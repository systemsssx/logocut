> **Interactive Project Blog: [https://systemsssx.github.io/logocut/](https://systemsssx.github.io/logocut/)**
>
> **[简体中文](README.md) | [English](README_EN.md) | [Download Portable](https://github.com/systemsssx/logocut/releases/tag/v2.1.0) | [AI Editing Guide](AI_EDITING_GUIDE.md) | [Changelog](CHANGELOG.md)**

# LogoCut · II

A local script-driven video editing workbench built around a timeline cursor and brace-bound clip attachments, with live monitor preview and dual FFmpeg / Premiere XML export.

[![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-1C1916)](https://github.com/systemsssx/logocut/releases)
[![release](https://img.shields.io/badge/release-v2.1.0-8C4E27)](https://github.com/systemsssx/logocut/releases/tag/v2.1.0)
[![blog](https://img.shields.io/badge/docs-HTML%20Blog-786E62)](https://systemsssx.github.io/logocut/)

---

## Highlights

- **Mainline advances; braces cling**: `CLIP / HOLD / GAP` push the playhead forward, while captions, B-roll, SFX, `OMIT SILENCE`, and volume ramps inside `{ ... }` stay attached to that clip so ripple trims never desync downstream overlays.
- **Visual feedback for script editing**: Edits compile instantly into a lightweight JSON Timeline IR rendered live on Canvas 2D + Web Audio. Drag titles on the canvas to write `pos=()` back to code, or scrub the bottom filmstrip timeline to stamp timestamps and `MARK` anchors.
- **Folder-first workflow & background proxy hot-swap**: Bind entire media folders via `FOLDER` and reference clips by short names. High-bitrate 4K footage plays immediately while a non-blocking NVENC 720p proxy renders in the background and swaps in seamlessly.
- **Dual export & native AI protocol**: Export directly via FFmpeg (`h264_nvenc` / `libx264` + `libass` + sidechain ducking) or hand off to Premiere Pro via FCP7 `.xml` (`xmeml v4`) plus `.srt / .ass`. Ships `probe --silence`, `validate`, `push`, and `render` CLI/HTTP endpoints.

---

## Screenshots

| Zero-Media Title Reel & Live Monitor | Filmstrip Timeline & Silence Cut |
| :---: | :---: |
| ![Title Reel](docs/screenshots/01-title-reel.png) | ![Filmstrip Wave](docs/screenshots/02-filmstrip-wave.png) |
| **Night Skin & Folder Media Drawer** | **Appendable Editing Templates Codex** |
| ![Night Drawer](docs/screenshots/03-night-media-drawer.png) | ![Templates](docs/screenshots/04-templates-modal.png) |

---

## Download & Run

Download `LogoCut_Portable_Win64.zip` (`67.36 MB`) from [Releases v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0), extract, and run `LogoCut.exe` (requires `FFmpeg` / `FFprobe` on system `PATH`).

Or run from source:
```powershell
python launch_logocut.py
python logocut_cli.py validate presets\01_zero_media_title_reel.lcut
```

Built with [FFmpeg](https://ffmpeg.org/), [FastAPI](https://fastapi.tiangolo.com/), [Pillow](https://python-pillow.org/), and [pywebview](https://pywebview.flowrl.com/). All rights reserved.
