# 更新日志

## v2.1.0（2026-11-22）— 胶片看帧、定点标记与后台代理热切

### 新增
- 时间轴轨道连续平铺视频胶片缩略帧，鼠标划过实时弹出画面浮卡与精确时间码。
- 底部时间栏支持一键复制当前时间或入出点区间（`T`）与直接插入代码光标处。
- 新增带精确时间的 `MARK "M1" AT <时间>` 与波纹剪除指令 `DISCARD` / `KEEP`。
- 4K 高帧大素材改为非阻塞后台 NVENC 720p 代理转码，首次播放立即可看原片，代理就绪后无声热切。
- 同步产出 Windows 免安装绿色独立包 `LogoCut_Portable_Win64.zip`（含 `LogoCut.exe` 与 `LogoCut-CLI.exe`）。

## v2.0.0（2026-11-22）— 游标剪辑语言、实时监视器与双出口管线

### 核心能力
- 建立「主线 `CLIP / HOLD / GAP` 推进、花括号 `{ ... }` 块内粘附」剪辑语言，支持 `OMIT SILENCE`、`JCUT / LCUT`、`FROM .. TO`、`DUCK`、BPM 拍数与 `FUNC / PRESET / SEQ` 复用。
- 完成 Canvas 2D + Web Audio 实时监视器、画布拖字回写代码、文件夹素材抽屉与 16 款追加式剪辑模板。
- 打通 FFmpeg 9 `-/filter_complex` 硬件渲染与 Adobe Premiere Pro FCP7 `.xml`（`xmeml v4`）+ `.srt / .ass` 无损导出。
- 提供 `AI_EDITING_GUIDE.md`、`logocut_cli.py` 与 `/api/ai/*` 桥接接口。
