"""FastAPI server for LogoCut workbench, media hub, FFmpeg async render, Premiere XML export, and AI bridge."""

from __future__ import annotations

import mimetypes
import os
import re
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from . import get_bundle_dir, strip_emoji
from .exporter_xml import export_ass, export_fcp7_xml, export_srt
from .media_hub import MEDIA_HUB
from .presets_catalog import EDITING_TEMPLATES
from .project_io import (
    format_lcut_project,
    get_last_dir,
    get_recent_projects,
    parse_lcut_project,
    record_last_dir,
    record_recent_project,
    win32_folder_dialog,
    win32_open_dialog,
    win32_save_dialog,
)
from .renderer_ffmpeg import render_timeline_to_file
from .worker import RenderJobManager, WatchdogWorkerPool

BASE_DIR = get_bundle_dir()
FRONTEND_DIR = BASE_DIR / "frontend"
PRESETS_DIR = BASE_DIR / "presets"
AI_GUIDE_PATH = BASE_DIR / "AI_EDITING_GUIDE.md"

worker_pool = WatchdogWorkerPool(timeout_sec=8.0)
render_manager = RenderJobManager()

_state_lock = threading.Lock()
WORKSPACE_STATE: Dict[str, Any] = {
    "source": "",
    "project_path": None,
    "ok": True,
    "duration": 0.0,
    "cursor": 0.0,
    "stats": {"video_count": 0, "audio_count": 0, "sub_count": 0, "marker_count": 0, "track_count": 0},
    "markers": [],
    "error": "",
    "updated_at": 0.0,
}

AI_PUSH_STATE: Dict[str, Any] = {
    "rev": 0,
    "source": "",
    "mode": "replace",
    "seek_time": None,
    "compile_result": None,
}


def _compact_summary(data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "elapsed_ms": data.get("elapsed_ms", 0.0),
        "project": data.get("project"),
        "duration": data.get("duration", 0.0),
        "cursor": data.get("cursor", 0.0),
        "stats": data.get("stats"),
        "markers": data.get("markers", []),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_pool.start()
    try:
        yield
    finally:
        worker_pool.stop()


app = FastAPI(title="LogoCut Timeline Engine & AI Bridge", lifespan=lifespan)


class CompileRequest(BaseModel):
    source: str
    project_dir: Optional[str] = None


class ScanFolderRequest(BaseModel):
    path: str
    recursive: bool = False


class RenderStartRequest(BaseModel):
    source: str
    output_path: Optional[str] = None
    suggested_name: str = "logocut_export"
    use_gpu: bool = True
    codec: str = "h264"
    project_dir: Optional[str] = None


class ExportSimpleRequest(BaseModel):
    source: str
    output_path: Optional[str] = None
    filename: str = "logocut_export"
    project_dir: Optional[str] = None


class AIPushRequest(BaseModel):
    source: str
    mode: str = "replace"
    seek_time: Optional[float] = None


class AIProbeRequest(BaseModel):
    path: str
    recursive: bool = False
    detect_silence: bool = False
    noise_db: float = -35.0
    min_silence_sec: float = 0.45


class ProjectOpenRequest(BaseModel):
    path: Optional[str] = None


class ProjectParseRequest(BaseModel):
    raw_content: str
    filename: str = "未命名工程.lcut"


class ProjectSaveRequest(BaseModel):
    path: Optional[str] = None
    suggested_name: str = "未命名工程.lcut"
    source: str = ""
    meta: Optional[Dict[str, Any]] = None
    save_as: bool = False


class ProjectExportDialogRequest(BaseModel):
    format: str = "mp4"  # mp4 | mov | wav | mp3 | xml | srt | ass
    source: str = ""
    suggested_name: str = "logocut_export"
    use_gpu: bool = True
    project_dir: Optional[str] = None


STARTUP_PROJECT_PATH: Optional[str] = None


def set_startup_project(path: Optional[str]) -> None:
    global STARTUP_PROJECT_PATH
    if path and os.path.isfile(path):
        STARTUP_PROJECT_PATH = os.path.abspath(path)
    else:
        STARTUP_PROJECT_PATH = None


def _compile_source_sync(source: str, project_dir: Optional[str] = None) -> Dict[str, Any]:
    res = worker_pool.run_job("compile", source=source, project_dir=project_dir)
    if not res.get("ok"):
        with _state_lock:
            WORKSPACE_STATE.update({
                "source": source,
                "ok": False,
                "error": res.get("error", "编译失败"),
                "updated_at": time.time(),
            })
        return {"ok": False, "error": strip_emoji(res.get("error", "编译失败")), "line": res.get("line", 1)}

    data = res["data"]
    summary = _compact_summary(data)
    with _state_lock:
        WORKSPACE_STATE.update({
            "source": source,
            "project_path": project_dir,
            "ok": True,
            "duration": summary["duration"],
            "cursor": summary["cursor"],
            "stats": summary["stats"],
            "markers": summary["markers"],
            "error": "",
            "updated_at": time.time(),
        })
    return data


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "app": "LogoCut", "version": "2.0", "ai_bridge": True}


