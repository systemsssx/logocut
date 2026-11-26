# LogoCut · AI 专属程序式视频剪辑指令与直调协议

> 本文档专门面向 **AI 大模型 / Agent 智能体** 编写。只要遵循本文档的 **「主线磁吸推进 × 块内零漂移铁律」** 与语法规范，你就可以先通过 `probe` 扫描素材夹（获取每段时长、分辨率与静音气口点），再用纯文本剪辑剧本组织视频、字幕、配乐、转场与 PR 级特效，最后通过内置 HTTP 接口或 CLI 工具直接静默体检（`validate`）、实时推送到用户桌面监视器窗口（`push`），或直接用显卡硬编导出 `.mp4` / Premiere Pro `.xml` / `.srt`。

---

## 一、 核心设计哲学与四大铁律（AI 必读）

1. **「主线推进、块内粘附」绝对铁律（彻底告别 V1/V2 时间戳心算）**：
   - 主线上的 **`CLIP`**、**`HOLD`**、**`GAP`** 是推动全局时间游标往前走的动词；放完一段 6 秒的 `CLIP`，时间游标自动移到第 6 秒。
   - 写在 `CLIP ... { ... }` 花括号里的 **`SUB`、`TEXT`、`BROLL`、`SFX`、`OMIT`、`VOL`** **绝不推动主线时间**，而是自动“粘”在该镜头上一起移动。前面加减镜头时，后面所有字幕、空镜、音效自动同步跟随，永不音画错位。
2. **「加法挑选 × 减法挖洞」双轨剪辑**：
   - 加法支持直观时间写法：`0:05..0:12`（区间）、`0:05 + 6s`（起点+时长）、`ALL`、`FIRST 4s`、`LAST 3s`、`FIT 2b`（自动变速卡死拍数）。
   - 减法支持直接在 `CLIP { ... }` 内写 **`OMIT 0:08..0:12`** 挖掉口误，或 **`OMIT SILENCE > 0.45s pad=0.08s`** 一键自动切除空白气口；也支持在全局直接写 **`DISCARD "M1" TO "M2"`** / **`DISCARD 0:30..1:15`** 波纹抽掉不要的片段，或 **`KEEP "M1" TO "M2"`** 只留精华段落。
3. **「MARK ... AT / GOTO / FROM..TO」命名时间锚点**：
   - 支持直接给标记指定时间点（如 **`MARK "M1" AT 1:23.45`**，不移动主线游标），或在主线转折点插下 **`MARK "drop"`**；之后随时用 **`DISCARD "M1" TO "M2"`**、**`KEEP "M1" TO "M2"`**、**`GOTO "drop"`**（配合 **`BACK 0.5s` / `FWD 0.5s`**）或 **`FROM "intro" TO "end" { ... }`** 跨多段镜头自动铺满背景音乐（`BGM`）与全局调色调整层（`ADJUST`）。
4. **「先 `probe` 看素材、再 `validate` 体检、最后 `push` / 导出」**：
   - 严禁靠猜写素材文件名和时长！先用 `logocut_cli.py probe <文件夹> --silence` 拿到精确文件名、时长和静音区间，再用 `validate` 确保编译 0 报错后，推送到用户窗口即时预览或直出成片 / Premiere `.xml`。

---

## 二、 全量指令词典

### 1. 工程规格与文件夹直连
| 指令 | 语法与说明 |
| :--- | :--- |
| `PROJECT` | `PROJECT 1920x1080 30fps BPM=120 bg="#140E09"` |
| `BPM` | `BPM 128 offset=0.1s`（启用后全局可用 `2b`、`4b`、`1bar` 写时长） |
| `FOLDER` | `FOLDER "D:/素材夹"` 或命名绑定 `FOLDER broll = "D:/空镜"`；绑定后直接用不带后缀的短名（如 `"开场"`、`broll."夜景"` 或 `REPEAT broll AS item, i`） |
| `MEDIA` | `MEDIA bgm = "D:/music.wav"` |
| `STYLE` | `STYLE cap { font="Noto Serif SC" size=46 color="#F4EEE1" bg="rgba(20,14,9,0.55)" pos=bottom }` |

### 2. 主线剪辑、切除与标记
| 分类 | 语法 | 说明 |
| :--- | :--- | :--- |
| **主线推进** | `CLIP "素材" [区间 \| ALL \| FIRST 4s \| LAST 3s] [FIT 2b] [SPEED 1.5x] [mute] { ... }` | 顺流拼接主镜头，推动时间游标 |
| | `HOLD <时长> [bg="#1D150E"] { ... }` | 定格上一镜头末帧；若位于开头或指定 `bg=` 则生成纯色片头卡（支持零外部素材播放） |
| | `GAP <时长>` | 主线空出一段间隔 |
| **减法切除** | `OMIT <区间>` / `OMIT SILENCE > 0.45s pad=0.08s` | 放在 `CLIP { ... }` 内，挖除多余段或自动切除长静音，其余片段磁吸无缝接上 |
| | `TRIM start=0.5s end=0.5s` | 掐头去尾 |
| | `CUT_RANGE "A".."B"` / `DISCARD "M1" TO "M2"` / `DISCARD 0:30..1:15` | 对已排好的成片执行波纹切除（前后自动磁吸拼接，同 `DELETE`） |
| | `KEEP "M1" TO "M2"` / `KEEP 0:30..1:15` | 只保留指定标记或时间区间，自动掐头去尾清掉其余部分 |
| **转场错位** | `FADE 0.5s` / `WIPE LEFT 0.5s` / `SLIDE LEFT 0.4s` / `DIP_BLACK 0.5s` | 写在两段 `CLIP` 中间，自动交叉叠化 |
| | `JCUT 0.6s` / `LCUT 0.8s` | 声先画后 / 画换声留（自动错开音画切点并平滑过渡） |
| **标记跳转** | `MARK "M1" [AT 1:23.45]` / `GOTO "名称"` / `BACK <时长>` / `FWD <时长>` / `SAVE ... END` | 定点/顺流命名锚点与局部记忆回溯 |

