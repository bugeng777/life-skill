#!/usr/bin/env python3
"""Conservative, offline PNG recompression without changing decoded image data."""
import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_FILE = 64 * 1024 * 1024
MAX_RAW = 128 * 1024 * 1024
# Known metadata whose interpretation does not depend on IDAT chunk boundaries
# or the compressor's representation of the same filtered scanlines.
KNOWN_CHUNKS = set(
    b"IHDR PLTE IDAT IEND cHRM gAMA iCCP sBIT sRGB cICP mDCV cLLI "
    b"tRNS bKGD hIST pHYs sPLT eXIf tIME iTXt tEXt zTXt".split()
)
ANIMATION = {b"acTL", b"fcTL", b"fdAT"}


class KeepOriginal(ValueError):
    """The safe path is to leave this file alone."""


def png_chunk(kind, payload):
    crc = zlib.crc32(payload, zlib.crc32(kind))
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def parse_png(original):
    chunks = []
    cursor = len(SIGNATURE)
    while cursor + 12 <= len(original):
        if len(chunks) >= 100_000:
            raise KeepOriginal("PNG chunk count exceeds the validation limit")
        start = cursor
        length, kind = struct.unpack_from(">I4s", original, cursor)
        cursor += 12 + length
        if length > 0x7fffffff or cursor > len(original):
            raise KeepOriginal("invalid PNG chunk length")
        body = original[start + 8 : cursor - 4]
        crc = struct.unpack_from(">I", original, cursor - 4)[0]
        if crc != zlib.crc32(body, zlib.crc32(kind)):
            raise KeepOriginal("invalid PNG checksum")
        # Leave animations and PNGs carrying unknown chunks alone, including
        # vendor extensions that may encode gain maps, signatures or offsets.
        if kind in ANIMATION:
            raise KeepOriginal("animated PNG: unchanged")
        if kind not in KNOWN_CHUNKS:
            raise KeepOriginal("PNG contains an unrecognized chunk: unchanged")
        chunks.append((kind, body, start, cursor))
        if kind == b"IEND":
            if length or cursor != len(original):
                raise KeepOriginal("PNG has invalid or trailing data: unchanged")
            return chunks
    raise KeepOriginal("missing PNG end chunk")


def png_rows(header):
    if len(header) != 13:
        raise KeepOriginal("invalid PNG header")
    width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", header)
    specs = {
        0: (1, (1, 2, 4, 8, 16)),
        2: (3, (8, 16)),
        3: (1, (1, 2, 4, 8)),
        4: (2, (8, 16)),
        6: (4, (8, 16)),
    }
    if not (0 < width <= 0x7fffffff and 0 < height <= 0x7fffffff):
        raise KeepOriginal("invalid PNG dimensions")
    if color not in specs or depth not in specs[color][1] or comp or filt or interlace not in (0, 1):
        raise KeepOriginal("unsupported PNG header")
    bits = depth * specs[color][0]
    passes = (
        ((0, 0, 1, 1),)
        if interlace == 0
        else ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
              (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    )
    rows = []
    for x, y, dx, dy in passes:
        w = max(0, (width - x + dx - 1) // dx)
        h = max(0, (height - y + dy - 1) // dy)
        if w and h:
            rows.append((1 + (w * bits + 7) // 8, h))
    return width, height, rows


def recompress(original):
    if not original.startswith(SIGNATURE):
        raise KeepOriginal("this lossless tool only rewrites standard still PNG")
    chunks = parse_png(original)
    kinds = [entry[0] for entry in chunks]
    if kinds[0] != b"IHDR" or kinds.count(b"IHDR") != 1 or b"IDAT" not in kinds:
        raise KeepOriginal("invalid PNG chunk structure")
    width, height, rows = png_rows(chunks[0][1])
    first = kinds.index(b"IDAT")
    count = kinds.count(b"IDAT")
    last = first + count - 1
    if kinds[first : last + 1] != [b"IDAT"] * count:
        raise KeepOriginal("noncontiguous PNG image data")
    stream = b"".join(item[1] for item in chunks[first : last + 1])
    size = sum(stride * height for stride, height in rows)
    if size > MAX_RAW:
        raise KeepOriginal("decoded PNG exceeds the lossless validation limit")
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(stream, size + 1)
    except zlib.error as exc:
        raise KeepOriginal("invalid PNG image stream") from exc
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or len(raw) != size:
        raise KeepOriginal("PNG image data length does not match its header")
    offset = 0
    for stride, height_rows in rows:
        end = offset + stride * height_rows
        if any(v > 4 for v in raw[offset:end:stride]):
            raise KeepOriginal("invalid PNG scanline filter")
        offset = end
    encoded = zlib.compress(raw, level=9)
    if len(encoded) + 12 >= chunks[last][3] - chunks[first][2]:
        raise KeepOriginal("lossless recompression did not make the file smaller")
    if zlib.decompress(encoded) != raw:
        raise KeepOriginal("recompressed scanlines could not be verified")
    result = (
        original[: chunks[first][2]]
        + png_chunk(b"IDAT", encoded)
        + original[chunks[last][3] :]
    )
    return result, width, height


def write_new(path, data):
    # Exclusive creation avoids overwriting existing outputs and symlinks.
    with path.open("xb") as handle:
        try:
            handle.write(data)
            handle.flush()
        except OSError:
            handle.close()
            path.unlink(missing_ok=True)
            raise


def compress_path(source, output_dir=None, dry_run=False):
    record = {"input": str(source), "status": "kept"}
    if not source.is_file():
        raise OSError("input must be a regular file")
    record["input_bytes"] = source.stat().st_size
    if source.suffix.lower() != ".png":
        return dict(record, reason="format not supported in lossless mode: unchanged")
    if record["input_bytes"] > MAX_FILE:
        return dict(record, reason="input exceeds the lossless validation limit")
    with source.open("rb") as handle:
        original = handle.read(MAX_FILE + 1)
    record["input_bytes"] = len(original)
    if len(original) > MAX_FILE:
        return dict(record, reason="input exceeds the lossless validation limit")
    try:
        result, width, height = recompress(original)
    except KeepOriginal as exc:
        return dict(record, reason=str(exc))
    target = (output_dir or source.parent) / (source.stem + ".compressed.png")
    record.update(output=str(target), output_bytes=len(result), width=width, height=height)
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"output already exists: {target}")
    if not dry_run:
        write_new(target, result)
    record["status"] = "dry-run" if dry_run else "compressed"
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="input image paths; originals are never edited")
    parser.add_argument("--output-dir", type=Path, help="existing destination; defaults beside each input")
    parser.add_argument("--dry-run", action="store_true", help="compute eligible savings without writing files")
    args = parser.parse_args(argv)
    if args.output_dir and not args.output_dir.is_dir():
        parser.error("--output-dir must be an existing directory")
    failed = False
    for source in args.inputs:
        try:
            result = compress_path(source, args.output_dir, args.dry_run)
        except OSError as exc:
            failed = True
            result = {"input": str(source), "status": "error", "reason": str(exc)}
        print(json.dumps(result, ensure_ascii=True))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
