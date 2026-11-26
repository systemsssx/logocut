"""Media folder scanner, ffprobe metadata cache, waveform/thumbnail/proxy generator, silence detector, and SRT/ASS parser."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from . import find_ffmpeg, find_ffprobe

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts"}
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".aac", ".m4a", ".ogg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
SUB_EXTS = {".srt", ".ass"}
LUT_EXTS = {".cube"}
ALL_MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS | IMAGE_EXTS | SUB_EXTS | LUT_EXTS

_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9eE+\-.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9eE+\-.]+)")
_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def _subproc_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _cache_root() -> Path:
    primary = Path.home() / ".logocut" / "cache"
    try:
        primary.mkdir(parents=True, exist_ok=True)
        return primary
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "logocut_cache"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def make_media_id(abs_path: str) -> str:
    norm = os.path.normcase(os.path.abspath(abs_path))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def classify_ext(ext: str) -> Optional[str]:
    e = ext.lower()
    if e in VIDEO_EXTS:
        return "video"
    if e in AUDIO_EXTS:
        return "audio"
    if e in IMAGE_EXTS:
        return "image"
    if e in SUB_EXTS:
        return "sub"
    if e in LUT_EXTS:
        return "lut"
    return None


def _parse_fps_str(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        a, b = rate_str.split("/", 1)
        try:
            den = float(b)
            return round(float(a) / den, 3) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 0.0


def parse_subtitle_file(path: str) -> List[Dict[str, Any]]:
    """Parse .srt or .ass subtitle file into standardized event dicts."""
    p = Path(path)
    if not p.is_file():
        return []
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raw = p.read_text(encoding="gbk", errors="replace")

    ext = p.suffix.lower()
    events: List[Dict[str, Any]] = []

    if ext == ".srt":
        blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
        for blk in blocks:
            lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
            if not lines:
                continue
            time_idx = 0
            m = _SRT_TIME_RE.search(lines[0])
            if not m and len(lines) > 1:
                time_idx = 1
                m = _SRT_TIME_RE.search(lines[1])
            if not m:
                continue
            h1, m1, s1, ms1, h2, m2, s2, ms2 = m.groups()
            t0 = int(h1) * 3600 + int(m1) * 60 + int(s1) + int(ms1.ljust(3, "0")) / 1000.0
            t1 = int(h2) * 3600 + int(m2) * 60 + int(s2) + int(ms2.ljust(3, "0")) / 1000.0
            text_lines = lines[time_idx + 1:]
            txt = "\n".join(_HTML_TAG_RE.sub("", t) for t in text_lines).strip()
            if txt and t1 > t0:
                events.append({"start": round(t0, 4), "end": round(t1, 4), "text": txt})
        return events

    if ext == ".ass":
        in_events = False
        format_cols: List[str] = []
        for line in raw.splitlines():
            s = line.strip()
            if s.startswith("["):
                in_events = s.lower() == "[events]"
                continue
            if not in_events:
                continue
            if s.lower().startswith("format:"):
                cols = [c.strip().lower() for c in s[7:].split(",")]
                format_cols = cols
                continue
            if s.lower().startswith("dialogue:"):
                payload = s[9:].lstrip()
                ncols = len(format_cols) if format_cols else 10
                parts = payload.split(",", maxsplit=ncols - 1)
                if len(parts) < 3:
                    continue
                idx_start = format_cols.index("start") if "start" in format_cols else 1
                idx_end = format_cols.index("end") if "end" in format_cols else 2
                idx_text = format_cols.index("text") if "text" in format_cols else len(parts) - 1
                t0 = _parse_ass_time(parts[idx_start])
                t1 = _parse_ass_time(parts[idx_end])
                txt = _ASS_TAG_RE.sub("", parts[idx_text]).replace("\\N", "\n").replace("\\n", "\n").strip()
                if txt and t1 > t0:
                    events.append({"start": round(t0, 4), "end": round(t1, 4), "text": txt})
        return events

    return events


def _parse_ass_time(s: str) -> float:
    m = re.match(r"(\d+):(\d{2}):(\d{2})(?:\.(\d+))?", s.strip())
    if not m:
        return 0.0
    h, mn, sc, cs = m.groups()
    frac = float(f"0.{cs}") if cs else 0.0
    return int(h) * 3600 + int(mn) * 60 + int(sc) + frac


class MediaHub:
    """Thread-safe media inventory, ffprobe cache, waveform/thumbnail/proxy cache & silence detector."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache_dir = _cache_root()
        self._meta_index_path = self._cache_dir / "media_meta_index.json"
        self._meta_cache: Dict[str, Dict[str, Any]] = self._load_json(self._meta_index_path, {})
        self._silence_cache: Dict[Tuple[str, float, float, float], List[Tuple[float, float]]] = {}
        self._id_to_item: Dict[str, Dict[str, Any]] = {}
        self._path_to_id: Dict[str, str] = {}
        self._folders: Dict[str, List[Dict[str, Any]]] = {}
        self._folder_order: List[str] = []
        self._proxy_building: set[str] = set()

    @staticmethod
    def _load_json(path: Path, default: Any) -> Any:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return default
        return default

    def _save_meta_index(self) -> None:
        try:
            self._meta_index_path.write_text(
                json.dumps(self._meta_cache, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _probe_via_ffprobe(self, path: Path, kind: str) -> Dict[str, Any]:
        st = path.stat()
        abs_p = os.path.abspath(str(path))
        norm_key = os.path.normcase(abs_p)
        mid = make_media_id(abs_p)

        with self._lock:
            cached = self._meta_cache.get(norm_key)
            if cached and cached.get("mtime") == st.st_mtime and cached.get("size_bytes") == st.st_size:
                item = dict(cached)
                item["id"] = mid
                item["path"] = abs_p
                return item

        duration = 0.0
        width = 0
        height = 0
        fps = 0.0
        has_video = kind in ("video", "image")
        has_audio = kind == "audio"
        codec = kind

        if kind in ("video", "audio", "image"):
            cmd = [
                find_ffprobe(),
                "-v", "quiet",
                "-print_format", "json",
                "-show_format",
                "-show_streams",
                abs_p,
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=12,
                    creationflags=_subproc_flags(),
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    info = json.loads(proc.stdout)
                    fmt = info.get("format") or {}
                    try:
                        duration = float(fmt.get("duration") or 0.0)
                    except (TypeError, ValueError):
                        duration = 0.0
                    streams = info.get("streams") or []
                    has_video = False
                    has_audio = False
                    for s in streams:
                        stype = s.get("codec_type")
                        if stype == "video" and s.get("codec_name") not in ("mjpeg", "png") or (stype == "video" and kind in ("video", "image")):
                            if not has_video:
                                has_video = True
                                width = int(s.get("width") or 0)
                                height = int(s.get("height") or 0)
                                fps = _parse_fps_str(str(s.get("r_frame_rate") or ""))
                                codec = str(s.get("codec_name") or codec)
                                if duration <= 0.0 and s.get("duration"):
                                    try:
                                        duration = float(s["duration"])
                                    except (TypeError, ValueError):
                                        pass
                        elif stype == "audio":
                            has_audio = True
                            if codec == kind:
                                codec = str(s.get("codec_name") or codec)
                            if duration <= 0.0 and s.get("duration"):
                                try:
                                    duration = float(s["duration"])
                                except (TypeError, ValueError):
                                    pass
            except Exception:
                pass

        if kind == "image":
            duration = 5.0
            has_video = True
            has_audio = False
            if width == 0 or height == 0:
                try:
                    with Image.open(abs_p) as im:
                        width, height = im.size
                except Exception:
                    pass
        elif kind == "sub":
            evs = parse_subtitle_file(abs_p)
            duration = max((e["end"] for e in evs), default=0.0)
            has_video = False
            has_audio = False
        elif kind == "lut":
            duration = 0.0
            has_video = False
            has_audio = False

        item = {
            "id": mid,
            "name": path.name,
            "stem": path.stem,
            "ext": path.suffix.lower(),
            "kind": kind,
            "path": abs_p,
            "rel_path": path.name,
            "folder": str(path.parent),
            "duration": round(duration, 4),
            "width": width,
            "height": height,
            "fps": fps,
            "has_video": has_video,
            "has_audio": has_audio,
            "codec": codec,
            "size_bytes": st.st_size,
            "mtime": st.st_mtime,
        }

        with self._lock:
            self._meta_cache[norm_key] = dict(item)
        return item

    def _register_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._id_to_item[item["id"]] = item
            self._path_to_id[os.path.normcase(item["path"])] = item["id"]
        return item

    def probe_single(self, file_path: str) -> Optional[Dict[str, Any]]:
        p = Path(file_path)
        if not p.is_file():
            return None
        kind = classify_ext(p.suffix)
        if not kind:
            return None
        item = self._probe_via_ffprobe(p, kind)
        self._register_item(item)
        with self._lock:
            self._save_meta_index()
        return item

    def scan_folder(self, folder_path: str, recursive: bool = False) -> List[Dict[str, Any]]:
        root = Path(folder_path)
        if not root.is_dir():
            raise FileNotFoundError(f"找不到素材文件夹: {folder_path}")

        candidates: List[Tuple[Path, str]] = []
        iterator = root.rglob("*") if recursive else root.iterdir()
        for entry in sorted(iterator, key=lambda x: str(x).lower()):
            if not entry.is_file():
                continue
            kind = classify_ext(entry.suffix)
            if kind:
                candidates.append((entry, kind))

        items: List[Dict[str, Any]] = []
        if candidates:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [(p, pool.submit(self._probe_via_ffprobe, p, k)) for p, k in candidates]
                for p, fut in futures:
                    try:
                        item = fut.result()
                        try:
                            item["rel_path"] = str(p.relative_to(root)).replace("\\", "/")
                        except ValueError:
                            item["rel_path"] = p.name
                        item["folder"] = os.path.abspath(str(root))
                        self._register_item(item)
                        items.append(item)
                    except Exception:
                        continue

        norm_folder = os.path.normcase(os.path.abspath(str(root)))
        with self._lock:
            self._folders[norm_folder] = items
            if norm_folder not in self._folder_order:
                self._folder_order.append(norm_folder)
            self._save_meta_index()
        return items

    def get_item(self, media_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            it = self._id_to_item.get(media_id)
            return dict(it) if it else None

    def get_path(self, media_id: str) -> Optional[str]:
        with self._lock:
            it = self._id_to_item.get(media_id)
            return it["path"] if it else None

    def list_folders(self) -> List[str]:
        with self._lock:
            out: List[str] = []
            for nf in self._folder_order:
                items = self._folders.get(nf) or []
                out.append(items[0]["folder"] if items else nf)
            return out

    def list_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            seen = set()
            result: List[Dict[str, Any]] = []
            for nf in self._folder_order:
                for it in self._folders.get(nf, []):
                    if it["id"] not in seen:
                        seen.add(it["id"])
                        result.append(dict(it))
            for mid, it in self._id_to_item.items():
                if mid not in seen:
                    seen.add(mid)
                    result.append(dict(it))
            return result

    def resolve_media(
        self,
        ref: Any,
        bound_folders: Optional[List[List[Dict[str, Any]]]] = None,
        project_dir: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve a string stem/filename/relative path/absolute path or pre-resolved media dict."""
        if isinstance(ref, dict) and ref.get("path"):
            return self._register_item(ref)
        if not isinstance(ref, str):
            return None
        key = ref.strip()
        if not key:
            return None
        key_low = key.lower()
        key_stem_low = Path(key).stem.lower()

        # 1. Search explicitly bound FOLDER lists in script order
        if bound_folders:
            for flist in bound_folders:
                for it in flist:
                    if it["stem"].lower() == key_low or it["name"].lower() == key_low or it.get("rel_path", "").lower() == key_low:
                        return self._register_item(it)
            for flist in bound_folders:
                for it in flist:
                    if it["stem"].lower() == key_stem_low:
                        return self._register_item(it)

        # 2. Search already-scanned media hub inventory (e.g. imported via UI folder picker)
        with self._lock:
            all_items = list(self._id_to_item.values())
        for it in all_items:
            if it["stem"].lower() == key_low or it["name"].lower() == key_low:
                return it

        # 3. Direct filesystem path (project-relative or absolute)
        candidates: List[Path] = []
        p = Path(key)
        if p.is_absolute():
            candidates.append(p)
        else:
            if project_dir:
                candidates.append(Path(project_dir) / key)
            candidates.append(p)
            # Also try inside already-loaded folders with optional extensions
            for fld in self.list_folders():
                candidates.append(Path(fld) / key)

        for cand in candidates:
            if cand.is_file():
                probed = self.probe_single(str(cand))
                if probed:
                    return probed
        return None

    def get_waveform(self, media_id: str, samples: int = 360) -> List[float]:
        item = self.get_item(media_id)
        if not item or not item.get("has_audio"):
            return []
        cache_file = self._cache_dir / f"wave_{media_id}_{int(item['mtime'])}_{samples}.json"
        if cache_file.is_file():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except Exception:
                pass

        cmd = [
            find_ffmpeg(),
            "-v", "error",
            "-i", item["path"],
            "-vn",
            "-ac", "1",
            "-ar", "4000",
            "-f", "s16le",
            "pipe:1",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=20,
                creationflags=_subproc_flags(),
            )
            if proc.returncode != 0 or not proc.stdout:
                return []
            pcm = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
            if pcm.size == 0:
                return []
            pcm = np.abs(pcm) / 32768.0
            n = max(16, int(samples))
            if pcm.size <= n:
                peaks = [round(float(v), 4) for v in pcm]
            else:
                chunks = np.array_split(pcm, n)
                peaks = [round(float(np.max(c)), 4) if c.size > 0 else 0.0 for c in chunks]
            max_p = max(peaks, default=1.0)
            if max_p > 0.05:
                peaks = [round(min(1.0, v / max_p), 4) for v in peaks]
            try:
                cache_file.write_text(json.dumps(peaks), encoding="utf-8")
            except OSError:
                pass
            return peaks
        except Exception:
            return []

    def get_thumbnail(self, media_id: str) -> Optional[Path]:
        item = self.get_item(media_id)
        if not item:
            return None
        cache_file = self._cache_dir / f"thumb_{media_id}_{int(item['mtime'])}.jpg"
        if cache_file.is_file() and cache_file.stat().st_size > 0:
            return cache_file

        if item["kind"] == "image":
            try:
                with Image.open(item["path"]) as im:
                    im = im.convert("RGBA")
                    bg = Image.new("RGBA", im.size, (20, 14, 9, 255))
                    merged = Image.alpha_composite(bg, im).convert("RGB")
                    merged.thumbnail((240, 240))
                    merged.save(cache_file, format="JPEG", quality=84)
                return cache_file
            except Exception:
                return None

        if item["kind"] == "video":
            seek_t = min(1.0, max(0.0, item["duration"] * 0.15))
            cmd = [
                find_ffmpeg(),
                "-y",
                "-v", "error",
                "-ss", f"{seek_t:.3f}",
                "-i", item["path"],
                "-vframes", "1",
                "-vf", "scale=240:-2",
                "-q:v", "5",
                str(cache_file),
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=12, creationflags=_subproc_flags())
                if proc.returncode == 0 and cache_file.is_file():
                    return cache_file
            except Exception:
                pass
        return None

    def get_filmstrip(self, media_id: str, max_frames: int = 32, tile_w: int = 96, tile_h: int = 54) -> Optional[Path]:
        """Generate a lightweight horizontal filmstrip JPEG via parallel keyframe seeks (fast even for 4K 120Hz)."""
        item = self.get_item(media_id)
        if not item:
            return None
        dur = float(item.get("duration") or 0.0)
        count = 1 if item["kind"] == "image" else max(6, min(max_frames, int(round(dur * 1.5)) if dur > 0 else 10))
        cache_file = self._cache_dir / f"strip_{media_id}_{int(item['mtime'])}_{count}_{tile_w}x{tile_h}.jpg"
        if cache_file.is_file() and cache_file.stat().st_size > 200:
            return cache_file

        if item["kind"] == "image":
            try:
                with Image.open(item["path"]) as im:
                    im = im.convert("RGBA")
                    bg = Image.new("RGBA", im.size, (20, 14, 9, 255))
                    rgb = Image.alpha_composite(bg, im).convert("RGB")
                    rgb.thumbnail((tile_w, tile_h))
                    canvas = Image.new("RGB", (tile_w, tile_h), (20, 14, 9))
                    canvas.paste(rgb, ((tile_w - rgb.width) // 2, (tile_h - rgb.height) // 2))
                    canvas.save(cache_file, format="JPEG", quality=84)
                return cache_file
            except Exception:
                return None

        if item["kind"] != "video":
            return None

        ff = find_ffmpeg()
        src_path = item["path"]
        eff_dur = max(0.2, dur)

        def _grab_tile(idx: int) -> Tuple[int, Optional[Image.Image]]:
            t_seek = min(max(0.0, eff_dur - 0.05), (idx + 0.5) / count * eff_dur)
            cmd = [
                ff, "-v", "error",
                "-ss", f"{t_seek:.3f}",
                "-i", src_path,
                "-frames:v", "1",
                "-vf", f"scale={tile_w}:{tile_h}:force_original_aspect_ratio=increase,crop={tile_w}:{tile_h}",
                "-q:v", "6",
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "pipe:1",
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=12, creationflags=_subproc_flags())
                if proc.returncode == 0 and proc.stdout:
                    im = Image.open(io.BytesIO(proc.stdout)).convert("RGB")
                    return idx, im
            except Exception:
                pass
            return idx, None

        strip = Image.new("RGB", (count * tile_w, tile_h), (20, 14, 9))
        got_any = False
        with ThreadPoolExecutor(max_workers=6) as pool:
            for idx, tile in pool.map(_grab_tile, range(count)):
                if tile is not None:
                    if tile.size != (tile_w, tile_h):
                        tile = tile.resize((tile_w, tile_h))
                    strip.paste(tile, (idx * tile_w, 0))
                    got_any = True

        if not got_any:
            return None
        tmp_out = cache_file.with_suffix(".tmp.jpg")
        try:
            strip.save(tmp_out, format="JPEG", quality=80)
            os.replace(tmp_out, cache_file)
            return cache_file
        except OSError:
            return None

    def _needs_proxy(self, item: Dict[str, Any]) -> bool:
        if item.get("kind") != "video":
            return False
        return (
            int(item.get("width") or 0) > 1280
            or float(item.get("fps") or 0.0) > 61.0
            or item.get("ext", "") not in (".mp4", ".webm")
        )

    def get_proxy_status(self, media_id: str) -> Dict[str, Any]:
        item = self.get_item(media_id)
        if not item:
            return {"needed": False, "ready": False, "building": False}
        if not self._needs_proxy(item):
            return {"needed": False, "ready": True, "building": False}
        proxy_file = self._cache_dir / f"proxy_{media_id}_{int(item['mtime'])}.mp4"
        ready = proxy_file.is_file() and proxy_file.stat().st_size > 1024
        with self._lock:
            building = media_id in self._proxy_building
        return {"needed": True, "ready": ready, "building": building}

    def get_proxy_nonblocking(self, media_id: str) -> Optional[str]:
        """Return ready 720p30 proxy immediately; if not built yet, start background NVENC build and stream original."""
        item = self.get_item(media_id)
        if not item:
            return None
        if not self._needs_proxy(item):
            return item["path"]

        proxy_file = self._cache_dir / f"proxy_{media_id}_{int(item['mtime'])}.mp4"
        if proxy_file.is_file() and proxy_file.stat().st_size > 1024:
            return str(proxy_file)

        with self._lock:
            if media_id not in self._proxy_building:
                self._proxy_building.add(media_id)
                t = threading.Thread(
                    target=self._build_proxy_bg,
                    args=(media_id, item["path"], proxy_file),
                    daemon=True,
                )
                t.start()
        return item["path"]

    def _build_proxy_bg(self, media_id: str, src_path: str, proxy_file: Path) -> None:
        tmp_file = proxy_file.with_suffix(".tmp.mp4")
        ff = find_ffmpeg()
        try:
            # Prefer RTX h264_nvenc with dense 1-sec keyframes (-g 30) for instant scrubbing
            cmds = [
                [
                    ff, "-y", "-v", "error", "-i", src_path,
                    "-vf", "scale='min(1280,iw)':-2,fps=30",
                    "-c:v", "h264_nvenc", "-preset", "p1", "-cq", "26", "-g", "30", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                    str(tmp_file),
                ],
                [
                    ff, "-y", "-v", "error", "-i", src_path,
                    "-vf", "scale='min(1280,iw)':-2,fps=30",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-g", "30", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                    str(tmp_file),
                ],
            ]
            for cmd in cmds:
                proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=_subproc_flags())
                if proc.returncode == 0 and tmp_file.is_file() and tmp_file.stat().st_size > 1024:
                    os.replace(tmp_file, proxy_file)
                    break
        except Exception:
            try:
                if tmp_file.is_file():
                    tmp_file.unlink()
            except OSError:
                pass
        finally:
            with self._lock:
                self._proxy_building.discard(media_id)

    def ensure_proxy(self, media_id: str) -> Optional[str]:
        return self.get_proxy_nonblocking(media_id)

    def detect_silence(
        self,
        path: str,
        noise_db: float = -35.0,
        min_dur: float = 0.45,
        total_duration: Optional[float] = None,
    ) -> List[Tuple[float, float]]:
        abs_p = os.path.abspath(path)
        try:
            mtime = os.path.getmtime(abs_p)
        except OSError:
            return []

        key = (os.path.normcase(abs_p), mtime, round(float(noise_db), 1), round(float(min_dur), 3))
        with self._lock:
            if key in self._silence_cache:
                return list(self._silence_cache[key])

        cmd = [
            find_ffmpeg(),
            "-hide_banner",
            "-nostats",
            "-i", abs_p,
            "-vn",
            "-af", f"silencedetect=noise={noise_db:.1f}dB:d={min_dur:.3f}",
            "-f", "null",
            "-",
        ]
        intervals: List[Tuple[float, float]] = []
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=_subproc_flags(),
            )
            cur_start: Optional[float] = None
            for line in (proc.stderr or "").splitlines():
                ms = _SILENCE_START_RE.search(line)
                if ms:
                    try:
                        cur_start = float(ms.group(1))
                    except ValueError:
                        cur_start = None
                    continue
                me = _SILENCE_END_RE.search(line)
                if me and cur_start is not None:
                    try:
                        end_t = float(me.group(1))
                        if end_t > cur_start:
                            intervals.append((round(cur_start, 4), round(end_t, 4)))
                    except ValueError:
                        pass
                    cur_start = None
            if cur_start is not None and total_duration and total_duration > cur_start + min_dur * 0.5:
                intervals.append((round(cur_start, 4), round(total_duration, 4)))
        except Exception:
            intervals = []

        with self._lock:
            self._silence_cache[key] = list(intervals)
        return intervals


# Global shared MediaHub instance used by compiler & server
MEDIA_HUB = MediaHub()
