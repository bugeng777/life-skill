#!/usr/bin/env python3
"""
Media folder & video clean-rename toolkit for the `life` skill:
  - scan  : Inspect folders, videos, paired sidecar files (subtitles/nfo/art),
            filename lengths, and release/codec noise tags.
  - apply : Apply a JSON rename plan (videos + paired sidecars + subdirs + root dir)
            with --dry-run preview, collision/safety checks, and an undo manifest.
  - undo  : Losslessly revert a previous `apply` run using its undo manifest.
"""

import argparse
import datetime
import json
import os
import re
import sys
import tempfile
from typing import Dict, List, Optional, Set, Tuple

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".m2ts", ".mov", ".flv", ".wmv", ".webm", ".ts", ".rmvb", ".iso",
}
SUB_EXTS = {".ass", ".srt", ".ssa", ".sup", ".sub", ".idx", ".vtt", ".smi"}
EXTRA_SIDECAR_EXTS = {".nfo", ".jpg", ".jpeg", ".png", ".webp", ".bif", ".txt"}
SIDECAR_EXTS = SUB_EXTS | EXTRA_SIDECAR_EXTS

ILLEGAL_NAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

NOISE_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("bracket_tag", re.compile(r"\[[^\]]{2,}\]")),
    ("crc32", re.compile(r"[\[\(][0-9A-Fa-f]{8}[\]\)]")),
    ("resolution", re.compile(r"(?i)(?:^|[\s._\-\[\(])(2160p|1080p|1080i|720p|576p|480p|4K|UHD|Ma10p|Hi10p|Hi444PP|10bit|8bit|HDR10\+?|HDR|DoVi|DV)(?:$|[\s._\-\]\)])")),
    ("source", re.compile(r"(?i)(?:^|[\s._\-\[\(])(BDRip|BDMV|BluRay|Blu-Ray|WEBRip|WEB-DL|DVDRip|DVD|HDTV|REMUX|RAW|TVRip)(?:$|[\s._\-\]\)])")),
    ("codec", re.compile(r"(?i)(?:^|[\s._\-\[\(])(x265|x264|H\.?265|H\.?264|HEVC|AVC|AV1|VP9|FLAC|AAC|DDP\d?\.?\d?|EAC3|AC3|DTS(?:-HD)?|TrueHD|Atmos|Opus|PCM)(?:$|[\s._\-\]\)])")),
    ("release_meta", re.compile(r"(?i)(?:^|[\s._\-\[\(])(Dual[- ]?Audio|Multi[- ]?Sub|Subbed|Dubbed|Baha|CR|NF|AMZN|DSNP|VCB-Studio|DMG|BeanSub|SweetSub|LoliHouse|ANi|Sakurato|Lilith-Raws|SubsPlease|Erai-raws)(?:$|[\s._\-\]\)])")),
]


def detect_noise_tags(name: str) -> List[str]:
    stem = os.path.splitext(name)[0]
    tags: List[str] = []
    for label, rx in NOISE_PATTERNS:
        if rx.search(stem):
            tags.append(label)
    return tags


def is_long_or_noisy(name: str, threshold: int = 40) -> bool:
    stem = os.path.splitext(name)[0]
    tags = detect_noise_tags(name)
    if len(stem) >= threshold:
        return True
    # Multiple noise categories (e.g. resolution + codec, or bracket tag + codec)
    if len(tags) >= 2:
        return True
    # Any technical codec/source/resolution tag makes a name noisy
    if any(t in ("resolution", "source", "codec", "crc32", "release_meta") for t in tags):
        return True
    return False


def find_paired_sidecars(directory: str, video_filename: str, all_files: Optional[List[str]] = None) -> List[str]:
    """Return sidecar files (subtitles, nfo, artwork) paired to video_filename in the same directory."""
    stem, _ = os.path.splitext(video_filename)
    if all_files is None:
        all_files = sorted(
            f for f in os.listdir(directory)
            if not f.startswith(".") and os.path.isfile(os.path.join(directory, f))
        )
    paired: List[str] = []
    for f in all_files:
        if f == video_filename:
            continue
        ext = os.path.splitext(f)[1].lower()
        if ext not in SIDECAR_EXTS:
            continue
        # Exact stem prefix followed by '.' (e.g. stem.chs.ass, stem.srt, stem.nfo)
        # or media-server image suffix (e.g. stem-thumb.jpg, stem-poster.jpg)
        if f.startswith(stem + "."):
            paired.append(f)
        elif ext in {".jpg", ".jpeg", ".png", ".webp"} and (
            f.startswith(stem + "-thumb.")
            or f.startswith(stem + "-poster.")
            or f.startswith(stem + "-fanart.")
        ):
            paired.append(f)
    return paired


