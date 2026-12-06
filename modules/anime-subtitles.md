# 番剧/影视字幕下载、匹配与整理

本模块提供从「目录体检 → 开源搜索下载 → 编码清洗与时间轴对齐 → 外挂同名关联 → MKV 无损内封（含手机兼容 SRT） → 观看顺序编号」的一站式番剧/影视字幕处理能力。

## 依赖工具

- Python 3（仅用标准库，无需额外 pip 包）
- `ffmpeg` 与 `ffprobe`（需在 `PATH` 中，macOS 也自动兼容 `/opt/homebrew/bin` 与 `/usr/local/bin`）
- 配套脚本（`<skill_dir>` 为本 skill 所在目录）：
  - 开源字幕检索与下载：[../scripts/sub_share_search.py](../scripts/sub_share_search.py)
  - 本地体检、调轴、清洗、匹配、内封、排序工具：[../scripts/subtitle_kit.py](../scripts/subtitle_kit.py)

> **权限与网络提示**：脚本仅在需要联网检索 GitHub 或读写工作区外的媒体目录（如外置硬盘、NAS/共享目录）时需要对应网络或磁盘访问权限；本地清洗与测试可在临时目录内完成。

---

## 常见场景快速入口

根据用户的具体需求，可直接跳到对应步骤，不必每次从头走全流程：

| 用户想做的事 | 直接执行的步骤 |
| :--- | :--- |
| “看看这个番剧目录缺不缺字幕 / 有没有没关联上的字幕” | **步骤 1（体检诊断）** |
| “VLC / 手机播放器加载出来字幕对不上、串集、不同步或乱码” | **先看「VLC 字幕对不上排查与根治指南」→ 按根因执行对应步骤** |
| “帮我下载/补齐缺失的字幕并匹配上” | **步骤 1 → 2 → 3 → 4 → 5** |
| “我已经有下载好的字幕文件夹，帮我批量改名关联到视频” | **步骤 1 → 5A（外挂匹配）** |
| “手机播放器不认外挂字幕，帮我无损内封进 MKV” | **步骤 4（生成纯净 SRT）→ 5B（MKV 无损内封 + 字体附件）** |
| “OAD/番外编号很乱，按正确观看顺序在文件名前加 `[01]`” | **步骤 6（观看顺序前缀整理）** |

---

## 标准执行流程

### 步骤 1：扫描体检（外挂 + 内封 + 章节信息）

先对目标目录做只读扫描，查清：哪些集完整、哪些仅有外挂未内封、哪些彻底缺字幕、哪些外挂字幕文件名未与视频关联。

```bash
python3 <skill_dir>/scripts/subtitle_kit.py audit "<目标目录>"
```

若需要核对 BD/DVD 时间轴（如 OP/ED 起点），加上 `--chapters` 查看视频时长与章节时间点：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py audit "<目标目录>" --chapters --pattern "OAD0[123]"
```

---

### 步骤 2：搜索并下载开源字幕（主源：`foxofice/sub_share`）

优先从开源动漫字幕共享仓库 [`foxofice/sub_share`](https://github.com/foxofice/sub_share) 检索。脚本通过 GitHub 网页 JSON 路由（`codeViewTreeRoute`）抓取目录树并用 `raw.githubusercontent.com` 下载，可避开未登录 GitHub REST API 的 403 限流。

1. **按关键词和年份搜索目录**（可同时传中/日/罗马音/英文关键词，年份可填范围如 `2013-2019` 或 `all`）：

```bash
python3 <skill_dir>/scripts/sub_share_search.py search \
  --query "进击的巨人,Shingeki,Kyojin" \
  --years "2013,2014,2017,2018" \
  --category animation
```

> 剧场版/电影可设 `--category movie`（该目录直接按作品存放，不需要年份）。

2. **展开某个命中目录，查看所有字幕文件与直链**：

```bash
python3 <skill_dir>/scripts/sub_share_search.py tree \
  "subs_list/animation/2014/(2014.9.28)进击的巨人 OAD"
