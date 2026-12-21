import re
from decimal import Decimal

import pytest

from findocs.synthetic.statements import (
    BANKS,
    Statement,
    compute_totals,
    generate,
    late_fee_for,
    money,
)


@pytest.mark.parametrize(
    "balance, fee",
    [
        ("0", "0"),
        ("500", "0"),
        ("500.01", "500"),
        ("5000", "500"),
        ("9999", "750"),
        ("50000", "1200"),
    ],
)
def test_late_fee_slabs(balance, fee):
    assert late_fee_for(Decimal(balance)) == money(fee)


def base(**kw):
    import datetime as dt

    d = dt.date(2026, 1, 15)
    values = dict(
        id="stmt-x",
        bank="Banyan Bank",
        customer="Test Person",
        card_last4="1234",
        statement_date=d,
        due_date=d,
        credit_limit=money(100000),
        previous_balance=money(10000),
        payment_received=money(10000),
        paid_late=False,
    )
    return Statement(**(values | kw))


def test_paid_in_full_means_no_interest_or_fees():
    s = base()
    compute_totals(s)
    assert s.interest == s.late_fee == s.gst == money(0)
    assert s.total_due == money(0)


def test_partial_late_payment_math():
    s = base(previous_balance=money(10000), payment_received=money(4000), paid_late=True)
    compute_totals(s)
    assert s.interest == money("225.00")  # 6000 * 3.75%
    assert s.late_fee == money(750)  # balance 10000 is in the "up to 10000" slab
    assert s.gst == money("175.50")  # 18% of (225 + 750)
    assert s.total_due == money("7150.50")  # 6000 + 225 + 750 + 175.50
    assert s.minimum_due == money("357.53")  # 5% of total, 357.525 rounded half-up


def test_minimum_due_floor_never_exceeds_total():
    s = base(previous_balance=money(100), payment_received=money(0))
    compute_totals(s)
    assert s.minimum_due <= s.total_due


def test_generation_is_deterministic():
    a = [s.ground_truth() for s in generate(5)]
    b = [s.ground_truth() for s in generate(5)]
    assert a == b


def test_totals_add_up_for_every_generated_statement():
    for s in generate(10):
        unpaid = max(s.previous_balance - s.payment_received, Decimal(0))
        assert s.total_due == unpaid + s.purchases + s.interest + s.late_fee + s.gst


def test_only_fictional_banks_and_masked_cards():
    for s in generate(10):
        assert s.bank in BANKS
        gt = s.ground_truth()
        assert re.fullmatch(r"XXXX XXXX XXXX \d{4}", gt["masked_card"])
        # No 12+ digit run anywhere: nothing that could look like a real card number.
        assert not re.search(r"\d{12,}", str(gt))


def test_rendered_pdf_has_watermark_and_masked_card(tmp_path):
    import pypdfium2 as pdfium

    from findocs.ingest.pdf_safety import visible_page_text
    from findocs.synthetic.render import WATERMARK, render_pdf

    s = generate(1)[0]
    path = tmp_path / "s.pdf"
    render_pdf(s, path)
    doc = pdfium.PdfDocument(path)
    pages = [visible_page_text(doc[i]) for i in range(len(doc))]
    doc.close()
    for page_text in pages:
        assert WATERMARK in page_text  # every page, survives text extraction
    text = "".join(pages)
    assert s.masked_card in text
    assert str(s.total_due.quantize(Decimal("0.01"))) in text.replace(",", "")
