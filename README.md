> **项目介绍页（HTML Blog）：[https://systemsssx.github.io/logocut/](https://systemsssx.github.io/logocut/)**
>
> **[简体中文](README.md) | [English](README_EN.md) | [下载绿色版](https://github.com/systemsssx/logocut/releases/tag/v2.1.0) | [AI 剪辑协议](AI_EDITING_GUIDE.md) | [更新日志](CHANGELOG.md)**

# LogoCut · II

以时间游标和块内粘附组织的本地程序式视频剪辑台，改剧本时实时看画面，落稿可直出成片或交回 Premiere 精剪。

[![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-1C1916)](https://github.com/systemsssx/logocut/releases)
[![release](https://img.shields.io/badge/release-v2.1.0-8C4E27)](https://github.com/systemsssx/logocut/releases/tag/v2.1.0)
[![blog](https://img.shields.io/badge/docs-HTML%20Blog-786E62)](https://systemsssx.github.io/logocut/)
[![GitHub stars](https://img.shields.io/github/stars/systemsssx/logocut?style=flat&color=8C4E27)](https://github.com/systemsssx/logocut/stargazers)

---

## 核心要素

- **主线推进，块内粘附**：`CLIP / HOLD / GAP` 推动时间游标前进，花括号 `{ ... }` 内的字幕、空镜、音效、静音切除（`OMIT SILENCE`）与音量包络全部绑定在该镜头上；前面删减气口或丢弃标记段时，后方附着元素同步跟随不漂移。
- **预览与渲染解耦**：改完代码立刻编译为轻量时间表，在左侧 Canvas 2D 与 Web Audio 监视器里实时合帧；鼠标在画面上拖动字幕直接把坐标写回对应代码行，划过底部胶片缩略条弹浮卡看帧并一键落标或复制时间码。
- **整夹导入与大素材代理热切**：通过 `FOLDER` 直接绑定整夹素材，脚本内免写路径后缀或直接循环遍历；面对高码率 4K 长素材先直接播原片不阻塞，后台静默转完 720p 代理后自动无缝切换。
- **双出口交付与 AI 剪辑闭环**：支持 FFmpeg（RTX NVENC 硬件加速与 `libass` 字幕）直出 `.mp4 / .mov / .wav`，也可导出保留多轨、标记与关键帧的 Premiere Pro FCP7 `.xml` 与 `.srt / .ass`；附带 `probe --silence`、校验与实时推屏接口供 AI 调用。

---

## 界面实景

| 零素材动态片头与字幕实景 | 胶片缩略条、波形与气口切除 |
| :---: | :---: |
| ![动态片头](docs/screenshots/01-title-reel.png) | ![胶片波形](docs/screenshots/02-filmstrip-wave.png) |
| **夜制皮肤与素材抽屉** | **追加式剪辑与特效模板库** |
| ![夜制素材库](docs/screenshots/03-night-media-drawer.png) | ![模板库](docs/screenshots/04-templates-modal.png) |

---

## 获取与运行

### 免安装绿色版（Windows 10 / 11 x64）

前往 [Releases v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0) 下载 `LogoCut_Portable_Win64.zip`（`67.36 MB`），解压后双击 `LogoCut.exe` 启动（同目录附带 `LogoCut-CLI.exe`）。

- SHA256：`DF373D29F42064796CBAB7F3E007B780E8D1D34FA654A97B3EA9E329ADC83059`

> 注：视频探测、抽帧与成片导出依赖本机 `FFmpeg / FFprobe`（加入系统 `PATH` 即可，支持 NVIDIA NVENC 硬件编码并自动回退软件编码）。

### 从源码运行与 AI 命令行

```powershell
python launch_logocut.py                 # 独立桌面窗口（默认端口 8766）
python launch_logocut.py --browser       # 系统浏览器模式
python logocut_cli.py probe D:\clips --silence
python logocut_cli.py validate presets\01_zero_media_title_reel.lcut
python logocut_cli.py render presets\01_zero_media_title_reel.lcut -o out.mp4
python logocut_cli.py export-xml presets\01_zero_media_title_reel.lcut -o out.xml
```

---

## 边界与致谢

- 所有素材扫描、代理缓存、实时预览与最终渲染均在本地完成，不上传任何媒体文件。
- 基于 [FFmpeg](https://ffmpeg.org/)、[FastAPI](https://fastapi.tiangolo.com/)、[Pillow](https://python-pillow.org/) 与 [pywebview](https://pywebview.flowrl.com/) 构建。All rights reserved.
