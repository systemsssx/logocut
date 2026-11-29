<p>
  <strong>Logo Suite</strong> &nbsp;·&nbsp;
  <a href="https://github.com/systemsssx/logocad">I · LogoCAD</a> (Parametric CAD) &nbsp;/&nbsp;
  <strong>II · LogoCut</strong> (Scripted Video) &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logoview">III · LogoView</a> (3D Inspection)
</p>

# LogoCut · II

> Interactive Darkroom Reel: **[https://systemsssx.github.io/logocut/](https://systemsssx.github.io/logocut/)** · [简体中文](README.md) · [Download v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0) · [AI Spec](AI_EDITING_GUIDE.md) · [Discussions](https://github.com/systemsssx/logocut/discussions)

A local Windows scripted video editing workbench built around a **timeline cursor and brace-bound attachments**: edit script with live frame preview, then render straight via FFmpeg or hand off to Premiere Pro XML.

![LogoCut · II Filmstrip and Silence Cut](docs/screenshots/02-filmstrip-wave.png)

---

### Why Brace Binding Beats Loose Multi-Track Timelines

```text
MARK "open"
CLIP "studio_reel" ALL {
  OMIT SILENCE > 0.45s pad=0.08s     // Cut dead air; attached items stay locked
  LETTERBOX 2.35:1
  SUB "Cut pauses upfront without drifting downstream titles"
  SUB "Hover the filmstrip to inspect frames and drop markers"
}
MARK "end"                           // Spanning BGM resizes automatically
```

- **Decoupled live preview (`<15ms` compile)**: Edits compile into lightweight JSON Timeline IR rendered on a Canvas 2D + Web Audio monitor. Drag text directly on the monitor to write `pos` coordinates back into code; scrub the bottom filmstrip for instant hover frame inspection; 4K footage plays immediately while a 720p NVENC proxy hot-swaps in the background.
- **Dual delivery exits**: Export final `.mp4 / .mov / .wav` via **FFmpeg 9** (NVENC + `libass` + audio ducking + LUTs), or export lossless **Premiere Pro FCP7 `.xml`** with tracks, markers, and keyframes intact.

---

### Download & CLI (Windows 10 / 11 x64)

Download `LogoCut_Portable_Win64.zip` (`67.36 MB`) from **[Releases v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0)** and launch `LogoCut.exe` (requires `FFmpeg / FFprobe` on system `PATH`).

- **SHA256**: `DF373D29F42064796CBAB7F3E007B780E8D1D34FA654A97B3EA9E329ADC83059`

```powershell
python launch_logocut.py
python logocut_cli.py probe D:\clips --silence
python logocut_cli.py render presets\01_zero_media_title_reel.lcut -o out.mp4
python logocut_cli.py export-xml presets\01_zero_media_title_reel.lcut -o out.xml
```
