"""LogoCut backend package."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path


_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE0F]")


def get_bundle_dir() -> Path:
    """Resolve root directory containing bundled assets in both source and frozen modes."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def strip_emoji(text: str) -> str:
    """Remove any system emoji characters before returning text to UI."""
    if not text:
        return ""
    return _EMOJI_RE.sub("", str(text))


def find_ffmpeg() -> str:
    """Locate ffmpeg executable on PATH or standard Windows install locations."""
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    winget = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    if winget.is_dir():
        for exe in winget.rglob("ffmpeg.exe"):
            return str(exe)
    return "ffmpeg"


def find_ffprobe() -> str:
    """Locate ffprobe executable alongside ffmpeg or on PATH."""
    hit = shutil.which("ffprobe")
    if hit:
        return hit
    ff = Path(find_ffmpeg())
    cand = ff.with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
    if cand.is_file():
        return str(cand)
    return "ffprobe"
