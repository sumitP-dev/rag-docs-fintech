import pymupdf
import pytest

from findocs.ingest import manifest as manifest_mod
from findocs.ingest.loaders import (
    clean_text,
    find_repeated_edge_lines,
    is_garbled,
    load_pdf,
    strip_edge_lines,
)
from findocs.ingest.manifest import ManifestEntry
from findocs.ingest.pdf_safety import UnsafePDFError

BODY = "Late payment charges are levied when the minimum amount due is not paid."


@pytest.fixture
def raw_dir(tmp_path, monkeypatch):
    # Point data/raw at a temp folder so tests never touch real data.
    monkeypatch.setattr(manifest_mod, "RAW_DIR", tmp_path)
    (tmp_path / "mitc").mkdir()
    return tmp_path


def write_pdf(path, page_texts):
    doc = pymupdf.open()
    for t in page_texts:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), t, fontsize=10)
    doc.save(path)
    doc.close()


def entry_for(file):
    return ManifestEntry(
        id="test-bank-mitc",
        title="Test MITC",
        type="mitc",
        bank="Test Bank",
        source_url="https://www.hdfcbank.com/x",
        file=file,
    )


def test_clean_text_removes_invisible_and_control_chars():
    # Escapes, not literal characters: invisible chars in source code are
    # themselves a review hazard.
    hidden = "Fee is \u20b9500\u200b\u202e per year"
    assert clean_text(hidden) == "Fee is \u20b9500 per year"


def test_control_chars_become_spaces_not_glue():
    # Seen in ICICI's MITC: \x03 used as the word separator.
    assert clean_text("Annual\x03Fee\x07waived") == "Annual Fee waived"


@pytest.mark.parametrize(
    "line, garbled",
    [
        ("\u00ee\u0191\u0113\u0199 \u01c5\u013f\u01a5\u013a \u0160\u016b", True),  # ICICI sample
        ("Annual fee: Rs. 500 + GST", False),
        ("Caf\u00e9 Coffee Day voucher", False),  # é is Latin-1, not Latin Extended
        ("\u0132", False),  # too short to judge
    ],
)
def test_is_garbled(line, garbled):
    assert is_garbled(line) is garbled


def test_clean_text_folds_ligatures_and_collapses_whitespace():
    assert clean_text("ﬁnance   charge\n\n\n\nnext") == "finance charge\n\nnext"


def test_repeated_header_and_page_footer_detected():
    pages = [["ACME BANK MITC", "body a", f"Page {i} of 4"] for i in range(1, 5)]
    pages[1].insert(1, "unique line")
    rep = find_repeated_edge_lines(pages)
    assert "acme bank mitc" in rep
    assert "page # of #" in rep
    assert "unique line" not in rep


def test_no_repeat_detection_on_short_docs():
    assert find_repeated_edge_lines([["Header", "x"], ["Header", "y"]]) == set()


def test_repeated_line_in_middle_of_page_is_kept():
    rep = {"acme bank mitc"}
    lines = ["ACME BANK MITC", "clause 1", "ACME BANK MITC", "clause 2"]
    assert strip_edge_lines(lines, rep) == ["clause 1", "ACME BANK MITC", "clause 2"]


def test_load_pdf_keeps_real_page_numbers_and_skips_empty(raw_dir):
    texts = [
        f"ACME BANK MITC\n{BODY} One.\nPage 1 of 4",
        "ACME BANK MITC\n\nPage 2 of 4",  # only furniture → empty after stripping
        f"ACME BANK MITC\n{BODY} Three.\nPage 3 of 4",
        f"ACME BANK MITC\n{BODY} Four.\nPage 4 of 4",
    ]
    write_pdf(raw_dir / "mitc" / "acme.pdf", texts)
    doc = load_pdf(entry_for("mitc/acme.pdf"))

    assert [p.page_number for p in doc.pages] == [1, 3, 4]  # not renumbered
    assert doc.empty_pages == [2]
    assert all("ACME BANK MITC" not in p.text for p in doc.pages)
    assert all("Page" not in p.text for p in doc.pages)
    assert doc.pages[1].text.endswith("Three.")
    assert doc.pages[0].doc_id == "test-bank-mitc"
    assert len(doc.pdf.sha256) == 64


def test_load_pdf_runs_safety_checks_first(raw_dir):
    (raw_dir / "mitc" / "fake.pdf").write_text("not a pdf at all")
    with pytest.raises(UnsafePDFError):
        load_pdf(entry_for("mitc/fake.pdf"))