@app.get("/api/templates")
def list_templates() -> Dict[str, List[Dict[str, str]]]:
    return {"templates": EDITING_TEMPLATES}


@app.get("/api/presets")
def list_presets() -> Dict[str, List[Dict[str, str]]]:
    items: List[Dict[str, str]] = []
    if PRESETS_DIR.exists():
        for p in sorted(PRESETS_DIR.glob("*.lcut")):
            text = p.read_text(encoding="utf-8")
            title = p.stem
            first_line = text.splitlines()[0].strip() if text else ""
            if first_line.startswith("//"):
                title = first_line[2:].strip()
            items.append({"id": p.stem, "title": title, "source": text})
    return {"presets": items}


# ==================== Media Hub & Range Streaming ====================

@app.post("/api/media/pick-folder")
def media_pick_folder() -> JSONResponse:
    if sys.platform != "win32":
        return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
    chosen = win32_folder_dialog(initial_dir=get_last_dir("media"), title="选择素材文件夹（支持视频/音频/图片/字幕/LUT）")
    if not chosen:
        return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
    try:
        items = MEDIA_HUB.scan_folder(chosen, recursive=False)
        record_last_dir(chosen, kind="media")
        return JSONResponse(status_code=200, content={
            "ok": True,
            "cancelled": False,
            "folder": chosen,
            "items": items,
            "all_items": MEDIA_HUB.list_all(),
            "folders": MEDIA_HUB.list_folders(),
        })
    except Exception as ex:
        return JSONResponse(status_code=422, content={"ok": False, "error": strip_emoji(str(ex))})


@app.post("/api/media/scan-folder")
def media_scan_folder(req: ScanFolderRequest) -> JSONResponse:
    try:
        items = MEDIA_HUB.scan_folder(req.path, recursive=req.recursive)
        record_last_dir(req.path, kind="media")
        return JSONResponse(status_code=200, content={
            "ok": True,
            "folder": os.path.abspath(req.path),
            "items": items,
            "all_items": MEDIA_HUB.list_all(),
            "folders": MEDIA_HUB.list_folders(),
        })
    except FileNotFoundError as ex:
        return JSONResponse(status_code=404, content={"ok": False, "error": str(ex)})
    except Exception as ex:
        return JSONResponse(status_code=422, content={"ok": False, "error": strip_emoji(str(ex))})


@app.get("/api/media/list")
def media_list() -> Dict[str, Any]:
    return {"ok": True, "items": MEDIA_HUB.list_all(), "folders": MEDIA_HUB.list_folders()}


@app.get("/api/media/thumb/{media_id}")
def media_thumb(media_id: str):
    p = MEDIA_HUB.get_thumbnail(media_id)
    if not p or not p.is_file():
        raise HTTPException(status_code=404, detail="No thumbnail")
    return FileResponse(str(p), media_type="image/jpeg")


