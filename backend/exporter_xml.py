"""Premiere Pro FCP7 XML (xmeml v4) and standalone SRT / ASS subtitle exporter for LogoCut."""

from __future__ import annotations

import math
import os
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List
from xml.dom import minidom

from .renderer_ffmpeg import build_ass_content


def _to_pathurl(file_path: str) -> str:
    abs_p = os.path.abspath(file_path).replace("\\", "/")
    if not abs_p.startswith("/"):
        abs_p = "/" + abs_p
    encoded = urllib.parse.quote(abs_p, safe="/:")
    return f"file://localhost{encoded}"


def _sec_to_frames(sec: float, fps: float) -> int:
    return max(0, int(round(float(sec) * float(fps))))


def _db_to_linear(db: float) -> float:
    return round(math.pow(10.0, float(db) / 20.0), 4)


def _format_srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - math.floor(sec)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def export_srt(ir: Dict[str, Any], out_path: str) -> Dict[str, Any]:
    """Export timeline subtitles/titles to standard UTF-8 .srt file."""
    subs = sorted(ir.get("subtitles", []), key=lambda s: float(s["timeline_start"]))
    blocks: List[str] = []
    for idx, s in enumerate(subs, start=1):
        t0 = _format_srt_time(s["timeline_start"])
        t1 = _format_srt_time(s["timeline_end"])
        txt = str(s.get("text", "")).strip()
        if not txt:
            continue
        blocks.append(f"{idx}\n{t0} --> {t1}\n{txt}")
    content = "\n\n".join(blocks) + ("\n" if blocks else "")
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return {"ok": True, "format": "srt", "path": str(p), "count": len(blocks), "size_bytes": p.stat().st_size}


def export_ass(ir: Dict[str, Any], out_path: str) -> Dict[str, Any]:
    """Export styled ASS subtitle script."""
    content = build_ass_content(ir)
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return {"ok": True, "format": "ass", "path": str(p), "count": len(ir.get("subtitles", [])), "size_bytes": p.stat().st_size}


def _sub_el(parent: ET.Element, tag: str, text: Any = None, **attrib: str) -> ET.Element:
    el = ET.SubElement(parent, tag, attrib)
    if text is not None:
        el.text = str(text)
    return el


def _add_rate(parent: ET.Element, fps: float) -> None:
    rate = _sub_el(parent, "rate")
    tb = int(round(fps))
    is_ntsc = abs(fps - 23.976) < 0.05 or abs(fps - 29.97) < 0.05 or abs(fps - 59.94) < 0.05
    _sub_el(rate, "timebase", tb)
    _sub_el(rate, "ntsc", "TRUE" if is_ntsc else "FALSE")


def _extract_scalar(val: Any, default: float) -> tuple[float, list]:
    if isinstance(val, dict) and "kf" in val:
        return float(val["kf"][0][1]), val["kf"]
    if isinstance(val, (int, float)):
        return float(val), []
    return default, []


def _extract_pos(val: Any) -> tuple[list[float], list]:
    if isinstance(val, dict) and "kf" in val:
        return list(val["kf"][0][1]), val["kf"]
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        return [float(val[0]), float(val[1])], []
    return [0.5, 0.5], []