```

3. **下载候选字幕到临时暂存目录**（可传多个仓库内相对路径或 `--url`）：

```bash
python3 <skill_dir>/scripts/sub_share_search.py download \
  --out "/tmp/sub_staging" \
  --paths "subs_list/animation/2014/(2014.9.28)进击的巨人 OAD/info.txt" \
          "subs_list/animation/2014/(2014.9.28)进击的巨人 OAD/BD/..."
```

> **备用公开字幕源**（若 `sub_share` 未收录）：用 `search_web` 检索 `assrt.net`（伪射手）、`subhd.tv`（SubHD）、`zimuku.org`（字幕库）、`kitsunekko.net` 或 `nyaa.si` / `acg.rip` 对应发布页说明（注意 VCB-Studio 等压制组常在发布页注明某几集缺失或推荐的替代字幕组）。

---

### 步骤 3：内容核对与时间轴校验（切勿盲信文件名！）

下载完候选字幕后，**务必先核对内容与时间轴**，避免 TV/DVDRip 与 BDRip 轴差、集数错位（如 OAD 顺序混乱）或编码乱码：

1. **检查编码、分辨率、样式与首尾对白**：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py inspect /tmp/sub_staging/*.ass
```

2. **对比两个版本的时间轴差异**（例如已有 BD 同步的简体版 vs 另一组的繁体版，或参考已知正确同步的同系列集数）：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py compare \
  "/tmp/sub_staging/bd_chs.ass" \
  "/tmp/sub_staging/dvd_cht.ass"
```

输出会统计最频繁的起始时间差（例如 `[(0.56, 904)]` 表示整体恒定偏移 `+0.56s`）。
同时将字幕中 OP/ED 起点与步骤 1 `--chapters` 查到的 MKV 章节起点比对，确认误差在 `±0.2s` 以内。

---

### 步骤 4：清洗、调轴与生成纯净手机兼容 SRT

对选定并确认偏移量的字幕，执行统一标准化处理：
- 自动识别 GB18030 / UTF-16 / Big5 / UTF-8 并统一输出 UTF-8 BOM（`utf-8-sig`）
- 应用恒定时间轴偏移（`--offset`，正数延后、负数提前）
- 将零时长 / 分节装饰线（如 `==== OP ====`）自动转为 `Comment:`，防止部分播放器误显示
- 生成纯净简体 `.srt`（自动剥离 ASS 特效代码 `{...}`、矢量绘图 `\p1..9`、特效粒子、日文/英文歌词轨，只保留干净中文对话与中文歌词）

```bash
python3 <skill_dir>/scripts/subtitle_kit.py prep \
  "/tmp/sub_staging/src_chs.ass" \
  "/tmp/sub_ready/video_stem.chs.ass" \
  --offset 0.0 \
  --srt "/tmp/sub_ready/video_stem.chs.srt"
```

---

### 步骤 5：匹配关联到番剧目录 & MKV 无损内封

#### 5A. 外挂字幕批量匹配与关联（Infuse / VidHub / nPlayer / VLC / Emby / Jellyfin 通用）

先用 `--dry-run` 预览匹配表，确认无误后再去掉 `--dry-run` 执行复制/重命名：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py match \
  "<视频目录>" "<字幕目录>" --dry-run
```

命名规范：
- 简体：`<视频主文件名>.chs.ass`（或 `.chs.srt`）
- 繁体：`<视频主文件名>.cht.ass`
- 若用户播放器只认完全同名字幕，可用 `--no-lang-tag` 生成 `<视频主文件名>.ass`

#### 5B. MKV 无损内封（推荐用于手机端直连/离线播放）

使用 `ffmpeg` 无损拷贝原视频、音频、字体附件与章节（绝不重编码），按标准三轨规格内封：
- Track 0（默认开启）：`简体中文 (CHS ASS)`
- Track 1：`繁體中文 (CHT ASS)`
- Track 2：`简体中文 (SRT 通用兼容)`

```bash
python3 <skill_dir>/scripts/subtitle_kit.py mux \
  "<视频.mkv>" \
  --chs "<对应.chs.ass>" \
  --cht "<对应.cht.ass>" \
  --srt "<对应.chs.srt>" \
  --fonts-dir "<可选：解压后的字体目录>"
```