@app.get("/api/media/filmstrip/{media_id}")
def media_filmstrip(media_id: str):
    p = MEDIA_HUB.get_filmstrip(media_id)
    if not p or not p.is_file():
        raise HTTPException(status_code=404, detail="No filmstrip")
    return FileResponse(str(p), media_type="image/jpeg")


@app.get("/api/media/proxy-status/{media_id}")
def media_proxy_status(media_id: str) -> Dict[str, Any]:
    return {"ok": True, "media_id": media_id, **MEDIA_HUB.get_proxy_status(media_id)}


@app.get("/api/media/waveform/{media_id}")
def media_waveform(media_id: str, samples: int = Query(360, ge=32, le=1200)) -> Dict[str, Any]:
    peaks = MEDIA_HUB.get_waveform(media_id, samples=samples)
    return {"ok": True, "media_id": media_id, "peaks": peaks}


@app.get("/api/media/stream/{media_id}")
async def media_stream(media_id: str, request: Request, proxy: int = Query(0)):
    item = MEDIA_HUB.get_item(media_id)
    if not item:
        raise HTTPException(status_code=404, detail="Media not found")
    file_path = MEDIA_HUB.ensure_proxy(media_id) if proxy else item["path"]
    if not file_path or not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="File missing on disk")

    file_size = os.path.getsize(file_path)
    mime, _ = mimetypes.guess_type(file_path)
    content_type = mime or "application/octet-stream"
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(file_path, media_type=content_type, headers={"Accept-Ranges": "bytes"})

    m = re.match(r"bytes=(\d+)-(\d*)", range_header.strip())
    if not m:
        raise HTTPException(status_code=416, detail="Invalid Range")
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else min(file_size - 1, start + 2 * 1024 * 1024 - 1)
    if start >= file_size or end < start:
        raise HTTPException(status_code=416, detail="Range Not Satisfiable")
    end = min(end, file_size - 1)
    chunk_len = end - start + 1

    def _iter_file():
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = chunk_len
            while remaining > 0:
                buf = f.read(min(65536, remaining))
                if not buf:
                    break
                remaining -= len(buf)
                yield buf

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_len),
    }
    return StreamingResponse(_iter_file(), status_code=206, media_type=content_type, headers=headers)


# ==================== Compile & Async Render & XML/Subtitle Export ====================

@app.post("/api/compile")
def compile_code(req: CompileRequest) -> JSONResponse:
    if not req.source.strip():
        empty_ir = {
            "ok": True,
            "elapsed_ms": 0.0,
            "project": {"width": 1920, "height": 1080, "fps": 30.0, "bpm": 120.0, "bpm_offset": 0.0, "bg": "#140E09"},
            "duration": 0.0,
            "cursor": 0.0,
            "active_track": "V1",
            "markers": [],
            "video_clips": [],
            "audio_clips": [],
            "subtitles": [],
            "adjustments": [],
            "media_used": [],
            "line_snapshots": {},
            "stats": {"video_count": 0, "audio_count": 0, "sub_count": 0, "marker_count": 0, "track_count": 0},
        }
        return JSONResponse(status_code=200, content=empty_ir)

    res = _compile_source_sync(req.source, project_dir=req.project_dir)
    return JSONResponse(status_code=200, content=res)


