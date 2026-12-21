import re
import time

import pytest

from findocs.ingest.chunking import HEADING, PAGE_SEPARATOR, chunk_by_structure
from findocs.ingest.loaders import Page


def pages_of(*texts: str, first_page: int = 1, doc: str = "doc-a") -> list[Page]:
    return [Page(doc_id=doc, page_number=first_page + i, text=t) for i, t in enumerate(texts)]


def words(s: str) -> list[str]:
    return s.split()


FILLER = "The cardholder shall pay the amount due on or before the due date. "

# ── validation ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("max_size, min_size", [(0, 0), (-1, 0), (100, -1), (100, 101)])
def test_invalid_sizes_rejected(max_size, min_size):
    with pytest.raises(ValueError):
        chunk_by_structure(pages_of("x"), max_size=max_size, min_size=min_size)


def test_mixed_documents_rejected():
    with pytest.raises(ValueError):
        chunk_by_structure(pages_of("a", doc="d1") + pages_of("b", doc="d2"))


def test_empty_input():
    assert chunk_by_structure([]) == []
    assert chunk_by_structure(pages_of("   \n  ")) == []


# ── heading detection (patterns measured on the real MITCs) ───────────


@pytest.mark.parametrize(
    "line, is_heading",
    [
        ("A. Annual Fees & Renewal Fees", True),
        ("2. Finance Charges*:", True),
        ("iii. Late Payment Charges", True),
        ("12. Reward Points (on eligible spends)", True),
        ("7.Late Payment Charges (LPC):", True),  # ICICI style, no space
        ("U.S. Dollar transactions", False),  # letters still need the space
        ("01.02.22 01.02.22 Payment Dues", False),  # table dates
        ("36.99 Db 100% 36.99", False),  # table numbers
        ("SELECT", False),  # ALL CAPS table cell
        ("i.e. the minimum amount", False),
        ("a. lower-case list item", False),
    ],
)
def test_heading_pattern(line, is_heading):
    assert (HEADING.match(line) is not None) is is_heading


# ── behaviour ─────────────────────────────────────────────────────────


def test_each_big_section_starts_its_own_chunk_with_heading_metadata():
    a = "A. Annual Fees\n" + FILLER * 6
    b = "B. Late Payment Charges\n" + FILLER * 6
    chunks = chunk_by_structure(pages_of(a + "\n" + b), max_size=1000, min_size=100)
    assert [c.text.split("\n")[0] for c in chunks] == ["A. Annual Fees", "B. Late Payment Charges"]
    assert chunks[1].metadata == {"heading": "B. Late Payment Charges"}
    assert chunks[0].strategy == "structure_1000_100"


def test_small_sections_are_merged_not_fragmented():
    items = "\n".join(f"{i}. Item number {i} costs Rs. {i * 10}" for i in range(1, 21))
    chunks = chunk_by_structure(pages_of(items), max_size=400, min_size=150)
    assert 1 < len(chunks) < 20  # merged, but still split at max_size
    assert all(len(c.text) <= 400 for c in chunks)


def test_long_section_split_inside_never_mid_word():
    text = "A. Terms\n" + (FILLER * 40)
    chunks = chunk_by_structure(pages_of(text), max_size=300, min_size=50)
    assert len(chunks) > 1
    source_words = set(words(text))
    for c in chunks:
        assert len(c.text) <= 300
        assert set(words(c.text)) <= source_words  # every word whole: no "ule of"
    # continuation pieces keep the section's heading
    assert all(c.metadata == {"heading": "A. Terms"} for c in chunks)


def test_prefers_paragraph_breaks():
    para = FILLER * 3  # ~210 chars
    text = "\n\n".join([para] * 4)
    chunks = chunk_by_structure(pages_of(text), max_size=500, min_size=0)
    assert all(c.text.endswith(".") for c in chunks)  # cut at paragraph ends


def test_no_text_lost_and_order_kept():
    text = "Preamble text here.\n" + "\n".join(
        f"{L}. Section {L}\n" + FILLER * (i % 5 + 1) for i, L in enumerate("ABCDEFG")
    )
    chunks = chunk_by_structure(pages_of(text, text), max_size=350, min_size=100)
    assert words(" ".join(c.text for c in chunks)) == words(PAGE_SEPARATOR.join([text, text]))
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_page_numbers_follow_real_pages():
    pages = [
        Page("doc-a", 3, "A. Fees\n" + FILLER * 2),
        Page("doc-a", 7, "B. Interest\n" + FILLER * 2),
    ]
    chunks = chunk_by_structure(pages, max_size=1000, min_size=50)
    assert [(c.page_start, c.page_end) for c in chunks] == [(3, 3), (7, 7)]


def test_chunk_spanning_pages_reports_both():
    pages = pages_of("A. Fees\n" + FILLER, FILLER)  # one section across two pages
    chunks = chunk_by_structure(pages, max_size=1000, min_size=50)
    assert len(chunks) == 1
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)


# ── robustness / security ──────────────────────────────────────────────


def test_giant_word_is_hard_cut_without_looping_forever():
    blob = "x" * 5000  # e.g. a long URL or base64 blob, no whitespace at all
    chunks = chunk_by_structure(pages_of(blob), max_size=1000, min_size=0)
    assert [len(c.text) for c in chunks] == [1000] * 5


def test_hostile_text_runs_in_linear_time():
    # Patterns that make badly written regexes backtrack (ReDoS).
    nasty = ("1." + " " * 50 + "a") * 4000 + ("A." * 20000) + ("iii" * 20000)
    t0 = time.perf_counter()
    chunk_by_structure(pages_of(nasty), max_size=1000, min_size=300)
    assert time.perf_counter() - t0 < 2.0


def test_heading_regex_has_no_nested_quantifiers():
    # Guard against someone "improving" the pattern into a ReDoS risk.
    assert not re.search(r"\([^)]*[+*][^)]*\)[+*]", HEADING.pattern)


def test_long_section_is_split_into_balanced_pieces():
    # 2100 chars of body: naive splitting gives 1000 + 1000 + 100 (a useless tail).
    text = "A. Terms\n" + FILLER * 30
    sizes = [len(c.text) for c in chunk_by_structure(pages_of(text), max_size=1000, min_size=0)]
    assert len(sizes) == 3
    assert min(sizes) > 500  # balanced, no tiny tail


def test_lone_heading_is_not_orphaned():
    # Real case from the IDFC MITC: a heading directly followed by a big sub-section.
    text = "2. Finance Charges*:\nA. Interest on purchases\n" + FILLER * 20
    chunks = chunk_by_structure(pages_of(text), max_size=1000, min_size=300)
    assert chunks[0].text.startswith("2. Finance Charges*:\nA. Interest on purchases")
    assert len(chunks[0].text) > 300  # the heading carries real content with it
    assert all(len(c.text) <= 1000 for c in chunks)
