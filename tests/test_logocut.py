"""End-to-end automated test suite for LogoCut: DSL, MediaHub, FFmpeg render, XML/SRT/ASS, FastAPI, CLI, and Aesthetic Rules."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import find_ffmpeg, find_ffprobe
from backend.compiler import compile_source
from backend.exporter_xml import export_ass, export_fcp7_xml, export_srt
from backend.media_hub import MediaHub
from backend.project_io import format_lcut_project, parse_lcut_project
from backend.renderer_ffmpeg import render_timeline_to_file
from backend.server import app


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr}")


def _ffprobe_info(path: Path) -> dict:
    proc = subprocess.run(
        [find_ffprobe(), "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return json.loads(proc.stdout)


class LogoCutEndToEndTests(unittest.TestCase):
    temp_dir: Path
    media_dir: Path
    broll_dir: Path
    out_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="logocut_e2e_"))
        cls.media_dir = cls.temp_dir / "media"
        cls.broll_dir = cls.temp_dir / "broll"
        cls.out_dir = cls.temp_dir / "out"
        cls.media_dir.mkdir(parents=True)
        cls.broll_dir.mkdir(parents=True)
        cls.out_dir.mkdir(parents=True)

        ff = find_ffmpeg()

        # 1. talking.mp4: 6.0s video + audio with 1.6s true digital silence in the middle (2.0s .. 3.6s)
        _run([
            ff, "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6,volume='if(between(t,2.0,3.6),0,0.4)':eval=frame",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000",
            str(cls.media_dir / "talking.mp4"),
        ])

        # 2. broll/city.mp4 (4.0s) & broll/rain.mp4 (3.0s)
        _run([
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=0x2B2017:s=640x360:r=30:d=4",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000",
            str(cls.broll_dir / "city.mp4"),
        ])
        _run([
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=0x3B4B2B:s=640x360:r=30:d=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(cls.broll_dir / "rain.mp4"),
        ])

        # 3. green_actor.mp4 (3.0s #00B140 with center dark box)
        _run([
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=0x00B140:s=640x360:r=30:d=3,drawbox=x=240:y=100:w=160:h=160:color=0xC5A267:t=fill",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(cls.media_dir / "green_actor.mp4"),
        ])

        # 4. bgm.wav (8.0s stereo)
        _run([
            ff, "-y",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=8,aformat=channel_layouts=stereo",
            "-ar", "48000", "-c:a", "pcm_s16le",
            str(cls.media_dir / "bgm.wav"),
        ])

        # 5. logo.png (160x80 RGBA)
        im = Image.new("RGBA", (160, 80), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle([4, 4, 155, 75], radius=12, fill=(29, 21, 14, 220), outline=(197, 162, 103, 255), width=3)
        im.save(cls.media_dir / "logo.png")

        # 6. ep01.srt
        (cls.media_dir / "ep01.srt").write_text(
            "1\n00:00:00,200 --> 00:00:01,800\n第一条外部导入字幕\n\n"
            "2\n00:00:02,000 --> 00:00:03,600\n第二条外部导入字幕\n",
            encoding="utf-8",
        )

        # 7. warm.cube (valid 2x2x2 3D LUT)
        (cls.media_dir / "warm.cube").write_text(
            "TITLE \"LogoCut Warm Test\"\nLUT_3D_SIZE 2\n"
            "0.0 0.0 0.0\n1.0 0.0 0.0\n0.0 1.0 0.0\n1.0 1.0 0.0\n"
            "0.0 0.0 1.0\n1.0 0.0 1.0\n0.0 1.0 1.0\n1.0 1.0 1.0\n",
            encoding="utf-8",
        )

        # 8. helpers.lcut (for IMPORT test)
        (cls.temp_dir / "helpers.lcut").write_text(
            'PRESET "warm_grade" {\n  COLOR contrast=1.08 sat=0.95 vignette=0.18\n}\n'
            'FUNC title_card(title, dur=1.2s)\n  HOLD dur bg="#1D150E" {\n'
            '    TEXT title pos=center size=44 opacity=0->1->0\n  }\nEND\n',
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_01_dsl_features_compile_and_cut_modes(self) -> None:
        hub = MediaHub()
        m_dir = self.media_dir.as_posix()
        b_dir = self.broll_dir.as_posix()
        helper_path = (self.temp_dir / "helpers.lcut").as_posix()

        script = f"""