@app.post("/api/render/start")
def render_start(req: RenderStartRequest) -> JSONResponse:
    ir = _compile_source_sync(req.source, project_dir=req.project_dir)
    if not ir.get("ok"):
        return JSONResponse(status_code=422, content=ir)

    if req.output_path:
        out_p = os.path.abspath(req.output_path)
    else:
        stem = Path(req.suggested_name or "logocut_export").stem or "logocut_export"
        chosen = win32_save_dialog(
            default_name=f"{stem}.mp4",
            initial_dir=get_last_dir(),
            title="导出成片视频",
            filters=[
                ("MP4 视频 (*.mp4)", "*.mp4"),
                ("MOV 专业剪辑 (*.mov)", "*.mov"),
                ("WAV 纯音频 (*.wav)", "*.wav"),
                ("MP3 纯音频 (*.mp3)", "*.mp3"),
            ],
            def_ext="mp4",
        )
        if not chosen:
            return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
        out_p = os.path.abspath(chosen)
        record_last_dir(out_p)

    job_id = render_manager.start_job(ir, output_path=out_p, use_gpu=req.use_gpu, codec=req.codec)
    return JSONResponse(status_code=200, content={"ok": True, "cancelled": False, "job_id": job_id, "output_path": out_p})


@app.get("/api/render/status/{job_id}")
def render_status(job_id: str) -> JSONResponse:
    st = render_manager.get_status(job_id)
    if not st:
        return JSONResponse(status_code=404, content={"ok": False, "error": "找不到渲染任务"})
    return JSONResponse(status_code=200, content={"ok": True, **st})


@app.post("/api/render/cancel/{job_id}")
def render_cancel(job_id: str) -> Dict[str, Any]:
    return {"ok": render_manager.cancel_job(job_id)}


@app.post("/api/export/{fmt}")
def export_structured(fmt: str, req: ExportSimpleRequest):
    fmt_clean = fmt.lower().strip(".")
    if fmt_clean not in ("xml", "srt", "ass"):
        raise HTTPException(status_code=400, detail=f"不支持导出格式: {fmt}")

    ir = _compile_source_sync(req.source, project_dir=req.project_dir)
    if not ir.get("ok"):
        return JSONResponse(status_code=422, content=ir)

    if req.output_path:
        out_p = os.path.abspath(req.output_path)
        fn = {"xml": export_fcp7_xml, "srt": export_srt, "ass": export_ass}[fmt_clean]
        res = fn(ir, out_p)
        return JSONResponse(status_code=200, content=res)

    safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in req.filename).strip("_") or "logocut_export"
    fd, tmp_path = tempfile.mkstemp(prefix="logocut_", suffix=f".{fmt_clean}")
    os.close(fd)
    fn = {"xml": export_fcp7_xml, "srt": export_srt, "ass": export_ass}[fmt_clean]
    fn(ir, tmp_path)

    def _cleanup(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            pass

    return FileResponse(
        tmp_path,
        media_type="application/xml" if fmt_clean == "xml" else "text/plain; charset=utf-8",
        filename=f"{safe_name}.{fmt_clean}",
        background=BackgroundTask(_cleanup, tmp_path),
    )


@app.post("/api/project/export-dialog")
def project_export_dialog(req: ProjectExportDialogRequest) -> JSONResponse:
    fmt_clean = req.format.lower().strip(".")
    if fmt_clean not in ("mp4", "mov", "wav", "mp3", "xml", "srt", "ass"):
        raise HTTPException(status_code=400, detail=f"不支持导出格式: {req.format}")

    ir = _compile_source_sync(req.source, project_dir=req.project_dir)
    if not ir.get("ok"):
        return JSONResponse(status_code=422, content=ir)

    filters_map = {
        "mp4": [("MP4 H.264 成片 (*.mp4)", "*.mp4")],
        "mov": [("MOV 视频 (*.mov)", "*.mov")],
        "wav": [("WAV 无损音频 (*.wav)", "*.wav")],
        "mp3": [("MP3 音频 (*.mp3)", "*.mp3")],
        "xml": [("Premiere Pro FCP7 XML (*.xml)", "*.xml")],
        "srt": [("SRT 外挂字幕 (*.srt)", "*.srt")],
        "ass": [("ASS 特效字幕 (*.ass)", "*.ass")],
    }
    stem = Path(req.suggested_name or "logocut_export").stem or "logocut_export"
    chosen = win32_save_dialog(
        default_name=f"{stem}.{fmt_clean}",
        initial_dir=get_last_dir(),
        title=f"导出 {fmt_clean.upper()} 文件",
        filters=filters_map[fmt_clean] + [("所有文件 (*.*)", "*.*")],
        def_ext=fmt_clean,
    )
    if not chosen:
        return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})

    out_path = os.path.abspath(chosen)
    record_last_dir(out_path)

    if fmt_clean in ("xml", "srt", "ass"):
        fn = {"xml": export_fcp7_xml, "srt": export_srt, "ass": export_ass}[fmt_clean]
        res = fn(ir, out_path)
        return JSONResponse(status_code=200, content={
            "ok": True,
            "cancelled": False,
            "async": False,
            "path": out_path,
            "name": Path(out_path).name,
            **res,
        })

    job_id = render_manager.start_job(ir, output_path=out_path, use_gpu=req.use_gpu, codec="h264")
    return JSONResponse(status_code=200, content={
        "ok": True,
        "cancelled": False,
        "async": True,
        "job_id": job_id,
        "path": out_path,
        "name": Path(out_path).name,
    })