def validate_basename(name: str) -> Optional[str]:
    if not name or not name.strip():
        return "empty name"
    if name in (".", ".."):
        return f"invalid name: {name!r}"
    if ILLEGAL_NAME_CHARS_RE.search(name):
        return f"contains illegal filesystem characters: {name!r}"
    if name.endswith(" ") or name.endswith("."):
        return f"trailing space or dot is unsafe across OSes: {name!r}"
    if len(name.encode("utf-8")) > 240:
        return f"name too long ({len(name.encode('utf-8'))} bytes): {name!r}"
    return None


# ---------------------------------------------------------------------------
# Subcommand: scan
# ---------------------------------------------------------------------------

def cmd_scan(args: argparse.Namespace) -> int:
    target = os.path.abspath(args.target)
    if not os.path.exists(target):
        print(f"Error: path not found: {target}", file=sys.stderr)
        return 2

    threshold = args.length_threshold

    if os.path.isfile(target):
        parent = os.path.dirname(target)
        fname = os.path.basename(target)
        ext = os.path.splitext(fname)[1].lower()
        sidecars = find_paired_sidecars(parent, fname) if ext in VIDEO_EXTS else []
        tags = detect_noise_tags(fname)
        noisy = is_long_or_noisy(fname, threshold)
        report = {
            "target": target,
            "is_file": True,
            "recommend_clean": noisy,
            "file": {
                "name": fname,
                "length": len(os.path.splitext(fname)[0]),
                "noise_tags": tags,
                "noisy": noisy,
                "sidecars": sidecars,
            },
        }
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            flag = "NOISY/LONG" if noisy else "CLEAN"
            print(f"[{flag}] {fname} (len={len(os.path.splitext(fname)[0])}, tags={tags})")
            if sidecars:
                print(f"  sidecars ({len(sidecars)}): {', '.join(sidecars)}")
        return 0

    root_name = os.path.basename(target)
    root_tags = detect_noise_tags(root_name)
    root_noisy = is_long_or_noisy(root_name, threshold)

    dir_entries = []
    total_videos = 0
    total_noisy_videos = 0
    total_sidecars = 0
    total_noisy_dirs = 1 if root_noisy else 0

    for cur_root, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rel_dir = os.path.relpath(cur_root, target)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        if depth > args.max_depth:
            dirs[:] = []
            continue

        visible_files = sorted(f for f in files if not f.startswith("."))
        videos = [f for f in visible_files if os.path.splitext(f)[1].lower() in VIDEO_EXTS]

        dir_name = os.path.basename(cur_root)
        d_tags = detect_noise_tags(dir_name)
        d_noisy = is_long_or_noisy(dir_name, threshold)
        if rel_dir != "." and d_noisy:
            total_noisy_dirs += 1

        video_records = []
        paired_all: Set[str] = set()
        for v in videos:
            sidecars = find_paired_sidecars(cur_root, v, visible_files)
            paired_all.update(sidecars)
            v_tags = detect_noise_tags(v)
            v_noisy = is_long_or_noisy(v, threshold)
            total_videos += 1
            if v_noisy:
                total_noisy_videos += 1
            total_sidecars += len(sidecars)
            video_records.append({
                "name": v,
                "rel_path": v if rel_dir == "." else os.path.join(rel_dir, v),
                "length": len(os.path.splitext(v)[0]),
                "noise_tags": v_tags,
                "noisy": v_noisy,
                "sidecars": sidecars,
            })

        unpaired_subs = [
            f for f in visible_files
            if os.path.splitext(f)[1].lower() in SUB_EXTS and f not in paired_all
        ]

        dir_entries.append({
            "rel_path": rel_dir,
            "name": dir_name,
            "depth": depth,
            "length": len(dir_name),
            "noise_tags": d_tags,
            "noisy": d_noisy,
            "videos": video_records,
            "unpaired_subs": unpaired_subs,
        })

    recommend_clean = (total_noisy_dirs > 0) or (total_noisy_videos > 0)
    report = {
        "target": target,
        "is_file": False,
        "summary": {
            "total_dirs": len(dir_entries),
            "noisy_dirs": total_noisy_dirs,
            "total_videos": total_videos,
            "noisy_videos": total_noisy_videos,
            "paired_sidecars": total_sidecars,
            "recommend_clean": recommend_clean,
        },
        "root": {
            "name": root_name,
            "length": len(root_name),
            "noise_tags": root_tags,
            "noisy": root_noisy,
        },
        "directories": dir_entries,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print(f"Target: {target}")
    print(
        f"Summary: dirs={len(dir_entries)} (noisy={total_noisy_dirs}), "
        f"videos={total_videos} (noisy={total_noisy_videos}), "
        f"paired_sidecars={total_sidecars}, recommend_clean={recommend_clean}"
    )
    for d in dir_entries:
        flag = "NOISY" if d["noisy"] else "OK"
        tag_str = f" tags={d['noise_tags']}" if d["noise_tags"] else ""
        print(f"\n[{flag}] DIR: {d['rel_path']}  (name={d['name']!r}, len={d['length']}{tag_str})")
        for v in d["videos"]:
            v_flag = "NOISY" if v["noisy"] else "OK"
            v_tags = f" tags={v['noise_tags']}" if v["noise_tags"] else ""
            sc = f" (+{len(v['sidecars'])} sidecar)" if v["sidecars"] else ""
            print(f"  [{v_flag}] {v['name']} (len={v['length']}{v_tags}){sc}")
        if d["unpaired_subs"]:
            print(f"  [WARN] Unpaired subtitles ({len(d['unpaired_subs'])}): {', '.join(d['unpaired_subs'][:5])}")

    return 0


# ---------------------------------------------------------------------------
# Subcommand: apply
# ---------------------------------------------------------------------------

def resolve_plan_path(root: str, p: str) -> str:
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(root, p))


