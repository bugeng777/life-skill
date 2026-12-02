---
name: life
description: >-
  Personal daily-life assistant and extensible, self-updatable life-skills hub
  (日常生活技能合集). Use this skill whenever the user invokes /life, asks what
  daily-life tasks the skill can help with, wants to check for updates or
  upgrade this skill (检查更新/升级life skill), wants to add a new daily-life
  capability into this skill, or requests help with any registered capability —
  currently including: structured fill-in-the-blank brief & prompt scaffolding
  for unfamiliar domains such as game visuals, design, or new hobbies
  (陌生领域拆解、不知道怎么描述想要什么、填空式表达模板、游戏画面/概念图描述框架、
  让AI生成更贴合心里想法), anime watch-order explanation & spoiler-safe viewing
  guide (番剧/动漫观看顺序解析、播放顺序指南、多季/OAD/OVA/剧场版目录盘点与防剧透顺序),
  anime/video subtitle search & download (番剧/动漫/影视字幕下载), checking
  missing or mismatched subtitles (检查缺字幕/字幕未关联), fixing VLC/mobile
  subtitle mismatches, wrong-episode loading, desync, garbled text, or missing
  fonts (解决VLC加载字幕对不上/串集/不同步/乱码/缺字体), syncing BD/DVD
  subtitle timing (校准字幕时间轴/TV与BD分段调轴), generating clean
  mobile-compatible SRT from ASS (ASS转纯净SRT), lossless MKV subtitle & font
  muxing (MKV无损内封字幕与字体 方便手机/VLC播放), and adding viewing-order
  filename/folder prefixes (整理番剧/OAD观看顺序编号).
---

# Life — 可持续扩展、可自动更新的日常生活技能库

这是一个面向日常高频痛点的**开源生活技能总入口**。当你调用 `/life` 或直接描述日常需求时，Agent 会自动对照「能力路由表」与你的本地私有扩展目录 `custom/` 匹配现成方案，并主动提醒“这里也许还可以这么做”。

> **路径约定**：下文及各模块中的 `<skill_dir>` 均指本 `SKILL.md` 所在的目录（例如 `~/.agents/skills/life`、`~/.claude/skills/life` 或项目内 `.agents/skills/life`）。执行脚本时请解析为当前实际路径。

---

## 能力路由与自匹配协议（Agent 必读）

每次激活本 skill 时，按以下流程处理用户请求：

1. **解析意图并同时检索「官方能力表 + 本地 `custom/`」**：
   - 先对照下方「已收录能力路由表」匹配官方模块；
   - 若 `<skill_dir>/custom/` 下存在用户自建的 `.md` 模块，也一并纳入匹配（用户自建模块优先满足个性化需求，且**不会被上游更新覆盖**）。
2. **命中能力（精准或组合匹配）**：
   - 仅读取命中的 `modules/<module>.md`（或 `custom/<module>.md`）手册，实现渐进式加载。
   - 优先使用配套 `scripts/` 可执行脚本完成任务并做结果校验。
   - 若请求跨多个模块（如先理清番剧顺序 → 再补字幕并内封 → 最后加顺序前缀），按自然顺序串联执行。
3. **意图宽泛 / 询问能力（如仅输入 `/life` 或“看看你能帮我做什么”）**：
   - 简洁列出当前官方能力 + 本地 `custom/` 能力，请用户直接点单或描述问题。
4. **未命中任何已有能力**：
   - 明确告知用户：“当前 `life` 技能库里还没有现成模块。”
   - 提供两个选择：① 先用通用能力直接帮你解决；② 解决后顺手沉淀为 `custom/`（个人私有）或 `modules/`（准备提 PR 开源）的新模块。
5. **主动提醒原则（“这里也许可以这么做”）**：
   - 完成用户当前诉求后，结合现场观察到的真实情况，用 **1～3 条简短、具体、可执行的建议** 主动提醒潜在痛点或顺手优化项（见各模块「主动提醒清单」）。
   - **边界纪律**：只提有实际价值的建议；涉及改名、内封、覆盖等写操作时，**只提醒不擅自越权执行**，等用户确认后再动手。

---

## 已收录能力路由表（Capabilities Index）