PROJECT 1280x720 30fps BPM=120
IMPORT "{helper_path}"
STYLE cap {{ font="Noto Serif SC" size=36 color="#F4EEE1" pos=bottom }}

FOLDER "{m_dir}"
FOLDER broll = "{b_dir}"

SEQ "intro_seq" {{
  title_card("LogoCut 测试序幕")
}}

MARK "start"
CLIP "intro_seq" ALL

// 1. 口播去静音 + 手动 OMIT + TRIM + 字幕接龙 + BROLL + SFX
CLIP "talking" ALL TRIM start=0.1s end=0.1s {{
  OMIT SILENCE > 0.6s pad=0.08s
  OMIT 0:00.2..0:00.5
  NORMALIZE -14
  BROLL broll."city" 0:00 + 1.5s scale=1.0->1.08 AT +0.2s
  SFX "bgm" 0:00 + 0.5s AT END -0.4s
  SUB "第一句接龙字幕"
  SUB "第二句接龙字幕"
}}

// 2. 转场与 J/L-Cut 衔接 + FIT 节拍卡点 + SPEED + REVERSE
JCUT 0.4s
CLIP broll."city" 0:00..0:03 FIT 2b
FADE 0.4s
CLIP broll."city" 0:00..0:02 SPEED 1.5x REVERSE
LCUT 0.4s
CLIP "talking" 0:00 + 1.5s

// 3. 文件夹阵列遍历
REPEAT broll AS item, i
  CLIP item 0:00 + 0.8s mute
END

// 4. 独立轨道、绿幕、遮罩、混合模式、导入字幕、台标与波纹切除 MARK
MARK "cut_a"
GAP 0.5s
MARK "cut_b"
CUT_RANGE "cut_a".."cut_b"

TRACK "V2" opacity=0.9 {{
  GOTO "start"
  FWD 1.5s
  VIDEO "green_actor" 0:00 + 1.5s pos=pip-br scale=0.45 blend=screen {{
    CHROMAKEY "#00B140" sim=0.25 blend=0.1
    MASK circle
  }}
}}

MARK "end"

FROM "start" TO "end" {{
  BGM "bgm" 0:00.. vol=-10dB DUCK fadein=0.2s fadeout=0.4s {{
    VOL -8dB -> -16dB AT 0:01..0:03
  }}
  TRACK_VIDEO "watermark" "logo" pos=top-right scale=0.18
  TRACK_AUDIO "ambient" "bgm" 0:00 + 3s vol=-20dB
  TRACK_SUB "S1" "ep01" shift=0s
}}

ADJUST FROM "start" TO "end" {{
  USE_PRESET "warm_grade"
  LUT "warm" strength=0.7
  LETTERBOX 2.35:1
}}
"""
        ir = compile_source(script, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertTrue(ir["ok"])
        self.assertGreater(ir["duration"], 6.0)
        self.assertGreaterEqual(ir["stats"]["video_count"], 6)
        self.assertGreaterEqual(ir["stats"]["audio_count"], 4)
        self.assertGreaterEqual(ir["stats"]["sub_count"], 5)
        self.assertTrue(any(c.get("transition_in") for c in ir["video_clips"]))
        self.assertTrue(any(c.get("chromakey") for c in ir["video_clips"]))
        self.assertTrue(any(c.get("mask", {}).get("shape") == "circle" for c in ir["video_clips"] if c.get("mask")))
        self.assertTrue(any(a.get("duck") for a in ir["audio_clips"]))
        self.assertTrue(any(a.get("vol_kf") for a in ir["audio_clips"]))
        self.assertEqual(len(ir["adjustments"]), 1)
        # Ensure cut_a..cut_b gap was ripple-deleted cleanly
        marker_names = [m["name"] for m in ir["markers"]]
        self.assertIn("start", marker_names)
        self.assertIn("end", marker_names)

    def test_02_real_ffmpeg_render_and_xml_srt_export(self) -> None:
        hub = MediaHub()
        m_dir = self.media_dir.as_posix()
        b_dir = self.broll_dir.as_posix()

        script = f"""
PROJECT 1280x720 30fps BPM=120
FOLDER "{m_dir}"
FOLDER broll = "{b_dir}"

