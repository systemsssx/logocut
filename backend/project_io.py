"""Native .lcut project file serialization, workspace recent-file state, and Win32 STA file/folder dialogs."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_HEADER = "// @LOGOCUT-PROJECT v1"
META_PREFIX = "// @META "
MAX_RECENT = 10


def _state_file_path() -> Path:
    primary = Path.home() / ".logocut" / "workspace_state.json"
    try:
        primary.parent.mkdir(parents=True, exist_ok=True)
        return primary
    except OSError:
        return Path(tempfile.gettempdir()) / "logocut_workspace_state.json"


def _load_workspace_config() -> Dict[str, Any]:
    path = _state_file_path()
    if not path.is_file():
        return {"recent": [], "last_dir": "", "last_media_dir": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "recent": data.get("recent", []) if isinstance(data.get("recent"), list) else [],
                "last_dir": str(data.get("last_dir") or ""),
                "last_media_dir": str(data.get("last_media_dir") or ""),
            }
    except Exception:
        pass
    return {"recent": [], "last_dir": "", "last_media_dir": ""}


def _save_workspace_config(cfg: Dict[str, Any]) -> None:
    path = _state_file_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def get_last_dir(kind: str = "project") -> str:
    cfg = _load_workspace_config()
    key = "last_media_dir" if kind == "media" else "last_dir"
    ld = cfg.get(key, "") or cfg.get("last_dir", "")
    if ld and os.path.isdir(ld):
        return ld
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        return str(desktop)
    return str(Path.home())


def get_recent_projects() -> List[Dict[str, str]]:
    cfg = _load_workspace_config()
    cleaned: List[Dict[str, str]] = []
    seen = set()
    for item in cfg.get("recent", []):
        if not isinstance(item, dict):
            continue
        raw_p = str(item.get("path") or "").strip()
        if not raw_p or not os.path.isfile(raw_p):
            continue
        norm = os.path.normcase(os.path.abspath(raw_p))
        if norm in seen:
            continue
        seen.add(norm)
        cleaned.append({
            "path": os.path.abspath(raw_p),
            "name": Path(raw_p).name,
            "updated_at": str(item.get("updated_at") or ""),
        })
        if len(cleaned) >= MAX_RECENT:
            break
    return cleaned


def record_recent_project(file_path: str) -> List[Dict[str, str]]:
    abs_path = os.path.abspath(file_path)
    cfg = _load_workspace_config()
    norm_new = os.path.normcase(abs_path)
    existing = [
        item for item in get_recent_projects()
        if os.path.normcase(os.path.abspath(item["path"])) != norm_new
    ]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    updated = [{"path": abs_path, "name": Path(abs_path).name, "updated_at": now_str}] + existing
    cfg["recent"] = updated[:MAX_RECENT]
    parent_dir = str(Path(abs_path).parent)
    if os.path.isdir(parent_dir):
        cfg["last_dir"] = parent_dir
    _save_workspace_config(cfg)
    return cfg["recent"]


def record_last_dir(dir_or_file: str, kind: str = "project") -> None:
    p = Path(dir_or_file)
    d = str(p if p.is_dir() else p.parent)
    if not os.path.isdir(d):
        return
    cfg = _load_workspace_config()
    cfg["last_media_dir" if kind == "media" else "last_dir"] = d
    _save_workspace_config(cfg)


# ==================== .lcut Project Format Serialization ====================

def strip_project_header(text: str) -> str:
    clean = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = clean.split("\n")
    if not lines or not lines[0].strip().startswith("// @LOGOCUT-PROJECT"):
        return clean
    idx = 1
    if idx < len(lines) and lines[idx].strip().startswith("// @META"):
        idx += 1
    if idx < len(lines) and lines[idx].strip() == "":
        idx += 1
    return "\n".join(lines[idx:])


def format_lcut_project(source: str, meta: Optional[Dict[str, Any]] = None) -> str:
    clean_src = strip_project_header(source or "").rstrip("\n")
    payload: Dict[str, Any] = {
        "version": 1,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }
    if meta:
        for k, v in meta.items():
            if v is not None:
                payload[k] = v
    meta_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    header = f"{PROJECT_HEADER}\n{META_PREFIX}{meta_json}\n\n"
    if not clean_src:
        return header
    return header + clean_src + "\n"


def parse_lcut_project(raw_text: str, file_path: Optional[str] = None) -> Dict[str, Any]:
    normalized = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    has_header = bool(lines and lines[0].strip().startswith("// @LOGOCUT-PROJECT"))
    meta: Optional[Dict[str, Any]] = None
    if has_header and len(lines) >= 2 and lines[1].strip().startswith("// @META"):
        raw_json = lines[1].strip()[len("// @META"):].strip()
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:
            meta = None

    clean_source = strip_project_header(normalized)
    default_name = (
        Path(file_path).name
        if file_path
        else (str(meta.get("name")) if meta and meta.get("name") else "未命名工程.lcut")
    )
    return {
        "source": clean_source,
        "meta": meta,
        "has_project_header": has_header,
        "name": default_name,
    }


# ==================== Win32 STA Native File & Folder Dialogs ====================

class _OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wt.DWORD),
        ("hwndOwner", wt.HWND),
        ("hInstance", wt.HINSTANCE),
        ("lpstrFilter", ctypes.c_void_p),
        ("lpstrCustomFilter", ctypes.c_void_p),
        ("nMaxCustFilter", wt.DWORD),
        ("nFilterIndex", wt.DWORD),
        ("lpstrFile", ctypes.c_void_p),
        ("nMaxFile", wt.DWORD),
        ("lpstrFileTitle", ctypes.c_void_p),
        ("nMaxFileTitle", wt.DWORD),
        ("lpstrInitialDir", wt.LPCWSTR),
        ("lpstrTitle", wt.LPCWSTR),
        ("Flags", wt.DWORD),
        ("nFileOffset", wt.WORD),
        ("nFileExtension", wt.WORD),
        ("lpstrDefExt", wt.LPCWSTR),
        ("lCustData", wt.LPARAM),
        ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wt.LPCWSTR),
        ("pvReserved", ctypes.c_void_p),
        ("dwReserved", wt.DWORD),
        ("FlagsEx", wt.DWORD),
    ]


class _BROWSEINFOW(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wt.HWND),
        ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", wt.LPWSTR),
        ("lpszTitle", wt.LPCWSTR),
        ("ulFlags", wt.UINT),
        ("lpfn", ctypes.c_void_p),
        ("lParam", wt.LPARAM),
        ("iImage", ctypes.c_int),
    ]


_BFFCALLBACK = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HWND, wt.UINT, wt.LPARAM, wt.LPARAM)


def _build_filter_str(pairs: List[Tuple[str, str]]) -> str:
    return "".join(f"{desc}\0{pat}\0" for desc, pat in pairs)


def _run_sta_dialog(
    is_save: bool,
    default_name: str,
    initial_dir: str,
    title: str,
    filters: List[Tuple[str, str]],
    def_ext: str,
) -> Optional[str]:
    if sys.platform != "win32":
        return None
    result_box: Dict[str, Any] = {"path": None}

    def _worker() -> None:
        ole32 = ctypes.windll.ole32
        comdlg32 = ctypes.windll.comdlg32
        user32 = ctypes.windll.user32
        hr = ole32.CoInitializeEx(None, 2)
        try:
            flt_buf = ctypes.create_unicode_buffer(_build_filter_str(filters))
            file_buf = ctypes.create_unicode_buffer(default_name or "", 4096)

            ofn = _OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(_OPENFILENAMEW)
            ofn.hwndOwner = user32.GetForegroundWindow()
            ofn.lpstrFilter = ctypes.addressof(flt_buf)
            ofn.nFilterIndex = 1
            ofn.lpstrFile = ctypes.addressof(file_buf)
            ofn.nMaxFile = 4096
            ofn.lpstrInitialDir = initial_dir if initial_dir and os.path.isdir(initial_dir) else None
            ofn.lpstrTitle = title
            ofn.lpstrDefExt = def_ext

            base_flags = 0x00080000 | 0x00000008 | 0x00000800
            if is_save:
                ofn.Flags = base_flags | 0x00000002
                ok = comdlg32.GetSaveFileNameW(ctypes.byref(ofn))
            else:
                ofn.Flags = base_flags | 0x00001000
                ok = comdlg32.GetOpenFileNameW(ctypes.byref(ofn))

            if ok and file_buf.value:
                chosen = file_buf.value.strip()
                if is_save and def_ext and not Path(chosen).suffix:
                    chosen = f"{chosen}.{def_ext}"
                result_box["path"] = chosen
        finally:
            if hr in (0, 1):
                ole32.CoUninitialize()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join()
    return result_box["path"]


def win32_folder_dialog(initial_dir: Optional[str] = None, title: str = "选择素材文件夹") -> Optional[str]:
    """Show native Windows Folder Picker dialog via SHBrowseForFolderW on an STA thread."""
    if sys.platform != "win32":
        return None
    init = initial_dir or get_last_dir("media")
    result_box: Dict[str, Any] = {"path": None}

    def _worker() -> None:
        ole32 = ctypes.windll.ole32
        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wt.LPWSTR]
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

        hr = ole32.CoInitializeEx(None, 2)
        try:
            init_buf = ctypes.create_unicode_buffer(init) if init and os.path.isdir(init) else None
            init_ptr = ctypes.addressof(init_buf) if init_buf is not None else 0

            @_BFFCALLBACK
            def _cb(hwnd: wt.HWND, umsg: int, _lp: int, lp_data: int) -> int:
                # BFFM_INITIALIZED = 1, BFFM_SETSELECTIONW = 1127
                if umsg == 1 and lp_data:
                    user32.SendMessageW(hwnd, 1127, 1, lp_data)
                return 0

            disp_buf = ctypes.create_unicode_buffer(260)
            bi = _BROWSEINFOW()
            bi.hwndOwner = user32.GetForegroundWindow()
            bi.pszDisplayName = ctypes.cast(disp_buf, wt.LPWSTR)
            bi.lpszTitle = title
            # BIF_RETURNONLYFSDIRS (0x0001) | BIF_NEWDIALOGSTYLE (0x0040) | BIF_NONEWFOLDERBUTTON (0x0200)
            bi.ulFlags = 0x0001 | 0x0040
            bi.lpfn = ctypes.cast(_cb, ctypes.c_void_p)
            bi.lParam = init_ptr

            pidl = shell32.SHBrowseForFolderW(ctypes.byref(bi))
            if pidl:
                try:
                    path_buf = ctypes.create_unicode_buffer(4096)
                    if shell32.SHGetPathFromIDListW(pidl, path_buf) and path_buf.value:
                        result_box["path"] = os.path.abspath(path_buf.value.strip())
                finally:
                    ole32.CoTaskMemFree(pidl)
        finally:
            if hr in (0, 1):
                ole32.CoUninitialize()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join()
    return result_box["path"]


def win32_open_dialog(initial_dir: Optional[str] = None) -> Optional[str]:
    return _run_sta_dialog(
        is_save=False,
        default_name="",
        initial_dir=initial_dir or get_last_dir(),
        title="打开 LogoCut 工程文件",
        filters=[("LogoCut 剪辑工程 (*.lcut)", "*.lcut"), ("所有文件 (*.*)", "*.*")],
        def_ext="lcut",
    )


def win32_save_dialog(
    default_name: str = "未命名工程.lcut",
    initial_dir: Optional[str] = None,
    title: str = "保存 LogoCut 工程文件",
    filters: Optional[List[Tuple[str, str]]] = None,
    def_ext: str = "lcut",
) -> Optional[str]:
    flt = filters or [("LogoCut 剪辑工程 (*.lcut)", "*.lcut"), ("所有文件 (*.*)", "*.*")]
    return _run_sta_dialog(
        is_save=True,
        default_name=default_name,
        initial_dir=initial_dir or get_last_dir(),
        title=title,
        filters=flt,
        def_ext=def_ext,
    )
