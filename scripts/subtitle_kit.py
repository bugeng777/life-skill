#!/usr/bin/env python3
"""
Reusable anime/video subtitle toolkit for the `life` skill:
  - audit        : Scan directories for video files, external subs, embedded subs, and chapters
  - inspect      : Inspect subtitle encoding, resolution, styles, timestamps, and sample lines
  - compare      : Compare two ASS files to detect constant time offsets (e.g. BD vs DVDRip)
  - prep         : Normalize encoding (UTF-8 BOM), shift timestamps, clean dividers, export clean SRT
  - match        : Pair external subtitle files to video files by episode number (with --dry-run)
  - mux          : Losslessly mux ASS/SRT subtitles into MKV via ffmpeg with ffprobe verification
  - prefix-order : Add [01]/[02]... viewing-order prefixes to videos and paired external subtitles
"""

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m2ts", ".mov", ".flv", ".wmv"}
SUB_EXTS = {".ass", ".srt", ".ssa", ".sup", ".sub", ".idx", ".vtt"}
TEXT_SUB_EXTS = {".ass", ".srt", ".ssa", ".vtt"}

NON_CHINESE_STYLE_RE = re.compile(
    r"^(?:"
    r"(?:OP|ED|IN)?[-_ ]?(?:JP|JAP|JPN|EN|ENG|ROMAJI|OTHER)(?:[-_ ].*|\d+)?|"
    r"(?:歌词|副本歌词)[-_ ]?日|"
    r"EL"
    r")$",
    re.IGNORECASE,
)


def find_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for candidate in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", f"/usr/bin/{name}"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError(f"Required binary '{name}' not found in PATH or /opt/homebrew/bin.")


def read_text_auto(path: str) -> Tuple[str, str]:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-16", "utf-8", "gb18030", "big5"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(replace)"