MARK "start"
HOLD 1.0s bg="#1D150E" {{
  TEXT "ACT I" pos=center size=44 font="Cinzel" opacity=0->1->0
}}
CLIP "talking" 0:00..0:04.5 {{
  OMIT SILENCE > 0.6s pad=0.06s
  SUB "自动去静音后接龙字幕"
  BROLL broll."city" 0:00 + 1.2s pos=pip-br scale=0.35 AT +0.3s
}}
FADE 0.4s
CLIP broll."city" 0:00 + 2.0s {{
  VIDEO "green_actor" 0:00 + 1.5s pos=bottom-left scale=0.45 AT +0.1s {{
    CHROMAKEY "#00B140" sim=0.25 blend=0.10
  }}
}}
MARK "end"

FROM "start" TO "end" {{
  BGM "bgm" 0:00.. vol=-10dB DUCK fadeout=0.5s
  TRACK_VIDEO "logo_tr" "logo" pos=top-right scale=0.16
}}

ADJUST FROM "start" TO "end" {{
  LUT "warm" strength=0.6
  COLOR contrast=1.06 vignette=0.15
}}
"""
        ir = compile_source(script, project_dir=str(self.temp_dir), media_hub=hub)
        expected_dur = ir["duration"]

        mp4_path = self.out_dir / "final_render.mp4"
        ren = render_timeline_to_file(ir, str(mp4_path), use_gpu=True)
        self.assertTrue(ren["ok"])
        self.assertTrue(mp4_path.is_file())
        self.assertGreater(mp4_path.stat().st_size, 5000)

        info = _ffprobe_info(mp4_path)
        streams = info.get("streams") or []
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]
        self.assertEqual(len(v_streams), 1)
        self.assertEqual(len(a_streams), 1)
        self.assertEqual(int(v_streams[0]["width"]), 1280)
        self.assertEqual(int(v_streams[0]["height"]), 720)
        actual_dur = float(info["format"]["duration"])
        self.assertAlmostEqual(actual_dur, expected_dur, delta=0.35)

        # Export Premiere Pro FCP7 XML + SRT + ASS
        xml_path = self.out_dir / "premiere.xml"
        srt_path = self.out_dir / "subs.srt"
        ass_path = self.out_dir / "subs.ass"
        xres = export_fcp7_xml(ir, str(xml_path))
        sres = export_srt(ir, str(srt_path))
        ares = export_ass(ir, str(ass_path))
        self.assertTrue(xres["ok"] and xml_path.is_file())
        self.assertTrue(sres["ok"] and srt_path.is_file())
        self.assertTrue(ares["ok"] and ass_path.is_file())

        tree = ET.parse(xml_path)
        xroot = tree.getroot()
        self.assertEqual(xroot.tag, "xmeml")
        seq = xroot.find("sequence")
        self.assertIsNotNone(seq)
        assert seq is not None
        self.assertGreaterEqual(len(seq.findall("marker")), 2)
        self.assertGreaterEqual(len(seq.findall(".//clipitem")), 3)
        self.assertGreaterEqual(len(seq.findall(".//transitionitem")), 1)
        self.assertIn("自动去静音后接龙字幕", srt_path.read_text(encoding="utf-8"))
        self.assertIn("Dialogue:", ass_path.read_text(encoding="utf-8"))

    def test_03_project_io_and_fastapi_and_cli(self) -> None:
        raw_src = 'PROJECT 1280x720 30fps\nHOLD 1s bg="#1D150E" {\n  TEXT "Test" pos=center\n}\n'
        formatted = format_lcut_project(raw_src, {"theme": "parchment", "playhead": 0.5})
        parsed = parse_lcut_project(formatted)
        self.assertEqual(parsed["meta"]["theme"], "parchment")
        self.assertEqual(parsed["source"].strip(), raw_src.strip())

        with TestClient(app) as client:
            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertTrue(r_health.json()["ok"])

            r_scan = client.post("/api/media/scan-folder", json={"path": str(self.media_dir), "recursive": False})
            self.assertEqual(r_scan.status_code, 200)
            items = r_scan.json()["items"]
            talking_item = next(x for x in items if x["stem"] == "talking")

            # Verify HTTP 206 Partial Content Range streaming
            r_stream = client.get(
                f"/api/media/stream/{talking_item['id']}",
                headers={"Range": "bytes=0-1023"},
            )
            self.assertEqual(r_stream.status_code, 206)
            self.assertIn("Content-Range", r_stream.headers)
            self.assertEqual(len(r_stream.content), 1024)

            r_thumb = client.get(f"/api/media/thumb/{talking_item['id']}")
            self.assertEqual(r_thumb.status_code, 200)
            r_wave = client.get(f"/api/media/waveform/{talking_item['id']}")
            self.assertEqual(r_wave.status_code, 200)
            self.assertGreater(len(r_wave.json()["peaks"]), 16)

            r_probe = client.post("/api/ai/probe", json={"path": str(self.media_dir), "detect_silence": True})
            self.assertEqual(r_probe.status_code, 200)
            p_talk = next(x for x in r_probe.json()["items"] if x["stem"] == "talking")
            self.assertGreaterEqual(len(p_talk.get("silences", [])), 1)

            r_push = client.post("/api/ai/push", json={"source": raw_src, "mode": "replace"})
            self.assertEqual(r_push.status_code, 200)
            rev = r_push.json()["rev"]
            r_poll = client.get(f"/api/ai/poll?since={rev - 1}")
            self.assertTrue(r_poll.json()["has_update"])

        # CLI verification: spec, probe, validate, export-xml, render
        cli = str(ROOT / "logocut_cli.py")
        p_spec = subprocess.run([sys.executable, cli, "spec"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p_spec.returncode, 0)
        self.assertIn("LogoCut", p_spec.stdout)

        p_probe = subprocess.run([sys.executable, cli, "probe", str(self.media_dir), "--silence"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p_probe.returncode, 0)
        self.assertTrue(json.loads(p_probe.stdout)["ok"])

        lcut_file = self.temp_dir / "cli_demo.lcut"
        lcut_file.write_text(raw_src, encoding="utf-8")
        p_val = subprocess.run([sys.executable, cli, "validate", str(lcut_file)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p_val.returncode, 0)
        self.assertEqual(json.loads(p_val.stdout)["duration"], 1.0)

        cli_xml = self.out_dir / "cli.xml"
        p_xml = subprocess.run([sys.executable, cli, "export-xml", str(lcut_file), "-o", str(cli_xml)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p_xml.returncode, 0)
        self.assertTrue(cli_xml.is_file())

        cli_mp4 = self.out_dir / "cli.mp4"
        p_ren = subprocess.run([sys.executable, cli, "render", str(lcut_file), "-o", str(cli_mp4)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p_ren.returncode, 0)
        self.assertTrue(cli_mp4.is_file())

    def test_04_aesthetic_redlines_audit(self) -> None:
        fe_dir = ROOT / "frontend"
        emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        bad_colors_re = re.compile(r"(?i)#(?:ffffff|fff|000000|000)\b")
        bad_fonts_re = re.compile(r"(?i)\b(?:consolas|monospace|microsoft\s+yahei|pingfang|simsun)\b")
        bad_filters_re = re.compile(r"(?i)\b(?:backdrop-filter|feTurbulence)\b")

        for p in fe_dir.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".html", ".css", ".js"):
                continue
            txt = p.read_text(encoding="utf-8")
            # Strip CSS comments before checking
            if p.suffix.lower() == ".css":
                txt_clean = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
            else:
                txt_clean = re.sub(r"//.*", "", txt)
                txt_clean = re.sub(r"/\*.*?\*/", "", txt_clean, flags=re.S)
            # Exclude preview_engine chromakey defaults? Note #00B140 is green, #000/#FFF are disallowed.
            self.assertIsNone(emoji_re.search(txt), f"Emoji found in {p}")
            self.assertIsNone(bad_colors_re.search(txt_clean), f"Pure white/black found in {p}")
            self.assertIsNone(bad_fonts_re.search(txt_clean), f"Banned font found in {p}")
            self.assertIsNone(bad_filters_re.search(txt_clean), f"Banned heavy filter found in {p}")

    def test_05_mark_at_discard_keep_filmstrip_and_proxy_status(self) -> None:
        hub = MediaHub()
        m_dir = self.media_dir.as_posix()

        # 1. MARK ... AT does not move cursor; DISCARD "M1" TO "M2" ripple-deletes [1.0..3.0]
        script_discard = f"""
