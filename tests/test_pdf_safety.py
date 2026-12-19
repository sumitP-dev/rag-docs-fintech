import hashlib

import pymupdf
import pytest

from findocs.ingest import pdf_safety
from findocs.ingest.pdf_safety import UnsafePDFError, check_pdf


def make_pdf(path, pages=2, **save_kwargs):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"Page {i + 1} text")
    doc.save(path, **save_kwargs)
    doc.close()
    return path


def test_valid_pdf_passes_with_correct_hash(tmp_path):
    p = make_pdf(tmp_path / "ok.pdf", pages=3)
    c = check_pdf(p)
    assert c.page_count == 3
    assert c.sha256 == hashlib.sha256(p.read_bytes()).hexdigest()


def test_renamed_non_pdf_rejected(tmp_path):
    p = tmp_path / "invoice.pdf"
    p.write_bytes(b"MZ\x90\x00 this is actually an .exe")
    with pytest.raises(UnsafePDFError, match="not a PDF"):
        check_pdf(p)


def test_empty_file_rejected(tmp_path):
    p = tmp_path / "e.pdf"
    p.touch()
    with pytest.raises(UnsafePDFError, match="empty"):
        check_pdf(p)


def test_symlink_rejected(tmp_path):
    real = make_pdf(tmp_path / "real.pdf")
    link = tmp_path / "link.pdf"
    link.symlink_to(real)
    with pytest.raises(UnsafePDFError, match="symlink"):
        check_pdf(link)


def test_missing_file_rejected(tmp_path):
    with pytest.raises(UnsafePDFError, match="not a regular file"):
        check_pdf(tmp_path / "nope.pdf")


def test_oversized_file_rejected(tmp_path, monkeypatch):
    p = make_pdf(tmp_path / "big.pdf")
    monkeypatch.setattr(pdf_safety, "MAX_FILE_BYTES", 100)
    with pytest.raises(UnsafePDFError, match="exceeds"):
        check_pdf(p)


def test_too_many_pages_rejected(tmp_path, monkeypatch):
    p = make_pdf(tmp_path / "long.pdf", pages=5)
    monkeypatch.setattr(pdf_safety, "MAX_PAGES", 4)
    with pytest.raises(UnsafePDFError, match="pages exceeds"):
        check_pdf(p)


def test_encrypted_pdf_rejected(tmp_path):
    p = make_pdf(
        tmp_path / "locked.pdf",
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-test",
        user_pw="user-test",
    )
    with pytest.raises(UnsafePDFError, match="encrypted"):
        check_pdf(p)


def test_corrupt_pdf_rejected(tmp_path):
    p = tmp_path / "corrupt.pdf"
    p.write_bytes(b"%PDF-1.7\n" + b"\x00garbage" * 50)
    with pytest.raises(UnsafePDFError):
        check_pdf(p)