def safe_rename_pair(old_path: str, new_path: str) -> None:
    """Rename old_path -> new_path, handling case-only renames on case-insensitive FS."""
    if old_path == new_path:
        return
    if old_path.lower() == new_path.lower():
        # Case-only rename on APFS/HFS+/NTFS requires an intermediate hop
        tmp_path = old_path + ".__life_case_tmp__"
        idx = 0
        while os.path.exists(tmp_path):
            idx += 1
            tmp_path = f"{old_path}.__life_case_tmp_{idx}__"
        os.rename(old_path, tmp_path)
        os.rename(tmp_path, new_path)
    else:
        os.rename(old_path, new_path)


def execute_rename_group(ops: List[Tuple[str, str, str]]) -> List[Dict[str, str]]:
    """Execute a group of same-parent renames safely, using staging hops if sources and targets overlap."""
    if not ops:
        return []
    pending_targets = {os.path.basename(new_p).lower() for _, new_p, _ in ops}
    pending_sources = {os.path.basename(old_p).lower() for old_p, _, _ in ops}
    needs_staging = bool(pending_targets & pending_sources)

    executed: List[Dict[str, str]] = []
    if needs_staging:
        staged: List[Tuple[str, str, str, str]] = []
        for idx, (old_p, new_p, kind) in enumerate(ops):
            tmp_p = f"{old_p}.__life_stage_{idx}__"
            while os.path.exists(tmp_p):
                idx += 1
                tmp_p = f"{old_p}.__life_stage_{idx}__"
            os.rename(old_p, tmp_p)
            staged.append((old_p, tmp_p, new_p, kind))
        for old_p, tmp_p, new_p, kind in staged:
            os.rename(tmp_p, new_p)
            executed.append({"old": old_p, "new": new_p, "kind": kind})
    else:
        for old_p, new_p, kind in ops:
            safe_rename_pair(old_p, new_p)
            executed.append({"old": old_p, "new": new_p, "kind": kind})
    return executed