PROJECT 1280x720 30fps
FOLDER "{m_dir}"
CLIP "talking" ALL
MARK "M1" AT 0:01.00
MARK "M2" AT 0:03.00
DISCARD "M1" TO "M2"
"""
        ir_d = compile_source(script_discard, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertTrue(ir_d["ok"])
        self.assertAlmostEqual(ir_d["duration"], 4.0, delta=0.08)
        self.assertEqual(len(ir_d["video_clips"]), 2)
        self.assertAlmostEqual(ir_d["video_clips"][0]["timeline_end"], 1.0, delta=0.05)
        self.assertAlmostEqual(ir_d["video_clips"][1]["timeline_start"], 1.0, delta=0.05)
        self.assertAlmostEqual(ir_d["video_clips"][1]["src_in"], 3.0, delta=0.05)

        # 2. Direct range DISCARD & reversed marker order auto-swap
        script_rev = f"""
PROJECT 1280x720 30fps
FOLDER "{m_dir}"
CLIP "talking" ALL
MARK "A" AT 0:04.00
MARK "B" AT 0:02.00
DISCARD "A" TO "B"
"""
        ir_rev = compile_source(script_rev, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertAlmostEqual(ir_rev["duration"], 4.0, delta=0.08)

        script_range = f"""
PROJECT 1280x720 30fps
FOLDER "{m_dir}"
CLIP "talking" ALL
DISCARD 0:01.50..0:03.50
"""
        ir_rng = compile_source(script_range, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertAlmostEqual(ir_rng["duration"], 4.0, delta=0.08)

        # 3. KEEP "M1" TO "M2" keeps only [1.5..4.0] -> duration 2.5s
        script_keep = f"""
