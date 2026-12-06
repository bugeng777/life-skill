# Changelog

All notable changes to the `life` Agent Skill will be documented in this file.

## [0.3.0] - 2026-12-06

### Added
- **PDF ↔ Word**: Local Word-to-PDF export and editable PDF-to-DOCX conversion, with separate OCR handling and layout checks.
- **Image compression**: Lossless PNG compression by default, preserving original dimensions and metadata. Keep the original when an image cannot be made smaller without a verified lossless path.

## [0.2.0] - 2026-12-03

### Added
- **Self-Update System (`scripts/update_skill.py`)**: Dual-mode updater supporting both `git pull --ff-only` and tarball/archive upgrades with automatic `.backup/` snapshots, `rollback`, and strict `custom/` user-module protection.
- **`domain-brief-builder` Module**: Structured fill-in-the-blank scaffolding for unfamiliar domains (with an 8-slot Game Visual/Concept preset + Universal Domain Scaffold).
- **`anime-watch-order` Module**: Standardized 4-part spoiler-safe anime watch-order guide, local multi-season/OAD inventory, and `--dirs` folder prefix ordering.
- **VLC / Mobile Subtitle Troubleshooting**: Added root-cause diagnosis matrix, split-point timing shift (`prep --after`), FPS drift scaling (`prep --scale`), and lossless MKV font attachment muxing (`mux --fonts-dir`).
- **Proactive Hints Principle**: Added the "这里也许可以这么做" proactive suggestion guideline across all modules.
- **Open-Source Release Scaffolding**: Added `README.md`, `VERSION`, `skill.json`, `LICENSE`, `.gitignore`, and `custom/README.md`.

## [0.1.0] - 2026-12-03

### Added
- Initial `life` skill hub (`SKILL.md`) with progressive-disclosure capability routing.
- `anime-subtitles` module with zero-dependency Python scripts (`sub_share_search.py`, `subtitle_kit.py`) for open-source subtitle search, audit, alignment, clean SRT export, batch matching, lossless MKV muxing, and viewing-order filename prefixing.
