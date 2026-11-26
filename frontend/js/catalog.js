/**
 * Complete LogoCut Intuitive Editing Command Catalog
 * Grouped into 5 modules: edit, mark, audio, fx, logic
 */

export const COMMAND_CATALOG = [
  // ==================== 剪辑与切除 (edit) ====================
  { cmd: 'PROJECT', mod: 'edit', sig: 'PROJECT 1920x1080 30fps BPM=120', insert: 'PROJECT 1920x1080 30fps BPM=120', desc: '设定画幅分辨率、帧率与音乐 BPM 节拍基准' },
  { cmd: 'FOLDER', mod: 'edit', sig: 'FOLDER "素材文件夹路径"', insert: 'FOLDER ""', desc: '整夹导入视频/音频/图片/字幕/LUT，直接用短文件名调用' },
  { cmd: 'MEDIA', mod: 'edit', sig: 'MEDIA 别名 = "路径"', insert: 'MEDIA ', desc: '绑定单个素材文件或列表别名' },
  { cmd: 'CLIP', mod: 'edit', sig: 'CLIP "素材" 0:00..0:08 { ... }', insert: 'CLIP "" ALL {\n  \n}', desc: '主线剪辑：顺流拼接并自动推进时间游标；块内修改不漂移' },
  { cmd: 'OMIT', mod: 'edit', sig: 'OMIT 0:05..0:09', insert: 'OMIT ', desc: '在 CLIP 块内挖除多余口误区间，前后自动磁吸无缝连接' },
  { cmd: 'OMIT SILENCE', mod: 'edit', sig: 'OMIT SILENCE > 0.45s pad=0.08s', insert: 'OMIT SILENCE > 0.45s pad=0.08s', desc: '自动探测并切除口播长静音气口，保留自然呼吸留白' },
  { cmd: 'TRIM', mod: 'edit', sig: 'TRIM start=0.5s end=0.5s', insert: 'TRIM start=0.5s end=0.5s', desc: '对选中素材快速掐头去尾' },
  { cmd: 'CUT_RANGE', mod: 'edit', sig: 'CUT_RANGE "起标记".."止标记"', insert: 'CUT_RANGE ""..""', desc: '对已排时间线执行波纹切除（中间整段抽走、后续左移补齐）' },
  { cmd: 'DISCARD', mod: 'edit', sig: 'DISCARD "M1" TO "M2" 或 0:30..1:15', insert: 'DISCARD "M1" TO "M2"', desc: '波纹丢弃指定标记或时间区间，前后画面自动磁吸无缝拼合（同 DELETE）' },
  { cmd: 'KEEP', mod: 'edit', sig: 'KEEP "M1" TO "M2" 或 0:30..1:15', insert: 'KEEP "M1" TO "M2"', desc: '只保留指定标记或时间区间内的内容，掐头去尾自动清掉其余部分' },
  { cmd: 'HOLD', mod: 'edit', sig: 'HOLD 2s { ... }', insert: 'HOLD 2s {\n  \n}', desc: '将上一镜头末帧定格（或配合 bg= 生成纯色片头卡）' },
  { cmd: 'GAP', mod: 'edit', sig: 'GAP 1.0s', insert: 'GAP 1.0s', desc: '主线时间游标留白前进指定时长' },
  { cmd: 'FIT', mod: 'edit', sig: 'FIT 2b (或 3s)', insert: 'FIT 2b', desc: '在 CLIP 后自动变速使素材严丝合缝卡入指定拍数或秒数' },
  { cmd: 'SPEED', mod: 'edit', sig: 'SPEED 1.5x', insert: 'SPEED 1.5x', desc: '设定片段播放倍速（支持 0.25x ~ 8x）' },
  { cmd: 'REVERSE', mod: 'edit', sig: 'REVERSE', insert: 'REVERSE', desc: '画面与音频倒放' },

  // ==================== 标记、转场与轨道 (mark) ====================
  { cmd: 'MARK', mod: 'mark', sig: 'MARK "M1" AT 1:23.45', insert: 'MARK "M1" AT ', desc: '在指定时间点（或当前游标）插下命名锚点，供 DISCARD / KEEP / GOTO 直接引用' },
  { cmd: 'GOTO', mod: 'mark', sig: 'GOTO "锚点名"', insert: 'GOTO ""', desc: '时间游标瞬移至指定锚点（配合 BACK / FWD 做错位切入）' },
  { cmd: 'BACK', mod: 'mark', sig: 'BACK 0.5s', insert: 'BACK 0.5s', desc: '时间游标回退指定时长（写 J-Cut / 提前进字常用）' },
  { cmd: 'FWD', mod: 'mark', sig: 'FWD 0.5s', insert: 'FWD 0.5s', desc: '时间游标向前微移指定时长' },
  { cmd: 'SAVE', mod: 'mark', sig: 'SAVE ... END', insert: 'SAVE\n  \nEND', desc: '局部时间游标记忆块，出块后游标自动复原到进入前位置' },
  { cmd: 'BPM', mod: 'mark', sig: 'BPM 128 offset=0s', insert: 'BPM 128', desc: '设定节拍速度，后续可直接用 2b / 4b / 1bar 写时长' },
  { cmd: 'FADE', mod: 'mark', sig: 'FADE 0.5s', insert: 'FADE 0.5s', desc: '写在两段 CLIP 之间：自动重叠叠化与音画交叉淡化' },
  { cmd: 'JCUT', mod: 'mark', sig: 'JCUT 0.6s', insert: 'JCUT 0.6s', desc: '声先画后：下一段声音提前 0.6 秒铺入上一段画面尾端' },
  { cmd: 'LCUT', mod: 'mark', sig: 'LCUT 0.8s', insert: 'LCUT 0.8s', desc: '画换声留：上一段声音多延续 0.8 秒流进下一段画面' },
  { cmd: 'WIPE', mod: 'mark', sig: 'WIPE LEFT 0.5s', insert: 'WIPE LEFT 0.5s', desc: '划像转场（支持 LEFT / RIGHT / UP / DOWN）' },
  { cmd: 'SLIDE', mod: 'mark', sig: 'SLIDE LEFT 0.4s', insert: 'SLIDE LEFT 0.4s', desc: '推拉滑入转场' },
  { cmd: 'DIP_BLACK', mod: 'mark', sig: 'DIP_BLACK 0.6s', insert: 'DIP_BLACK 0.6s', desc: '浸入暗场过渡转场' },
  { cmd: 'BROLL', mod: 'mark', sig: 'BROLL "空镜" 0:00 + 4s AT +2s', insert: 'BROLL "" 0:00 + 4s AT +0s', desc: '自动静音的画面空镜覆盖（不推动主线时间）' },
  { cmd: 'VIDEO', mod: 'mark', sig: 'VIDEO "画中画" 0:00 + 5s pos=pip-br scale=0.35', insert: 'VIDEO "" 0:00 + 5s pos=pip-br scale=0.35', desc: '叠加视频或图片图层（支持九宫格与圆角）' },
  { cmd: 'TRACK', mod: 'mark', sig: 'TRACK "V2" { ... }', insert: 'TRACK "V2" {\n  \n}', desc: '独立多轨块：支持轨道统一透明度、音量、静音与混合模式' },
  { cmd: 'TRACK_SUB', mod: 'mark', sig: 'TRACK_SUB "主字幕" "ep01.srt" shift=0s', insert: 'TRACK_SUB "S1" ".srt"', desc: '一键整条导入 .srt / .ass 字幕文件' },
  { cmd: 'TRACK_AUDIO', mod: 'mark', sig: 'TRACK_AUDIO "环境音" "rain.wav" loop=true', insert: 'TRACK_AUDIO "A3" "" vol=-14dB loop=true', desc: '导入整条独立音频轨道' },
  { cmd: 'TRACK_VIDEO', mod: 'mark', sig: 'TRACK_VIDEO "台标" "logo.png" pos=top-right scale=0.18', insert: 'TRACK_VIDEO "V3" "" pos=top-right scale=0.2', desc: '导入全程持续的视频/PNG台标水印轨' },
  { cmd: 'FROM', mod: 'mark', sig: 'FROM "开场" TO "结尾" { ... }', insert: 'FROM "" TO "" {\n  \n}', desc: '按两个 MARK 锚点自动圈定跨度区间铺配乐或调色' },

  // ==================== 字幕与音频音量 (audio) ====================
  { cmd: 'SUB', mod: 'audio', sig: 'SUB "台词字幕" [AT 0s..3s]', insert: 'SUB ""', desc: '附着在镜头上的字幕（块内多句自动接龙，或用 AT 定位）' },
  { cmd: 'TEXT', mod: 'audio', sig: 'TEXT "大标题" pos=center size=52 opacity=0->1', insert: 'TEXT "" pos=center size=52 opacity=0->1->0', desc: '装饰标题花字（支持 fade_up / slide_left 等动画）' },
  { cmd: 'STYLE', mod: 'audio', sig: 'STYLE 名称 { font=... size=46 pos=bottom }', insert: 'STYLE caption {\n  font="Noto Serif SC"\n  size=46\n  color="#F4EEE1"\n  pos=bottom\n}', desc: '定义可全局复用的字幕与标题排版样式' },
  { cmd: 'BGM', mod: 'audio', sig: 'BGM "配乐" 0:00.. vol=-12dB DUCK fadeout=2s', insert: 'BGM "" 0:00.. vol=-12dB DUCK fadeout=2s', desc: '背景音乐铺底（自动循环至结束点，加 DUCK 遇人声自动压低）' },
  { cmd: 'SFX', mod: 'audio', sig: 'SFX "音效" AT +2s -0.2s vol=-4dB', insert: 'SFX "" AT +0s', desc: '在指定相对锚点触发短音效（如转场风声/提示音）' },
  { cmd: 'AUDIO', mod: 'audio', sig: 'AUDIO "音轨" 0:00..0:10 vol=-6dB', insert: 'AUDIO "" ALL vol=-6dB', desc: '放置普通音频片段或块内叠加音量包络' },
  { cmd: 'VOL', mod: 'audio', sig: 'VOL -6dB -> -18dB AT 0:04..0:05.5', insert: 'VOL -6dB -> -18dB AT 0:00..0:02', desc: '用箭头绘制平滑音量关键帧包络曲线' },
  { cmd: 'DUCK', mod: 'audio', sig: 'DUCK (或 duck_by=main)', insert: 'DUCK', desc: '开启侧链自动闪避：主轨一说话配乐自动让位' },
  { cmd: 'NORMALIZE', mod: 'audio', sig: 'NORMALIZE -14LUFS', insert: 'NORMALIZE -14', desc: 'EBU R128 响度自动标准化' },
  { cmd: 'DENOISE', mod: 'audio', sig: 'DENOISE', insert: 'DENOISE', desc: '音频降噪滤除底噪电流声' },
  { cmd: 'EQ', mod: 'audio', sig: 'EQ voice | phone | warm | muffled', insert: 'EQ voice', desc: '一键调用常用均衡器音色曲线' },
  { cmd: 'REVERB', mod: 'audio', sig: 'REVERB 0.4', insert: 'REVERB 0.4', desc: '为对白或音效添加空间混响' },
  { cmd: 'PAN', mod: 'audio', sig: 'PAN -0.6 (左声道 ~ +1 右声道)', insert: 'PAN 0.0', desc: '立体声声像左右摆位' },

  // ==================== PR 级调色与视觉特效 (fx) ====================
  { cmd: 'ADJUST', mod: 'fx', sig: 'ADJUST FROM "A" TO "B" { ... }', insert: 'ADJUST FROM "" TO "" {\n  COLOR contrast=1.08 vignette=0.2\n}', desc: 'PR 同款调整图层：跨多段镜头统一应用调色/LUT/黑边' },
  { cmd: 'COLOR', mod: 'fx', sig: 'COLOR exp=0 contrast=1.1 sat=1.05 temp=10 vignette=0.2', insert: 'COLOR contrast=1.08 sat=1.05 vignette=0.18', desc: 'Lumetri 式曝光、对比度、饱和度、色温与暗角调节' },
  { cmd: 'LUT', mod: 'fx', sig: 'LUT "胶片.cube" strength=0.7', insert: 'LUT "" strength=0.75', desc: '加载标准 3D .cube 电影调色 LUT' },
  { cmd: 'CHROMAKEY', mod: 'fx', sig: 'CHROMAKEY "#00B140" sim=0.25 blend=0.1', insert: 'CHROMAKEY "#00B140" sim=0.25 blend=0.1', desc: '绿幕/蓝幕超级抠像去除背景' },
  { cmd: 'MASK', mod: 'fx', sig: 'MASK circle | rounded radius=16 feather=12', insert: 'MASK rounded radius=16', desc: '为画面施加圆角/圆形/矩形裁切蒙版' },
  { cmd: 'EFFECT', mod: 'fx', sig: 'EFFECT blur=8 sharpen=1.2 grain=0.15 bw', insert: 'EFFECT blur=6', desc: '常用画面滤镜：高斯模糊、锐化、胶片颗粒、黑白、反相' },
  { cmd: 'LETTERBOX', mod: 'fx', sig: 'LETTERBOX 2.35:1', insert: 'LETTERBOX 2.35:1', desc: '添加电影宽银幕上下遮幅黑边' },
  { cmd: 'KENBURNS', mod: 'fx', sig: 'KENBURNS', insert: 'KENBURNS', desc: '为静态图片一键赋予纪录片缓慢推拉运镜' },
  { cmd: 'MOSAIC', mod: 'fx', sig: 'MOSAIC 16', insert: 'MOSAIC 16', desc: '像素块马赛克效果' },
  { cmd: 'FFMPEG_VF', mod: 'fx', sig: 'FFMPEG_VF "原生滤镜字符串"', insert: 'FFMPEG_VF ""', desc: '万能逃生舱：直接透传 FFmpeg 400+ 原生视频滤镜链' },
  { cmd: 'FFMPEG_AF', mod: 'fx', sig: 'FFMPEG_AF "原生音频滤镜字符串"', insert: 'FFMPEG_AF ""', desc: '直接透传 FFmpeg 原生音频滤镜链' },

  // ==================== 打包函数、嵌套与逻辑 (logic) ====================
  { cmd: 'FUNC', mod: 'logic', sig: 'FUNC 名称(参数=默认值) ... END', insert: 'FUNC title_card(title, dur=2.5s)\n  HOLD dur bg="#1D150E" {\n    TEXT title pos=center size=50 opacity=0->1->0\n  }\nEND', desc: '将高频动作打包为可带默认参数的复用函数' },
  { cmd: 'PRESET', mod: 'logic', sig: 'PRESET "名称" { ... }', insert: 'PRESET "电影质感" {\n  COLOR contrast=1.1 sat=0.92 vignette=0.22\n  LETTERBOX 2.35:1\n}', desc: '打包调色与特效组合包，后续用 USE_PRESET 一键套用' },
  { cmd: 'USE_PRESET', mod: 'logic', sig: 'USE_PRESET "预设名"', insert: 'USE_PRESET ""', desc: '在 CLIP 或 ADJUST 块内应用已打包的预设组合' },
  { cmd: 'SEQ', mod: 'logic', sig: 'SEQ "序列名" { ... }', insert: 'SEQ "片头序列" {\n  \n}', desc: 'PR 同款嵌套序列：将多段剪辑打包为一个复合体调用' },
  { cmd: 'IMPORT', mod: 'logic', sig: 'IMPORT "常用脚本.lcut"', insert: 'IMPORT ""', desc: '导入外部 .lcut 文件中的 FUNC / PRESET / STYLE 库' },
  { cmd: 'VAR', mod: 'logic', sig: 'VAR x = 表达式', insert: 'VAR ', desc: '声明可全片联动的参数变量' },
  { cmd: 'REPEAT', mod: 'logic', sig: 'REPEAT 次数/素材夹 AS item, i ... END', insert: 'REPEAT 4 AS i\n  \nEND', desc: '循环次数或直接遍历整夹素材批量出片' },
  { cmd: 'IF', mod: 'logic', sig: 'IF 条件 ... ELSE ... END', insert: 'IF \n  \nEND', desc: '条件分支判断（支持 ELIF / ELSE）' },
  { cmd: 'RETURN', mod: 'logic', sig: 'RETURN [值]', insert: 'RETURN ', desc: '从 FUNC 函数返回计算结果' },
  { cmd: 'END', mod: 'logic', sig: 'END', insert: 'END', desc: '闭合 REPEAT / IF / FUNC / SAVE 代码块' },
];