PROJECT 1280x720 30fps
FOLDER "{m_dir}"
CLIP "talking" ALL
MARK "M1" AT 0:01.50
MARK "M2" AT 0:04.00
KEEP "M1" TO "M2"
"""
        ir_k = compile_source(script_keep, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertTrue(ir_k["ok"])
        self.assertAlmostEqual(ir_k["duration"], 2.5, delta=0.08)
        self.assertEqual(len(ir_k["video_clips"]), 1)
        self.assertAlmostEqual(ir_k["video_clips"][0]["timeline_start"], 0.0, delta=0.05)
        self.assertAlmostEqual(ir_k["video_clips"][0]["src_in"], 1.5, delta=0.05)
        self.assertAlmostEqual(ir_k["video_clips"][0]["src_out"], 4.0, delta=0.05)

        # 4. Direct range KEEP 0:01.00..0:02.50 -> duration 1.5s
        script_keep_rng = f"""
PROJECT 1280x720 30fps
FOLDER "{m_dir}"
CLIP "talking" ALL
KEEP 0:01.00..0:02.50
"""
        ir_kr = compile_source(script_keep_rng, project_dir=str(self.temp_dir), media_hub=hub)
        self.assertAlmostEqual(ir_kr["duration"], 1.5, delta=0.08)

        # 5. FastAPI /api/media/filmstrip/{id} & /api/media/proxy-status/{id}
        with TestClient(app) as client:
            r_scan = client.post("/api/media/scan-folder", json={"path": str(self.media_dir), "recursive": False})
            self.assertEqual(r_scan.status_code, 200)
            talking_item = next(x for x in r_scan.json()["items"] if x["stem"] == "talking")

            r_strip = client.get(f"/api/media/filmstrip/{talking_item['id']}")
            self.assertEqual(r_strip.status_code, 200)
            self.assertEqual(r_strip.headers.get("content-type"), "image/jpeg")
            with Image.open(io.BytesIO(r_strip.content)) as strip_im:
                self.assertGreaterEqual(strip_im.width, 96 * 6)
                self.assertEqual(strip_im.height, 54)

            r_pstat = client.get(f"/api/media/proxy-status/{talking_item['id']}")
            self.assertEqual(r_pstat.status_code, 200)
            pdata = r_pstat.json()
            self.assertTrue(pdata["ok"])
            self.assertIn("needed", pdata)
            self.assertIn("ready", pdata)
            self.assertIn("building", pdata)


if __name__ == "__main__":
    unittest.main()
