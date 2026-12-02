#!/usr/bin/env python3
"""
Search, browse, and download anime/movie subtitles from the open-source
GitHub repository `foxofice/sub_share` without needing a GitHub API token.

Uses GitHub's web JSON route (`Accept: application/json`) to avoid anonymous
REST API 403 rate limits, and downloads files directly from
`raw.githubusercontent.com`.
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

REPO_OWNER = "foxofice"
REPO_NAME = "sub_share"
BRANCH = "master"

JSON_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "application/json",
}
RAW_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
}


def encode_repo_path(path: str) -> str:
    clean = path.strip("/")
    return "/".join(urllib.parse.quote(seg, safe="") for seg in clean.split("/") if seg)


def raw_url_for(repo_path: str) -> str:
    return f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/{encode_repo_path(repo_path)}"


def get_tree(repo_path: str, retries: int = 4, timeout: int = 25) -> List[Dict[str, Any]]:
    encoded = encode_repo_path(repo_path)
    url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/tree/{BRANCH}/{encoded}"
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=JSON_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            payload = data.get("payload", {})
            for key in ("codeViewTreeRoute", "codeViewRepoRoute"):
                if key in payload and "tree" in payload[key]:
                    return payload[key]["tree"].get("items", [])
            return payload.get("tree", {}).get("items", [])
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    print(f"[WARN] Failed to fetch tree '{repo_path}': {last_err}", file=sys.stderr, flush=True)
    return []


def parse_years(years_arg: Optional[str]) -> List[str]:
    if not years_arg or years_arg.strip().lower() == "all":
        items = get_tree("subs_list/animation")
        return sorted(
            it["name"]
            for it in items
            if it.get("contentType") == "directory" and it.get("name", "").isdigit()
        )
    result: List[str] = []
    for token in years_arg.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            start_s, end_s = token.split("-", 1)
            start, end = int(start_s.strip()), int(end_s.strip())
            result.extend(str(y) for y in range(start, end + 1))
        else:
            result.append(token)
    return sorted(set(result))


def matches_keywords(name: str, keywords: List[str]) -> bool:
    low = name.lower()
    return any(k in low for k in keywords)


def cmd_search(args: argparse.Namespace) -> int:
    keywords = [k.strip().lower() for k in args.query.split(",") if k.strip()]
    if not keywords:
        print("Error: --query must contain at least one keyword.", file=sys.stderr)
        return 2

    matches: List[Dict[str, str]] = []
    if args.category == "movie":
        items = get_tree("subs_list/movie")
        print(f"movie: {len(items)} items scanned", flush=True)
        for it in items:
            if matches_keywords(it.get("name", ""), keywords):
                matches.append({"scope": "movie", "type": it["contentType"], "path": it["path"]})
    else:
        years = parse_years(args.years)
        for year in years:
            items = get_tree(f"subs_list/animation/{year}")
            print(f"animation/{year}: {len(items)} items scanned", flush=True)
            for it in items:
                if matches_keywords(it.get("name", ""), keywords):
                    matches.append({"scope": year, "type": it["contentType"], "path": it["path"]})

    if args.json:
        print(json.dumps(matches, ensure_ascii=False, indent=2))
    else:
        print(f"\n=== Matches ({len(matches)}) ===")
        for m in matches:
            print(f"  [{m['scope']}] ({m['type']}) {m['path']}")
    return 0


def walk_dir(repo_path: str, max_depth: int, depth: int = 0, out: Optional[List[Dict[str, Any]]] = None) -> None:
    items = get_tree(repo_path)
    for it in items:
        ctype = it.get("contentType", "file")
        path = it.get("path", "")
        name = it.get("name", "")
        url = raw_url_for(path) if ctype == "file" else ""
        if out is not None:
            out.append({"type": ctype, "name": name, "path": path, "raw_url": url})
        else:
            suffix = f" | {url}" if ctype == "file" else ""
            print(f"{'  ' * depth}{ctype}: {name}{suffix}", flush=True)
        if ctype == "directory" and depth < max_depth:
            walk_dir(path, max_depth, depth + 1, out)


def cmd_tree(args: argparse.Namespace) -> int:
    if args.json:
        out: List[Dict[str, Any]] = []
        walk_dir(args.path, args.max_depth, 0, out)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"DIR: {args.path}", flush=True)
        walk_dir(args.path, args.max_depth, 1, None)
    return 0


def download_file(url: str, dst_path: str, retries: int = 4, timeout: int = 30) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=RAW_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            with open(dst_path, "wb") as f:
                f.write(data)
            return len(data)
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed downloading {url}: {last_err}")


def cmd_download(args: argparse.Namespace) -> int:
    os.makedirs(args.out, exist_ok=True)
    targets: List[tuple] = []

    for repo_path in args.paths or []:
        clean = repo_path.strip("/")
        rel = clean if args.preserve_tree else os.path.basename(clean)
        targets.append((raw_url_for(clean), os.path.join(args.out, rel)))

    for url in args.urls or []:
        parsed = urllib.parse.urlparse(url)
        fname = urllib.parse.unquote(os.path.basename(parsed.path)) or "downloaded_file"
        targets.append((url, os.path.join(args.out, fname)))

    if not targets:
        print("Error: provide at least one --paths or --urls entry.", file=sys.stderr)
        return 2

    failures = 0
    for url, dst in targets:
        try:
            size = download_file(url, dst)
            print(f"OK   {dst} ({size} bytes)", flush=True)
        except Exception as exc:
            failures += 1
            print(f"ERR  {dst}: {exc}", file=sys.stderr, flush=True)
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Search and download open-source anime subtitles from foxofice/sub_share."
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search anime/movie subtitle folders by keywords")
    p_search.add_argument("--query", required=True, help="Comma-separated keywords (e.g. '进击的巨人,Shingeki')")
    p_search.add_argument("--years", default="all", help="Year list or range, e.g. '2013,2014' or '2018-2023' or 'all'")
    p_search.add_argument("--category", choices=["animation", "movie"], default="animation")
    p_search.add_argument("--json", action="store_true", help="Output JSON")
    p_search.set_defaults(func=cmd_search)

    p_tree = sub.add_parser("tree", help="Recursively list files and raw URLs inside a matched repo path")
    p_tree.add_argument("path", help="Repo path, e.g. 'subs_list/animation/2014/(2014.9.28)进击的巨人 OAD'")
    p_tree.add_argument("--max-depth", type=int, default=4, help="Maximum directory recursion depth")
    p_tree.add_argument("--json", action="store_true", help="Output JSON")
    p_tree.set_defaults(func=cmd_tree)

    p_dl = sub.add_parser("download", help="Download specific subtitle files from sub_share or raw URLs")
    p_dl.add_argument("--out", required=True, help="Local destination directory")
    p_dl.add_argument("--paths", nargs="+", help="One or more repo-relative file paths")
    p_dl.add_argument("--urls", nargs="+", help="One or more direct raw URLs")
    p_dl.add_argument("--preserve-tree", action="store_true", help="Keep repo subdirectory layout under --out")
    p_dl.set_defaults(func=cmd_download)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
