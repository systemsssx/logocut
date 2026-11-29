<p>
  <strong>Logo Suite</strong> &nbsp;·&nbsp;
  <a href="https://github.com/systemsssx/logocad">I · LogoCAD</a>（空间游标建模） &nbsp;/&nbsp;
  <strong>II · LogoCut</strong>（时间游标剪辑） &nbsp;/&nbsp;
  <a href="https://github.com/systemsssx/logoview">III · LogoView</a>（本地三维观物）
</p>

# LogoCut · II

> 暗室剪辑展示站：**[https://systemsssx.github.io/logocut/](https://systemsssx.github.io/logocut/)** · [English](README_EN.md) · [下载 v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0) · [AI 剪辑协议](AI_EDITING_GUIDE.md) · [讨论区](https://github.com/systemsssx/logocut/discussions)

以时间游标与花括号块内粘附组织的本地程序式视频剪辑台：写剧本时实时看画面，落稿直出成片或转交 Premiere 精剪。

![LogoCut · II 胶片缩略条、波形与静音切除实景](docs/screenshots/02-filmstrip-wave.png)

---

### 为什么把字幕和空镜装进一对花括号里

| 场景 | 传统多轨时间轴 | LogoCut · II 块内粘附 |
| :--- | :--- | :--- |
| **口播片头裁掉 2 秒气口** | 后方未锁定的字幕、空镜、音效漂移，需要逐轨拉回对齐 | 放在镜头 `{ ... }` 内的所有附着元素随主线波纹同步前移，零偏移 |
| **大段录屏删废段** | 手动多轨切刀并清理空隙 | 落两个标记，一句 `DISCARD "M1" TO "M2"` 波纹抽除 |
| **改字幕位置与查帧** | 纯脚本要盲猜像素坐标并反复转码 | 监视器画面上直接拖字回写 `pos`；划过底部胶片条弹浮卡看帧 |

```text
MARK "开场"
CLIP "studio_reel" ALL {
  OMIT SILENCE > 0.45s pad=0.08s     // 自动挖除空白气口，下方元素紧跟磁吸
  LETTERBOX 2.35:1
  SUB "切除中间空白气口，后面字幕紧跟着走"
  SUB "鼠标划过胶片条即可预览画面并落标"
}
MARK "收尾"                           // 跨段 BGM 随起止标记自动伸缩
```

---

### 实时预览与双出口交付

- **15ms 轻编译监视器**：改完剧本直出 JSON Timeline IR 在左侧 Canvas 2D + Web Audio 监视器实时合帧；遇到高码率 4K 长素材先直接播原片，后台静默转完 720p NVENC 代理自动无缝切入。
- **双出口按需落地**：

| 交付出口 | 适用场景 | 核心能力 |
| :--- | :--- | :--- |
| **FFmpeg 9 直出成片** | 独立完片发布（`.mp4 / .mov / .wav`） | NVIDIA NVENC 硬件编码（自动回退软编）、`libass` 衬线字体内嵌、`sidechaincompress` 音频闪避、`xfade` 转场与 3D LUT |
| **Premiere Pro 交接** | 进非线性软件精剪调色（`.xml / .srt / .ass`） | 生成标准 FCP7 `xmeml v4`，完整保留多轨片段、入出点、标记与关键帧 |

| 夜制皮肤与整夹素材抽屉 | 追加式剪辑与特效模板库 |
| :---: | :---: |
| ![夜制素材抽屉](docs/screenshots/03-night-media-drawer.png) | ![剪辑模板库](docs/screenshots/04-templates-modal.png) |

---

### 下载与运行（Windows 10 / 11 x64）

前往 **[Releases v2.1.0](https://github.com/systemsssx/logocut/releases/tag/v2.1.0)** 下载绿色独立版 `LogoCut_Portable_Win64.zip`（`67.36 MB`），解压后双击 `LogoCut.exe` 启动（同目录附带 `LogoCut-CLI.exe`；需本机已将 `FFmpeg / FFprobe` 加入系统 `PATH`）。

- **SHA256**：`DF373D29F42064796CBAB7F3E007B780E8D1D34FA654A97B3EA9E329ADC83059`

#### 源码与 AI 探测剪辑闭环

```powershell
python launch_logocut.py                                    # 桌面剪辑台（127.0.0.1:8766）
python logocut_cli.py probe D:\clips --silence              # 先探测整夹时长、帧率与静音停顿
python logocut_cli.py validate presets\01_zero_media_title_reel.lcut
python logocut_cli.py render presets\01_zero_media_title_reel.lcut -o out.mp4
python logocut_cli.py export-xml presets\01_zero_media_title_reel.lcut -o out.xml
```

---

<sub>所有素材探测、代理转码、监视器合成与成片导出均在本机离线完成，不上传任何媒体文件。更新记录见 [CHANGELOG.md](CHANGELOG.md)。</sub>
