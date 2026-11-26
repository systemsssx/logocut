"""Launcher for LogoCut desktop window (pywebview) and web server modes."""

from __future__ import annotations

import argparse
import multiprocessing
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from backend import get_bundle_dir

BASE_DIR = get_bundle_dir()
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _ensure_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


_ensure_stdio()

import uvicorn


def _find_open_port(preferred: int = 8766) -> int:
    for p in range(preferred, preferred + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return preferred


def _wait_for_health(url: str, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def main() -> None:
    orig_cwd = Path.cwd()
    parser = argparse.ArgumentParser(description="LogoCut 桌面与本地服务器启动器")
    parser.add_argument("project_file", nargs="?", help="启动时自动打开的 .lcut 工程文件路径")
    parser.add_argument("--serve", action="store_true", help="仅启动本地 HTTP 服务（前台阻塞）")
    parser.add_argument("--browser", action="store_true", help="使用系统默认浏览器打开界面")
    parser.add_argument("--port", type=int, default=8766, help="服务端口（默认 8766）")
    args = parser.parse_args()

    work_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else BASE_DIR
    os.chdir(work_dir)
    from backend.server import app, set_startup_project, worker_pool

    if args.project_file:
        cand = Path(args.project_file)
        if not cand.is_absolute():
            cand = orig_cwd / cand
        if cand.is_file():
            set_startup_project(str(cand.resolve()))

    if args.serve:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", log_config=None)
        return

    port = _find_open_port(args.port)
    url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()

    _wait_for_health(url, timeout=15.0)

    if args.browser:
        webbrowser.open(url)
        print(f"LogoCut 已在浏览器打开: {url} （按 Ctrl+C 退出服务）")
        try:
            while srv_thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.should_exit = True
            worker_pool.stop()
        return

    opened_webview = False
    try:
        import webview

        webview.create_window(
            "LogoCut · 时间游标视频剪辑台",
            url,
            width=1500,
            height=920,
            min_size=(1060, 680),
            background_color="#1D150E",
        )
        opened_webview = True
        webview.start()
    except Exception as ex:
        if not opened_webview:
            print(f"桌面窗体不可用 ({ex})，已回退至浏览器模式: {url}")
            webbrowser.open(url)
            try:
                while srv_thread.is_alive():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                pass

    server.should_exit = True
    worker_pool.stop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    _ensure_stdio()
    main()
