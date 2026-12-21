"""Tests for chunk_fixed. They fail until you implement it — that's the point."""

import math

import pytest

from findocs.ingest.chunking import PAGE_SEPARATOR, Chunk, chunk_fixed
from findocs.ingest.loaders import Page

# [LEARN] scaffold: while chunk_fixed only raises NotImplementedError these
# tests count as "expected failures", so CI stays green. Any OTHER failure
# (a wrong implementation) fails for real. Remove this line once implemented.
pytestmark = pytest.mark.xfail(raises=NotImplementedError, reason="[LEARN] not implemented yet")


def pages_of(*texts: str, first_page: int = 1, doc: str = "doc-a") -> list[Page]:
    return [Page(doc_id=doc, page_number=first_page + i, text=t) for i, t in enumerate(texts)]


def joined(pages: list[Page]) -> str:
    return PAGE_SEPARATOR.join(p.text for p in pages)


# ── argument validation (security: no infinite loops) ──────────────────


@pytest.mark.parametrize("size, overlap", [(0, 0), (-5, 0), (10, 10), (10, 20), (10, -1)])
def test_invalid_size_or_overlap_rejected(size, overlap):
    with pytest.raises(ValueError):
        chunk_fixed(pages_of("some text"), size=size, overlap=overlap)


def test_mixed_documents_rejected():
    mixed = pages_of("a" * 50, doc="doc-a") + pages_of("b" * 50, doc="doc-b")
    with pytest.raises(ValueError):
        chunk_fixed(mixed, size=20, overlap=5)


# ── basic shapes ───────────────────────────────────────────────────────


def test_no_pages_gives_no_chunks():
    assert chunk_fixed([], size=100, overlap=10) == []


def test_short_text_is_one_chunk():
    pages = pages_of("Late payment fee is Rs. 500.")
    chunks = chunk_fixed(pages, size=100, overlap=10)
    assert len(chunks) == 1
    c = chunks[0]
    assert isinstance(c, Chunk)
    assert c.text == "Late payment fee is Rs. 500."
    assert (c.page_start, c.page_end) == (1, 1)
    assert c.chunk_index == 0
    assert c.doc_id == "doc-a"
    assert c.strategy == "fixed_100_10"


def test_sizes_and_step():
    pages = pages_of("".join(chr(ord("a") + i % 26) for i in range(95)))
    chunks = chunk_fixed(pages, size=20, overlap=5)
    assert all(len(c.text) <= 20 for c in chunks)
    assert all(len(c.text) == 20 for c in chunks[:-1])  # only the last may be shorter
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert a.text[-5:] == b.text[:5]  # neighbours share exactly `overlap` chars


@pytest.mark.parametrize(
    "length, size, overlap", [(95, 20, 5), (100, 20, 0), (21, 20, 5), (20, 20, 5)]
)
def test_chunk_count(length, size, overlap):
    pages = pages_of("x" * length)
    expected = 1 if length <= size else math.ceil((length - size) / (size - overlap)) + 1
    assert len(chunk_fixed(pages, size=size, overlap=overlap)) == expected


def test_chunks_cover_all_text_in_order():
    pages = pages_of("alpha " * 30, "beta " * 30, "gamma " * 30)
    size, overlap = 50, 10
    chunks = chunk_fixed(pages, size=size, overlap=overlap)
    rebuilt = chunks[0].text + "".join(c.text[overlap:] for c in chunks[1:])
    assert rebuilt == joined(pages)  # nothing lost, nothing duplicated
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


# ── page numbers (citations depend on these) ───────────────────────────


def test_chunk_spanning_a_page_break_reports_both_pages():
    pages = pages_of("A" * 30, "B" * 30)
    chunks = chunk_fixed(pages, size=40, overlap=0)
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)  # 30 A's + "\n\n" + 8 B's
    assert (chunks[1].page_start, chunks[1].page_end) == (2, 2)


def test_real_page_numbers_are_kept_not_renumbered():
    # Pages 3 and 7, e.g. because pages 4-6 were empty and dropped by the loader.
    pages = [Page("doc-a", 3, "C" * 30), Page("doc-a", 7, "G" * 30)]
    chunks = chunk_fixed(pages, size=25, overlap=0)
    assert chunks[0].page_start == 3
    assert chunks[-1].page_end == 7
    assert {c.page_start for c in chunks} <= {3, 7}


def test_separator_belongs_to_previous_page():
    pages = pages_of("A" * 10, "B" * 10)
    # chars 0-9 = page 1, chars 10-11 = separator (page 1), chars 12-21 = page 2
    chunks = chunk_fixed(pages, size=12, overlap=0)
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 1)
    assert (chunks[1].page_start, chunks[1].page_end) == (2, 2)