# ==================== AI Dedicated Editing Bridge ====================

@app.get("/api/ai/spec")
def ai_get_spec() -> Dict[str, Any]:
    guide = AI_GUIDE_PATH.read_text(encoding="utf-8") if AI_GUIDE_PATH.exists() else ""
    return {
        "ok": True,
        "guide": guide,
        "endpoints": [
            {"method": "GET", "path": "/api/ai/spec", "desc": "获取完整 AI 剪辑指令规范"},
            {"method": "GET", "path": "/api/ai/workspace", "desc": "读取当前窗口代码、时长、轨道与标记信息"},
            {"method": "POST", "path": "/api/ai/probe", "desc": "扫描素材文件夹并提取时长/分辨率/静音段"},
            {"method": "POST", "path": "/api/ai/compile", "desc": "静默预编译时间线并返回体检指标"},
            {"method": "POST", "path": "/api/ai/push", "desc": "推送代码至桌面窗口实时刷新监视器与波形条"},
            {"method": "POST", "path": "/api/ai/render", "desc": "同步渲染导出 MP4 / MOV / WAV 成片"},
            {"method": "POST", "path": "/api/ai/export-xml", "desc": "直接导出 Premiere Pro FCP7 XML / SRT / ASS"},
        ],
    }


@app.get("/api/ai/workspace")
def ai_get_workspace() -> Dict[str, Any]:
    with _state_lock:
        ws = dict(WORKSPACE_STATE)
    ws["loaded_folders"] = MEDIA_HUB.list_folders()
    ws["media_count"] = len(MEDIA_HUB.list_all())
    return ws


@app.post("/api/ai/probe")
def ai_probe(req: AIProbeRequest) -> JSONResponse:
    p = Path(req.path)
    if p.is_dir():
        items = MEDIA_HUB.scan_folder(str(p), recursive=req.recursive)
    elif p.is_file():
        one = MEDIA_HUB.probe_single(str(p))
        items = [one] if one else []
    else:
        return JSONResponse(status_code=404, content={"ok": False, "error": f"路径不存在: {req.path}"})

    if req.detect_silence:
        enriched = []
        for it in items:
            copy_it = dict(it)
            if copy_it.get("has_audio"):
                copy_it["silences"] = MEDIA_HUB.detect_silence(
                    copy_it["path"],
                    noise_db=req.noise_db,
                    min_dur=req.min_silence_sec,
                    total_duration=copy_it.get("duration"),
                )
            enriched.append(copy_it)
        items = enriched

    return JSONResponse(status_code=200, content={"ok": True, "count": len(items), "items": items})


@app.post("/api/ai/compile")
def ai_compile(req: CompileRequest) -> JSONResponse:
    res = worker_pool.run_job("compile", source=req.source, project_dir=req.project_dir)
    if not res.get("ok"):
        return JSONResponse(status_code=200, content={"ok": False, "error": res.get("error", "编译失败"), "line": res.get("line", 1)})
    return JSONResponse(status_code=200, content=_compact_summary(res["data"]))


