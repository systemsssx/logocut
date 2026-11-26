"""AI-ready CLI bridge for LogoCut: spec, media probing + silence detection, validation, live push, FFmpeg render, and Premiere XML/SRT export."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import sys
import urllib.error
import urllib.request
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from backend import get_bundle_dir, strip_emoji
from backend.compiler import ExecutionError, compile_source
from backend.exporter_xml import export_ass, export_fcp7_xml, export_srt
from backend.lexer_parser import SyntaxParseError
from backend.media_hub import MEDIA_HUB
from backend.renderer_ffmpeg import render_timeline_to_file

BASE_DIR = get_bundle_dir()


def _read_source(file_arg: str | None, code_arg: str | None) -> tuple[str, str | None]:
    if code_arg is not None:
        return code_arg.replace("\\n", "\n"), None
    if file_arg and file_arg != "-":
        p = Path(file_arg).resolve()
        return p.read_text(encoding="utf-8"), str(p.parent)
    return sys.stdin.read(), None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="LogoCut AI 剪辑直调命令行工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("spec", help="输出 AI_EDITING_GUIDE.md 全文")

    p_probe = sub.add_parser("probe", help="扫描素材文件夹或文件，输出时长/分辨率与可选静音段 JSON")
    p_probe.add_argument("path", help="素材文件夹或单文件路径")
    p_probe.add_argument("--recursive", action="store_true", help="递归扫描子文件夹")
    p_probe.add_argument("--silence", action="store_true", help="同步运行 silencedetect 提取静音气口区间")
    p_probe.add_argument("--noise-db", type=float, default=-35.0, help="静音判定阈值 dB (默认 -35)")
    p_probe.add_argument("--min-silence", type=float, default=0.45, help="最小静音持续秒数 (默认 0.45)")

    p_val = sub.add_parser("validate", help="编译并体检时间线，返回紧凑 JSON 指标")
    p_val.add_argument("file", nargs="?", help="LogoCut 脚本路径（传 '-' 从标准输入读取）")
    p_val.add_argument("--code", help="直接传入 LogoCut 源码字符串（支持 \\n 换行）")

    p_push = sub.add_parser("push", help="将剪辑剧本推送至正在运行的 LogoCut 桌面窗口")
    p_push.add_argument("file", nargs="?", help="LogoCut 脚本路径")
    p_push.add_argument("--code", help="直接传入源码字符串")
    p_push.add_argument("--append", action="store_true", help="追加到当前脚本末尾")
    p_push.add_argument("--port", type=int, default=8766, help="LogoCut 服务端口（默认 8766）")

    p_ren = sub.add_parser("render", help="直接调用 FFmpeg 管线渲染输出 MP4 / MOV / WAV")
    p_ren.add_argument("file", nargs="?", help="LogoCut 脚本路径")
    p_ren.add_argument("-o", "--out", required=True, help="输出视频/音频路径 (.mp4/.mov/.wav)")
    p_ren.add_argument("--code", help="直接传入源码字符串")
    p_ren.add_argument("--cpu", action="store_true", help="强制使用 CPU libx264 编码")

    p_xml = sub.add_parser("export-xml", help="无损导出 Premiere Pro FCP7 .xml / .srt / .ass")
    p_xml.add_argument("file", nargs="?", help="LogoCut 脚本路径")
    p_xml.add_argument("-o", "--out", required=True, help="输出文件路径 (.xml/.srt/.ass)")
    p_xml.add_argument("--code", help="直接传入源码字符串")

    args = parser.parse_args()

    if args.cmd == "spec":
        print((BASE_DIR / "AI_EDITING_GUIDE.md").read_text(encoding="utf-8"))
        return 0

    if args.cmd == "probe":
        p = Path(args.path)
        if p.is_dir():
            items = MEDIA_HUB.scan_folder(str(p), recursive=args.recursive)
        elif p.is_file():
            one = MEDIA_HUB.probe_single(str(p))
            items = [one] if one else []
        else:
            print(json.dumps({"ok": False, "error": f"路径不存在: {args.path}"}, ensure_ascii=False))
            return 1

        if args.silence:
            for it in items:
                if it.get("has_audio"):
                    it["silences"] = MEDIA_HUB.detect_silence(
                        it["path"], noise_db=args.noise_db, min_dur=args.min_silence, total_duration=it.get("duration")
                    )
        print(json.dumps({"ok": True, "count": len(items), "items": items}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "validate":
        src, pdir = _read_source(args.file, args.code)
        try:
            ir = compile_source(src, project_dir=pdir, media_hub=MEDIA_HUB)
            out = {
                "ok": True,
                "elapsed_ms": ir["elapsed_ms"],
                "project": ir["project"],
                "duration": ir["duration"],
                "cursor": ir["cursor"],
                "stats": ir["stats"],
                "markers": ir["markers"],
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        except (SyntaxParseError, ExecutionError) as ex:
            print(json.dumps({"ok": False, "line": ex.line, "error": strip_emoji(str(ex))}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "render":
        src, pdir = _read_source(args.file, args.code)
        try:
            ir = compile_source(src, project_dir=pdir, media_hub=MEDIA_HUB)
            res = render_timeline_to_file(ir, args.out, use_gpu=not args.cpu)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        except (SyntaxParseError, ExecutionError, RuntimeError) as ex:
            line = getattr(ex, "line", 1)
            print(json.dumps({"ok": False, "line": line, "error": strip_emoji(str(ex))}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "export-xml":
        src, pdir = _read_source(args.file, args.code)
        try:
            ir = compile_source(src, project_dir=pdir, media_hub=MEDIA_HUB)
            ext = Path(args.out).suffix.lower()
            if ext == ".srt":
                res = export_srt(ir, args.out)
            elif ext == ".ass":
                res = export_ass(ir, args.out)
            else:
                res = export_fcp7_xml(ir, args.out)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        except (SyntaxParseError, ExecutionError) as ex:
            print(json.dumps({"ok": False, "line": ex.line, "error": strip_emoji(str(ex))}, ensure_ascii=False, indent=2))
            return 1

    if args.cmd == "push":
        src, _ = _read_source(args.file, args.code)
        payload = json.dumps({
            "source": src,
            "mode": "append" if args.append else "replace",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/api/ai/push",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                print(resp.read().decode("utf-8"))
                return 0
        except urllib.error.HTTPError as ex:
            print(ex.read().decode("utf-8", errors="ignore"))
            return 1
        except Exception as ex:
            print(json.dumps({"ok": False, "error": f"连接 LogoCut 服务失败: {ex}"}, ensure_ascii=False))
            return 1

    return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
