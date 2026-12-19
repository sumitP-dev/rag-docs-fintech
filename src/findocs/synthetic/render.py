"""Render a synthetic Statement to PDF, watermarked on every page."""

from decimal import Decimal
from pathlib import Path

import pymupdf

from findocs.synthetic.statements import Statement

WATERMARK = "SYNTHETIC - NOT A REAL STATEMENT"
PAGE_BOTTOM = 780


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


def _new_page(doc: pymupdf.Document) -> pymupdf.Page:
    page = doc.new_page()
    # Watermark as real text (not an image), so it shows in extracted text.
    # Note: on docs of 3+ pages the loader strips it as a repeated header; the
    # reliable "this is synthetic" signal is doc_type='statement' in the DB.
    page.insert_text((50, 30), WATERMARK, fontsize=9, color=(0.6, 0, 0))
    page.insert_text((50, 820), WATERMARK, fontsize=9, color=(0.6, 0, 0))
    return page


def render_pdf(s: Statement, path: Path) -> None:
    doc = pymupdf.open()
    page, y = _new_page(doc), 60
    for text, size in statement_lines(s):
        if y > PAGE_BOTTOM:
            page, y = _new_page(doc), 60
        font = "cour" if text[:2].isdigit() else "helv"  # monospace keeps the table aligned
        page.insert_text((50, y), text, fontsize=size, fontname=font)
        y += size + 8
    doc.set_metadata({"title": f"{s.bank} statement {s.id}", "subject": WATERMARK})
    doc.save(path, garbage=3, deflate=True)
    doc.close()
