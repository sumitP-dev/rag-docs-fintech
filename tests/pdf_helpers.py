"""Build small test PDFs with reportlab (BSD). Shared by several test files."""

import io
from pathlib import Path

from reportlab.lib import pdfencrypt
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

_, PAGE_H = A4


def _draw(c: canvas.Canvas, page_texts: list[str]) -> None:
    for text in page_texts:
        c.setFont("Helvetica", 10)
        y = PAGE_H - 60
        for line in text.split("\n"):
            c.drawString(50, y, line)
            y -= 14
        c.showPage()
    c.save()


def make_pdf(path: Path, page_texts: list[str], user_password: str | None = None) -> Path:
    """One page per string; '\\n' starts a new line. Optionally password-protected."""
    encrypt = (
        pdfencrypt.StandardEncryption(user_password, ownerPassword="owner-test", strength=128)
        if user_password
        else None
    )
    _draw(canvas.Canvas(str(path), pagesize=A4, invariant=1, encrypt=encrypt), page_texts)
    return path


def pdf_bytes(page_texts: list[str]) -> bytes:
    buf = io.BytesIO()
    _draw(canvas.Canvas(buf, pagesize=A4, invariant=1), page_texts)
    return buf.getvalue()