@app.post("/api/ai/push")
def ai_push(req: AIPushRequest) -> JSONResponse:
    mode = req.mode if req.mode in ("replace", "append") else "replace"
    with _state_lock:
        cur_src = WORKSPACE_STATE.get("source", "")
        proj_dir = WORKSPACE_STATE.get("project_path")
    full_source = (cur_src.rstrip() + "\n\n" + req.source) if (mode == "append" and cur_src.strip()) else req.source

    res = worker_pool.run_job("compile", source=full_source, project_dir=proj_dir)
    if not res.get("ok"):
        return JSONResponse(status_code=422, content={"ok": False, "error": res.get("error", "推送前预编译失败"), "line": res.get("line", 1)})

    data = res["data"]
    summary = _compact_summary(data)
    with _state_lock:
        AI_PUSH_STATE["rev"] += 1
        AI_PUSH_STATE["source"] = full_source
        AI_PUSH_STATE["mode"] = mode
        AI_PUSH_STATE["seek_time"] = req.seek_time
        AI_PUSH_STATE["compile_result"] = data
        rev = AI_PUSH_STATE["rev"]
        WORKSPACE_STATE.update({
            "source": full_source,
            "ok": True,
            "duration": summary["duration"],
            "cursor": summary["cursor"],
            "stats": summary["stats"],
            "markers": summary["markers"],
            "error": "",
            "updated_at": time.time(),
        })
    return JSONResponse(status_code=200, content={"rev": rev, **summary})


@app.get("/api/ai/poll")
def ai_poll(since: int = Query(0, ge=0)) -> Dict[str, Any]:
    with _state_lock:
        if AI_PUSH_STATE["rev"] <= since:
            return {"has_update": False, "rev": AI_PUSH_STATE["rev"]}
        return {
            "has_update": True,
            "rev": AI_PUSH_STATE["rev"],
            "source": AI_PUSH_STATE["source"],
            "mode": AI_PUSH_STATE["mode"],
            "seek_time": AI_PUSH_STATE["seek_time"],
            "compile_result": AI_PUSH_STATE["compile_result"],
        }


@app.post("/api/ai/render")
def ai_render(req: RenderStartRequest) -> JSONResponse:
    ir = _compile_source_sync(req.source, project_dir=req.project_dir)
    if not ir.get("ok"):
        return JSONResponse(status_code=422, content=ir)
    out_p = req.output_path or str(Path(tempfile.gettempdir()) / f"{req.suggested_name}.mp4")
    res = render_timeline_to_file(ir, output_path=out_p, use_gpu=req.use_gpu, codec=req.codec)
    return JSONResponse(status_code=200, content=res)


@app.post("/api/ai/export-xml")
def ai_export_xml(req: ExportSimpleRequest) -> JSONResponse:
    ir = _compile_source_sync(req.source, project_dir=req.project_dir)
    if not ir.get("ok"):
        return JSONResponse(status_code=422, content=ir)
    out_p = req.output_path or str(Path(tempfile.gettempdir()) / f"{req.filename}.xml")
    ext = Path(out_p).suffix.lower()
    if ext == ".srt":
        res = export_srt(ir, out_p)
    elif ext == ".ass":
        res = export_ass(ir, out_p)
    else:
        res = export_fcp7_xml(ir, out_p)
    return JSONResponse(status_code=200, content=res)


# ==================== Native .lcut Project Endpoints ====================

