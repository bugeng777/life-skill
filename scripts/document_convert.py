#!/usr/bin/env python3
"""Convert PDF and Word locally, preserving the source and never overwriting."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree


class ConversionError(Exception):
    pass


def run(command, timeout):
    try:
        subprocess.run(command, check=True, timeout=timeout, capture_output=True)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(f"{Path(command[0]).name} timed out.") from exc
    except subprocess.CalledProcessError as exc:
        raise ConversionError(f"{Path(command[0]).name} failed (exit {exc.returncode}); "
                              "check file integrity, fonts or OCR languages.") from exc


def tool(*names):
    for name in names:
        value = shutil.which(name)
        if value:
            return value
    raise ConversionError(f"Local dependency missing: {' / '.join(names)}.")


def check_pdf(path):
    with path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ConversionError("Expected a PDF file, not just a .pdf suffix.")


def pdf_text(path):
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError as exc:
            raise ConversionError("Install PyMuPDF locally to read the PDF.") from exc
    with fitz.open(str(path)) as doc:
        if doc.needs_pass:
            raise ConversionError("PDF is encrypted. Request an authorized unlocked copy.")
        pages, likely_scans = [], []
        for number, page in enumerate(doc, 1):
            text = page.get_text("text", sort=True).strip()
            pages.append(text)
            if not text and page.get_image_info():
                likely_scans.append(number)
        return pages, likely_scans


def check_docx(path, editable=False):
    try:
        with ZipFile(path) as archive:
            if "word/document.xml" not in archive.namelist():
                raise ConversionError("Expected a Word DOCX package.")
            if editable:
                info = archive.getinfo("word/document.xml")
                if info.file_size > 64 * 1024 * 1024:
                    raise ConversionError("Converted DOCX XML is too large to verify.")
                root = ElementTree.fromstring(archive.read(info))
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                if not any((node.text or "").strip() for node in root.iter(ns + "t")):
                    raise ConversionError("Converted DOCX contains no editable text.")
    except (BadZipFile, ElementTree.ParseError) as exc:
        raise ConversionError("Invalid DOCX container.") from exc


def write_new(source, target):
    # Exclusive creation also refuses a symlink or concurrently created output.
    created = False
    try:
        with target.open("xb") as out:
            created = True
            with source.open("rb") as data:
                shutil.copyfileobj(data, out)
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def pdf_to_docx(source, staged, work, text_only, ocr_lang):
    check_pdf(source)
    pages, scans = pdf_text(source)
    if ocr_lang and (scans or not any(pages)):
        searchable = work / "ocr.pdf"
        run([tool("ocrmypdf"), "--skip-text", "--output-type", "pdf",
             "--optimize", "0", "-l", ocr_lang, str(source), str(searchable)], 900)
        source = searchable
        pages, scans = pdf_text(source)
    if scans or not any(pages):
        detail = f" Likely scanned pages: {', '.join(map(str, scans[:20]))}." if scans else ""
        raise ConversionError("No usable text on one or more pages." + detail
                              + " Inspect the pages or allow local OCR; no DOCX written.")
    if text_only:
        try:
            from docx import Document
        except ImportError as exc:
            raise ConversionError("--text-only requires python-docx.") from exc
        output = Document()
        for index, page in enumerate(pages):
            if index:
                output.add_page_break()
            for line in page.splitlines():
                output.add_paragraph(line)
        output.save(staged)
    else:
        try:
            from pdf2docx import Converter
        except ImportError as exc:
            raise ConversionError("Install pdf2docx locally for layout reconstruction, "
                                  "or explicitly choose --text-only if plain editable text is enough.") from exc
        converter = Converter(str(source))
        try:
            converter.convert(str(staged))
        finally:
            converter.close()
    check_docx(staged, editable=True)


def word_to_pdf(source, staged, work):
    if source.suffix.lower() == ".docx":
        check_docx(source)
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if not binary:
        binary = str(mac) if mac.is_file() else tool("soffice", "libreoffice")
    export = work / "export"
    export.mkdir()
    run([binary, f"-env:UserInstallation={(work / 'lo-profile').as_uri()}",
         "--headless", "--convert-to", "pdf:writer_pdf_Export",
         "--outdir", str(export), str(source)], 180)
    produced = export / (source.stem + ".pdf")
    check_pdf(produced)
    produced.replace(staged)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--text-only", action="store_true",
                        help="PDF to DOCX: keep editable text, not tables or layout")
    parser.add_argument("--ocr-lang", metavar="LANG",
                        help="PDF to DOCX: explicitly allow local OCR, e.g. chi_sim+eng")
    args = parser.parse_args(argv)
    source = args.source.absolute()
    target = args.output.absolute()
    pair = (source.suffix.lower(), target.suffix.lower())
    pdf_direction = pair == (".pdf", ".docx")
    if not pdf_direction and pair not in {(".docx", ".pdf"), (".doc", ".pdf")}:
        parser.error("use .pdf -> .docx, or .doc/.docx -> .pdf")
    if not pdf_direction and (args.text_only or args.ocr_lang):
        parser.error("--text-only and --ocr-lang only apply to PDF to DOCX")
    if args.ocr_lang and not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", args.ocr_lang):
        parser.error("invalid --ocr-lang; use codes such as chi_sim+eng")
    try:
        if not source.is_file():
            raise ConversionError("Input file is missing or not a regular file.")
        if os.path.lexists(target):
            raise ConversionError("Output already exists; choose a new path.")
        if not target.parent.is_dir():
            raise ConversionError("Output folder does not exist.")
        with tempfile.TemporaryDirectory(prefix="life-doc-") as temp:
            work = Path(temp).resolve()
            staged = work / ("converted" + pair[1])
            if pdf_direction:
                pdf_to_docx(source, staged, work, args.text_only, args.ocr_lang)
            else:
                word_to_pdf(source, staged, work)
            write_new(staged, target)
    except (ConversionError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Conversion failed: {exc}\n")
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