| 能力 ID | 能力名称 | 触发场景 / 典型需求 | 详细手册 | 配套脚本 |
| :--- | :--- | :--- | :--- | :--- |
| `domain-brief-builder` | **陌生领域拆解与填空式需求表达** | 进入不熟悉的领域（如想做游戏先生成画面、做设计、选设备、规划新事物）心里有感觉但**不知道怎么描述**；由 AI 拆出白话维度+对标选项填空模板，填入后再升维翻译成高精度 Prompt / 规范并按槽位微调 | [domain-brief-builder.md](./modules/domain-brief-builder.md) | — |
| `anime-watch-order` | **番剧目录盘点与规范观看顺序指南** | 下载了番剧/多季/OAD/OVA/剧场版目录不知道播放顺序、分不清某文件夹是第几部、看不懂 `3.25`/`0.5A`/`13.5` 等特殊编号、想知道防剧透观看路线、按顺序给文件或分季文件夹加 `[01]` 前缀 | [anime-watch-order.md](./modules/anime-watch-order.md) | [subtitle_kit.py](./scripts/subtitle_kit.py) |
| `anime-subtitles` | **番剧/影视字幕下载、匹配、VLC 排错与整理** | 查缺字幕（外挂+内封）、开源仓库搜/下番剧字幕、**VLC/手机播放器加载字幕对不上/串集/不同步/乱码/缺字体排查与根治**、外挂字幕自动配对改名、BD/DVD 恒定与分段调轴、ASS 转纯净手机兼容 SRT、无损内封字幕与字体附件进 MKV | [anime-subtitles.md](./modules/anime-subtitles.md) | [subtitle_kit.py](./scripts/subtitle_kit.py)<br>[sub_share_search.py](./scripts/sub_share_search.py) |
| `skill-update` | **技能版本检查、自动升级与回滚** | 查看当前版本、检查上游是否有新模块或修复、一键无损升级（保留 `custom/` 私有模块）、更新后回滚 | 见下方「检查与更新技能」 | [update_skill.py](./scripts/update_skill.py) |

---

## 检查与更新技能（`skill-update`）

当用户说“检查 `life` 有没有更新”、“升级一下生活 skill”或“回滚上次更新”时，运行内置更新脚本 [update_skill.py](./scripts/update_skill.py)：

```bash
# 1. 查看当前版本、安装模式（git / tarball）及本地 custom 模块
python3 <skill_dir>/scripts/update_skill.py status

# 2. 检查上游是否有新版本及更新日志（只读，不改文件）
python3 <skill_dir>/scripts/update_skill.py check

# 3. 先预览将要更新的文件（--dry-run），确认后再执行正式升级
python3 <skill_dir>/scripts/update_skill.py upgrade --dry-run
python3 <skill_dir>/scripts/update_skill.py upgrade

# 4. 如升级后出现异常（非 git 安装模式），可一键回滚到升级前快照
python3 <skill_dir>/scripts/update_skill.py rollback
```

- **自动保护私有扩展**：无论通过 `git clone` 还是压缩包安装，更新流程都**不会覆盖 `<skill_dir>/custom/`** 中的个人自建模块。
- 若尚未配置上游仓库地址，可通过 `--repo <owner>/<repo>` 或在 `skill.json` 中填写 `"repo"` 指定。

---

## 扩展新能力规范（往生活 Skill 塞新技能）

1. **个人私有扩展（推荐日常自用，升级不冲突）**：
   - 将你的专属模块放入 `custom/<capability-id>.md`（配套脚本可放 `custom/scripts/`），详见 [custom/README.md](./custom/README.md)。
2. **官方/社区共建模块（准备开源或提 PR）**：
   - 在 `modules/<capability-id>.md` 编写精炼手册（含流程、校验与「主动提醒清单」）；
   - 如需脚本，封装为无复杂第三方依赖的 CLI 放入 `scripts/`（提供 `--help` 与 `--dry-run`）；
   - 在本文件「已收录能力路由表」中注册该模块，并同步把核心中英文触发词写入顶部 YAML `description`（遵循 Agent Skills 标准，使各支持平台可通过渐进式披露自动匹配）；
   - 更新 `VERSION`、`skill.json` 与 `CHANGELOG.md`。
