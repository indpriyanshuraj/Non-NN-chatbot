"""Lightweight local document extractors with RAM/disk budget guards.

- `.docx`: built-in pure-Python stdlib (`zipfile` + `xml.etree.ElementTree`), zero external deps.
- `.pdf` / OCR images: optional local tools (`pdftotext` / `pypdf` / `tesseract`) only if installed;
  otherwise returns an honest unavailable result without adding heavyweight or neural deps.
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCX_XML_BYTES = 2 * 1024 * 1024  # 2 MB zip-bomb guard
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"})


@dataclass(frozen=True)
class ExtractedDocument:
    ok: bool
    text: str
    extractor: str
    error: str = ""


def extractor_status() -> dict[str, Any]:
    has_pdftotext = shutil.which("pdftotext") is not None
    has_pypdf = importlib.util.find_spec("pypdf") is not None
    has_tesseract = shutil.which("tesseract") is not None
    return {
        "text": {"available": True, "backend": "utf8_stdlib"},
        "docx": {"available": True, "backend": "zipfile_xml_stdlib"},
        "pdf": {
            "available": has_pdftotext or has_pypdf,
            "backend": "pdftotext" if has_pdftotext else ("pypdf" if has_pypdf else "none (optional)"),
        },
        "ocr": {
            "available": has_tesseract,
            "backend": "tesseract" if has_tesseract else "none (optional)",
        },
    }


def extract_docx_bytes(data: bytes, *, max_uncompressed_bytes: int = _MAX_DOCX_XML_BYTES) -> ExtractedDocument:
    """Extract paragraph text from a .docx OOXML zip archive using stdlib only."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "word/document.xml" not in zf.namelist():
                return ExtractedDocument(
                    ok=False,
                    text="",
                    extractor="docx_stdlib",
                    error="Invalid .docx archive (missing word/document.xml).",
                )
            info = zf.getinfo("word/document.xml")
            if info.file_size > max_uncompressed_bytes:
                return ExtractedDocument(
                    ok=False,
                    text="",
                    extractor="docx_stdlib",
                    error=f".docx document XML exceeds {max_uncompressed_bytes // 1024} KB safety cap.",
                )
            raw_xml = zf.read("word/document.xml")
            if len(raw_xml) > max_uncompressed_bytes:
                return ExtractedDocument(
                    ok=False,
                    text="",
                    extractor="docx_stdlib",
                    error=".docx expanded XML exceeds safety cap.",
                )
    except (zipfile.BadZipFile, OSError, KeyError) as exc:
        return ExtractedDocument(ok=False, text="", extractor="docx_stdlib", error=f"Malformed .docx file: {exc}")

    try:
        root = ET.fromstring(raw_xml)
    except ET.ParseError as exc:
        return ExtractedDocument(ok=False, text="", extractor="docx_stdlib", error=f"Invalid .docx XML: {exc}")

    paragraphs: list[str] = []
    for para in root.iter(f"{_W_NS}p"):
        parts: list[str] = []
        for elem in para.iter():
            tag = elem.tag
            if tag == f"{_W_NS}t" and elem.text:
                parts.append(elem.text)
            elif tag == f"{_W_NS}tab":
                parts.append("\t")
            elif tag == f"{_W_NS}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)

    return ExtractedDocument(ok=True, text="\n".join(paragraphs), extractor="docx_stdlib")


def extract_pdf_bytes(data: bytes) -> ExtractedDocument:
    """Use optional local pdftotext or pypdf if installed; never adds heavy default deps."""
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as tmp:
            tmp.write(data)
            tmp.flush()
            try:
                proc = subprocess.run(
                    [pdftotext, "-layout", tmp.name, "-"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                return ExtractedDocument(ok=False, text="", extractor="pdftotext", error=str(exc))
            if proc.returncode == 0 and proc.stdout.strip():
                return ExtractedDocument(ok=True, text=proc.stdout, extractor="pdftotext")
            return ExtractedDocument(
                ok=False,
                text="",
                extractor="pdftotext",
                error="pdftotext returned no extractable text (scanned PDFs require optional OCR).",
            )
    if importlib.util.find_spec("pypdf") is not None:
        try:
            from pypdf import PdfReader  # type: ignore[import-not-found]

            reader = PdfReader(io.BytesIO(data))
            pages = [p.extract_text() or "" for p in reader.pages[:50]]
            return ExtractedDocument(ok=True, text="\n\n".join(pages).strip(), extractor="pypdf")
        except Exception as exc:
            return ExtractedDocument(ok=False, text="", extractor="pypdf", error=str(exc))
    return ExtractedDocument(
        ok=False,
        text="",
        extractor="pdf_unavailable",
        error="PDF extraction is optional and not installed (install poppler/pdftotext or pypdf if needed within RAM/disk budget).",
    )


def extract_ocr_bytes(data: bytes, suffix: str = ".png") -> ExtractedDocument:
    """Run optional local tesseract OCR only if installed."""
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return ExtractedDocument(
            ok=False,
            text="",
            extractor="ocr_unavailable",
            error="OCR is optional and not installed (tesseract binary not found; skipped to stay within Termux RAM/disk budget).",
        )
    safe_suffix = suffix if suffix.lower() in _IMAGE_EXTS else ".png"
    with tempfile.NamedTemporaryFile(suffix=safe_suffix, delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            proc = subprocess.run(
                [tesseract, tmp.name, "stdout", "--psm", "3"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ExtractedDocument(ok=False, text="", extractor="tesseract", error=str(exc))
        if proc.returncode == 0:
            return ExtractedDocument(ok=True, text=proc.stdout.strip(), extractor="tesseract")
        return ExtractedDocument(ok=False, text="", extractor="tesseract", error=proc.stderr.strip() or "OCR failed.")


def extract_upload_bytes(name: str, data: bytes, mime: str = "") -> ExtractedDocument:
    """Dispatch upload bytes to the appropriate lightweight local extractor."""
    suffix = Path(name).suffix.casefold()
    mime_low = mime.casefold()
    if suffix == ".docx" or "wordprocessingml" in mime_low:
        return extract_docx_bytes(data)
    if suffix == ".pdf" or mime_low == "application/pdf":
        return extract_pdf_bytes(data)
    if suffix in _IMAGE_EXTS or mime_low.startswith("image/"):
        return extract_ocr_bytes(data, suffix=suffix or ".png")
    if b"\x00" in data:
        return ExtractedDocument(ok=False, text="", extractor="binary_rejected", error="Binary file format is not supported.")
    return ExtractedDocument(ok=True, text=data.decode("utf-8", errors="replace"), extractor="utf8_stdlib")