def export_fcp7_xml(ir: Dict[str, Any], out_path: str, sequence_name: str = "LogoCut Sequence") -> Dict[str, Any]:
    """Export Timeline IR into Adobe Premiere Pro compatible FCP7 XML (xmeml v4)."""
    proj = ir["project"]
    w = int(proj["width"])
    h = int(proj["height"])
    fps = float(proj["fps"])
    total_dur = max(0.5, float(ir["duration"]))
    total_frames = max(1, _sec_to_frames(total_dur, fps))

    root = ET.Element("xmeml", version="4")
    seq = _sub_el(root, "sequence", id="sequence-1")
    _sub_el(seq, "name", sequence_name)
    _sub_el(seq, "duration", total_frames)
    _add_rate(seq, fps)

    tc = _sub_el(seq, "timecode")
    _add_rate(tc, fps)
    _sub_el(tc, "string", "00:00:00:00")
    _sub_el(tc, "frame", 0)
    _sub_el(tc, "displayformat", "NDF")

    for mk in ir.get("markers", []):
        m_el = _sub_el(seq, "marker")
        _sub_el(m_el, "name", mk.get("name", "Marker"))
        _sub_el(m_el, "comment", f"Line {mk.get('line', '')}")
        _sub_el(m_el, "in", _sec_to_frames(mk["time"], fps))
        _sub_el(m_el, "out", -1)

    media_el = _sub_el(seq, "media")
    declared_files: set[str] = set()
    media_meta_by_id = {m["id"]: m for m in ir.get("media_used", []) if m.get("id")}

    def _attach_file_el(parent: ET.Element, mid: str, path: str, name: str, has_v: bool, has_a: bool) -> None:
        fid = f"file-{mid}"
        if fid in declared_files:
            _sub_el(parent, "file", id=fid)
            return
        declared_files.add(fid)
        m_info = media_meta_by_id.get(mid, {})
        mfps = float(m_info.get("fps") or fps)
        mdur = float(m_info.get("duration") or 10.0)
        mw = int(m_info.get("width") or w)
        mh = int(m_info.get("height") or h)

        f_el = _sub_el(parent, "file", id=fid)
        _sub_el(f_el, "name", name)
        _sub_el(f_el, "pathurl", _to_pathurl(path))
        _add_rate(f_el, mfps)
        _sub_el(f_el, "duration", max(1, _sec_to_frames(mdur, mfps)))
        f_media = _sub_el(f_el, "media")
        if has_v:
            fv = _sub_el(f_media, "video")
            fsc = _sub_el(_sub_el(fv, "samplecharacteristics"), "rate")
            _sub_el(fsc, "timebase", int(round(mfps)))
            _sub_el(fsc, "ntsc", "FALSE")
            sc_parent = fv.find("samplecharacteristics")
            assert sc_parent is not None
            _sub_el(sc_parent, "width", mw)
            _sub_el(sc_parent, "height", mh)
        if has_a:
            fa = _sub_el(f_media, "audio")
            asc = _sub_el(fa, "samplecharacteristics")
            _sub_el(asc, "depth", 16)
            _sub_el(asc, "samplerate", 48000)

    # ---- Video Tracks ----
    v_el = _sub_el(media_el, "video")
    v_fmt = _sub_el(_sub_el(v_el, "format"), "samplecharacteristics")
    _add_rate(v_fmt, fps)
    _sub_el(v_fmt, "width", w)
    _sub_el(v_fmt, "height", h)
    _sub_el(v_fmt, "anamorphic", "FALSE")
    _sub_el(v_fmt, "pixelaspectratio", "square")
    _sub_el(v_fmt, "fielddominance", "none")

    v_tracks: Dict[str, List[Dict[str, Any]]] = {}
    for vc in ir.get("video_clips", []):
        v_tracks.setdefault(vc.get("track", "V1"), []).append(vc)
    if not v_tracks:
        v_tracks["V1"] = []

    for tr_name, clips in v_tracks.items():
        tr_el = _sub_el(v_el, "track")
        _sub_el(tr_el, "enabled", "TRUE")
        _sub_el(tr_el, "locked", "FALSE")
        for vc in sorted(clips, key=lambda x: float(x["timeline_start"])):
            if vc.get("kind") == "solid" or not vc.get("path"):
                continue
            s_fr = _sec_to_frames(vc["timeline_start"], fps)
            e_fr = max(s_fr + 1, _sec_to_frames(vc["timeline_end"], fps))
            in_fr = _sec_to_frames(vc.get("src_in", 0.0), fps)
            out_fr = max(in_fr + 1, _sec_to_frames(vc.get("src_out", 0.0), fps))
            dur_fr = e_fr - s_fr

            tr_in = vc.get("transition_in")
            if tr_in:
                tdur_fr = max(2, _sec_to_frames(tr_in.get("duration", 0.5), fps))
                tr_el_item = _sub_el(tr_el, "transitionitem")
                _sub_el(tr_el_item, "start", s_fr)
                _sub_el(tr_el_item, "end", s_fr + tdur_fr)
                _sub_el(tr_el_item, "alignment", "start")
                _add_rate(tr_el_item, fps)
                eff = _sub_el(tr_el_item, "effect")
                _sub_el(eff, "name", "Cross Dissolve")
                _sub_el(eff, "effectid", "Cross Dissolve")
                _sub_el(eff, "effectcategory", "Dissolve")
                _sub_el(eff, "effecttype", "transition")
                _sub_el(eff, "mediatype", "video")

            ci = _sub_el(tr_el, "clipitem", id=f"clip-{vc['id']}")
            _sub_el(ci, "name", vc.get("name", "clip"))
            _sub_el(ci, "enabled", "TRUE")
            _sub_el(ci, "duration", dur_fr)
            _add_rate(ci, fps)
            _sub_el(ci, "start", s_fr)
            _sub_el(ci, "end", e_fr)
            _sub_el(ci, "in", in_fr)
            _sub_el(ci, "out", out_fr)
            _attach_file_el(ci, vc["media_id"], vc["path"], vc["name"], True, vc.get("media_kind") == "video")

            # Basic Motion filter
            sc0, sc_kf = _extract_scalar(vc.get("scale", 1.0), 1.0)
            p0, p_kf = _extract_pos(vc.get("pos", [0.5, 0.5]))
            if abs(sc0 - 1.0) > 1e-3 or sc_kf or abs(p0[0] - 0.5) > 1e-3 or abs(p0[1] - 0.5) > 1e-3 or p_kf:
                flt = _sub_el(ci, "filter")
                eff = _sub_el(flt, "effect")
                _sub_el(eff, "name", "Basic Motion")
                _sub_el(eff, "effectid", "basic")
                _sub_el(eff, "effectcategory", "Motion")
                _sub_el(eff, "effecttype", "motion")
                _sub_el(eff, "mediatype", "video")

                p_sc = _sub_el(eff, "parameter")
                _sub_el(p_sc, "parameterid", "scale")
                _sub_el(p_sc, "name", "Scale")
                _sub_el(p_sc, "value", round(sc0 * 100.0, 2))
                for t_norm, sv in sc_kf:
                    kf_el = _sub_el(p_sc, "keyframe")
                    _sub_el(kf_el, "when", in_fr + int(round(float(t_norm) * dur_fr)))
                    _sub_el(kf_el, "value", round(float(sv) * 100.0, 2))

                p_ct = _sub_el(eff, "parameter")
                _sub_el(p_ct, "parameterid", "center")
                _sub_el(p_ct, "name", "Center")
                val_ct = _sub_el(p_ct, "value")
                _sub_el(val_ct, "horiz", round(p0[0] - 0.5, 4))
                _sub_el(val_ct, "vert", round(p0[1] - 0.5, 4))
                for t_norm, pv in p_kf:
                    kf_el = _sub_el(p_ct, "keyframe")
                    _sub_el(kf_el, "when", in_fr + int(round(float(t_norm) * dur_fr)))
                    kv = _sub_el(kf_el, "value")
                    _sub_el(kv, "horiz", round(float(pv[0]) - 0.5, 4))
                    _sub_el(kv, "vert", round(float(pv[1]) - 0.5, 4))

            # Opacity filter
            op0, op_kf = _extract_scalar(vc.get("opacity", 1.0), 1.0)
            if op0 < 0.999 or op_kf:
                flt = _sub_el(ci, "filter")
                eff = _sub_el(flt, "effect")
                _sub_el(eff, "name", "Opacity")
                _sub_el(eff, "effectid", "opacity")
                _sub_el(eff, "effectcategory", "Motion")
                _sub_el(eff, "effecttype", "motion")
                _sub_el(eff, "mediatype", "video")
                p_op = _sub_el(eff, "parameter")
                _sub_el(p_op, "parameterid", "opacity")
                _sub_el(p_op, "name", "Opacity")
                _sub_el(p_op, "value", round(op0 * 100.0, 2))
                for t_norm, ov in op_kf:
                    kf_el = _sub_el(p_op, "keyframe")
                    _sub_el(kf_el, "when", in_fr + int(round(float(t_norm) * dur_fr)))
                    _sub_el(kf_el, "value", round(float(ov) * 100.0, 2))

    # ---- Audio Tracks ----
    a_el = _sub_el(media_el, "audio")
    _sub_el(a_el, "numOutputChannels", 2)
    a_fmt = _sub_el(_sub_el(a_el, "format"), "samplecharacteristics")
    _sub_el(a_fmt, "depth", 16)
    _sub_el(a_fmt, "samplerate", 48000)

    a_tracks: Dict[str, List[Dict[str, Any]]] = {}
    for ac in ir.get("audio_clips", []):
        a_tracks.setdefault(ac.get("track", "A1"), []).append(ac)
    if not a_tracks:
        a_tracks["A1"] = []

    for tr_name, clips in a_tracks.items():
        tr_el = _sub_el(a_el, "track")
        _sub_el(tr_el, "enabled", "TRUE")
        _sub_el(tr_el, "locked", "FALSE")
        for ac in sorted(clips, key=lambda x: float(x["timeline_start"])):
            if not ac.get("path") or ac.get("mute"):
                continue
            s_fr = _sec_to_frames(ac["timeline_start"], fps)
            e_fr = max(s_fr + 1, _sec_to_frames(ac["timeline_end"], fps))
            in_fr = _sec_to_frames(ac.get("src_in", 0.0), fps)
            out_fr = max(in_fr + 1, _sec_to_frames(ac.get("src_out", 0.0), fps))
            dur_fr = e_fr - s_fr

            ci = _sub_el(tr_el, "clipitem", id=f"clip-{ac['id']}")
            _sub_el(ci, "name", ac.get("name", "audio"))
            _sub_el(ci, "enabled", "TRUE")
            _sub_el(ci, "duration", dur_fr)
            _add_rate(ci, fps)
            _sub_el(ci, "start", s_fr)
            _sub_el(ci, "end", e_fr)
            _sub_el(ci, "in", in_fr)
            _sub_el(ci, "out", out_fr)
            _attach_file_el(ci, ac["media_id"], ac["path"], ac["name"], False, True)
            st = _sub_el(ci, "sourcetrack")
            _sub_el(st, "mediatype", "audio")
            _sub_el(st, "trackindex", 1)

            vol_db = float(ac.get("vol_db", 0.0))
            vol_kf = ac.get("vol_kf") or []
            if abs(vol_db) > 0.05 or vol_kf:
                flt = _sub_el(ci, "filter")
                eff = _sub_el(flt, "effect")
                _sub_el(eff, "name", "Audio Levels")
                _sub_el(eff, "effectid", "audiolevels")
                _sub_el(eff, "effectcategory", "Audio Levels")
                _sub_el(eff, "effecttype", "audiolevels")
                _sub_el(eff, "mediatype", "audio")
                p_lv = _sub_el(eff, "parameter")
                _sub_el(p_lv, "parameterid", "level")
                _sub_el(p_lv, "name", "Level")
                _sub_el(p_lv, "value", _db_to_linear(vol_db))
                for t_norm, dbv in vol_kf:
                    kf_el = _sub_el(p_lv, "keyframe")
                    _sub_el(kf_el, "when", in_fr + int(round(float(t_norm) * dur_fr)))
                    _sub_el(kf_el, "value", _db_to_linear(float(dbv)))

    xml_bytes = ET.tostring(root, encoding="utf-8")
    pretty = minidom.parseString(xml_bytes).toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(pretty, encoding="utf-8")
    return {
        "ok": True,
        "format": "xml",
        "path": str(p),
        "video_clips": sum(len(v) for v in v_tracks.values()),
        "audio_clips": sum(len(a) for a in a_tracks.values()),
        "markers": len(ir.get("markers", [])),
        "size_bytes": p.stat().st_size,
    }
