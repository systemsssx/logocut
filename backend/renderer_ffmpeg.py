"""FFmpeg 9.0.2 rendering backend for LogoCut Timeline IR (with NVENC GPU acceleration, libass subtitles, and sidechain ducking)."""

from __future__ import annotations

import math
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import find_ffmpeg, get_bundle_dir, strip_emoji

XFADE_SUPPORTED = {
    "fade", "fadeblack", "fadewhite", "distance",
    "wipeleft", "wiperight", "wipeup", "wipedown",
    "slideleft", "slideright", "slideup", "slidedown",
    "smoothleft", "smoothright", "smoothup", "smoothdown",
    "circleopen", "circleclose", "rectcrop", "dissolve",
    "pixelize", "radial", "hblur", "zoomin",
}


def _subproc_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _esc_ffmpeg_path(p: str) -> str:
    """Escape file path for FFmpeg filter options on Windows/POSIX."""
    s = os.path.abspath(p).replace("\\", "/")
    s = s.replace(":", "\\:")
    s = s.replace("'", "\\'")
    return s


def _hex_to_ffmpeg_color(c: str, default: str = "0x140E09") -> str:
    s = (c or "").strip()
    if s.startswith("#") and len(s) in (7, 9):
        return "0x" + s[1:7]
    return default


def _hex_to_ass_color(c: str, default: str = "&H00E1EEF4") -> str:
    """Convert #RRGGBB or rgba(r,g,b,a) into ASS &HAABBGGRR color."""
    s = (c or "").strip()
    if s.lower() in ("none", "transparent", ""):
        return "&HFF000000"
    if s.startswith("rgba(") and s.endswith(")"):
        parts = [p.strip() for p in s[5:-1].split(",")]
        if len(parts) >= 4:
            try:
                r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
                a = max(0.0, min(1.0, float(parts[3])))
                aa = int(round((1.0 - a) * 255))
                return f"&H{aa:02X}{b:02X}{g:02X}{r:02X}"
            except ValueError:
                return default
    if s.startswith("#") and len(s) >= 7:
        r = s[1:3]
        g = s[3:5]
        b = s[5:7]
        aa = "00"
        if len(s) == 9:
            alpha = int(s[7:9], 16)
            aa = f"{255 - alpha:02X}"
        return f"&H{aa}{b}{g}{r}".upper()
    return default


