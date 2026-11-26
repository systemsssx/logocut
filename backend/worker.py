"""Pre-warmed persistent compiler subprocess worker with watchdog timeout + async FFmpeg render manager."""

from __future__ import annotations

import multiprocessing
import queue
import threading
import time
import traceback
import uuid
from typing import Any, Dict, List, Optional

from . import strip_emoji
from .compiler import ExecutionError, compile_source
from .lexer_parser import SyntaxParseError
from .media_hub import MEDIA_HUB
from .renderer_ffmpeg import render_timeline_to_file


def _worker_loop(req_q: multiprocessing.Queue, resp_q: multiprocessing.Queue) -> None:
    while True:
        item = req_q.get()
        if item is None:
            break
        job_id = item["id"]
        op = item["op"]
        try:
            if op == "compile":
                for fld in item.get("known_folders") or []:
                    if fld not in MEDIA_HUB.list_folders():
                        try:
                            MEDIA_HUB.scan_folder(fld)
                        except Exception:
                            pass
                res = compile_source(item["source"], project_dir=item.get("project_dir"), media_hub=MEDIA_HUB)
                resp_q.put({"id": job_id, "ok": True, "data": res, "folders": MEDIA_HUB.list_folders()})
            else:
                resp_q.put({"id": job_id, "ok": False, "error": f"未知操作: {op}", "line": 1})
        except SyntaxParseError as ex:
            resp_q.put({"id": job_id, "ok": False, "error": strip_emoji(str(ex)), "line": ex.line})
        except ExecutionError as ex:
            resp_q.put({"id": job_id, "ok": False, "error": strip_emoji(str(ex)), "line": ex.line})
        except Exception as ex:
            resp_q.put({
                "id": job_id,
                "ok": False,
                "error": strip_emoji(f"时间线编译异常: {ex}"),
                "line": 1,
                "trace": traceback.format_exc(),
            })


class WatchdogWorkerPool:
    """Keeps one warm compiler subprocess alive; kills and restarts on timeout."""

    def __init__(self, timeout_sec: float = 8.0):
        self.timeout_sec = timeout_sec
        self._ctx = multiprocessing.get_context("spawn")
        self._lock = threading.Lock()
        self._proc: multiprocessing.Process | None = None
        self._req_q: multiprocessing.Queue | None = None
        self._resp_q: multiprocessing.Queue | None = None
        self._counter = 0

    def start(self) -> None:
        with self._lock:
            self._ensure_alive_locked()

    def _ensure_alive_locked(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        self._req_q = self._ctx.Queue()
        self._resp_q = self._ctx.Queue()
        self._proc = self._ctx.Process(target=_worker_loop, args=(self._req_q, self._resp_q), daemon=True)
        self._proc.start()

    def _kill_and_reset_locked(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.is_alive():
                    self._proc.kill()
                    self._proc.join(timeout=1.0)
            except Exception:
                pass
        self._proc = None
        self._req_q = None
        self._resp_q = None

    def run_job(self, op: str, **payload: Any) -> Dict[str, Any]:
        with self._lock:
            self._ensure_alive_locked()
            self._counter += 1
            job_id = self._counter
            assert self._req_q is not None and self._resp_q is not None
            payload["known_folders"] = MEDIA_HUB.list_folders()
            self._req_q.put({"id": job_id, "op": op, **payload})
            try:
                while True:
                    msg = self._resp_q.get(timeout=self.timeout_sec)
                    if msg.get("id") == job_id:
                        if msg.get("ok"):
                            # Sync any newly scanned folders & media items back into main server hub
                            for fld in msg.get("folders") or []:
                                if fld not in MEDIA_HUB.list_folders():
                                    try:
                                        MEDIA_HUB.scan_folder(fld)
                                    except Exception:
                                        pass
                            for m in (msg.get("data") or {}).get("media_used") or []:
                                if m.get("path") and not MEDIA_HUB.get_item(m.get("id", "")):
                                    MEDIA_HUB.probe_single(m["path"])
                        return msg
            except queue.Empty:
                self._kill_and_reset_locked()
                self._ensure_alive_locked()
                return {
                    "id": job_id,
                    "ok": False,
                    "error": f"编译超时（>{self.timeout_sec:.1f}s 已自动熔断），请检查是否存在死循环 REPEAT 或过长素材扫描。",
                    "line": 1,
                }

    def stop(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.is_alive() and self._req_q is not None:
                try:
                    self._req_q.put(None)
                    self._proc.join(timeout=1.0)
                except Exception:
                    pass
            self._kill_and_reset_locked()


class RenderJobManager:
    """Manages background FFmpeg export jobs with live progress and cancellation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._cancels: Dict[str, threading.Event] = {}

    def start_job(
        self,
        ir: Dict[str, Any],
        output_path: str,
        use_gpu: bool = True,
        codec: str = "h264",
    ) -> str:
        job_id = uuid.uuid4().hex[:10]
        cancel_ev = threading.Event()
        with self._lock:
            self._cancels[job_id] = cancel_ev
            self._jobs[job_id] = {
                "job_id": job_id,
                "status": "running",
                "progress_pct": 0.0,
                "message": "正在准备渲染管线...",
                "output_path": output_path,
                "codec": "",
                "size_bytes": 0,
                "elapsed_sec": 0.0,
                "error": "",
                "started_at": time.time(),
            }

        def _on_progress(pct: float, msg: str) -> None:
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id]["progress_pct"] = pct
                    self._jobs[job_id]["message"] = strip_emoji(msg)

        def _runner() -> None:
            try:
                res = render_timeline_to_file(
                    ir,
                    output_path=output_path,
                    use_gpu=use_gpu,
                    codec=codec,
                    progress_cb=_on_progress,
                    cancel_event=cancel_ev,
                )
                with self._lock:
                    self._jobs[job_id].update({
                        "status": "done",
                        "progress_pct": 100.0,
                        "message": f"导出完成 ({res['codec']} · {res['elapsed_sec']}s)",
                        "codec": res["codec"],
                        "size_bytes": res["size_bytes"],
                        "elapsed_sec": res["elapsed_sec"],
                    })
            except Exception as ex:
                status = "cancelled" if cancel_ev.is_set() else "error"
                with self._lock:
                    self._jobs[job_id].update({
                        "status": status,
                        "error": strip_emoji(str(ex)),
                        "message": strip_emoji(str(ex)),
                    })

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        return job_id

    def get_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancels.get(job_id)
            if ev:
                ev.set()
                return True
            return False
