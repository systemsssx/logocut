"""Build script to package LogoCut into a standalone Windows GUI/CLI directory & portable zip."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICON_PATH = ASSETS_DIR / "logocut.ico"
SPEC_PATH = ROOT / "LogoCut.spec"
DIST_DIR = ROOT / "dist"
APP_DIR = DIST_DIR / "LogoCut"
ZIP_PATH = DIST_DIR / "LogoCut_Portable_Win64.zip"


def generate_icon(out_path: Path) -> None:
    """Render an antique walnut & brass film-frame play-seal icon at multiple ICO sizes."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 20
    radius = 96
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(29, 21, 14, 255),
        outline=(142, 110, 62, 255),
        width=12,
    )
    pad2 = 42
    draw.rounded_rectangle(
        [pad2, pad2, size - pad2, size - pad2],
        radius=radius - 20,
        outline=(217, 164, 65, 220),
        width=5,
    )

    # Film strip frame
    fx0, fy0, fx1, fy1 = 108, 138, 404, 374
    draw.rounded_rectangle([fx0, fy0, fx1, fy1], radius=20, fill=(36, 25, 17, 255), outline=(229, 213, 184, 255), width=9)

    # Sprocket perforations along left and right rails
    for y_off in (160, 218, 276, 334):
        draw.rounded_rectangle([fx0 + 16, y_off - 10, fx0 + 36, y_off + 10], radius=4, fill=(197, 162, 103, 255))
        draw.rounded_rectangle([fx1 - 36, y_off - 10, fx1 - 16, y_off + 10], radius=4, fill=(197, 162, 103, 255))

    # Central brass play triangle
    cx, cy = size // 2 + 8, size // 2
    tri = [(cx - 46, cy - 56), (cx + 62, cy), (cx - 46, cy + 56)]
    draw.polygon(tri, fill=(217, 164, 65, 255), outline=(240, 223, 184, 255), width=6)

    img.save(
        out_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"[1/4] Generated icon: {out_path} ({out_path.stat().st_size // 1024} KB)")


def write_readme(app_dir: Path) -> None:
    readme = app_dir / "使用说明.txt"
    readme.write_text(
        "LogoCut · 时间游标视频剪辑台（免安装绿色独立版）\n"
        "==================================================\n\n"
        "1. 桌面工作台：\n"
        "   直接双击运行 LogoCut.exe（需本机已安装 FFmpeg）。\n"
        "   - 顶栏「导入素材夹」直接选整夹视频/音频/图片/字幕\n"
        "   - 左侧监视器支持直接拖动字幕与叠层位置并回写代码\n"
        "   - 底部波形条支持 Space 播放 / I 入点 / O 出点 / C 切除写入 OMIT / M 打标\n\n"
        "2. 专属 .lcut 工程文件：\n"
        "   - Ctrl+S 原地保存 | Ctrl+Shift+S 另存 | Ctrl+O 打开 | 支持拖拽直开\n"
        "   - 顶栏「导出」支持 RTX NVENC MP4 / MOV / Premiere Pro XML / SRT / ASS / WAV\n\n"
        "3. AI 智能体命令行工具（LogoCut-CLI.exe）：\n"
        "   - LogoCut-CLI.exe spec\n"
        "   - LogoCut-CLI.exe probe D:\\clips --silence\n"
        "   - LogoCut-CLI.exe validate demo.lcut\n"
        "   - LogoCut-CLI.exe render demo.lcut -o out.mp4\n"
        "   - LogoCut-CLI.exe export-xml demo.lcut -o out.xml\n"
        "   - LogoCut-CLI.exe push demo.lcut\n",
        encoding="utf-8",
    )


def create_portable_zip(app_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(p for p in app_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in files:
            zf.write(f, arcname=f.relative_to(app_dir.parent))
    size_mb = zip_path.stat().st_size / 1048576.0
    print(f"[4/4] Created portable archive: {zip_path} ({size_mb:.1f} MB)")


def main() -> int:
    t0 = time.perf_counter()
    os.chdir(ROOT)
    generate_icon(ICON_PATH)
    if APP_DIR.exists():
        shutil.rmtree(APP_DIR, ignore_errors=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC_PATH)]
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        return proc.returncode
    write_readme(APP_DIR)
    create_portable_zip(APP_DIR, ZIP_PATH)
    print(f"Done in {time.perf_counter() - t0:.1f} s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