def _format_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - math.floor(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _resolve_kf_xy(pos_val: Any) -> Tuple[List[float], Optional[List[List[Any]]]]:
    if isinstance(pos_val, dict) and "kf" in pos_val:
        pts = pos_val["kf"]
        return list(pts[0][1]), pts
    if isinstance(pos_val, (list, tuple)) and len(pos_val) >= 2:
        return [float(pos_val[0]), float(pos_val[1])], None
    return [0.5, 0.5], None


def _resolve_kf_scalar(val: Any, default: float) -> Tuple[float, Optional[List[List[Any]]]]:
    if isinstance(val, dict) and "kf" in val:
        pts = val["kf"]
        return float(pts[0][1]), pts
    if isinstance(val, (int, float)):
        return float(val), None
    return default, None


def build_ass_content(ir: Dict[str, Any]) -> str:
    """Generate clean ASS subtitle document matching LogoCut preview typography and coordinates."""
    proj = ir["project"]
    w = int(proj["width"])
    h = int(proj["height"])

    lines = [
        "[Script Info]",
        "Title: LogoCut Subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {w}",
        f"PlayResY: {h}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,Noto Serif SC,46,&H00E1EEF4,&H00E1EEF4,&H00090E14,&H88090E14,0,0,0,0,100,100,0,0,1,2,0,5,24,24,24,1",
        f"Style: Boxed,Noto Serif SC,46,&H00E1EEF4,&H00E1EEF4,&H88090E14,&H88090E14,0,0,0,0,100,100,0,0,3,8,0,5,24,24,24,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for sub in ir.get("subtitles", []):
        t0 = _format_ass_time(sub["timeline_start"])
        t1 = _format_ass_time(sub["timeline_end"])
        dur_ms = max(100, int(round((sub["timeline_end"] - sub["timeline_start"]) * 1000)))
        font = sub.get("font", "Noto Serif SC")
        size = int(sub.get("size", 46))
        col_ass = _hex_to_ass_color(sub.get("color", "#F4EEE1"), "&H00E1EEF4")
        scol_ass = _hex_to_ass_color(sub.get("stroke_color", "#140E09"), "&H00090E14")
        bg_raw = str(sub.get("bg", "none")).strip().lower()
        has_bg = bg_raw not in ("", "none", "transparent")
        style_name = "Boxed" if has_bg else "Default"
        stroke = float(sub.get("stroke", 2.0))

        pos0, pos_kf = _resolve_kf_xy(sub.get("pos", [0.5, 0.88]))
        x0, y0 = round(pos0[0] * w, 1), round(pos0[1] * h, 1)

        op0, op_kf = _resolve_kf_scalar(sub.get("opacity", 1.0), 1.0)
        anim = sub.get("anim", "fade")

        tags: List[str] = [f"\\an5\\fn{font}\\fs{size}\\c{col_ass}"]
        if has_bg:
            bg_ass = _hex_to_ass_color(bg_raw, "&H88090E14")
            tags.append(f"\\3c{bg_ass}\\bord8")
        else:
            tags.append(f"\\3c{scol_ass}\\bord{stroke:.1f}")

        if pos_kf and len(pos_kf) >= 2:
            p_end = pos_kf[-1][1]
            x1, y1 = round(p_end[0] * w, 1), round(p_end[1] * h, 1)
            tags.append(f"\\move({x0},{y0},{x1},{y1})")
        elif anim == "fade_up":
            tags.append(f"\\move({x0},{y0 + 18},{x0},{y0},0,{min(300, dur_ms // 2)})")
        elif anim == "slide_left":
            tags.append(f"\\move({x0 + 48},{y0},{x0},{y0},0,{min(280, dur_ms // 2)})")
        else:
            tags.append(f"\\pos({x0},{y0})")

        if op_kf and len(op_kf) >= 2:
            fi = min(350, dur_ms // 3) if op_kf[0][1] < 0.2 else 0
            fo = min(350, dur_ms // 3) if op_kf[-1][1] < 0.2 else 0
            if fi or fo:
                tags.append(f"\\fad({fi},{fo})")
        elif anim in ("fade", "fade_up", "slide_left", "blur_in"):
            tags.append(f"\\fad({min(220, dur_ms // 3)},{min(160, dur_ms // 3)})")

        text_esc = str(sub.get("text", "")).replace("\n", "\\N")
        tag_str = "{" + "".join(tags) + "}"
        lines.append(f"Dialogue: 0,{t0},{t1},{style_name},,0,0,0,,{tag_str}{text_esc}")

    return "\n".join(lines) + "\n"


def _build_atempo_filters(speed: float) -> List[str]:
    s = max(0.1, min(16.0, float(speed)))
    if abs(s - 1.0) < 1e-4:
        return []
    filters: List[str] = []
    while s > 2.0:
        filters.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        filters.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-4:
        filters.append(f"atempo={s:.5f}")
    return filters


def _piecewise_expr(kf: List[List[Any]], dur: float, var: str = "t") -> str:
    """Build FFmpeg piecewise-linear expression over local clip time t in [0, dur]."""
    if not kf or len(kf) == 1:
        v = float(kf[0][1]) if kf else 1.0
        return f"{v:.4f}"
    pts = [(float(p[0]) * dur, float(p[1])) for p in kf]
    expr = f"{pts[-1][1]:.4f}"
    for i in range(len(pts) - 2, -1, -1):
        t0, v0 = pts[i]
        t1, v1 = pts[i + 1]
        dt = max(1e-4, t1 - t0)
        seg_lerp = f"({v0:.4f}+({v1 - v0:.4f})*min(1,max(0,({var}-{t0:.4f})/{dt:.4f})))"
        if i == 0:
            expr = f"if(lt({var},{t1:.4f}),{seg_lerp},{expr})"
        else:
            expr = f"if(lt({var},{t1:.4f}),{seg_lerp},{expr})"
    return expr


def _build_color_and_effect_filters(c_cfg: Dict[str, Any], e_cfg: Dict[str, Any], lut: Optional[Dict[str, Any]], letterbox: float, w: int, h: int) -> List[str]:
    filters: List[str] = []
    b = float(c_cfg.get("brightness", 0.0))
    con = float(c_cfg.get("contrast", 1.0))
    sat = float(c_cfg.get("sat", 1.0))
    gam = float(c_cfg.get("gamma", 1.0))
    temp = float(c_cfg.get("temp", 0.0))
    vig = float(c_cfg.get("vignette", 0.0))

    if e_cfg.get("bw"):
        sat = 0.0
    if abs(b) > 1e-3 or abs(con - 1.0) > 1e-3 or abs(sat - 1.0) > 1e-3 or abs(gam - 1.0) > 1e-3:
        filters.append(f"eq=brightness={b:.3f}:contrast={con:.3f}:saturation={sat:.3f}:gamma={gam:.3f}")
    if abs(temp) > 0.5:
        shift = max(-0.25, min(0.25, temp / 200.0))
        r_m = 1.0 + shift
        b_m = 1.0 - shift
        filters.append(f"colorbalance=rm={shift * 0.5:.3f}:bm={-shift * 0.5:.3f}")
        _ = (r_m, b_m)
    if lut and lut.get("path") and os.path.isfile(lut["path"]):
        lp = _esc_ffmpeg_path(lut["path"])
        filters.append(f"lut3d=file='{lp}'")
    if vig > 0.01:
        ang = min(math.pi / 2.2, max(0.15, vig * 1.1))
        filters.append(f"vignette=angle={ang:.3f}")
    blur = float(e_cfg.get("blur", 0.0))
    if blur > 0.05:
        filters.append(f"gblur=sigma={blur:.2f}")
    sharpen = float(e_cfg.get("sharpen", 0.0))
    if sharpen > 0.05:
        amt = min(3.0, sharpen)
        filters.append(f"unsharp=5:5:{amt:.2f}:5:5:0.0")
    grain = float(e_cfg.get("grain", 0.0))
    if grain > 0.01:
        st = min(35, int(round(grain * 35)))
        filters.append(f"noise=alls={st}:allf=t+u")
    mosaic = float(e_cfg.get("mosaic", 0.0))
    if mosaic >= 2.0:
        blk = max(2, int(round(mosaic)))
        filters.append(f"scale=max(2,iw/{blk}):max(2,ih/{blk}):flags=neighbor,scale={w}:{h}:flags=neighbor")
    if e_cfg.get("invert"):
        filters.append("negate")
    if letterbox and letterbox > 1.0:
        target_h = int(round(w / letterbox))
        if target_h < h - 4:
            bar = max(2, (h - target_h) // 2)
            filters.append(f"drawbox=x=0:y=0:w={w}:h={bar}:color=0x0E0A06:t=fill")
            filters.append(f"drawbox=x=0:y={h - bar}:w={w}:h={bar}:color=0x0E0A06:t=fill")
    return filters


def render_timeline_to_file(
    ir: Dict[str, Any],
    output_path: str,
    use_gpu: bool = True,
    codec: str = "h264",
    progress_cb: Optional[Callable[[float, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Compile Timeline IR to FFmpeg -filter_complex_script and render output video/audio."""
    t0 = time.perf_counter()
    proj = ir["project"]
    w = int(proj["width"])
    h = int(proj["height"])
    fps = float(proj["fps"])
    total_dur = max(0.5, float(ir["duration"]))
    bg_hex = _hex_to_ffmpeg_color(proj.get("bg", "#140E09"))

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    ext = out_p.suffix.lower()
    audio_only = ext in (".wav", ".mp3", ".aac", ".m4a", ".flac")

    with tempfile.TemporaryDirectory(prefix="logocut_render_") as tmpdir:
        tmp = Path(tmpdir)
        ass_path = tmp / "subs.ass"
        script_path = tmp / "filter_complex.txt"

        has_subs = bool(ir.get("subtitles"))
        if has_subs:
            ass_path.write_text(build_ass_content(ir), encoding="utf-8")

        inputs: List[str] = []
        v_filters: List[str] = []
        a_filters: List[str] = []
        in_idx = 0

        # ---- Build Video Filter Graph ----
        if not audio_only:
            v_filters.append(f"color=c={bg_hex}:s={w}x{h}:d={total_dur:.4f}:r={fps:.3f},format=rgba[base]")
            vclips = sorted(ir.get("video_clips", []), key=lambda c: (int(c.get("z", 0)), float(c["timeline_start"])))

            # Helper to build individual normalized video clip chain
            def _make_clip_stream(vc: Dict[str, Any], tag: str, force_canvas_size: bool = False) -> str:
                nonlocal in_idx
                dur = max(0.04, float(vc["timeline_end"]) - float(vc["timeline_start"]))
                src_in = max(0.0, float(vc.get("src_in", 0.0)))
                src_out = max(src_in + 0.04, float(vc.get("src_out", src_in + dur)))
                src_dur = src_out - src_in
                speed = max(0.05, float(vc.get("speed", 1.0)))
                kind = vc.get("kind", "media")
                mkind = vc.get("media_kind", "video")

                if kind == "solid":
                    c_bg = _hex_to_ffmpeg_color(vc.get("bg_color", proj.get("bg", "#140E09")))
                    v_filters.append(f"color=c={c_bg}:s={w}x{h}:d={dur:.4f}:r={fps:.3f},format=rgba[{tag}_raw]")
                    src_label = f"{tag}_raw"
                elif mkind == "image":
                    inputs.extend(["-loop", "1", "-t", f"{dur:.4f}", "-i", vc["path"]])
                    v_filters.append(f"[{in_idx}:v]fps={fps:.3f},format=rgba[{tag}_raw]")
                    src_label = f"{tag}_raw"
                    in_idx += 1
                elif vc.get("freeze"):
                    inputs.extend(["-ss", f"{src_in:.4f}", "-i", vc["path"]])
                    v_filters.append(
                        f"[{in_idx}:v]trim=start_frame=0:end_frames=1,setpts=PTS-STARTPTS,"
                        f"tpad=stop_mode=clone:stop_duration={dur:.4f},fps={fps:.3f},trim=duration={dur:.4f},format=rgba[{tag}_raw]"
                    )
                    src_label = f"{tag}_raw"
                    in_idx += 1
                else:
                    inputs.extend(["-ss", f"{src_in:.4f}", "-t", f"{src_dur + 0.1:.4f}", "-i", vc["path"]])
                    chain = [f"[{in_idx}:v]trim=duration={src_dur:.4f}", "setpts=PTS-STARTPTS"]
                    if vc.get("reverse"):
                        chain.append("reverse")
                    if abs(speed - 1.0) > 1e-4:
                        chain.append(f"setpts=PTS/{speed:.5f}")
                    chain.append(f"fps={fps:.3f}")
                    chain.append("format=rgba")
                    v_filters.append(",".join(chain) + f"[{tag}_raw]")
                    src_label = f"{tag}_raw"
                    in_idx += 1

                # Fit to canvas keeping aspect ratio, then apply clip scale/crop/fx
                ops: List[str] = []
                if kind != "solid":
                    # Fit inside canvas cleanly
                    ops.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
                    ops.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x00000000")

                if vc.get("crop"):
                    cl, ct, cr, cb = vc["crop"]
                    cw = max(0.05, 1.0 - cl - cr)
                    ch = max(0.05, 1.0 - ct - cb)
                    ops.append(f"crop=iw*{cw:.4f}:ih*{ch:.4f}:iw*{cl:.4f}:ih*{ct:.4f}")
                if vc.get("flip_h"):
                    ops.append("hflip")
                if vc.get("flip_v"):
                    ops.append("vflip")

                sc0, sc_kf = _resolve_kf_scalar(vc.get("scale", 1.0), 1.0)
                if sc_kf:
                    sc_expr = _piecewise_expr(sc_kf, dur, "t")
                    ops.append(f"scale=w='trunc(iw*({sc_expr})/2)*2':h='trunc(ih*({sc_expr})/2)*2':eval=frame")
                elif abs(sc0 - 1.0) > 1e-3:
                    sw = max(2, int(round(w * sc0 / 2.0)) * 2)
                    sh = max(2, int(round(h * sc0 / 2.0)) * 2)
                    ops.append(f"scale={sw}:{sh}")

                rot0, rot_kf = _resolve_kf_scalar(vc.get("rot", 0.0), 0.0)
                if rot_kf:
                    rexp = _piecewise_expr(rot_kf, dur, "t")
                    ops.append(f"rotate=({rexp})*PI/180:fillcolor=none:ow=rotw(iw):oh=roth(ih)")
                elif abs(rot0) > 0.05:
                    ops.append(f"rotate={rot0:.3f}*PI/180:fillcolor=none:ow=rotw(iw):oh=roth(ih)")

                if vc.get("chromakey"):
                    ck = vc["chromakey"]
                    ck_col = _hex_to_ffmpeg_color(ck.get("color", "#00B140"), "0x00B140")
                    ops.append(f"colorkey={ck_col}:{float(ck.get('sim', 0.25)):.3f}:{float(ck.get('blend', 0.1)):.3f}")
                if vc.get("lumakey"):
                    lk = vc["lumakey"]
                    ops.append(f"lumakey=threshold={float(lk.get('threshold', 0.1)):.3f}:tolerance={float(lk.get('tolerance', 0.1)):.3f}:softness={float(lk.get('softness', 0.1)):.3f}")

                ops.extend(_build_color_and_effect_filters(vc.get("color", {}), vc.get("effect", {}), vc.get("lut"), float(vc.get("letterbox", 0.0)), w, h))

                if vc.get("mask"):
                    mk = vc["mask"]
                    shape = str(mk.get("shape", "rounded")).lower()
                    if shape == "circle":
                        ops.append("format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(lte(hypot(X-W/2,Y-H/2),min(W,H)*0.48),alpha(X,Y),0)'")
                    elif shape == "rounded":
                        rad = max(2, int(round(float(mk.get("radius", 16.0)))))
                        ops.append(
                            f"format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                            f"a='if(gt(max(0,abs(X-W/2)-(W/2-{rad}))*max(0,abs(X-W/2)-(W/2-{rad}))+"
                            f"max(0,abs(Y-H/2)-(H/2-{rad}))*max(0,abs(Y-H/2)-(H/2-{rad})),{rad}*{rad}),0,alpha(X,Y))'"
                        )

                if vc.get("ffmpeg_vf"):
                    ops.append(str(vc["ffmpeg_vf"]))

                op0, op_kf = _resolve_kf_scalar(vc.get("opacity", 1.0), 1.0)
                if op_kf:
                    if op_kf[0][1] < 0.2:
                        t_in = max(0.05, float(op_kf[1][0]) * dur)
                        ops.append(f"fade=t=in:st=0:d={t_in:.3f}:alpha=1")
                    if op_kf[-1][1] < 0.2 and len(op_kf) >= 2:
                        t_out_start = float(op_kf[-2][0]) * dur
                        d_out = max(0.05, dur - t_out_start)
                        ops.append(f"fade=t=out:st={t_out_start:.3f}:d={d_out:.3f}:alpha=1")
                elif op0 < 0.999:
                    ops.append(f"colorchannelmixer=aa={max(0.0, op0):.3f}")

                if force_canvas_size:
                    ops.append(f"pad=max(iw\\,{w}):max(ih\\,{h}):(ow-iw)/2:(oh-ih)/2:color=0x00000000")
                    ops.append(f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2")
                ops.append("setsar=1,format=rgba")
                out_lbl = f"{tag}_fx"
                v_filters.append(f"[{src_label}]" + ",".join(ops) + f"[{out_lbl}]")
                return out_lbl

            # Group V1 xfade-linked clips cleanly, overlay everything onto [base]
            cur_canvas = "base"
            i = 0
            while i < len(vclips):
                vc = vclips[i]
                # Check if subsequent clip on same track/z chains into an xfade sequence
                chain_clips = [vc]
                j = i + 1
                while j < len(vclips):
                    nxt = vclips[j]
                    if nxt["track"] == vc["track"] and nxt.get("transition_in"):
                        chain_clips.append(nxt)
                        j += 1
                    else:
                        break

                if len(chain_clips) == 1:
                    c_lbl = _make_clip_stream(vc, f"vc{i}")
                    tl_s = float(vc["timeline_start"])
                    tl_e = float(vc["timeline_end"])

                    p0, p_kf = _resolve_kf_xy(vc.get("pos", [0.5, 0.5]))
                    dur = max(0.04, tl_e - tl_s)
                    if p_kf:
                        kx = [[pt[0], pt[1][0]] for pt in p_kf]
                        ky = [[pt[0], pt[1][1]] for pt in p_kf]
                        px_expr = _piecewise_expr(kx, dur, f"(t-{tl_s:.4f})")
                        py_expr = _piecewise_expr(ky, dur, f"(t-{tl_s:.4f})")
                        ov_x = f"({px_expr})*W-w/2"
                        ov_y = f"({py_expr})*H-h/2"
                    else:
                        ov_x = f"{p0[0]:.5f}*W-w/2"
                        ov_y = f"{p0[1]:.5f}*H-h/2"

                    nxt_canvas = f"cmp_{i}"
                    bmode = str(vc.get("blend", "normal")).lower()
                    blend_ff = {"screen": "screen", "multiply": "multiply", "overlay": "overlay", "add": "addition"}.get(bmode)
                    if blend_ff:
                        v_filters.append(f"color=c=0x00000000:s={w}x{h}:d={dur:.4f}:r={fps:.3f},format=rgba[{c_lbl}_padbg]")
                        v_filters.append(f"[{c_lbl}_padbg][{c_lbl}]overlay=x='{ov_x}':y='{ov_y}':shortest=1[{c_lbl}_full]")
                        v_filters.append(f"[{c_lbl}_full]setpts=PTS-STARTPTS+{tl_s:.4f}/TB[{c_lbl}_full_ts]")
                        v_filters.append(f"[{cur_canvas}]split=2[{cur_canvas}_b1][{cur_canvas}_b2]")
                        v_filters.append(f"[{cur_canvas}_b1][{c_lbl}_full_ts]blend=all_mode={blend_ff}:shortest=0[{c_lbl}_blended]")
                        v_filters.append(
                            f"[{cur_canvas}_b2][{c_lbl}_blended]overlay=0:0:eof_action=pass:"
                            f"enable='between(t,{tl_s:.4f},{tl_e:.4f})'[{nxt_canvas}]"
                        )
                    else:
                        v_filters.append(f"[{c_lbl}]setpts=PTS-STARTPTS+{tl_s:.4f}/TB[{c_lbl}_ts]")
                        v_filters.append(
                            f"[{cur_canvas}][{c_lbl}_ts]overlay=x='{ov_x}':y='{ov_y}':"
                            f"eof_action=pass:enable='between(t,{tl_s:.4f},{tl_e:.4f})'[{nxt_canvas}]"
                        )
                    cur_canvas = nxt_canvas
                    i += 1
                else:
                    # Chain consecutive xfade clips cleanly (force uniform WxH so xfade never mismatches)
                    chain_start = float(chain_clips[0]["timeline_start"])
                    chain_end = float(chain_clips[-1]["timeline_end"])
                    acc_lbl = _make_clip_stream(chain_clips[0], f"vc{i}_0", force_canvas_size=True)
                    for k in range(1, len(chain_clips)):
                        ck = chain_clips[k]
                        k_lbl = _make_clip_stream(ck, f"vc{i}_{k}", force_canvas_size=True)
                        tr = ck["transition_in"]
                        xf_type = tr.get("type", "fade")
                        if xf_type not in XFADE_SUPPORTED:
                            xf_type = "fade"
                        xf_dur = max(0.05, float(tr.get("duration", 0.5)))
                        offset = max(0.0, float(ck["timeline_start"]) - chain_start)
                        out_xf = f"xf{i}_{k}"
                        v_filters.append(
                            f"[{acc_lbl}][{k_lbl}]xfade=transition={xf_type}:duration={xf_dur:.4f}:offset={offset:.4f}[{out_xf}]"
                        )
                        acc_lbl = out_xf

                    v_filters.append(f"[{acc_lbl}]setpts=PTS-STARTPTS+{chain_start:.4f}/TB[{acc_lbl}_ts]")
                    nxt_canvas = f"cmp_{i}"
                    v_filters.append(
                        f"[{cur_canvas}][{acc_lbl}_ts]overlay=x=0:y=0:"
                        f"eof_action=pass:enable='between(t,{chain_start:.4f},{chain_end:.4f})'[{nxt_canvas}]"
                    )
                    cur_canvas = nxt_canvas
                    i = j

            # Apply adjustment layers (with between(t, s, e) enable!)
            for idx_a, adj in enumerate(ir.get("adjustments", [])):
                s_a = float(adj["timeline_start"])
                e_a = float(adj["timeline_end"])
                if e_a <= s_a:
                    continue
                adj_ops = _build_color_and_effect_filters(adj.get("color", {}), adj.get("effect", {}), adj.get("lut"), float(adj.get("letterbox", 0.0)), w, h)
                if adj_ops:
                    adj_ops_enabled = []
                    for op in adj_ops:
                        if ":enable=" not in op and not op.startswith(("scale=", "lut3d=", "vignette=", "gblur=")):
                            adj_ops_enabled.append(f"{op}:enable='between(t,{s_a:.4f},{e_a:.4f})'")
                        else:
                            adj_ops_enabled.append(op)
                    nxt_canvas = f"adj_{idx_a}"
                    # Use split + trim overlay if non-timeline filter present
                    if any(":enable=" not in x for x in adj_ops_enabled):
                        v_filters.append(f"[{cur_canvas}]split=2[{cur_canvas}_o][{cur_canvas}_f]")
                        v_filters.append(f"[{cur_canvas}_f]" + ",".join(adj_ops) + f"[{cur_canvas}_fx]")
                        v_filters.append(f"[{cur_canvas}_o][{cur_canvas}_fx]overlay=0:0:enable='between(t,{s_a:.4f},{e_a:.4f})'[{nxt_canvas}]")
                    else:
                        v_filters.append(f"[{cur_canvas}]" + ",".join(adj_ops_enabled) + f"[{nxt_canvas}]")
                    cur_canvas = nxt_canvas

            # Burn ASS subtitles cleanly with bundled Noto Serif SC / Cormorant Garamond / Cinzel fonts
            if has_subs:
                fonts_dir = get_bundle_dir() / "frontend" / "static" / "typefaces"
                ass_esc = _esc_ffmpeg_path(str(ass_path))
                if fonts_dir.is_dir():
                    fdir_esc = _esc_ffmpeg_path(str(fonts_dir))
                    v_filters.append(f"[{cur_canvas}]ass=filename='{ass_esc}':fontsdir='{fdir_esc}'[vsub]")
                else:
                    v_filters.append(f"[{cur_canvas}]ass=filename='{ass_esc}'[vsub]")
                cur_canvas = "vsub"

            v_filters.append(f"[{cur_canvas}]format=yuv420p[vout]")

        # ---- Build Audio Filter Graph ----
        acclips = list(ir.get("audio_clips", []))
        has_solo = any(a.get("solo") for a in acclips)
        active_audio = [
            a for a in acclips
            if not a.get("mute") and (not has_solo or a.get("solo"))
        ]

        main_labels: List[str] = []
        duck_labels: List[str] = []
        other_labels: List[str] = []

        for idx_a, ac in enumerate(active_audio):
            dur = max(0.04, float(ac["timeline_end"]) - float(ac["timeline_start"]))
            src_in = max(0.0, float(ac.get("src_in", 0.0)))
            src_out = max(src_in + 0.04, float(ac.get("src_out", src_in + dur)))
            speed = max(0.1, float(ac.get("speed", 1.0)))
            src_dur = dur * speed if ac.get("loop") else (src_out - src_in)

            if ac.get("loop"):
                inputs.extend(["-stream_loop", "-1", "-ss", f"{src_in:.4f}", "-t", f"{src_dur + 0.1:.4f}", "-i", ac["path"]])
            else:
                inputs.extend(["-ss", f"{src_in:.4f}", "-t", f"{src_dur + 0.1:.4f}", "-i", ac["path"]])

            chain = [f"[{in_idx}:a]atrim=duration={src_dur:.4f}", "asetpts=PTS-STARTPTS"]
            if ac.get("reverse"):
                chain.append("areverse")
            chain.extend(_build_atempo_filters(speed))
            chain.append("aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo")

            if ac.get("normalize"):
                chain.append("loudnorm=I=-14:TP=-1.5:LRA=11")
            if ac.get("denoise"):
                chain.append("afftdn=nf=-25")
            eq = str(ac.get("eq", "")).lower()
            if eq == "voice":
                chain.append("highpass=f=85,equalizer=f=3200:t=q:w=1.2:g=3")
            elif eq == "phone":
                chain.append("highpass=f=350,lowpass=f=3400")
            elif eq == "warm":
                chain.append("equalizer=f=180:t=q:w=1.0:g=3.5,lowpass=f=8500")
            elif eq == "muffled":
                chain.append("lowpass=f=900")
            rev = float(ac.get("reverb", 0.0))
            if rev > 0.01:
                dec = min(0.75, max(0.15, rev))
                chain.append(f"aecho=0.8:0.85:55:{dec:.2f}")

            if ac.get("vol_kf"):
                # Convert normalized [0..1] keyframes in dB -> linear gain expression over local t
                kf_gain = [[pt[0], math.pow(10.0, float(pt[1]) / 20.0)] for pt in ac["vol_kf"]]
                gexpr = _piecewise_expr(kf_gain, dur, "t")
                chain.append(f"volume='{gexpr}':eval=frame")
            elif abs(float(ac.get("vol_db", 0.0))) > 0.05:
                chain.append(f"volume={float(ac['vol_db']):.2f}dB")

            fi = float(ac.get("fade_in", 0.0))
            fo = float(ac.get("fade_out", 0.0))
            if fi > 0.02:
                chain.append(f"afade=t=in:st=0:d={min(fi, dur):.4f}")
            if fo > 0.02 and dur > fo:
                chain.append(f"afade=t=out:st={max(0.0, dur - fo):.4f}:d={min(fo, dur):.4f}")

            pan = float(ac.get("pan", 0.0))
            if abs(pan) > 0.02:
                chain.append(f"stereotools=mpan={max(-1.0, min(1.0, pan)):.3f}")

            if ac.get("ffmpeg_af"):
                chain.append(str(ac["ffmpeg_af"]))

            delay_ms = max(0, int(round(float(ac["timeline_start"]) * 1000)))
            if delay_ms > 0:
                chain.append(f"adelay={delay_ms}|{delay_ms}:all=1")

            lbl = f"aud{idx_a}"
            a_filters.append(",".join(chain) + f"[{lbl}]")
            in_idx += 1

            if ac.get("duck"):
                duck_labels.append(lbl)
            elif ac.get("role") in ("main", "voice"):
                main_labels.append(lbl)
            else:
                other_labels.append(lbl)

        has_audio_out = bool(active_audio)
        if not active_audio:
            a_filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total_dur:.4f}[aout]")
            has_audio_out = True
        else:
            mix_inputs: List[str] = []
            if duck_labels and main_labels:
                if len(main_labels) == 1:
                    a_filters.append(f"[{main_labels[0]}]asplit=2[main_dry][duck_key]")
                else:
                    ms = "".join(f"[{x}]" for x in main_labels)
                    a_filters.append(f"{ms}amix=inputs={len(main_labels)}:duration=longest:dropout_transition=0:normalize=0,asplit=2[main_dry][duck_key]")
                if len(duck_labels) == 1:
                    duck_src = f"[{duck_labels[0]}]"
                else:
                    ds = "".join(f"[{x}]" for x in duck_labels)
                    a_filters.append(f"{ds}amix=inputs={len(duck_labels)}:duration=longest:dropout_transition=0:normalize=0[duck_raw]")
                    duck_src = "[duck_raw]"
                a_filters.append(
                    f"{duck_src}[duck_key]sidechaincompress=threshold=0.03:ratio=8:attack=25:release=350:makeup=1[ducked]"
                )
                mix_inputs.extend(["[main_dry]", "[ducked]"])
                mix_inputs.extend(f"[{x}]" for x in other_labels)
            else:
                mix_inputs.extend(f"[{x}]" for x in (main_labels + duck_labels + other_labels))

            if len(mix_inputs) == 1:
                a_filters.append(f"{mix_inputs[0]}alimiter=limit=0.98[aout]")
            else:
                ms_all = "".join(mix_inputs)
                a_filters.append(
                    f"{ms_all}amix=inputs={len(mix_inputs)}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.98[aout]"
                )

        all_filters = v_filters + a_filters
        script_path.write_text(";\n".join(all_filters), encoding="utf-8")

        def _run_ffmpeg_once(v_codec: str) -> Tuple[int, str]:
            cmd = [find_ffmpeg(), "-y"] + inputs + [
                "-/filter_complex", str(script_path),
            ]
            if audio_only:
                cmd.extend(["-map", "[aout]", "-t", f"{total_dur:.4f}"])
                if ext == ".mp3":
                    cmd.extend(["-c:a", "libmp3lame", "-b:a", "256k"])
                else:
                    cmd.extend(["-c:a", "pcm_s16le"])
            else:
                cmd.extend(["-map", "[vout]"])
                if has_audio_out:
                    cmd.extend(["-map", "[aout]"])
                cmd.extend(["-t", f"{total_dur:.4f}"])
                if v_codec == "h264_nvenc":
                    cmd.extend(["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20", "-pix_fmt", "yuv420p"])
                elif v_codec == "hevc_nvenc":
                    cmd.extend(["-c:v", "hevc_nvenc", "-preset", "p4", "-cq", "22", "-pix_fmt", "yuv420p"])
                elif v_codec == "prores":
                    cmd.extend(["-c:v", "prores_ks", "-profile:v", "3"])
                else:
                    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p"])
                cmd.extend(["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"])

            cmd.extend(["-progress", "pipe:1", "-nostats", "-loglevel", "error", str(out_p)])

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_subproc_flags(),
            )
            assert proc.stdout is not None and proc.stderr is not None
            err_lines: List[str] = []

            def _read_err() -> None:
                for ln in proc.stderr:  # type: ignore[union-attr]
                    err_lines.append(ln.rstrip())

            t_err = threading.Thread(target=_read_err, daemon=True)
            t_err.start()

            try:
                for line in proc.stdout:
                    if cancel_event and cancel_event.is_set():
                        proc.kill()
                        proc.wait(timeout=2)
                        raise RuntimeError("渲染任务已由用户取消")
                    if line.startswith("out_time_us="):
                        try:
                            us = int(line.split("=", 1)[1].strip())
                            pct = min(99.0, max(1.0, (us / 1_000_000.0) / total_dur * 100.0))
                            if progress_cb:
                                progress_cb(round(pct, 1), f"正在编码渲染 ({v_codec}) {pct:.0f}%")
                        except ValueError:
                            pass

                rc = proc.wait()
                t_err.join(timeout=2)
                return rc, "\n".join(err_lines)
            finally:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
                try:
                    proc.stderr.close()
                except Exception:
                    pass

        vcodec = "h264_nvenc" if (use_gpu and codec == "h264") else ("hevc_nvenc" if (use_gpu and codec == "hevc") else ("prores" if ext == ".mov" and codec == "prores" else "libx264"))
        if progress_cb:
            progress_cb(2.0, f"启动 FFmpeg 管线 ({vcodec})...")

        rc, err_msg = _run_ffmpeg_once(vcodec)
        if rc != 0 and "nvenc" in vcodec and not (cancel_event and cancel_event.is_set()):
            vcodec = "libx264"
            if progress_cb:
                progress_cb(3.0, "NVENC 不可用或参数不兼容，已自动切换 libx264 编码...")
            rc, err_msg = _run_ffmpeg_once(vcodec)

        if rc != 0:
            raise RuntimeError(strip_emoji(f"FFmpeg 渲染失败 (退出码 {rc}): {err_msg or '未知错误'}"))

    if progress_cb:
        progress_cb(100.0, f"渲染完成 ({vcodec})")

    return {
        "ok": True,
        "path": str(out_p),
        "codec": vcodec,
        "duration": total_dur,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "size_bytes": out_p.stat().st_size if out_p.is_file() else 0,
    }
