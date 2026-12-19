"""PDF → list of pages (text + real page number + document metadata).

Why the page number matters: every answer cites `[doc, p. N]`, so N must be
the PDF's real page number. Empty pages are dropped but never renumbered.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

import pymupdf

from findocs.ingest.manifest import ManifestEntry
from findocs.ingest.pdf_safety import CheckedPDF, check_pdf

MAX_CHARS_PER_PAGE = 100_000  # a dense A4 page is ~5k chars; 20x headroom
MIN_CHARS_PER_PAGE = 20  # below this a page is treated as empty (scan or blank)

# Header/footer detection: look at the first/last EDGE_LINES lines of each page;
# a line repeated on >= REPEAT_RATIO of pages is page furniture, not content.
EDGE_LINES = 3
REPEAT_RATIO = 0.5
MIN_PAGES_FOR_REPEAT_DETECTION = 3  # with 1-2 pages, "repeated" means nothing

# Invisible characters: zero-width chars and bidi overrides. Humans can't see
# them, the LLM can — so they could hide instructions (prompt injection) or
# make two identical-looking strings differ.
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class Page:
    doc_id: str
    page_number: int  # 1-based, as printed by a PDF viewer
    text: str


@dataclass(frozen=True)
class LoadedDocument:
    entry: ManifestEntry
    pdf: CheckedPDF
    pages: list[Page]  # non-empty pages only
    empty_pages: list[int]  # page numbers dropped as empty

    @property
    def total_chars(self) -> int:
        return sum(len(p.text) for p in self.pages)


def clean_text(text: str) -> str:
    # NFKC folds ligatures/full-width forms from PDFs ("ﬁ" → "fi") so search
    # matches what users type. ₹ and other symbols are unaffected.
    text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub("", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    # Collapse runs of blank lines to one; keep single blank lines because
    # they often separate clauses, which structure-aware chunking will use.
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def _line_key(line: str) -> str:
    # "Page 3 of 12" and "Page 4 of 12" should count as the same footer.
    return re.sub(r"\d+", "#", line.lower()).strip()


def find_repeated_edge_lines(pages_lines: list[list[str]]) -> set[str]:
    """Return normalized keys of lines that look like headers/footers."""
    if len(pages_lines) < MIN_PAGES_FOR_REPEAT_DETECTION:
        return set()
    counts: Counter[str] = Counter()
    for lines in pages_lines:
        non_empty = [ln for ln in lines if ln]
        edges = non_empty[:EDGE_LINES] + non_empty[-EDGE_LINES:]
        counts.update({_line_key(ln) for ln in edges})  # set: count once per page
    threshold = REPEAT_RATIO * len(pages_lines)
    return {k for k, c in counts.items() if c >= threshold and k}


def strip_edge_lines(lines: list[str], repeated: set[str]) -> list[str]:
    """Remove repeated lines, but only from the top/bottom edges of a page.

    A repeated line in the middle of a page is probably real content (e.g. a
    recurring clause heading), so we leave it alone.
    """
    lines = list(lines)
    for _ in range(EDGE_LINES):
        while lines and not lines[0]:
            lines.pop(0)
        if lines and _line_key(lines[0]) in repeated:
            lines.pop(0)
    for _ in range(EDGE_LINES):
        while lines and not lines[-1]:
            lines.pop()
        if lines and _line_key(lines[-1]) in repeated:
            lines.pop()
    return lines


def load_pdf(entry: ManifestEntry) -> LoadedDocument:
    checked = check_pdf(entry.path)  # safety checks before parsing

    raw_pages: list[list[str]] = []
    with pymupdf.open(checked.path, filetype="pdf") as doc:
        for page in doc:
            # sort=True orders text blocks top-to-bottom, left-to-right, which
            # fixes the jumbled reading order some bank PDFs produce.
            text = page.get_text("text", sort=True)[:MAX_CHARS_PER_PAGE]
            raw_pages.append(clean_text(text).splitlines())

    repeated = find_repeated_edge_lines(raw_pages)
    pages: list[Page] = []
    empty: list[int] = []
    for number, lines in enumerate(raw_pages, start=1):
        text = "\n".join(strip_edge_lines(lines, repeated)).strip()
        if len(text) < MIN_CHARS_PER_PAGE:
            empty.append(number)
        else:
            pages.append(Page(doc_id=entry.id, page_number=number, text=text))

    return LoadedDocument(entry=entry, pdf=checked, pages=pages, empty_pages=empty)
