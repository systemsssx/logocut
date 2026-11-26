# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LogoCut standalone Windows distribution (GUI + CLI shared _internal)."""

from __future__ import annotations

import pathlib
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = pathlib.Path(SPECPATH).resolve()
ICON_PATH = ROOT / "assets" / "logocut.ico"

extra_datas: list[tuple[str, str]] = [
    (str(ROOT / "frontend"), "frontend"),
    (str(ROOT / "presets"), "presets"),
    (str(ROOT / "AI_EDITING_GUIDE.md"), "."),
]
extra_datas += collect_data_files("clr_loader", include_py_files=False)
extra_datas += collect_data_files("pythonnet", include_py_files=False)
extra_datas += collect_data_files("webview", subdir="lib")
extra_datas += collect_data_files("webview", subdir="js")

extra_binaries: list[tuple[str, str]] = []
extra_binaries += collect_dynamic_libs("webview")
extra_binaries += collect_dynamic_libs("pythonnet")
extra_binaries += collect_dynamic_libs("clr_loader")

hidden_imports = (
    [
        "backend",
        "backend.lexer_parser",
        "backend.media_hub",
        "backend.compiler",
        "backend.renderer_ffmpeg",
        "backend.exporter_xml",
        "backend.presets_catalog",
        "backend.project_io",
        "backend.worker",
        "backend.server",
        "webview",
        "webview.platforms",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "webview.platforms.mshtml",
        "webview.platforms.win32",
        "clr",
        "pythonnet",
        "clr_loader",
        "anyio",
        "anyio._backends",
        "anyio._backends._asyncio",
        "pydantic_core",
    ]
    + collect_submodules("uvicorn")
    + collect_submodules("starlette")
    + collect_submodules("fastapi")
)

excludes = ["tkinter", "_tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "pytest", "IPython"]

a_gui = Analysis(
    [str(ROOT / "launch_logocut.py")],
    pathex=[str(ROOT)],
    binaries=extra_binaries,
    datas=extra_datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

a_cli = Analysis(
    [str(ROOT / "logocut_cli.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "AI_EDITING_GUIDE.md"), ".")],
    hiddenimports=[
        "backend",
        "backend.lexer_parser",
        "backend.media_hub",
        "backend.compiler",
        "backend.renderer_ffmpeg",
        "backend.exporter_xml",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz_gui = PYZ(a_gui.pure)
pyz_cli = PYZ(a_cli.pure)

exe_gui = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="LogoCut",
    debug=False,
    console=False,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="LogoCut-CLI",
    debug=False,
    console=True,
    icon=str(ICON_PATH) if ICON_PATH.exists() else None,
)

coll = COLLECT(
    exe_gui,
    a_gui.binaries,
    a_gui.datas,
    exe_cli,
    a_cli.binaries,
    a_cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LogoCut",
)
