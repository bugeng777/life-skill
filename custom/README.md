# Custom Private Modules (`custom/`)

把你自己专属的**私人生活技能**放在这个目录下（例如 `custom/bill-tracker.md`、`custom/nas-backup.md`、`custom/scripts/...`）。

## 为什么放这里？

- **升级永不被覆盖**：运行 `python3 <skill_dir>/scripts/update_skill.py upgrade` 或 `git pull` 更新官方技能库时，`custom/` 目录下的私有文件会被自动忽略和保留，零冲突、零丢失。
- **同样享受自动路由**：`SKILL.md` 的能力路由协议会同时扫描官方 `modules/` 和你的 `custom/` 目录。
- **不污染开源仓库**：`.gitignore` 默认忽略 `custom/` 下的所有自定义文件（仅保留本 `README.md`）。

## 私有模块建议模板

在 `custom/` 下新建 `<topic>.md`：

```markdown
# 我的专属能力名称

- **触发场景**：当我提到 XX / YY 时使用本模块。
- **操作步骤**：
  1. ...
  2. ...
- **主动提醒**：完成后顺手提醒我检查 ...
```
