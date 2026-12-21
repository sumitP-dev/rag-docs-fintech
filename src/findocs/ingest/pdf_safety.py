"""Open PDFs as untrusted input.

PDFs are a classic attack vector (malformed structures, decompression bombs,
embedded JavaScript). We reduce exposure by:
- checking cheap things (size, magic bytes) BEFORE the parser touches the file;
- capping pages and extracted text so a crafted file can't exhaust memory;
- refusing encrypted files (we never handle passwords);
- only extracting text — pdfium (Google's PDF engine, via pypdfium2) does not
  run embedded JavaScript here, and we never render, open links or extract
  attachments;
- only reading text inside the visible page area (see visible_page_text):
  hidden off-page text is a known way to smuggle prompt injections into RAG.

Note: pdfium is not thread-safe. Use it from one thread (Phase 7's ingestion
worker must process documents one at a time per process).
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MB: far above any MITC/RBI doc we expect
MAX_PAGES = 1000
PDF_MAGIC = b"%PDF-"


class UnsafePDFError(ValueError):
    """The file failed a safety check and was not parsed."""


@dataclass(frozen=True)
class CheckedPDF:
    path: Path
    sha256: str
    size_bytes: int
    page_count: int


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def check_pdf(path: Path) -> CheckedPDF:
    """Run all safety checks; raise UnsafePDFError on the first failure."""
    if path.is_symlink():
        raise UnsafePDFError(f"{path.name}: symlinks are not allowed")
    if not path.is_file():
        raise UnsafePDFError(f"{path.name}: not a regular file")

    size = path.stat().st_size
    if size == 0:
        raise UnsafePDFError(f"{path.name}: empty file")
    if size > MAX_FILE_BYTES:
        raise UnsafePDFError(f"{path.name}: {size} bytes exceeds {MAX_FILE_BYTES}")

    # The extension proves nothing; the first bytes do. The spec allows the
    # header anywhere in the first 1024 bytes.
    with path.open("rb") as f:
        if PDF_MAGIC not in f.read(1024):
            raise UnsafePDFError(f"{path.name}: not a PDF (missing %PDF- header)")

    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as e:
        # Files that need a password fail to open; we never handle passwords.
        if "password" in str(e).lower():
            raise UnsafePDFError(f"{path.name}: encrypted PDFs are not supported") from e
        raise UnsafePDFError(f"{path.name}: unreadable PDF ({type(e).__name__})") from e
    try:
        pages = len(doc)
    finally:
        doc.close()
    if pages == 0:
        raise UnsafePDFError(f"{path.name}: no pages")
    if pages > MAX_PAGES:
        raise UnsafePDFError(f"{path.name}: {pages} pages exceeds {MAX_PAGES}")

    return CheckedPDF(path=path, sha256=sha256_file(path), size_bytes=size, page_count=pages)


def visible_page_text(page: pdfium.PdfPage) -> str:
    """Text inside the page's visible (crop) box only.

    Measured on the SBI MITC: unbounded extraction returned 2.36M chars of
    mostly duplicated, off-page text vs 78k visible. Text a reader can't see
    must not reach the LLM.
    """
    textpage = page.get_textpage()
    try:
        left, bottom, right, top = page.get_cropbox()
        return textpage.get_text_bounded(left=left, bottom=bottom, right=right, top=top)
    finally:
        textpage.close()
