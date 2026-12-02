#!/usr/bin/env python3
"""
Self-updater for the `life` Agent Skill.

Supports two installation modes automatically:
  1. Git install (`.git` present): checks clean working tree and fast-forward pulls from upstream.
  2. Tarball / copy install (no `.git`): fetches latest GitHub archive, validates package layout,
     snapshots current core files to `.backup/`, and syncs managed files without touching `custom/`.

Subcommands:
  - status   : Show current version, install mode, upstream repo, official & custom modules
  - check    : Check upstream VERSION and preview changelog without modifying files
  - upgrade  : Upgrade managed skill files (--dry-run supported; preserves `custom/`)
  - rollback : Restore the most recent `.backup/` snapshot (for tarball/copy installs)
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from typing import Dict, List, Optional, Tuple

DEFAULT_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADERS = {"User-Agent": "life-skill-updater/1.0"}

MANAGED_FILES = [
    "SKILL.md",
    "VERSION",
    "CHANGELOG.md",
    "README.md",
    "LICENSE",
    "skill.json",
    ".gitignore",
]
MANAGED_DIRS = ["modules", "scripts", "assets"]
PROTECTED_NAMES = {"custom", ".backup", ".git"}
MAX_BACKUPS = 3


def parse_semver(ver: str) -> Tuple[int, int, int, str]:
    clean = ver.strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", clean)
    if not m:
        return (0, 0, 0, clean)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4))


def read_local_version(skill_dir: str) -> str:
    v_path = os.path.join(skill_dir, "VERSION")
    if os.path.isfile(v_path):
        return open(v_path, "r", encoding="utf-8").read().strip()
    manifest = load_manifest(skill_dir)
    return str(manifest.get("version", "0.0.0"))


def load_manifest(skill_dir: str) -> Dict:
    m_path = os.path.join(skill_dir, "skill.json")
    if os.path.isfile(m_path):
        try:
            return json.load(open(m_path, "r", encoding="utf-8"))
        except Exception:
            return {}
    return {}


def is_git_install(skill_dir: str) -> bool:
    return os.path.isdir(os.path.join(skill_dir, ".git"))


def parse_github_repo(url: str) -> Optional[str]:
    url = url.strip()
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    if m:
        return m.group(1)
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", url):
        return url
    return None


def detect_repo_and_branch(skill_dir: str, repo_arg: Optional[str], branch_arg: Optional[str]) -> Tuple[Optional[str], str]:
    manifest = load_manifest(skill_dir)
    branch = branch_arg or manifest.get("branch") or "main"

    if repo_arg:
        parsed = parse_github_repo(repo_arg)
        return (parsed or repo_arg.strip(), branch)

    if manifest.get("repo"):
        parsed = parse_github_repo(str(manifest["repo"]))
        if parsed:
            return (parsed, branch)

    if is_git_install(skill_dir):
        proc = subprocess.run(
            ["git", "-C", skill_dir, "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            parsed = parse_github_repo(proc.stdout.strip())
            if parsed:
                return (parsed, branch)

    return (None, branch)


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def download_binary(url: str, dst: str, timeout: int = 45) -> None:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        with open(dst, "wb") as f:
            shutil.copyfileobj(resp, f)


def list_md_modules(directory: str) -> List[str]:
    if not os.path.isdir(directory):
        return []
    return sorted(
        f[:-3]
        for f in os.listdir(directory)
        if f.endswith(".md") and f.lower() != "readme.md" and not f.startswith(".")
    )


def safe_extract_tarball(tar_path: str, extract_root: str) -> str:
    """Safely extract a GitHub tar.gz archive and return the extracted top-level skill root."""
    with tarfile.open(tar_path, "r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            if m.islnk() or m.issym():
                raise RuntimeError(f"Refusing archive with symlink/hardlink: {m.name}")
            dest = os.path.abspath(os.path.join(extract_root, m.name))
            if not dest.startswith(os.path.abspath(extract_root) + os.sep) and dest != os.path.abspath(extract_root):
                raise RuntimeError(f"Unsafe path in archive: {m.name}")
        tf.extractall(extract_root)

    # GitHub tarballs wrap contents inside `<repo>-<branch>/`
    entries = [os.path.join(extract_root, e) for e in os.listdir(extract_root) if not e.startswith(".")]
    dirs = [e for e in entries if os.path.isdir(e)]
    if len(dirs) == 1 and os.path.isfile(os.path.join(dirs[0], "SKILL.md")):
        return dirs[0]
    if os.path.isfile(os.path.join(extract_root, "SKILL.md")):
        return extract_root
    # Also support repos that place the skill under `skills/life/`
    if len(dirs) == 1:
        nested = os.path.join(dirs[0], "skills", "life")
        if os.path.isfile(os.path.join(nested, "SKILL.md")):
            return nested
    raise RuntimeError("Downloaded archive does not contain a valid SKILL.md layout.")


def snapshot_managed(skill_dir: str, old_version: str) -> str:
    backup_root = os.path.join(skill_dir, ".backup")
    os.makedirs(backup_root, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_dir = os.path.join(backup_root, f"{ts}_v{old_version}")
    os.makedirs(snap_dir, exist_ok=True)

    for fname in MANAGED_FILES:
        src = os.path.join(skill_dir, fname)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(snap_dir, fname))

    for dname in MANAGED_DIRS:
        src = os.path.join(skill_dir, dname)
        if os.path.isdir(src):
            shutil.copytree(
                src,
                os.path.join(snap_dir, dname),
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
            )

    # Prune old snapshots beyond MAX_BACKUPS
    snaps = sorted(
        d for d in os.listdir(backup_root) if os.path.isdir(os.path.join(backup_root, d))
    )
    while len(snaps) > MAX_BACKUPS:
        oldest = snaps.pop(0)
        shutil.rmtree(os.path.join(backup_root, oldest), ignore_errors=True)

    return snap_dir


def sync_managed_from_dir(src_root: str, dst_root: str, dry_run: bool = False) -> List[str]:
    """Sync managed files and directories from src_root to dst_root, never touching custom/."""
    changes: List[str] = []

    for fname in MANAGED_FILES:
        src = os.path.join(src_root, fname)
        dst = os.path.join(dst_root, fname)
        if os.path.isfile(src):
            changes.append(f"FILE  {fname}")
            if not dry_run:
                shutil.copy2(src, dst)

    for dname in MANAGED_DIRS:
        src_d = os.path.join(src_root, dname)
        dst_d = os.path.join(dst_root, dname)
        if not os.path.isdir(src_d):
            continue
        for cur, _subdirs, files in os.walk(src_d):
            rel_dir = os.path.relpath(cur, src_root)
            if "__pycache__" in rel_dir.split(os.sep):
                continue
            for fn in sorted(files):
                if fn.startswith(".") or fn.endswith(".pyc"):
                    continue
                rel_path = os.path.join(rel_dir, fn)
                changes.append(f"FILE  {rel_path}")
                if not dry_run:
                    target = os.path.join(dst_root, rel_path)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy2(os.path.join(cur, fn), target)
                    if dname == "scripts" and fn.endswith(".py"):
                        os.chmod(target, 0o755)

        # Ensure custom/README.md exists if user hasn't created custom/ yet
    custom_readme_src = os.path.join(src_root, "custom", "README.md")
    custom_readme_dst = os.path.join(dst_root, "custom", "README.md")
    if os.path.isfile(custom_readme_src) and not os.path.exists(custom_readme_dst):
        changes.append("INIT  custom/README.md")
        if not dry_run:
            os.makedirs(os.path.dirname(custom_readme_dst), exist_ok=True)
            shutil.copy2(custom_readme_src, custom_readme_dst)

    return changes


def print_changelog_preview(changelog_text: str, max_lines: int = 24) -> None:
    lines = changelog_text.strip().splitlines()
    if not lines:
        return
    print("\n--- Latest CHANGELOG ---")
    for line in lines[:max_lines]:
        print(" ", line)
    if len(lines) > max_lines:
        print("  ...")


# ---------------------------------------------------------------------------
# Subcommand: status
# ---------------------------------------------------------------------------
def cmd_status(args: argparse.Namespace) -> int:
    skill_dir = os.path.abspath(args.skill_dir)
    local_ver = read_local_version(skill_dir)
    mode = "git" if is_git_install(skill_dir) else "tarball/copy"
    repo, branch = detect_repo_and_branch(skill_dir, args.repo, args.branch)
    official_mods = list_md_modules(os.path.join(skill_dir, "modules"))
    custom_mods = list_md_modules(os.path.join(skill_dir, "custom"))

    print(f"Skill dir       : {skill_dir}")
    print(f"Local version   : v{local_ver}")
    print(f"Install mode    : {mode}")
    print(f"Upstream repo   : {repo or '(not configured — set in skill.json or pass --repo owner/repo)'}")
    print(f"Upstream branch : {branch}")
    print(f"Official modules: {', '.join(official_mods) or '(none)'}")
    print(f"Custom modules  : {', '.join(custom_mods) or '(none — put private modules in custom/)'}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: check
# ---------------------------------------------------------------------------
def cmd_check(args: argparse.Namespace) -> int:
    skill_dir = os.path.abspath(args.skill_dir)
    local_ver = read_local_version(skill_dir)

    if args.source_dir:
        src = os.path.abspath(args.source_dir)
        remote_ver = read_local_version(src)
        changelog_p = os.path.join(src, "CHANGELOG.md")
        changelog = open(changelog_p, encoding="utf-8").read() if os.path.isfile(changelog_p) else ""
        print(f"Local version : v{local_ver}")
        print(f"Remote version: v{remote_ver} (from local source dir)")
        if parse_semver(remote_ver) > parse_semver(local_ver):
            print("Status: UPDATE AVAILABLE")
            print_changelog_preview(changelog)
        else:
            print("Status: Up to date.")
        return 0

    repo, branch = detect_repo_and_branch(skill_dir, args.repo, args.branch)

    if is_git_install(skill_dir) and not args.repo:
        fetch = subprocess.run(
            ["git", "-C", skill_dir, "fetch", "origin", branch],
            capture_output=True,
            text=True,
            check=False,
        )
        if fetch.returncode == 0:
            rev = subprocess.run(
                ["git", "-C", skill_dir, "rev-list", "--count", f"HEAD..origin/{branch}"],
                capture_output=True,
                text=True,
                check=False,
            )
            ahead_commits = int((rev.stdout or "0").strip() or "0")
            rver_proc = subprocess.run(
                ["git", "-C", skill_dir, "show", f"origin/{branch}:VERSION"],
                capture_output=True,
                text=True,
                check=False,
            )
            remote_ver = rver_proc.stdout.strip() if rver_proc.returncode == 0 else local_ver
            print(f"Local version : v{local_ver}")
            print(f"Remote version: v{remote_ver} (origin/{branch}, {ahead_commits} new commit(s))")
            if ahead_commits > 0 or parse_semver(remote_ver) > parse_semver(local_ver):
                print("Status: UPDATE AVAILABLE")
                log = subprocess.run(
                    ["git", "-C", skill_dir, "log", "--oneline", f"HEAD..origin/{branch}"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if log.stdout.strip():
                    print("\nIncoming commits:")
                    for line in log.stdout.strip().splitlines()[:15]:
                        print(" ", line)
            else:
                print("Status: Up to date.")
            return 0

    if not repo:
        print(
            "Error: upstream repo is not configured yet.\n"
            "Set \"repo\": \"<owner>/<repo>\" in skill.json, add a git origin remote, or pass --repo <owner>/<repo>.",
            file=sys.stderr,
        )
        return 2

    ver_url = f"https://raw.githubusercontent.com/{repo}/{branch}/VERSION"
    cl_url = f"https://raw.githubusercontent.com/{repo}/{branch}/CHANGELOG.md"
    try:
        remote_ver = fetch_text(ver_url).strip()
    except Exception as exc:
        print(f"Error fetching upstream VERSION from {ver_url}: {exc}", file=sys.stderr)
        return 1

    print(f"Local version : v{local_ver}")
    print(f"Remote version: v{remote_ver} ({repo}@{branch})")
    if parse_semver(remote_ver) > parse_semver(local_ver):
        print("Status: UPDATE AVAILABLE")
        try:
            print_changelog_preview(fetch_text(cl_url))
        except Exception:
            pass
    else:
        print("Status: Up to date.")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: upgrade
# ---------------------------------------------------------------------------
def cmd_upgrade(args: argparse.Namespace) -> int:
    skill_dir = os.path.abspath(args.skill_dir)
    old_ver = read_local_version(skill_dir)
    repo, branch = detect_repo_and_branch(skill_dir, args.repo, args.branch)

    # Mode 1: Git fast-forward upgrade (unless --source-dir or --tarball-url explicitly given)
    if is_git_install(skill_dir) and not args.source_dir and not args.tarball_url:
        status_proc = subprocess.run(
            ["git", "-C", skill_dir, "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        )
        dirty_lines = [
            line for line in status_proc.stdout.splitlines()
            if line.strip() and not line[3:].startswith(("custom/", ".backup/"))
        ]
        if dirty_lines:
            print("Error: local uncommitted changes detected in managed files:", file=sys.stderr)
            for l in dirty_lines:
                print(f"  {l}", file=sys.stderr)
            print(
                "Please commit/stash your changes or move personal modules into `custom/` before upgrading.",
                file=sys.stderr,
            )
            return 1

        subprocess.run(["git", "-C", skill_dir, "fetch", "origin", branch], check=True)
        diff_stat = subprocess.run(
            ["git", "-C", skill_dir, "diff", "--stat", f"HEAD..origin/{branch}"],
            capture_output=True,
            text=True,
            check=True,
        )
        if not diff_stat.stdout.strip():
            print(f"Already up to date (v{old_ver}).")
            return 0

        print(f"Git upgrade plan ({'DRY-RUN' if args.dry_run else 'LIVE'}) from origin/{branch}:")
        print(diff_stat.stdout.strip())
        if args.dry_run:
            print("\nProtected directory `custom/` will not be touched.")
            return 0

        subprocess.run(["git", "-C", skill_dir, "pull", "--ff-only", "origin", branch], check=True)
        new_ver = read_local_version(skill_dir)
        print(f"\nUpgraded OK: v{old_ver} -> v{new_ver} (custom/ preserved)")
        return 0

    # Mode 2: Tarball or local source directory upgrade
    tmp_dir = tempfile.mkdtemp(prefix="life_skill_upgrade_")
    try:
        if args.source_dir:
            src_root = os.path.abspath(args.source_dir)
            if not os.path.isfile(os.path.join(src_root, "SKILL.md")):
                print(f"Error: {src_root} does not contain SKILL.md", file=sys.stderr)
                return 2
        else:
            tar_path = os.path.join(tmp_dir, "upstream.tar.gz")
            if args.tarball_url:
                url = args.tarball_url
            else:
                if not repo:
                    print(
                        "Error: upstream repo is not configured.\n"
                        "Pass --repo <owner>/<repo> or set \"repo\" in skill.json.",
                        file=sys.stderr,
                    )
                    return 2
                url = f"https://github.com/{repo}/archive/refs/heads/{branch}.tar.gz"
            print(f"Downloading {url} ...")
            download_binary(url, tar_path)
            src_root = safe_extract_tarball(tar_path, os.path.join(tmp_dir, "extracted"))

        new_ver = read_local_version(src_root)
        planned = sync_managed_from_dir(src_root, skill_dir, dry_run=True)
        print(f"Upgrade plan ({'DRY-RUN' if args.dry_run else 'LIVE'}): v{old_ver} -> v{new_ver}")
        for line in planned:
            print(f"  {line}")
        print("Protected directory `custom/` will NOT be overwritten.")

        if args.dry_run:
            return 0

        snap_dir = snapshot_managed(skill_dir, old_ver)
        sync_managed_from_dir(src_root, skill_dir, dry_run=False)
        print(f"\nBackup saved : {snap_dir}")
        print(f"Upgraded OK  : v{old_ver} -> v{new_ver} (custom/ preserved)")
        return 0
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Subcommand: rollback
# ---------------------------------------------------------------------------
def cmd_rollback(args: argparse.Namespace) -> int:
    skill_dir = os.path.abspath(args.skill_dir)
    if is_git_install(skill_dir) and not os.path.isdir(os.path.join(skill_dir, ".backup")):
        print(
            "This is a Git installation without tarball snapshots.\n"
            f"Run `git -C {skill_dir} log --oneline -n 5` and `git -C {skill_dir} reset --hard <commit>` to roll back."
        )
        return 0

    backup_root = os.path.join(skill_dir, ".backup")
    if not os.path.isdir(backup_root):
        print("Error: no `.backup/` snapshots found.", file=sys.stderr)
        return 1

    snaps = sorted(
        d for d in os.listdir(backup_root) if os.path.isdir(os.path.join(backup_root, d))
    )
    if not snaps:
        print("Error: no backup snapshots available.", file=sys.stderr)
        return 1

    latest = os.path.join(backup_root, snaps[-1])
    cur_ver = read_local_version(skill_dir)
    target_ver = read_local_version(latest)
    print(f"Restoring snapshot: {snaps[-1]} (v{cur_ver} -> v{target_ver})")
    if args.dry_run:
        print("(DRY-RUN) No files modified.")
        return 0

    sync_managed_from_dir(latest, skill_dir, dry_run=False)
    print(f"Rollback OK: restored v{target_ver} (custom/ preserved).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Check, upgrade, and roll back the `life` Agent Skill.")
    p.add_argument("--skill-dir", default=DEFAULT_SKILL_DIR, help="Path to installed life skill directory")
    p.add_argument("--repo", help="Upstream GitHub repo in 'owner/repo' format (overrides skill.json & git origin)")
    p.add_argument("--branch", help="Upstream branch name (default: skill.json branch or 'main')")

    sub = p.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("status", help="Show local version, install mode, and installed modules")
    p_st.set_defaults(func=cmd_status)

    p_ck = sub.add_parser("check", help="Check upstream version without modifying files")
    p_ck.add_argument("--source-dir", help="Optional local upstream directory (for testing/offline checks)")
    p_ck.set_defaults(func=cmd_check)

    p_up = sub.add_parser("upgrade", help="Upgrade managed skill files while preserving custom/")
    p_up.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    p_up.add_argument("--tarball-url", help="Optional custom tar.gz URL (e.g. a release archive or mirror)")
    p_up.add_argument("--source-dir", help="Optional local upstream directory (for testing/offline upgrades)")
    p_up.set_defaults(func=cmd_upgrade)

    p_rb = sub.add_parser("rollback", help="Restore the latest pre-upgrade backup snapshot")
    p_rb.add_argument("--dry-run", action="store_true", help="Preview rollback without modifying files")
    p_rb.set_defaults(func=cmd_rollback)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