@app.get("/api/project/state")
def project_state() -> Dict[str, Any]:
    startup_obj: Optional[Dict[str, Any]] = None
    if STARTUP_PROJECT_PATH and os.path.isfile(STARTUP_PROJECT_PATH):
        try:
            raw = Path(STARTUP_PROJECT_PATH).read_text(encoding="utf-8")
            parsed = parse_lcut_project(raw, STARTUP_PROJECT_PATH)
            recent = record_recent_project(STARTUP_PROJECT_PATH)
            pdir = str(Path(STARTUP_PROJECT_PATH).parent)
            comp = _compile_source_sync(parsed["source"], project_dir=pdir)
            startup_obj = {
                "path": STARTUP_PROJECT_PATH,
                "name": Path(STARTUP_PROJECT_PATH).name,
                "source": parsed["source"],
                "meta": parsed["meta"],
                "compile_result": comp,
            }
        except Exception:
            recent = get_recent_projects()
    else:
        recent = get_recent_projects()

    return {
        "ok": True,
        "native_dialog": sys.platform == "win32",
        "recent": recent,
        "startup_project": startup_obj,
        "media_items": MEDIA_HUB.list_all(),
    }


@app.post("/api/project/open")
def project_open(req: ProjectOpenRequest) -> JSONResponse:
    if req.path:
        chosen_path = os.path.abspath(req.path)
        if not os.path.isfile(chosen_path):
            return JSONResponse(status_code=404, content={"ok": False, "error": f"找不到工程文件: {chosen_path}"})
    else:
        chosen = win32_open_dialog(initial_dir=get_last_dir())
        if not chosen:
            return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
        chosen_path = os.path.abspath(chosen)

    try:
        raw = Path(chosen_path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = Path(chosen_path).read_text(encoding="gbk", errors="replace")
    except OSError as ex:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"读取工程文件失败: {ex}"})

    parsed = parse_lcut_project(raw, chosen_path)
    recent = record_recent_project(chosen_path)
    pdir = str(Path(chosen_path).parent)
    comp = _compile_source_sync(parsed["source"], project_dir=pdir)
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "cancelled": False,
            "path": chosen_path,
            "name": Path(chosen_path).name,
            "source": parsed["source"],
            "meta": parsed["meta"],
            "compile_result": comp,
            "recent": recent,
            "media_items": MEDIA_HUB.list_all(),
        },
    )


@app.post("/api/project/parse")
def project_parse(req: ProjectParseRequest) -> JSONResponse:
    parsed = parse_lcut_project(req.raw_content, None)
    comp = _compile_source_sync(parsed["source"])
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "path": None,
            "name": req.filename or parsed["name"],
            "source": parsed["source"],
            "meta": parsed["meta"],
            "compile_result": comp,
            "media_items": MEDIA_HUB.list_all(),
        },
    )


@app.post("/api/project/save")
def project_save(req: ProjectSaveRequest) -> JSONResponse:
    if req.path and not req.save_as:
        target_path = os.path.abspath(req.path)
    else:
        init_dir = str(Path(req.path).parent) if req.path and os.path.isdir(str(Path(req.path).parent)) else get_last_dir()
        default_name = Path(req.path).name if req.path else (req.suggested_name or "未命名工程.lcut")
        if not default_name.lower().endswith(".lcut"):
            default_name += ".lcut"
        chosen = win32_save_dialog(
            default_name=default_name,
            initial_dir=init_dir,
            title="保存 LogoCut 工程文件",
            filters=[("LogoCut 剪辑工程 (*.lcut)", "*.lcut"), ("所有文件 (*.*)", "*.*")],
            def_ext="lcut",
        )
        if not chosen:
            return JSONResponse(status_code=200, content={"ok": True, "cancelled": True})
        target_path = os.path.abspath(chosen)

    meta_dict = dict(req.meta or {})
    meta_dict["name"] = Path(target_path).name
    formatted = format_lcut_project(req.source, meta_dict)

    try:
        Path(target_path).parent.mkdir(parents=True, exist_ok=True)
        Path(target_path).write_text(formatted, encoding="utf-8")
    except OSError as ex:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"保存工程失败: {ex}"})

    recent = record_recent_project(target_path)
    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "cancelled": False,
            "path": target_path,
            "name": Path(target_path).name,
            "saved_content": formatted,
            "recent": recent,
        },
    )


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
