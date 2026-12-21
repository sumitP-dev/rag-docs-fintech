"""Render a synthetic Statement to PDF, watermarked on every page (reportlab, BSD)."""

from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from findocs.synthetic.statements import Statement

WATERMARK = "SYNTHETIC - NOT A REAL STATEMENT"
PAGE_W, PAGE_H = A4
TOP_MARGIN = 60
BOTTOM_LIMIT = 780  # measured from the top, like reading a page


def _rs(x: Decimal) -> str:
    return f"Rs. {x:,.2f}"  # built-in PDF fonts lack the ₹ glyph; "Rs." is common on statements


def statement_lines(s: Statement) -> list[tuple[str, int]]:
    """(text, font size) per line. Kept separate from drawing so it's testable."""
    lines = [
        (s.bank.upper(), 16),
        ("Credit Card Statement", 12),
        (f"Customer: {s.customer}", 10),
        (f"Card number: {s.masked_card}", 10),
        (f"Statement date: {s.statement_date:%d %b %Y}", 10),
        (f"Payment due date: {s.due_date:%d %b %Y}", 10),
        (f"Credit limit: {_rs(s.credit_limit)}", 10),
        ("ACCOUNT SUMMARY", 11),
        (f"Previous balance: {_rs(s.previous_balance)}", 10),
        (f"Payments received: {_rs(s.payment_received)}", 10),
        (f"Purchases this cycle: {_rs(s.purchases)}", 10),
        (f"Finance charges (interest @ 3.75% per month): {_rs(s.interest)}", 10),
        (f"Late payment fee: {_rs(s.late_fee)}", 10),
        (f"GST @ 18% on fees and charges: {_rs(s.gst)}", 10),
        (f"Total amount due: {_rs(s.total_due)}", 10),
        (f"Minimum amount due: {_rs(s.minimum_due)}", 10),
        ("TRANSACTIONS", 11),
    ]
    for t in s.txns:
        sign = "Cr" if t.credit else "Dr"
        lines.append((f"{t.date:%d/%m/%Y}  {t.description:<30} {_rs(t.amount):>15} {sign}", 9))
    return lines


def _watermark(c: canvas.Canvas) -> None:
    # Real text (not an image), so it shows in extracted text too.
    # Note: on docs of 3+ pages the loader strips it as a repeated header; the
    # reliable "this is synthetic" signal is doc_type='statement' in the DB.
    c.setFillColorRGB(0.6, 0, 0)
    c.setFont("Helvetica", 9)
    c.drawString(50, PAGE_H - 30, WATERMARK)
    c.drawString(50, PAGE_H - 820, WATERMARK)
    c.setFillColorRGB(0, 0, 0)


def render_pdf(s: Statement, path: Path) -> None:
    # invariant=1: no timestamps or random IDs, so the same statement always
    # produces byte-identical PDFs (reproducible data, stable sha256).
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle(f"{s.bank} statement {s.id}")
    c.setSubject(WATERMARK)
    _watermark(c)
    y = TOP_MARGIN
    for text, size in statement_lines(s):
        if y > BOTTOM_LIMIT:
            c.showPage()
            _watermark(c)
            y = TOP_MARGIN
        font = "Courier" if text[:2].isdigit() else "Helvetica"  # monospace keeps the table aligned
        c.setFont(font, size)
        c.drawString(50, PAGE_H - y, text)
        y += size + 8
    c.save()
