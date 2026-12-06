# `life-skill` — 可自匹配、可自动更新的个人日常生活 Agent Skill

<p align="center">
  <img src="./assets/banner.png" alt="life-skill banner" width="100%" />
</p>

> 把日常生活里那些“每次都要折腾半天”的小痛点，沉淀成一个**会自己找工具、会主动提醒、还能一键更新**的开放式生活技能库。

遵循通用 **Agent Skills** 规范，开箱即用，兼容 **Antigravity / Claude Code / Cursor / Codex** 等主流支持 `SKILL.md` 的 AI Agent。

---

## 先试一个场景：把脑海里的游戏画面说清楚

有个画面但不知道怎么描述？[安装后](#快速安装)把这句话发给你的 Agent：

> 我想做一张复古像素游戏画面：主角夜里走上最后一班渡船。先别生成图片，用 `life` 给我一张能填空的画面需求卡。

先填构图、光线、角色和 UI，拿不准的先留空。再试着说「只把光线改暗一点，其他不动」。这个例子不需要 FFmpeg，也不用生成图片。

如果它帮你省了时间，欢迎点个 Star。遇到没触发或卡片不好填，欢迎在 [Issues](https://github.com/bugeng777/life-skill/issues) 告诉我你用的 Agent 和试过的输入。

---

## 为什么做这个 Skill？

大多数人的 AI 技能是散落的：今天写了个脚本整理番剧字幕，明天摸索出一套向 AI 描述陌生领域画面的提问格式，过两周全忘了。

**`life` 采用「总入口路由 + 模块按需加载 + 私有目录隔离」架构**：
1. **自动匹配 & 随时唤出**：直接输入 `/life` 或自然说出需求，Agent 自动查路由表命中对应模块；没有现成模块时明确告知，并支持一键沉淀成新模块。
2. **主动提醒（“这里也许可以这么做”）**：不只被动执行指令，还会根据现场情况给出 1～3 条克制、具体、不越权的顺手建议（例如：发现番剧缺第 1 季、VLC 可能串集、长文件名在手机端看不清集数）。
3. **支持自动升级，且永不覆盖私有技能**：内置 `update_skill.py`，支持 **Git 安装**与 **ZIP/复制安装** 双模式更新与一键回滚；你自己的私人技能放在 `custom/`，上游怎么升级都零冲突。
4. **按需启用工具**：图片无损压缩使用 Python 3 标准库；文档转换和媒体处理各自有本地可选工具，详见相应模块。

---

## 当前内置能力

| 能力 ID | 解决什么日常痛点 | 核心亮点 |
| :--- | :--- | :--- |
| **`domain-brief-builder`** | 进入陌生领域（如想做游戏先生成画面、做设计、选购器材），心里有感觉却**不知道怎么描述** | 先拆白话维度+选项填空表（含游戏画面 8 槽位预设 & 通用元模板），填入后再升维成专业 Prompt，支持按槽位定点微调 |
| **`anime-watch-order`** | 下载了一整套多季 / OAD / OVA / 剧场版番剧，面对 `3.25`、`0.5A`、`13.5` **不知道正确观看顺序** | 盘点本地目录（标出缺季/纯特典）→ 出规范防剧透顺序表 → 支持一键给单集或分季目录加 `[01]` 前缀 |
| **`anime-subtitles`** | 番剧**缺字幕、外挂对不上、VLC 串集/乱码/缺字体、TV 与 BD 时间轴偏移、手机不好看** | 开源仓库 `foxofice/sub_share` 免限流检索下载、恒定/分段/帧率调轴、ASS 转纯净手机 SRT、MKV 无损内封（字幕 + 字体附件） |
| [`document-conversion`](modules/document-conversion.md) | PDF 转可编辑 Word、Word 导出 PDF | 本地转换，扫描件单独做 OCR；转换结果需要检查排版 |
| [`image-compression`](modules/image-compression.md) | 图片占空间，想压缩又不想降画质 | PNG 优先无损，不缩尺寸、不删除元数据，不变小就保留原图；其他格式不做静默降质 |
| **`skill-update`** | 技能库持续更新后，想轻松同步新模块与修复，又怕冲掉自己加的私有技能 | `status / check / upgrade / rollback` 全流程，Git & 压缩包双模式，自动快照备份，严守 `custom/` 边界 |

---

## 快速安装

### 方式一：Git 安装（推荐，更新最丝滑）

```bash
# Antigravity / 通用 .agents 全局目录
git clone https://github.com/bugeng777/life-skill.git ~/.agents/skills/life

# 如果你使用 Claude Code，也可装到 ~/.claude/skills/life（或建软链接）
ln -s ~/.agents/skills/life ~/.claude/skills/life
```

### 方式二：下载压缩包安装

下载仓库 ZIP/tar.gz 解压到 `~/.agents/skills/life`（或你的 Agent 技能目录）即可。后续同样可以用内置更新脚本一键升级。

### 可选依赖

文档转换的依赖和安装方法见 [PDF 与 Word 互转](modules/document-conversion.md)。图片无损压缩不需要额外的 Python 包。

`anime-subtitles` 的 MKV 探测与内封使用 FFmpeg：

```bash
# macOS
brew install ffmpeg

# Ubuntu / Debian
sudo apt install ffmpeg
```

---

## 怎么用？

直接对你的 AI Agent 说话（也可以显式加 `/life`）：

- **拆解陌生领域**：
  > `/life 我想做一个复古像素独立游戏，想先生成一张游戏画面，但不知道怎么描述，给我个填空格式`
- **番剧观看顺序**：
  > `/life 帮我看看 @这个番剧目录 的正确观看顺序，有没有缺季？`
- **补字幕 & 解决 VLC 对不上**：
  > `/life 这个目录用 VLC 看字幕老是串集/缺了两集，帮我检查并补齐，无损内封好方便手机看`
- **PDF / Word 互转**：
  > `/life 把这份 PDF 转成可编辑 Word，发现扫描页就先说明 OCR 的影响。`
- **无损压图**：
  > `/life 把这些图片无损压一下，尺寸和透明度别变，压不小就留原图。`
- **检查或更新技能本身**：
  > `/life 检查一下有没有新版本，有的话帮我更新`

---

## 更新与回滚

除了直接让 Agent 帮你更新，也可以手动运行零依赖 CLI：

```bash
# 查看当前版本、安装方式与本地模块
python3 ~/.agents/skills/life/scripts/update_skill.py status

# 检查上游是否有新版本与更新日志
python3 ~/.agents/skills/life/scripts/update_skill.py check

# 预览并执行更新（自动保护 custom/ 不被覆盖）
python3 ~/.agents/skills/life/scripts/update_skill.py upgrade --dry-run
python3 ~/.agents/skills/life/scripts/update_skill.py upgrade

# 非 Git 安装模式下如遇问题，一键回滚到更新前快照
python3 ~/.agents/skills/life/scripts/update_skill.py rollback
```

---

## 目录结构

```text
life/
├── SKILL.md                       # Skill 总入口：路由协议 + 能力索引 + 主动提醒原则
├── VERSION                        # 当前 SemVer 版本号
├── skill.json                     # 机器可读元数据（版本、上游仓库、官方模块列表）
├── CHANGELOG.md                   # 版本更新日志
├── modules/                       # 官方/社区模块（按需加载）
│   ├── domain-brief-builder.md
│   ├── anime-watch-order.md
│   └── anime-subtitles.md
├── scripts/                       # 零第三方依赖 CLI 工具集
│   ├── update_skill.py            # 双模式自动更新与回滚
│   ├── sub_share_search.py        # foxofice/sub_share 检索与下载
│   └── subtitle_kit.py            # 字幕体检/调轴/纯净SRT/匹配/无损内封/顺序前缀
└── custom/                        # 用户私有扩展区（.gitignore 忽略，升级永不覆盖）
    └── README.md
```

---

## 欢迎共建（PR 指南）

你有任何好用的日常生活工作流（比如：旅行行程整理、账单分类、PDF/图片批处理、家庭 NAS 整理、购物比价决策框架等），都非常欢迎提 PR 一起塞进 `life`：

1. 在 `modules/<capability-id>.md` 新增精炼手册（包含流程、校验与「主动提醒清单」）；
2. 如有配套脚本，放入 `scripts/`（尽量只用标准库，提供 `--help` 与 `--dry-run`）；
3. 在 `SKILL.md` 的能力路由表和顶部 `description` 中注册触发词；
4. 同步更新 `VERSION`、`skill.json` 和 `CHANGELOG.md`。

---

## License

[MIT](./LICENSE)
