"""Open PDFs as untrusted input.

PDFs are a classic attack vector (malformed structures, decompression bombs,
embedded JavaScript). We reduce exposure by:
- checking cheap things (size, magic bytes) BEFORE the parser touches the file;
- capping pages and extracted text so a crafted file can't exhaust memory;
- refusing encrypted files (we never handle passwords);
- only extracting text — PyMuPDF does not run embedded JavaScript, and we never
  render, open links or extract attachments.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pymupdf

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
        doc = pymupdf.open(path, filetype="pdf")
    except Exception as e:
        raise UnsafePDFError(f"{path.name}: unreadable PDF ({type(e).__name__})") from e
    with doc:
        if doc.needs_pass or doc.is_encrypted:
            raise UnsafePDFError(f"{path.name}: encrypted PDFs are not supported")
        pages = doc.page_count
    if pages == 0:
        raise UnsafePDFError(f"{path.name}: no pages")
    if pages > MAX_PAGES:
        raise UnsafePDFError(f"{path.name}: {pages} pages exceeds {MAX_PAGES}")

    return CheckedPDF(path=path, sha256=sha256_file(path), size_bytes=size, page_count=pages)