> 若目录附带 `[Fonts].7z` / `.zip`，可先解压到临时目录（macOS/Linux 可用 `tar -xf "<Fonts.7z>" -C /tmp/fonts`、`7z x` 或 `unzip`；Windows 可用 7-Zip 解压），再传 `--fonts-dir <字体目录>`，即可把 `.ttf/.otf/.ttc` 字体一并作为 MKV 附件无损封入，彻底解决 VLC 缺字体排版错乱问题。

**内置安全机制**：脚本会先输出到同目录 `.muxtmp.mkv`，用 `ffprobe` 校验：
1. 视频轨、音频轨、章节数量与原文件完全一致；
2. 字幕轨与字体附件轨数量精确增加；
3. 输出体积 `>= 原体积 × 99%`；
全部通过后才原子替换（`os.replace`）原 `.mkv`，否则中止并保留原文件。

---

## VLC / 手机播放器字幕对不上排查与根治指南

当用户反馈“VLC 加载出来字幕对不上 / 串集 / 延迟 / 乱码 / 手机端不显示”时，**不要盲目重新下载**，先按下方 5 种常见根因快速定位并对症根治：

| 现象 | 常见根因 | 快速诊断方法 | 根治方案 |
| :--- | :--- | :--- | :--- |
| **台词完全牛头不对马嘴（串集）** 或 **SMB/手机 VLC 根本没加载字幕** | VLC 默认「模糊匹配」遇到同目录大量相似长文件名（如 `[VCB-Studio] ... [01]`/`[02]`）时容易挂错别集的外挂 `.ass`；或手机端/SMB 不自动加载 `.chs.ass` 双后缀外挂 | 运行 `audit` 检查外挂与内封状态；核对 VLC 当前选中的字幕轨文件名 | **最彻底根治**：用 **步骤 5B `mux`** 把对应集的简繁 ASS + 纯净 SRT **无损内封进 `.mkv`**（并将简体设为 `default`）。内封后 VLC 优先读容器内嵌轨，永远不会串集或丢外挂；若保留外挂，确认严格同名或移走冗余外挂 |
| **整集字幕统一快/慢固定秒数**（如全程提前 0.5s 或慢 2s） | 片源版本差异（如 DVDRip / WebRip 字幕配到 BDRip 视频，片头黑屏或 Logo 时长不同） | 运行 `audit --chapters` 查 MKV 的 OP/ED 章节起点，与 `inspect` 查到的字幕 OP/ED 起点相减得出精确偏移 | 用 `prep --offset <秒数>`（正数延后、负数提前）永久修正轴差，再外挂/内封（若已内封旧错轴轨需先提取替换或重封） |
| **前半段能对上，OP 后或下半场突然整体快/慢几秒** | **TVRip 字幕配到 BDRip**（TV 版 OP 后有 5–10 秒赞助商“提供”画面或中插 CM，BD 版删掉了） | 对比前半段与 OP 后/中插后的台词时间差，定位跳变时间点 `T` | 优先从 `sub_share` 换用真正的 **BD 轴字幕**；若没有 BD 轴，用 `prep --offset <差值> --after <跳变秒数>` 对跳变点之后的字幕做分段平移 |
| **开头能对上，越往后越不同步（线性漂移）** | 帧率不匹配（如 25fps PAL 字幕配 23.976fps 视频，每分钟差 ~2.5 秒） | 对比片头和片尾的时间差是否随播放时长线性增大 | 用 `prep --scale <视频时长/字幕时长>` 线性校正，或直接更换 23.976fps BD 版字幕 |
| **字幕乱码 / 方框 / 特效叠字 / 手机 VLC 卡顿闪退** | 编码为 GB18030/UTF-16；或缺少 `[Fonts].7z` 字体包；或移动版 VLC 的 libass 渲染复杂 ASS 矢量特效吃力 | 运行 `inspect` 查看编码、样式和是否有 `\p1..9` 矢量特效；检查目录有无 `[Fonts].7z` | 1. 用 `prep` 统一转 **UTF-8 BOM**、清理零时长分隔行，并导出 **纯净中文 SRT**；<br>2. 用 `mux --fonts-dir` 把字体附件和 **ASS + 纯净 SRT 三轨**一起无损内封进 MKV——电脑端看 ASS 原生特效，手机/VLC 卡顿时一键切 `简体中文 (SRT 通用兼容)` 轨即刻丝滑 |