def parse_ass_time(t: str) -> float:
    h, m, s = t.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fmt_ass_time(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    cs = int(round(sec * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def parse_srt_time(t: str) -> float:
    h, m, s_ms = t.strip().replace(".", ",").split(":")
    s, ms = s_ms.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def fmt_srt_time(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    ms = int(round(sec * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, rem = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def ffprobe_json(path: str, extra_args: List[str]) -> Dict:
    ffprobe = find_bin("ffprobe")
    proc = subprocess.run(
        [ffprobe, "-v", "error", *extra_args, "-of", "json", path],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"ffprobe failed on {path}")
    return json.loads(proc.stdout or "{}")


def get_embedded_subs(video_path: str) -> List[str]:
    try:
        data = ffprobe_json(
            video_path,
            ["-select_streams", "s", "-show_entries", "stream=index,codec_name:stream_tags=language,title"],
        )
    except Exception as exc:
        return [f"ERROR:{exc}"]
    result = []
    for s in data.get("streams", []):
        tags = s.get("tags") or {}
        lang = tags.get("language", "?")
        title = tags.get("title", "")
        codec = s.get("codec_name", "?")
        result.append(f"{codec}({lang}{':' + title if title else ''})")
    return result


# ---------------------------------------------------------------------------
# Subcommand: audit
# ---------------------------------------------------------------------------
def cmd_audit(args: argparse.Namespace) -> int:
    root = os.path.abspath(args.directory)
    if not os.path.isdir(root):
        print(f"Error: directory not found: {root}", file=sys.stderr)
        return 2

    pat = re.compile(args.pattern) if args.pattern else None
    dirs_to_scan: List[str] = []
    base_depth = root.rstrip(os.sep).count(os.sep)

    for cur, subdirs, _files in os.walk(root):
        subdirs.sort()
        depth = cur.rstrip(os.sep).count(os.sep) - base_depth
        if depth >= args.max_depth:
            subdirs[:] = []
        dirs_to_scan.append(cur)

    total_vids = 0
    total_missing = 0
    total_ext_only = 0
    total_unmatched_subs = 0

    for d in dirs_to_scan:
        entries = sorted(f for f in os.listdir(d) if not f.startswith("."))
        vids = [f for f in entries if os.path.splitext(f)[1].lower() in VIDEO_EXTS]
        subs = [f for f in entries if os.path.splitext(f)[1].lower() in SUB_EXTS]
        if not vids and not subs:
            continue

        rel_dir = os.path.relpath(d, root)
        print(f"\n=== {rel_dir} (videos={len(vids)}, ext_subs={len(subs)}) ===")

        vid_stems = {os.path.splitext(v)[0]: v for v in vids}
        matched_subs = set()

        for v in vids:
            if pat and not pat.search(v):
                continue
            total_vids += 1
            stem = os.path.splitext(v)[0]
            ext_for_v = []
            for s in subs:
                if s.startswith(stem + "."):
                    ext_for_v.append(s[len(stem):])
                    matched_subs.add(s)

            v_path = os.path.join(d, v)
            emb = [] if args.no_probe else get_embedded_subs(v_path)

            if not ext_for_v and not emb:
                status = "MISSING"
                total_missing += 1
            elif ext_for_v and not emb:
                status = "EXT_ONLY"
                total_ext_only += 1
            elif not ext_for_v and emb:
                status = "EMB_ONLY"
            else:
                status = "COMPLETE"

            print(f"  [{status:8s}] {v} | ext={ext_for_v} | emb={emb}")

            if args.chapters and not args.no_probe:
                try:
                    info = ffprobe_json(v_path, ["-show_format", "-show_chapters"])
                    dur = info.get("format", {}).get("duration")
                    print(f"             duration={dur}s")
                    for ch in info.get("chapters", []):
                        ctitle = (ch.get("tags") or {}).get("title", "")
                        print(f"             chapter: {ch.get('start_time')} -> {ch.get('end_time')} ({ctitle})")
                except Exception as exc:
                    print(f"             chapters error: {exc}")

        unmatched = [s for s in subs if s not in matched_subs]
        if unmatched:
            total_unmatched_subs += len(unmatched)
            print(f"  [UNMATCHED EXTERNAL SUBS ({len(unmatched)})]:")
            for s in unmatched:
                print(f"    - {s}")

    print(
        f"\nSummary: scanned_videos={total_vids}, missing={total_missing}, "
        f"ext_only={total_ext_only}, unmatched_ext_subs={total_unmatched_subs}"
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: inspect
# ---------------------------------------------------------------------------
def cmd_inspect(args: argparse.Namespace) -> int:
    for path in args.files:
        if not os.path.isfile(path):
            print(f"=== {path} (NOT FOUND) ===")
            continue
        text, enc = read_text_auto(path)
        ext = os.path.splitext(path)[1].lower()
        lines = text.splitlines()

        if ext in (".ass", ".ssa"):
            meta = [l for l in lines if l.startswith(("Title:", "PlayResX:", "PlayResY:"))]
            dlgs = [l for l in lines if l.startswith("Dialogue:")]
            print(f"\n=== {os.path.basename(path)} ({enc}, dialogues={len(dlgs)}, {meta}) ===")
            styles: Dict[str, List[Tuple[float, str, str, str]]] = collections.defaultdict(list)
            for l in dlgs:
                parts = l.split(",", 9)
                if len(parts) < 10:
                    continue
                st_s, en_s, sty, body = parts[1].strip(), parts[2].strip(), parts[3].strip(), parts[9]
                try:
                    st = parse_ass_time(st_s)
                    en = parse_ass_time(en_s)
                except Exception:
                    continue
                if en <= st or "====" in body:
                    continue
                styles[sty].append((st, st_s, en_s, body[:60]))
            for sty, vals in styles.items():
                vals.sort(key=lambda x: x[0])
                print(
                    f"  style={sty:16s} cnt={len(vals):4d} "
                    f"min={vals[0][1]} max={vals[-1][2]} | first={vals[0][3]}"
                )
        else:
            print(f"\n=== {os.path.basename(path)} ({enc}, lines={len(lines)}) ===")
            for l in lines[:12]:
                print(" ", l[:120])
            if len(lines) > 20:
                print("  ...")
                for l in lines[-6:]:
                    print(" ", l[:120])
    return 0


# ---------------------------------------------------------------------------
# Subcommand: compare
# ---------------------------------------------------------------------------
def cmd_compare(args: argparse.Namespace) -> int:
    t1, _ = read_text_auto(args.file_a)
    t2, _ = read_text_auto(args.file_b)
    l1 = [l for l in t1.splitlines() if l.startswith("Dialogue:")]
    l2 = [l for l in t2.splitlines() if l.startswith("Dialogue:")]
    print(f"A: {os.path.basename(args.file_a)} ({len(l1)} dialogues)")
    print(f"B: {os.path.basename(args.file_b)} ({len(l2)} dialogues)")

    diffs: Dict[float, int] = collections.Counter()
    for a, b in zip(l1, l2):
        pa, pb = a.split(",", 9), b.split(",", 9)
        if len(pa) < 10 or len(pb) < 10:
            continue
        try:
            dt = round(parse_ass_time(pa[1]) - parse_ass_time(pb[1]), 2)
        except Exception:
            continue
        diffs[dt] += 1

    print("Top start-time offsets (A - B in seconds):")
    for dt, cnt in diffs.most_common(10):
        print(f"  {dt:+.2f}s : {cnt} lines")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: prep
# ---------------------------------------------------------------------------
def shift_and_clean_ass(
    src_path: str,
    dst_path: str,
    offset_sec: float,
    after_sec: float = 0.0,
    scale: float = 1.0,
) -> int:
    text, _ = read_text_auto(src_path)
    out_lines: List[str] = []
    kept_dialogues = 0
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            if len(parts) == 10:
                st = parse_ass_time(parts[1])
                en = parse_ass_time(parts[2])
                body = parts[9]
                if en <= st or "====" in body or (parts[3].strip() == "Default" and not body.strip()):
                    out_lines.append("Comment:" + line[len("Dialogue:"):])
                    continue
                new_st = st * scale
                new_en = en * scale
                if offset_sec != 0.0 and st >= after_sec:
                    new_st += offset_sec
                    new_en += offset_sec
                if new_st != st or new_en != en:
                    parts[1] = fmt_ass_time(new_st)
                    parts[2] = fmt_ass_time(new_en)
                    line = ",".join(parts)
                kept_dialogues += 1
        out_lines.append(line)
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    with open(dst_path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write("\n".join(out_lines) + "\n")
    return kept_dialogues


def shift_srt(
    src_path: str,
    dst_path: str,
    offset_sec: float,
    after_sec: float = 0.0,
    scale: float = 1.0,
) -> int:
    text, _ = read_text_auto(src_path)
    time_re = re.compile(r"^(\d{1,2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{3})(.*)$")
    out_lines: List[str] = []
    cues = 0
    for line in text.splitlines():
        m = time_re.match(line.strip())
        if m:
            st = parse_srt_time(m.group(1))
            en = parse_srt_time(m.group(2))
            new_st = st * scale
            new_en = en * scale
            if offset_sec != 0.0 and st >= after_sec:
                new_st += offset_sec
                new_en += offset_sec
            out_lines.append(f"{fmt_srt_time(new_st)} --> {fmt_srt_time(new_en)}{m.group(3)}")
            cues += 1
        else:
            out_lines.append(line)
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    with open(dst_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(out_lines) + "\n")
    return cues


def ass_to_clean_srt(
    ass_path: str,
    srt_path: str,
    keep_jp: bool = False,
    extra_skip: Optional[set] = None,
    include_only: Optional[set] = None,
) -> int:
    text, _ = read_text_auto(ass_path)
    tag_re = re.compile(r"\{[^}]*\}")
    draw_re = re.compile(r"\\p[1-9]")
    entries: List[Tuple[float, float, str]] = []
    skip_set = extra_skip or set()

    for line in text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) != 10:
            continue
        style = parts[3].strip()
        if include_only and style not in include_only:
            continue
        if style in skip_set:
            continue
        if not keep_jp and NON_CHINESE_STYLE_RE.match(style):
            continue
        body = parts[9]
        if draw_re.search(body):
            continue
        st = parse_ass_time(parts[1])
        en = parse_ass_time(parts[2])
        if en <= st:
            continue
        clean = tag_re.sub("", body)
        clean = clean.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
        if not clean or clean in {"●", "○", "■", "□", "▲", "△"}:
            continue
        entries.append((st, en, clean))

    entries.sort(key=lambda x: (x[0], x[1]))
    os.makedirs(os.path.dirname(os.path.abspath(srt_path)), exist_ok=True)
    with open(srt_path, "w", encoding="utf-8", newline="\r\n") as f:
        for idx, (st, en, body) in enumerate(entries, 1):
            f.write(f"{idx}\n{fmt_srt_time(st)} --> {fmt_srt_time(en)}\n{body}\n\n")
    return len(entries)


def cmd_prep(args: argparse.Namespace) -> int:
    ext = os.path.splitext(args.src)[1].lower()
    if ext in (".ass", ".ssa"):
        cnt = shift_and_clean_ass(args.src, args.dst, args.offset, after_sec=args.after, scale=args.scale)
        print(
            f"Prepared ASS: {args.dst} ({cnt} dialogues, "
            f"offset={args.offset:+.2f}s, after={args.after:.2f}s, scale={args.scale:.5f})"
        )
        if args.srt:
            extra_skip = {s.strip() for s in args.skip_styles.split(",") if s.strip()} if args.skip_styles else set()
            include_only = (
                {s.strip() for s in args.include_styles.split(",") if s.strip()} if args.include_styles else None
            )
            srt_cnt = ass_to_clean_srt(
                args.dst,
                args.srt,
                keep_jp=args.keep_jp,
                extra_skip=extra_skip,
                include_only=include_only,
            )
            print(f"Generated clean SRT: {args.srt} ({srt_cnt} cues)")
    elif ext == ".srt":
        cues = shift_srt(args.src, args.dst, args.offset, after_sec=args.after, scale=args.scale)
        print(
            f"Prepared SRT: {args.dst} ({cues} cues, "
            f"offset={args.offset:+.2f}s, after={args.after:.2f}s, scale={args.scale:.5f})"
        )
    else:
        print(f"Error: unsupported subtitle format '{ext}'", file=sys.stderr)
        return 2
    return 0


# ---------------------------------------------------------------------------
# Subcommand: match
# ---------------------------------------------------------------------------
EP_PATTERNS = [
    re.compile(r"(?:OAD|OVA|SP)[\s._-]*0*(\d+(?:\.\d+)?)", re.IGNORECASE),
    re.compile(r"S\d+E0*(\d+(?:\.\d+)?)", re.IGNORECASE),
    re.compile(r"(?:EP|E)[\s._-]*0*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
    re.compile(r"第\s*0*(\d+(?:\.\d+)?)\s*[话話集回]"),
    re.compile(r"\[0*(\d{1,3}(?:\.\d+)?)(?:v\d+)?\]"),
    re.compile(r"[\s_-]-?\s*0*(\d{1,3}(?:\.\d+)?)(?:v\d+)?(?:\s|\[|\(|$)"),
]


def extract_ep_key(filename: str) -> Optional[str]:
    stem = os.path.splitext(filename)[0]
    # Remove common resolution/codec tokens so 1080/720/264/265 aren't mistaken as episode numbers
    cleaned = re.sub(r"\b(?:1080p|720p|480p|2160p|4k|x264|x265|h264|h265|10bit|ma10p|aac|flac|bdrip|webrip|dvdrip)\b", "", stem, flags=re.IGNORECASE)
    for idx, rx in enumerate(EP_PATTERNS):
        m = rx.search(cleaned)
        if m:
            num = m.group(1)
            prefix = "oad" if idx == 0 and "oad" in m.group(0).lower() else (
                "ova" if idx == 0 and "ova" in m.group(0).lower() else (
                    "sp" if idx == 0 and "sp" in m.group(0).lower() else "ep"
                )
            )
            return f"{prefix}:{num}"
    return None


def detect_lang_tag(filename: str) -> Optional[str]:
    low = filename.lower()
    if any(tok in low for tok in (".chs.", ".sc.", ".gb.", ".zh-hans.", "简体", "简日", "简中")):
        return "chs"
    if any(tok in low for tok in (".cht.", ".tc.", ".big5.", ".zh-hant.", "繁体", "繁體", "繁日", "繁中")):
        return "cht"
    return None


def cmd_match(args: argparse.Namespace) -> int:
    vid_dir = os.path.abspath(args.video_dir)
    sub_dir = os.path.abspath(args.sub_dir)
    vids = sorted(f for f in os.listdir(vid_dir) if not f.startswith(".") and os.path.splitext(f)[1].lower() in VIDEO_EXTS)
    subs = sorted(f for f in os.listdir(sub_dir) if not f.startswith(".") and os.path.splitext(f)[1].lower() in SUB_EXTS)

    vid_by_key: Dict[str, List[str]] = collections.defaultdict(list)
    for v in vids:
        k = extract_ep_key(v)
        if k:
            vid_by_key[k].append(v)

    planned: List[Tuple[str, str]] = []
    unmatched_subs: List[str] = []

    for s in subs:
        k = extract_ep_key(s)
        if not k or len(vid_by_key.get(k, [])) != 1:
            unmatched_subs.append(f"{s} (key={k}, candidates={vid_by_key.get(k, [])})")
            continue
        target_vid = vid_by_key[k][0]
        v_stem = os.path.splitext(target_vid)[0]
        s_ext = os.path.splitext(s)[1].lower()

        if args.no_lang_tag:
            new_name = f"{v_stem}{s_ext}"
        else:
            lang = detect_lang_tag(s) if args.lang == "auto" else args.lang
            new_name = f"{v_stem}.{lang}{s_ext}" if lang else f"{v_stem}{s_ext}"

        src_p = os.path.join(sub_dir, s)
        dst_p = os.path.join(vid_dir, new_name)
        if os.path.abspath(src_p) != os.path.abspath(dst_p):
            planned.append((src_p, dst_p))

    # Check destination collisions
    dst_counts = collections.Counter(d for _, d in planned)
    collisions = [d for d, c in dst_counts.items() if c > 1]
    if collisions:
        print("Error: multiple subtitles map to the same destination filename:", file=sys.stderr)
        for c in collisions:
            print(f"  - {c}", file=sys.stderr)
        return 1

    action = "MOVE" if args.move else "COPY"
    print(f"Planned {len(planned)} {action} operations ({'DRY-RUN' if args.dry_run else 'LIVE'}):")
    for src_p, dst_p in planned:
        print(f"  {os.path.basename(src_p)}  -->  {os.path.basename(dst_p)}")

    if unmatched_subs:
        print(f"\nSkipped/unmatched subtitles ({len(unmatched_subs)}):")
        for u in unmatched_subs:
            print(f"  - {u}")

    if not args.dry_run:
        for src_p, dst_p in planned:
            if args.move:
                shutil.move(src_p, dst_p)
            else:
                shutil.copy2(src_p, dst_p)
        print(f"\nCompleted {len(planned)} operations.")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: mux
# ---------------------------------------------------------------------------
def cmd_mux(args: argparse.Namespace) -> int:
    mkv_path = os.path.abspath(args.mkv)
    if not os.path.isfile(mkv_path):
        print(f"Error: MKV not found: {mkv_path}", file=sys.stderr)
        return 2

    tracks: List[Tuple[str, str, str, str, bool]] = []
    # Tuple: (file_path, codec, lang, title, is_default)
    if args.chs:
        tracks.append((os.path.abspath(args.chs), "copy", "chi", "简体中文 (CHS ASS)", True))
    if args.cht:
        tracks.append((os.path.abspath(args.cht), "copy", "chi", "繁體中文 (CHT ASS)", not bool(args.chs)))
    if args.srt:
        tracks.append((os.path.abspath(args.srt), "srt", "chi", "简体中文 (SRT 通用兼容)", not bool(args.chs or args.cht)))

    if not tracks:
        print("Error: specify at least one of --chs, --cht, --srt.", file=sys.stderr)
        return 2

    for p, *_ in tracks:
        if not os.path.isfile(p):
            print(f"Error: subtitle file not found: {p}", file=sys.stderr)
            return 2

    orig_info = ffprobe_json(mkv_path, ["-show_format", "-show_streams", "-show_chapters"])
    orig_size = os.path.getsize(mkv_path)
    orig_streams = orig_info.get("streams", [])
    orig_vids = [s for s in orig_streams if s.get("codec_type") == "video"]
    orig_auds = [s for s in orig_streams if s.get("codec_type") == "audio"]
    orig_atts = [s for s in orig_streams if s.get("codec_type") == "attachment"]
    orig_subs = [s for s in orig_streams if s.get("codec_type") == "subtitle"]
    orig_chapters = len(orig_info.get("chapters", []))

    if orig_subs and not args.force:
        print(f"Skipping {os.path.basename(mkv_path)}: already has {len(orig_subs)} embedded subtitle stream(s). Use --force to append.")
        return 0

    existing_att_names = {(s.get("tags") or {}).get("filename", "") for s in orig_atts}
    fonts_to_attach: List[Tuple[str, str]] = []
    if args.fonts_dir:
        fdir = os.path.abspath(args.fonts_dir)
        if not os.path.isdir(fdir):
            print(f"Error: fonts directory not found: {fdir}", file=sys.stderr)
            return 2
        for cur, _subdirs, files in os.walk(fdir):
            for fn in sorted(files):
                if fn.startswith("."):
                    continue
                ext = os.path.splitext(fn)[1].lower()
                if ext in (".ttf", ".ttc"):
                    mime = "application/x-truetype-font"
                elif ext == ".otf":
                    mime = "application/vnd.ms-opentype"
                else:
                    continue
                if fn not in existing_att_names:
                    fonts_to_attach.append((os.path.join(cur, fn), mime))
                    existing_att_names.add(fn)

    ffmpeg = find_bin("ffmpeg")
    tmp_mkv = mkv_path[:-4] + ".muxtmp.mkv" if mkv_path.lower().endswith(".mkv") else mkv_path + ".muxtmp.mkv"

    cmd = [ffmpeg, "-y", "-v", "warning", "-i", mkv_path]
    for path, *_ in tracks:
        cmd.extend(["-i", path])

    cmd.extend(["-map", "0"])
    for idx in range(len(tracks)):
        cmd.extend(["-map", f"{idx + 1}:0"])

    cmd.extend(["-c:v", "copy", "-c:a", "copy", "-c:t", "copy"])
    for old_s_idx in range(len(orig_subs)):
        cmd.extend([f"-c:s:{old_s_idx}", "copy"])
    base_sub_idx = len(orig_subs)
    for idx, (_path, codec, lang, title, is_default) in enumerate(tracks):
        s_idx = base_sub_idx + idx
        cmd.extend([f"-c:s:{s_idx}", codec])
        cmd.extend([f"-metadata:s:s:{s_idx}", f"language={lang}"])
        cmd.extend([f"-metadata:s:s:{s_idx}", f"title={title}"])
        cmd.extend([f"-disposition:s:{s_idx}", "default" if is_default else "0"])

    base_att_idx = len(orig_atts)
    for idx, (fpath, mime) in enumerate(fonts_to_attach):
        t_idx = base_att_idx + idx
        cmd.extend(["-attach", fpath, f"-metadata:s:t:{t_idx}", f"mimetype={mime}"])

    cmd.append(tmp_mkv)

    try:
        subprocess.run(cmd, check=True)
        new_info = ffprobe_json(tmp_mkv, ["-show_format", "-show_streams", "-show_chapters"])
        new_size = os.path.getsize(tmp_mkv)
        new_streams = new_info.get("streams", [])
        new_vids = [s for s in new_streams if s.get("codec_type") == "video"]
        new_auds = [s for s in new_streams if s.get("codec_type") == "audio"]
        new_atts = [s for s in new_streams if s.get("codec_type") == "attachment"]
        new_subs = [s for s in new_streams if s.get("codec_type") == "subtitle"]
        new_chapters = len(new_info.get("chapters", []))

        assert len(new_vids) == len(orig_vids), f"Video stream mismatch: {len(new_vids)} vs {len(orig_vids)}"
        assert len(new_auds) == len(orig_auds), f"Audio stream mismatch: {len(new_auds)} vs {len(orig_auds)}"
        assert len(new_atts) == len(orig_atts) + len(fonts_to_attach), (
            f"Attachment mismatch: {len(new_atts)} vs expected {len(orig_atts) + len(fonts_to_attach)}"
        )
        assert len(new_subs) == len(orig_subs) + len(tracks), (
            f"Subtitle count mismatch: {len(new_subs)} vs expected {len(orig_subs) + len(tracks)}"
        )
        assert new_chapters == orig_chapters, f"Chapter count mismatch: {new_chapters} vs {orig_chapters}"
        assert new_size >= orig_size * 0.99, f"Unexpected size shrink: {new_size} vs {orig_size}"

        os.replace(tmp_mkv, mkv_path)
        print(f"Muxed & verified OK: {os.path.basename(mkv_path)}")
        print(
            f"  size: {orig_size} -> {new_size} | chapters: {new_chapters} | "
            f"attachments: {len(new_atts)} (+{len(fonts_to_attach)} fonts)"
        )
        for s in new_subs:
            print(
                f"  sub #{s['index']}: {s.get('codec_name')} "
                f"default={s.get('disposition', {}).get('default')} tags={s.get('tags')}"
            )
        return 0
    except Exception as exc:
        if os.path.exists(tmp_mkv):
            os.remove(tmp_mkv)
        print(f"Error muxing {mkv_path}: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Subcommand: prefix-order
# ---------------------------------------------------------------------------
def cmd_prefix_order(args: argparse.Namespace) -> int:
    target_dir = os.path.abspath(args.directory)
    entries = sorted(f for f in os.listdir(target_dir) if not f.startswith("."))

    if args.dirs:
        targets = [f for f in entries if os.path.isdir(os.path.join(target_dir, f))]
        subs: List[str] = []
    else:
        targets = [f for f in entries if os.path.splitext(f)[1].lower() in VIDEO_EXTS]
        subs = [f for f in entries if os.path.splitext(f)[1].lower() in SUB_EXTS]

    order_map: Dict[str, int] = {}
    if args.map_json:
        raw_map = json.load(open(args.map_json, "r", encoding="utf-8"))
        for item in targets:
            for key, idx in raw_map.items():
                if key in item:
                    order_map[item] = int(idx)
                    break
    elif args.regex:
        rx = re.compile(args.regex)
        for item in targets:
            m = rx.search(item)
            if m:
                order_map[item] = int(m.group(1))
    else:
        print("Error: specify either --regex or --map-json.", file=sys.stderr)
        return 2

    already_prefixed_re = re.compile(r"^\[\d{2,3}\]\s*")
    renames: List[Tuple[str, str]] = []

    for item in targets:
        if already_prefixed_re.match(item):
            print(f"Already prefixed, skipping: {item}")
            continue
        if item not in order_map:
            print(f"No order matched, skipping: {item}")
            continue
        prefix = f"[{order_map[item]:02d}] "
        renames.append((item, prefix + item))
        if not args.dirs:
            stem = os.path.splitext(item)[0]
            for s in subs:
                if s.startswith(stem + ".") and not already_prefixed_re.match(s):
                    renames.append((s, prefix + s))

    print(f"Planned {len(renames)} renames ({'DRY-RUN' if args.dry_run else 'LIVE'}):")
    for old, new in renames:
        print(f"  {old}\n    -> {new}")

    if not args.dry_run:
        for old, new in renames:
            old_p = os.path.join(target_dir, old)
            new_p = os.path.join(target_dir, new)
            if os.path.exists(new_p):
                print(f"Error: target already exists: {new_p}", file=sys.stderr)
                return 1
            os.rename(old_p, new_p)

        if args.dirs:
            final_dirs = sorted(
                f for f in os.listdir(target_dir)
                if not f.startswith(".") and os.path.isdir(os.path.join(target_dir, f))
            )
            print(f"\nVerification: dirs={len(final_dirs)}")
        else:
            final_files = sorted(f for f in os.listdir(target_dir) if not f.startswith("."))
            final_v_stems = {os.path.splitext(f)[0] for f in final_files if os.path.splitext(f)[1].lower() in VIDEO_EXTS}
            final_subs = [f for f in final_files if os.path.splitext(f)[1].lower() in SUB_EXTS]
            unmatched = [s for s in final_subs if not any(s.startswith(vs + ".") for vs in final_v_stems)]
            print(f"\nVerification: videos={len(final_v_stems)}, ext_subs={len(final_subs)}, unmatched={len(unmatched)}")
            if unmatched:
                for u in unmatched:
                    print(f"  UNMATCHED: {u}", file=sys.stderr)
                return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Anime & video subtitle management toolkit.")
    sub = p.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Scan directory for videos, external & embedded subtitles")
    p_audit.add_argument("directory", help="Directory to scan")
    p_audit.add_argument("--max-depth", type=int, default=3, help="Max recursion depth (default: 3)")
    p_audit.add_argument("--chapters", action="store_true", help="Also print video duration and chapters")
    p_audit.add_argument("--pattern", help="Regex filter on video filename")
    p_audit.add_argument("--no-probe", action="store_true", help="Skip ffprobe embedded subtitle checks")
    p_audit.set_defaults(func=cmd_audit)

    p_ins = sub.add_parser("inspect", help="Inspect subtitle encoding, styles, timestamps, and preview lines")
    p_ins.add_argument("files", nargs="+", help="Subtitle file paths")
    p_ins.set_defaults(func=cmd_inspect)

    p_cmp = sub.add_parser("compare", help="Compare start-time offsets between two ASS files")
    p_cmp.add_argument("file_a", help="Reference ASS file (A)")
    p_cmp.add_argument("file_b", help="Candidate ASS file (B)")
    p_cmp.set_defaults(func=cmd_compare)

    p_prep = sub.add_parser("prep", help="Clean encoding/dividers, shift timestamps, optionally export clean SRT")
    p_prep.add_argument("src", help="Source .ass/.ssa/.srt file")
    p_prep.add_argument("dst", help="Destination cleaned file")
    p_prep.add_argument("--offset", type=float, default=0.0, help="Constant time shift in seconds (e.g. +0.56 or -0.09)")
    p_prep.add_argument("--after", type=float, default=0.0, help="Only apply --offset to cues starting at/after this second (for TV/BD split-point fixes)")
    p_prep.add_argument("--scale", type=float, default=1.0, help="Multiply timestamps by scale factor (for FPS drift fixes, e.g. 0.95904)")
    p_prep.add_argument("--srt", help="Also export a clean mobile-compatible SRT to this path (for ASS input)")
    p_prep.add_argument("--keep-jp", action="store_true", help="Keep JP/EN styles when exporting SRT")
    p_prep.add_argument("--skip-styles", help="Extra comma-separated ASS style names to skip in SRT")
    p_prep.add_argument("--include-styles", help="Comma-separated ASS style names to exclusively include in SRT")
    p_prep.set_defaults(func=cmd_prep)

    p_match = sub.add_parser("match", help="Pair external subtitles to videos by episode number")
    p_match.add_argument("video_dir", help="Directory containing video files")
    p_match.add_argument("sub_dir", help="Directory containing subtitle files")
    p_match.add_argument("--lang", choices=["auto", "chs", "cht"], default="auto", help="Language suffix detection mode")
    p_match.add_argument("--no-lang-tag", action="store_true", help="Use exact <video_stem>.<ext> without .chs/.cht")
    p_match.add_argument("--move", action="store_true", help="Move instead of copy")
    p_match.add_argument("--dry-run", action="store_true", help="Preview mapping without modifying files")
    p_match.set_defaults(func=cmd_match)

    p_mux = sub.add_parser("mux", help="Losslessly mux subtitles (and optional fonts) into an MKV with ffprobe verification")
    p_mux.add_argument("mkv", help="Target .mkv video file")
    p_mux.add_argument("--chs", help="Simplified Chinese ASS file (marked default)")
    p_mux.add_argument("--cht", help="Traditional Chinese ASS file")
    p_mux.add_argument("--srt", help="Clean Simplified Chinese SRT file for mobile compatibility")
    p_mux.add_argument("--fonts-dir", help="Optional directory of .ttf/.otf/.ttc fonts to attach into the MKV")
    p_mux.add_argument("--force", action="store_true", help="Mux even if MKV already has embedded subtitle streams")
    p_mux.set_defaults(func=cmd_mux)

    p_pre = sub.add_parser("prefix-order", help="Add [01]/[02]... viewing order prefix to videos+subs or subdirectories")
    p_pre.add_argument("directory", help="Target directory")
    p_pre.add_argument("--dirs", action="store_true", help="Prefix immediate subdirectories (e.g. seasons/OADs) instead of files")
    p_pre.add_argument("--regex", help="Regex with 1 capture group yielding the integer order (e.g. '\\[OAD(\\d{2})\\(')")
    p_pre.add_argument("--map-json", help="JSON file mapping filename/folder substring -> integer order")
    p_pre.add_argument("--dry-run", action="store_true", help="Preview renames without modifying files")
    p_pre.set_defaults(func=cmd_prefix_order)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