def cmd_apply(args: argparse.Namespace) -> int:
    plan_path = os.path.abspath(args.plan)
    if not os.path.isfile(plan_path):
        print(f"Error: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    with open(plan_path, "r", encoding="utf-8") as f:
        plan = json.load(f)

    root = os.path.abspath(plan.get("root", "."))
    if not os.path.isdir(root):
        print(f"Error: plan root directory not found: {root}", file=sys.stderr)
        return 2

    errors: List[str] = []

    # Step 1: Collect file renames (videos + paired sidecars)
    file_ops: List[Tuple[str, str, str]] = []  # (old_abs, new_abs, kind)
    seen_file_sources: Set[str] = set()

    for entry in plan.get("files", []):
        src = resolve_plan_path(root, entry["from"])
        if not os.path.isfile(src):
            errors.append(f"Source file not found: {src}")
            continue
        if src in seen_file_sources:
            errors.append(f"Duplicate source file in plan: {src}")
            continue
        seen_file_sources.add(src)

        src_dir = os.path.dirname(src)
        src_name = os.path.basename(src)
        src_stem, src_ext = os.path.splitext(src_name)

        raw_target = entry.get("to_name") or entry.get("to")
        if not raw_target:
            errors.append(f"Missing 'to_name' for file: {src}")
            continue

        # If target omits extension, inherit original video extension
        target_stem, target_ext = os.path.splitext(raw_target)
        if not target_ext:
            target_name = raw_target + src_ext
            target_stem = raw_target
        else:
            target_name = raw_target

        v_err = validate_basename(target_name)
        if v_err:
            errors.append(f"Invalid target file name for {src_name}: {v_err}")
            continue

        dst = os.path.join(src_dir, target_name)
        if src != dst:
            file_ops.append((src, dst, "video"))

        # Pair and rename sidecars unless explicitly disabled
        if entry.get("pair_sidecars", True) and src_ext.lower() in VIDEO_EXTS:
            for sc in find_paired_sidecars(src_dir, src_name):
                sc_old = os.path.join(src_dir, sc)
                suffix = sc[len(src_stem):]  # preserves .chs.ass, .srt, -thumb.jpg, etc.
                sc_new_name = target_stem + suffix
                sc_err = validate_basename(sc_new_name)
                if sc_err:
                    errors.append(f"Invalid sidecar name {sc_new_name}: {sc_err}")
                    continue
                sc_new = os.path.join(src_dir, sc_new_name)
                if sc_old != sc_new:
                    file_ops.append((sc_old, sc_new, "sidecar"))

    # Validate file collisions within each directory (case-insensitive safe)
    by_dir_sources: Dict[str, Set[str]] = {}
    by_dir_targets: Dict[str, Dict[str, str]] = {}
    for old_p, new_p, _ in file_ops:
        d = os.path.dirname(old_p)
        by_dir_sources.setdefault(d, set()).add(os.path.basename(old_p).lower())
        tmap = by_dir_targets.setdefault(d, {})
        key = os.path.basename(new_p).lower()
        if key in tmap:
            errors.append(f"Target file collision in {d}: {tmap[key]!r} and {old_p!r} -> {new_p!r}")
        tmap[key] = old_p

    for old_p, new_p, _ in file_ops:
        d = os.path.dirname(new_p)
        target_lower = os.path.basename(new_p).lower()
        # Check if destination already exists and is not one of the sources being moved away
        if os.path.exists(new_p) and target_lower not in by_dir_sources.get(d, set()):
            errors.append(f"Target file already exists: {new_p}")

    # Step 2: Collect subdirectory renames (ordered deepest-first)
    dir_ops: List[Tuple[str, str, str]] = []  # (old_abs, new_abs, kind)
    seen_dir_sources: Set[str] = set()

    for entry in plan.get("dirs", []):
        src_dir = resolve_plan_path(root, entry["from"])
        if not os.path.isdir(src_dir):
            errors.append(f"Source directory not found: {src_dir}")
            continue
        if src_dir == root:
            errors.append("Use top-level 'rename_root_to' instead of listing root in 'dirs'.")
            continue
        if src_dir in seen_dir_sources:
            errors.append(f"Duplicate source directory in plan: {src_dir}")
            continue
        seen_dir_sources.add(src_dir)

        new_dir_name = entry.get("to") or entry.get("to_name")
        if not new_dir_name:
            errors.append(f"Missing 'to' for directory: {src_dir}")
            continue
        d_err = validate_basename(new_dir_name)
        if d_err:
            errors.append(f"Invalid target directory name for {src_dir}: {d_err}")
            continue

        dst_dir = os.path.join(os.path.dirname(src_dir), new_dir_name)
        if src_dir != dst_dir:
            dir_ops.append((src_dir, dst_dir, "dir"))

    # Sort subdirs deepest first so child renames happen before parent renames
    dir_ops.sort(key=lambda x: x[0].count(os.sep), reverse=True)

    # Validate directory collisions per parent
    dir_sources_by_parent: Dict[str, Set[str]] = {}
    dir_targets_by_parent: Dict[str, Dict[str, str]] = {}
    for old_d, new_d, _ in dir_ops:
        parent = os.path.dirname(old_d)
        dir_sources_by_parent.setdefault(parent, set()).add(os.path.basename(old_d).lower())
        tmap = dir_targets_by_parent.setdefault(parent, {})
        key = os.path.basename(new_d).lower()
        if key in tmap:
            errors.append(f"Target directory collision in {parent}: {tmap[key]!r} and {old_d!r} -> {new_d!r}")
        tmap[key] = old_d

    for old_d, new_d, _ in dir_ops:
        parent = os.path.dirname(new_d)
        if os.path.exists(new_d) and os.path.basename(new_d).lower() not in dir_sources_by_parent.get(parent, set()):
            errors.append(f"Target directory already exists: {new_d}")

    # Step 3: Optional root folder rename (executed last)
    root_op: Optional[Tuple[str, str, str]] = None
    rename_root_to = plan.get("rename_root_to")
    if rename_root_to:
        r_err = validate_basename(rename_root_to)
        if r_err:
            errors.append(f"Invalid rename_root_to {rename_root_to!r}: {r_err}")
        else:
            new_root = os.path.join(os.path.dirname(root), rename_root_to)
            if new_root != root:
                if os.path.exists(new_root) and new_root.lower() != root.lower():
                    errors.append(f"Target root directory already exists: {new_root}")
                else:
                    root_op = (root, new_root, "root_dir")

    if errors:
        print("Validation FAILED. No files were modified:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    all_ops = file_ops + dir_ops + ([root_op] if root_op else [])
    mode = "DRY-RUN" if args.dry_run else "LIVE"
    print(f"Planned {len(all_ops)} renames ({mode}):")
    for old_p, new_p, kind in all_ops:
        old_disp = os.path.relpath(old_p, os.path.dirname(root))
        new_disp = os.path.relpath(new_p, os.path.dirname(root))
        print(f"  [{kind:8s}] {old_disp}\n             -> {new_disp}")

    if args.dry_run:
        return 0

    if not all_ops:
        print("Nothing to rename.")
        return 0

    # Execute with two-phase handling for chained/swapped names in the same folder
    executed_steps: List[Dict[str, str]] = []
    try:
        # Execute files grouped by directory so swaps (A->B, B->A) work cleanly
        files_by_dir: Dict[str, List[Tuple[str, str, str]]] = {}
        for op in file_ops:
            files_by_dir.setdefault(os.path.dirname(op[0]), []).append(op)

        for d, ops in files_by_dir.items():
            executed_steps.extend(execute_rename_group(ops))

        # Execute subdirectories grouped by depth (deepest-first) and parent dir
        dirs_by_depth_parent: Dict[Tuple[int, str], List[Tuple[str, str, str]]] = {}
        for op in dir_ops:
            depth = op[0].count(os.sep)
            parent = os.path.dirname(op[0])
            dirs_by_depth_parent.setdefault((depth, parent), []).append(op)
        for key in sorted(dirs_by_depth_parent.keys(), key=lambda k: k[0], reverse=True):
            executed_steps.extend(execute_rename_group(dirs_by_depth_parent[key]))

        # Execute root dir rename last
        if root_op:
            executed_steps.extend(execute_rename_group([root_op]))
    except Exception as exc:
        print(f"Error during rename: {exc}", file=sys.stderr)
        print("Attempting automatic rollback of completed steps...", file=sys.stderr)
        for step in reversed(executed_steps):
            try:
                safe_rename_pair(step["new"], step["old"])
            except Exception as rb_exc:
                print(f"  Rollback failed for {step['new']} -> {step['old']}: {rb_exc}", file=sys.stderr)
        return 1

    # Write undo manifest
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    undo_path = args.undo_log or os.path.join(tempfile.gettempdir(), f"life_media_rename_undo_{ts}.json")
    undo_manifest = {
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "original_root": root,
        "final_root": root_op[1] if root_op else root,
        "steps": executed_steps,
    }
    os.makedirs(os.path.dirname(os.path.abspath(undo_path)), exist_ok=True)
    with open(undo_path, "w", encoding="utf-8") as uf:
        json.dump(undo_manifest, uf, ensure_ascii=False, indent=2)

    # Post-execution verification: check videos and paired subtitles under final_root
    final_root = undo_manifest["final_root"]
    v_count = 0
    s_count = 0
    unmatched_subs: List[str] = []
    for cur_root, dirs, files in os.walk(final_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        vis = sorted(f for f in files if not f.startswith("."))
        vids = [f for f in vis if os.path.splitext(f)[1].lower() in VIDEO_EXTS]
        v_stems = {os.path.splitext(v)[0] for v in vids}
        subs = [f for f in vis if os.path.splitext(f)[1].lower() in SUB_EXTS]
        v_count += len(vids)
        s_count += len(subs)
        for s in subs:
            if vids and not any(s.startswith(vs + ".") for vs in v_stems):
                unmatched_subs.append(os.path.relpath(os.path.join(cur_root, s), final_root))

    print(f"\nCompleted {len(executed_steps)} renames.")
    print(f"Final root: {final_root}")
    print(f"Verification: videos={v_count}, external_subs={s_count}, unmatched_subs={len(unmatched_subs)}")
    print(f"Undo manifest saved: {undo_path}")
    if unmatched_subs:
        print("Warning: found unmatched external subtitles:", file=sys.stderr)
        for u in unmatched_subs[:10]:
            print(f"  - {u}", file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# Subcommand: undo
# ---------------------------------------------------------------------------

def cmd_undo(args: argparse.Namespace) -> int:
    manifest_path = os.path.abspath(args.manifest)
    if not os.path.isfile(manifest_path):
        print(f"Error: undo manifest not found: {manifest_path}", file=sys.stderr)
        return 2

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    steps = list(reversed(manifest.get("steps", [])))
    if not steps:
        print("Undo manifest contains no steps.")
        return 0

    mode = "DRY-RUN" if args.dry_run else "LIVE"
    print(f"Reverting {len(steps)} renames ({mode}):")
    for step in steps:
        print(f"  [{step.get('kind', 'item'):8s}] {step['new']}\n             -> {step['old']}")

    if args.dry_run:
        return 0

    # Group consecutive reversed steps by (kind_bucket, parent_dir) so swaps undo cleanly
    # Order: root_dir -> dirs (shallowest to deepest) -> files (by parent dir)
    buckets: List[List[Tuple[str, str, str]]] = []
    cur_key: Optional[Tuple[str, str]] = None
    for step in steps:
        src = step["new"]
        dst = step["old"]
        kind = step.get("kind", "item")
        kind_bucket = "file" if kind in ("video", "sidecar") else kind
        key = (kind_bucket, os.path.dirname(src))
        if key != cur_key:
            buckets.append([])
            cur_key = key
        buckets[-1].append((src, dst, kind))

    for group in buckets:
        group_sources = {os.path.basename(s).lower() for s, _, _ in group}
        for src, dst, _ in group:
            if not os.path.exists(src):
                print(f"Error: cannot undo, current path missing: {src}", file=sys.stderr)
                return 1
            if os.path.exists(dst) and os.path.basename(dst).lower() not in group_sources:
                print(f"Error: cannot undo, target already exists: {dst}", file=sys.stderr)
                return 1
        execute_rename_group(group)

    print(f"\nUndo complete. Restored root: {manifest.get('original_root')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Clean and shorten downloaded video folders & filenames safely.")
    sub = p.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Scan folder/file for long/noisy video & directory names and paired sidecars")
    p_scan.add_argument("target", help="Target directory or video file")
    p_scan.add_argument("--max-depth", type=int, default=4, help="Max recursion depth (default: 4)")
    p_scan.add_argument("--length-threshold", type=int, default=40, help="Filename stem length threshold to flag as long (default: 40)")
    p_scan.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    p_scan.set_defaults(func=cmd_scan)

    p_apply = sub.add_parser("apply", help="Apply a JSON rename plan with sidecar pairing, safety checks, and undo log")
    p_apply.add_argument("--plan", required=True, help="Path to JSON rename plan")
    p_apply.add_argument("--dry-run", action="store_true", help="Preview renames without modifying files")
    p_apply.add_argument("--undo-log", help="Custom path to write the undo manifest JSON (default: temp dir)")
    p_apply.set_defaults(func=cmd_apply)

    p_undo = sub.add_parser("undo", help="Revert a previous rename run from its undo manifest")
    p_undo.add_argument("manifest", help="Path to undo manifest JSON")
    p_undo.add_argument("--dry-run", action="store_true", help="Preview undo operations without modifying files")
    p_undo.set_defaults(func=cmd_undo)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