> **关键经验**：针对手机端 VLC / Infuse / VidHub 看 VCB-Studio 等 BD 合集，**「对齐 BD 时间轴 + 无损内封简繁 ASS 与纯净 SRT 三轨 + 封入字体附件」**是一劳永逸解决串集、漏载、缺字体和特效卡顿的黄金方案。

---

### 步骤 6：按观看顺序添加编号前缀（可选）

对于 OAD / OVA / 含小数话数（如 `3.25`、`3.75`、`0.5A`）或文件名过长导致手机端看不到集数的目录，可统一在最前面加上 `[01] `、`[02] ` 等前缀，**自动同步重命名视频及其所有同名外挂字幕**。

1. 若原文件名内含可提取的顺序号（如 `[OAD01(...)]`、`EP01`、`[01]`），先 `--dry-run` 预览：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py prefix-order \
  "<目标目录>" --regex "\[OAD(\d{2})\(" --dry-run
```

2. 若需要自定义观看顺序（如按官方剧情时间线重排），传入 JSON 映射表（`{"子串或原文件名": 1, ...}`）：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py prefix-order \
  "<目标目录>" --map-json "/tmp/order_map.json" --dry-run
```

确认预览无误后去掉 `--dry-run` 执行，脚本会自动校验重命名后视频与外挂字幕 100% 保持配对。

---

## 完成前必做校验

每次修改完媒体目录后，重新运行一次体检确认零失误：

```bash
python3 <skill_dir>/scripts/subtitle_kit.py audit "<目标目录>"
```

向用户汇报时，给出简洁清晰的结果摘要：
- 字幕来源与字幕组（以及时间轴偏移校正依据）
- 已关联/新增的外挂字幕文件
- 已内封的字幕轨明细（如有）

---

## 主动提醒清单（“这里也许可以这么做”）

在完成当前字幕任务后，结合本次体检发现的真实情况，主动挑选 **1～3 条最实用的顺手建议** 提醒用户（仅提醒，不未经确认改动文件）：

1. **仅有外挂字幕、尚未内封进 MKV（`EXT_ONLY`）** → “目前这几季只有外挂 `.chs.ass`，部分手机/电视播放器可能不自动识别带语言后缀的外挂或渲染复杂特效卡顿；我可以帮你按统一规格无损内封进 MKV，并额外生成一条纯净中文 SRT 兼容轨。”
2. **目录包含多季 / OAD / OVA / 剧场版 / 小数话数（如 `3.25`、`0.5A`、`13.5`）** → 联动 [anime-watch-order.md](./anime-watch-order.md)：“发现目录里有 OAD/外传或特殊编号，如果你不确定先后顺序，我可以帮你出一份防剧透的规范观看顺序对照表，也可以给文件或分季目录统一加上 `[01]`、`[02]` 顺序前缀。”
3. **长文件名压制包（如 `[DMG&EMD&BeanSub&VCB-Studio] ... [Ma10p_1080p][x265_flac]`）** → 联动 [media-clean-rename.md](./media-clean-rename.md)：“这批文件夹和视频文件名偏长且带了很多无用的压制/编码信息，手机端选集经常被截断；需要我顺手帮你把文件夹和里面的视频（连同外挂字幕）重命名为简短的指定语言名称（如中文/英文/日文）吗？或者仅在原文件名前加 `[01]` 顺序前缀（均支持预览和撤销，不影响字幕挂载）。”
4. **同级目录还有其他季/集缺字幕** → “刚才顺带扫到同目录下还有 XX 季（第 X–Y 集）也缺字幕，开源仓库里有现成资源，需要我一并帮你补齐吗？”
5. **存在 `[Fonts].7z` 字体包或复杂 ASS 特效** → “这套字幕依赖外挂字体包，电脑端安装字体或用支持字体附件的播放器效果最佳；手机端如果出现字体缺失或特效叠字，切到内封的 `简体中文 (SRT 通用兼容)` 轨就能清爽观看。”
