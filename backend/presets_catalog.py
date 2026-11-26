"""Library of 16 categorized, richly commented, append-safe video editing templates & PR-grade effect recipes."""

from __future__ import annotations

from typing import Dict, List


EDITING_TEMPLATES: List[Dict[str, str]] = [
    # ==================== 1. 剪辑结构 (4款) ====================
    {
        "id": "tpl_talk_silence_cut",
        "category": "剪辑结构",
        "name": "口播一键去气口",
        "summary": "整段读入原片，自动识别并切除静音停顿，保留自然呼吸与接龙字幕",
        "params": "OMIT SILENCE > 0.45s · pad=0.08s · 自动接龙字幕",
        "source": """// 【剪辑模板】口播一键去气口 + 接龙字幕（请替换为你的素材名）
CLIP "口播原片" ALL {
  OMIT SILENCE > 0.45s pad=0.08s
  EQ voice
  NORMALIZE -14LUFS
  SUB "第一句核心结论"
  SUB "第二句顺流接龙，不用算总秒数"
}""",
    },
    {
        "id": "tpl_jcut_lcut_dialogue",
        "category": "剪辑结构",
        "name": "电影感 J-Cut + L-Cut",
        "summary": "声先画后与画换声留，消除生硬转折，还原纪录片叙事呼吸感",
        "params": "JCUT 0.6s · LCUT 0.8s · 零时间戳手算",
        "source": """// 【剪辑模板】电影感声画错位衔接 (J-Cut & L-Cut)
MARK "dialogue_start"
CLIP "镜头A" 0:00 + 5s
JCUT 0.6s           // 下一段声音提前 0.6 秒铺入镜头A尾端
CLIP "镜头B" 0:02 + 6s
LCUT 0.8s           // 镜头B尾音多延续 0.8 秒流进下一段画面
CLIP "镜头C" 0:00 + 4s""",
    },
    {
        "id": "tpl_beat_sync_montage",
        "category": "剪辑结构",
        "name": "BPM 节拍卡点混剪循环",
        "summary": "设定音乐 BPM 后用 REPEAT 遍历多段素材，每段自动 FIT 刚好卡死 2 拍",
        "params": "BPM 128 · FIT 2b · 缓推运镜",
        "source": """// 【剪辑模板】音乐 BPM 节拍自动卡点混剪
BPM 128
MARK "drop_start"
// 将 FOLDER broll = "D:/你的空镜文件夹" 绑定后即可直接循环遍历
// REPEAT broll AS shot, i
//   CLIP shot 0:01..0:04 FIT 2b scale=1.0->1.08 mute
// END
REPEAT 4 AS i
  HOLD 2b bg="#1D150E" {
    TEXT ("SHOT 0" + (i + 1)) pos=center size=54 opacity=0->1->0
  }
END""",
    },
    {
        "id": "tpl_split_screen_compare",
        "category": "剪辑结构",
        "name": "左右双画面对比分屏",
        "summary": "同一时间点并排展示对比画面，配各自小标题与中间分割呼吸感",
        "params": "pos=left-half / right-half · scale=0.48 · 零坐标计算",
        "source": """// 【剪辑模板】左右对比双屏展示（基于当前时间点叠加）
SAVE
  VIDEO "改造前" 0:00 + 5s pos=left-half  scale=0.46 radius=8 mute
  VIDEO "改造后" 0:00 + 5s pos=right-half scale=0.46 radius=8 mute
  TEXT "BEFORE · 改造前" pos=bottom-left size=28 dur=5s
  TEXT "AFTER · 改造后"  pos=bottom-right size=28 dur=5s
END
GAP 5s""",
    },

    # ==================== 2. 字幕花字 (3款) ====================
    {
        "id": "tpl_serif_title_func",
        "category": "字幕花字",
        "name": "古籍章节片头打包函数",
        "summary": "用 FUNC 封装罗马数字眉批 + 主标题淡入淡出，全片一行复用",
        "params": "FUNC chapter_card(roman, title, dur=2.6s)",
        "source": """// 【字幕函数】章节片头打包函数（定义一次，全片一行复用）
FUNC chapter_card(roman, title, dur=2.6s)
  HOLD dur bg="#140E09" {
    EFFECT vignette=0.25
    TEXT roman pos=center-38 size=24 font="Cinzel" color="#C5A267" opacity=0->1->0
    TEXT title pos=center+14 size=52 font="Noto Serif SC" color="#EFE3CE" opacity=0->1->0 anim=fade_up
  }
END

// 调用示例：
chapter_card("ACT I", "器物工坊 · 序曲")""",
    },
    {
        "id": "tpl_caption_style_pack",
        "category": "字幕花字",
        "name": "雅致衬线底框字幕样式",
        "summary": "全局统一字幕字体、铁胆暗底半透明护眼底框与安全区位置",
        "params": "Noto Serif SC 44px · 暗胡桃半透底框",
        "source": """// 【样式定义】家族统一衬线字幕样式（一次定义，全局调用 style=vellum_cap）
STYLE vellum_cap {
  font="Noto Serif SC"
  size=44
  color="#F4EEE1"
  stroke=0
  bg="rgba(20,14,9,0.68)"
  pos=bottom
  anim=fade
}""",
    },
    {
        "id": "tpl_import_srt_track",
        "category": "字幕花字",
        "name": "整条 SRT/ASS 字幕导入",
        "summary": "一键把 Whisper/PR 导出的整份 .srt 文件导入时间轴并整体调偏移",
        "params": "TRACK_SUB · 支持 shift 微调时间轴",
        "source": """// 【轨道导入】整条外部 .srt / .ass 字幕轨导入
TRACK_SUB "主字幕轨" "ep01.srt" style=caption shift=0s""",
    },

    # ==================== 3. 音频混音 (3款) ====================
    {
        "id": "tpl_bgm_auto_duck",
        "category": "音频混音",
        "name": "BGM 全程铺底与人声自动闪避",
        "summary": "用 FROM..TO 圈出段落，BGM 遇到主轨人声自动压低 12dB 并在尾声平滑淡出",
        "params": "FROM..TO · sidechaincompress 自动闪避 · fadeout=2s",
        "source": """// 【音频混音】BGM 跨段落铺底 + 遇人声自动闪避 (Ducking)
FROM "start" TO "end" {
  BGM "主旋律" 0:00.. vol=-10dB DUCK fadein=1.0s fadeout=2.0s
}""",
    },
    {
        "id": "tpl_vol_keyframe_ramp",
        "category": "音频混音",
        "name": "音量关键帧包络曲线",
        "summary": "用箭头 -> 在指定片段时间点平滑拉低或推高背景音乐音量",
        "params": "VOL -6dB -> -20dB -> -6dB",
        "source": """// 【音频混音】音频音量关键帧包络（替代鼠标点菱形）
AUDIO "bgm" 0:00..0:20 vol=-6dB {
  VOL -6dB -> -20dB AT 0:04..0:05.5
  VOL -20dB -> -6dB AT 0:15..0:16.5
}""",
    },
    {
        "id": "tpl_voice_master_chain",
        "category": "音频混音",
        "name": "人声广播级清亮修音包",
        "summary": "一键降噪、切除低频轰鸣、提亮人声齿音清晰度并标准化到 -14 LUFS",
        "params": "DENOISE · EQ voice · NORMALIZE",
        "source": """// 【特效预设】人声清亮广播级处理包
PRESET "人声清亮" {
  DENOISE
  EQ voice
  NORMALIZE -14
}""",
    },

    # ==================== 4. 调色与 PR 特效 (4款) ====================
    {
        "id": "tpl_cinema_grade_preset",
        "category": "调色特效",
        "name": "电影感宽银幕调色调整层",
        "summary": "类似 PR 调整图层，用 ADJUST 跨多个镜头统一套用暖调对比、暗角与 2.35:1 黑边",
        "params": "ADJUST · contrast=1.1 · vignette=0.22 · 2.35:1",
        "source": """// 【调整图层】跨段落电影感调色与 2.35:1 宽银幕黑边
ADJUST FROM "start" TO "end" {
  COLOR contrast=1.10 sat=0.92 temp=12 vignette=0.22
  LETTERBOX 2.35:1
}""",
    },
    {
        "id": "tpl_pip_narrator",
        "category": "调色特效",
        "name": "右下角圆角画中画解说",
        "summary": "主画面铺底演示录屏，右下角自动缩进 34% 并裁切圆角边框",
        "params": "pos=pip-br · scale=0.34 · radius=18",
        "source": """// 【叠层模板】右下角圆角画中画讲解（附着于当前镜头）
BROLL "解说口播" 0:00 + 8s pos=pip-br scale=0.34 radius=18 AT +0s""",
    },
    {
        "id": "tpl_chromakey_overlay",
        "category": "调色特效",
        "name": "绿幕抠像与 Spine 动效合成",
        "summary": "实时去除绿幕背景并把角色动画或特效层叠在主镜头之上",
        "params": "CHROMAKEY #00B140 · sim=0.25 · blend=0.10",
        "source": """// 【抠像合成】绿幕人像 / 角色动效叠层
VIDEO "绿幕角色" 0:00 + 5s pos=bottom-right scale=0.65 AT +0s {
  CHROMAKEY "#00B140" sim=0.25 blend=0.10
}""",
    },
    {
        "id": "tpl_portrait_bg_blur",
        "category": "调色特效",
        "name": "竖屏素材转横屏模糊垫底",
        "summary": "在 16:9 横屏工程里优雅放置 9:16 竖屏素材，底层自动放大模糊铺满",
        "params": "底层 scale=1.8 blur=22 · 顶层居中清晰",
        "source": """// 【双层构图】竖屏转横屏高级模糊垫底
SAVE
  VIDEO "竖屏视频" 0:00 + 6s scale=1.9 mute {
    EFFECT blur=22 brightness=-0.12
  }
  VIDEO "竖屏视频" 0:00 + 6s pos=center scale=1.0
END
GAP 6s""",
    },

    # ==================== 5. 文件夹与嵌套复用 (2款) ====================
    {
        "id": "tpl_folder_batch_setup",
        "category": "素材与复用",
        "name": "整夹导入与变量化工程头",
        "summary": "一键绑定拍摄素材夹与空镜夹，后续全部用不带后缀的短文件名调用",
        "params": "FOLDER 整夹绑定 · 短名直调",
        "source": """// 【工程头部】1920x1080 标准横屏 + 整夹直连
PROJECT 1920x1080 30fps BPM=120
FOLDER "D:/拍摄素材"
FOLDER broll = "D:/空镜素材"
""",
    },
    {
        "id": "tpl_nested_sequence",
        "category": "素材与复用",
        "name": "嵌套序列包装 (SEQ)",
        "summary": "对标 PR 嵌套序列：把片头多轨组合打包为 SEQ，像单个片段一样重复调用",
        "params": "SEQ 嵌套复用 · 统一缩放/转场",
        "source": """// 【嵌套序列】打包多段镜头与字效为可复用复合片段
SEQ "通用片头" {
  HOLD 1.2s bg="#1D150E" {
    TEXT "LOGO STUDIO" pos=center size=48 font="Cinzel" opacity=0->1
  }
  HOLD 1.2s bg="#241911" {
    TEXT "PRESENTATION" pos=center size=32 font="Cinzel" opacity=1->0
  }
}

// 像普通素材一样直接调用并整体微推：
CLIP "通用片头" ALL scale=1.0->1.04""",
    },
]