### 3. 多轨导入、字幕花字与音频控制
- **块内附着与独立轨道**：
  - `BROLL`（自动静音上层空镜）、`VIDEO`、`PIC`、`SFX`、`AUDIO`（支持 `AT +3s -0.2s`、`AT 0s..4s`、`AT START`、`AT END -1s`）
  - `TRACK "V2" [opacity=0.9] [vol=-3dB] [blend=screen] { ... }`
  - `TRACK_SUB "S1" "ep01.srt" style=caption shift=0s`（整条导入 `.srt`/`.ass`）
  - `TRACK_AUDIO "A3" "rain.wav" vol=-16dB loop=true` / `TRACK_VIDEO "V3" "logo.png" pos=top-right scale=0.18`
  - `FROM "start" TO "end" { BGM "music" 0:00.. vol=-12dB DUCK fadeout=2s }`
- **字幕与花字**：
  - `SUB "字幕文本" [AT ...] [style=caption]`（块内连写多条 `SUB` 不写 `AT` 时自动接龙均分时长！）
  - `TEXT "标题" pos=center+12 size=52 opacity=0->1->0 anim=fade_up dur=2.5s`
- **音量与音频处理**：
  - `vol=-10dB` / `vol=80%`、`VOL -6dB -> -18dB AT 0:04..0:05.5`、`DUCK`（侧链闪避人声）、`NORMALIZE -14`、`DENOISE`、`EQ voice|phone|warm|muffled`、`REVERB 0.4`、`PAN -0.5`、`MUTE`、`SOLO`

### 4. PR 级调色特效、打包函数与复用
- **调色特效**：
  - `ADJUST FROM "A" TO "B" { ... }`（调整图层）
  - `COLOR exp=0 contrast=1.1 sat=1.05 temp=10 vignette=0.22`
  - `LUT "film.cube" strength=0.75`
  - `CHROMAKEY "#00B140" sim=0.25 blend=0.1`、`LUMAKEY`、`MASK circle|rounded radius=16`
  - `EFFECT blur=8 sharpen=1.2 grain=0.15 bw invert`、`MOSAIC 16`、`LETTERBOX 2.35:1`、`KENBURNS`
  - `FFMPEG_VF "..."` / `FFMPEG_AF "..."`（直通 FFmpeg 400+ 原生滤镜）
- **打包复用**：
  - `FUNC name(arg1, arg2=2.5s) ... END`
  - `PRESET "电影暗调" { ... }` + `USE_PRESET "电影暗调"`
  - `SEQ "片头" { ... }` + `CLIP "片头" ALL`
  - `IMPORT "常用函数库.lcut"`
  - `VAR x = 10`、`REPEAT 4 AS i ... END` / `REPEAT broll AS item, i ... END`、`IF ... ELSE ... END`

---

## 三、 AI 直接调用接口（HTTP 实时桥接 + CLI 命令行）

### 方式 1：HTTP 接口（LogoCut 服务默认端口 `http://127.0.0.1:8766`）
- `GET /api/ai/spec` → 获取本规范
- `POST /api/ai/probe` → `{"path": "D:/clips", "detect_silence": true}` 返回全部素材时长、分辨率、静音段
- `POST /api/ai/compile` → `{"source": "..."}` 静默校验语法并返回精确总时长与轨道统计
- `POST /api/ai/push` → `{"source": "...", "mode": "replace" | "append"}` 实时推送至桌面窗口刷新监视器与波形条
- `POST /api/ai/render` → 同步渲染导出成片 `.mp4`/`.mov`/`.wav`
- `POST /api/ai/export-xml` → 直接导出 Premiere Pro `.xml` / `.srt` / `.ass`

### 方式 2：CLI 命令行直调
```powershell
python C:\work\logocut\logocut_cli.py spec
python C:\work\logocut\logocut_cli.py probe D:\clips --silence
python C:\work\logocut\logocut_cli.py validate C:\work\demo.lcut
python C:\work\logocut\logocut_cli.py push C:\work\demo.lcut
python C:\work\logocut\logocut_cli.py render C:\work\demo.lcut -o C:\work\out.mp4
python C:\work\logocut\logocut_cli.py export-xml C:\work\demo.lcut -o C:\work\out.xml
```
