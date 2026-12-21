"""Split loaded pages into chunks for embedding and retrieval.

Why chunk at all? An embedding squeezes a text into one vector. A whole
60-page MITC as one vector is a blur: "late fee" and "lounge access" average
out. Small chunks keep each vector about one idea, so a question about late
fees lands on the late-fee paragraph. Too small, though, and a chunk loses the
context it needs ("Rs. 500" — for what?). Chunk size is that tradeoff.
"""

import bisect
import re
from collections import deque
from dataclasses import dataclass, field

from findocs.ingest.loaders import Page

# Defaults, in characters. ~4 chars ≈ 1 token for English, so 1000 chars ≈
# 250 tokens. bge-small-en-v1.5 reads at most 512 tokens and SILENTLY drops
# the rest, so chunks must stay well under ~2000 chars or their tails vanish.
DEFAULT_SIZE = 1000
DEFAULT_OVERLAP = 150  # ~15%: a sentence cut at a boundary appears whole in one chunk

PAGE_SEPARATOR = "\n\n"


class _Joined:
    """One document's pages glued into one string, with an offset -> page map.

    Separator chars sit before the next page's start offset, so they map to
    the previous page.
    """

    def __init__(self, pages: list[Page]):
        self.starts: list[int] = []
        self.numbers: list[int] = []
        offset = 0
        for p in pages:
            self.starts.append(offset)
            self.numbers.append(p.page_number)
            offset += len(p.text) + len(PAGE_SEPARATOR)
        self.text = PAGE_SEPARATOR.join(p.text for p in pages)

    def page_at(self, char_offset: int) -> int:
        return self.numbers[bisect.bisect_right(self.starts, char_offset) - 1]


def _check_one_doc(pages: list[Page]) -> None:
    if len({p.doc_id for p in pages}) > 1:
        raise ValueError("chunkers take the pages of exactly one document")


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    chunk_index: int  # 0, 1, 2, ... within (doc_id, strategy)
    text: str
    page_start: int  # real PDF page number of the chunk's first character
    page_end: int  # real PDF page number of the chunk's last character
    strategy: str  # e.g. "fixed_1000_150"; lets several strategies live in the DB
    metadata: dict = field(default_factory=dict)


def chunk_fixed(
    pages: list[Page], size: int = DEFAULT_SIZE, overlap: int = DEFAULT_OVERLAP
) -> list[Chunk]:
    """Fixed-size character chunks with overlap, keeping page numbers.

    The idea
    --------
    Glue the pages of ONE document into a single string, with PAGE_SEPARATOR
    between pages, then cut windows of `size` characters. Each window starts
    `size - overlap` characters after the previous one (the "step"), so
    neighbouring chunks share `overlap` characters:

        text:    [----------------------------------------]
        chunk 0: [----------]
        chunk 1:        [----------]          step = size - overlap
        chunk 2:               [----------]

    Why overlap? Without it, a sentence that straddles a cut is split in
    two and neither half may match the question. With overlap, it appears
    whole in at least one chunk (as long as it's shorter than `overlap`).

    Contract (the tests check each point)
    -------------------------------------
    - Raise ValueError unless 0 < size and 0 <= overlap < size.
      (overlap >= size means step <= 0: the loop never ends — a DoS bug.)
    - Raise ValueError if the pages come from more than one doc_id.
    - No pages, or only empty text -> return [].
    - Text that fits in one window -> exactly one chunk.
    - Every chunk is at most `size` characters; only the last may be shorter.
    - Chunk i+1 starts `size - overlap` characters after chunk i.
    - Stop after the chunk that reaches the end of the text: never emit a
      chunk that is entirely inside the previous one.
    - page_start / page_end are the REAL page numbers (Page.page_number) of
      the chunk's first and last character. Separator characters count as
      belonging to the page before them.
    - chunk_index counts 0, 1, 2, ...; strategy is f"fixed_{size}_{overlap}".

    Hints
    -----
    1. While joining, record where each page starts in the joined string:
       a list of (start_offset, page_number). That's your offset -> page map.
    2. `bisect.bisect_right(starts, offset) - 1` gives the index of the page
       containing a character offset, in O(log n).
    3. Loop `start` from 0 in steps of `size - overlap`; take
       `text[start:start + size]`; break once `start + size >= len(text)`.
    """
    # 1. Validate first. overlap >= size would make step <= 0 and loop forever.
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError(f"need 0 < size and 0 <= overlap < size, got {size=}, {overlap=}")
    _check_one_doc(pages)
    if not pages:
        return []

    # 2. Join pages, remembering where each page starts (see _Joined).
    joined = _Joined(pages)
    text, page_at = joined.text, joined.page_at
    if not text.strip():
        return []

    # 3. Slide a window of `size` chars, moving `step` chars each time.
    doc_id, strategy, step = pages[0].doc_id, f"fixed_{size}_{overlap}", size - overlap
    chunks: list[Chunk] = []
    start = 0
    while True:
        piece = text[start : start + size]
        chunks.append(
            Chunk(
                doc_id=doc_id,
                chunk_index=len(chunks),
                text=piece,
                page_start=page_at(start),
                page_end=page_at(start + len(piece) - 1),
                strategy=strategy,
            )
        )
        if start + size >= len(text):  # this window reached the end
            return chunks
        start += step


# ── Structure-aware chunking ───────────────────────────────────────────

DEFAULT_MIN_SIZE = 300  # below this, a chunk absorbs the next section instead of standing alone

# Section headings seen in the real MITCs (measured, see docs/commit message):
#   "A. Annual Fees & Renewal Fees"   (SBI, IDFC)
#   "2. Finance Charges*:"            (IDFC, Axis, ICICI)
#   "iii. Late Payment Charges"       (IDFC, HDFC)
#   "7.Late Payment Charges (LPC):"   (ICICI, Axis: no space after the number)
# Deliberately NOT headings: "01.02.22 ..." / "36.99 Db" (table numbers), ALL
# CAPS or Title Case lines (mostly table cells and card names in these PDFs).
# Anchored, no nested quantifiers: linear time, no ReDoS on hostile text.
HEADING = re.compile(
    # Numbers may omit the space ("7.Late"); letters/roman numerals may not,
    # so "U.S. Dollars" or "i.e." are never headings.
    r"^(?:\d{1,2}\.[ \t]*|(?:[A-Z]|i{1,3}|iv|vi{0,3}|ix|x)\.[ \t]+)[A-Z(]",
    re.MULTILINE,
)


@dataclass(frozen=True)
class _Unit:
    start: int
    end: int
    heading: str | None  # the section this text belongs to
    opens_section: bool  # True if this unit begins with the heading line


def _cut(text: str, start: int, limit: int, floor: int) -> int:
    """Best cut position in (start, limit]: paragraph > line > space > hard cut.

    Paragraph/line breaks must be past `floor`, so we don't create fragments.
    Hard cut only for one "word" longer than the window (e.g. a long URL); it
    always moves forward, so the caller's loop can't run forever.
    """
    for sep, lo in (("\n\n", floor), ("\n", floor), (" ", start + 1)):
        pos = text.rfind(sep, lo, limit)
        if pos > start:
            return pos
    return limit


def _skip_space(text: str, pos: int, end: int) -> int:
    while pos < end and text[pos].isspace():
        pos += 1
    return pos


def _split_span(text: str, start: int, end: int, max_size: int) -> list[tuple[int, int]]:
    """Cut [start, end) into BALANCED pieces <= max_size at natural boundaries.

    Balanced: a 2100-char section becomes ~3 x 700, not 1000 + 1000 + 100.
    Tiny leftover tails carry no context and pollute search results
    (measured: they were most of the <100-char chunks on the real MITCs).
    """
    pieces: list[tuple[int, int]] = []
    while end - start > max_size:
        remaining = end - start
        n_pieces = -(-remaining // max_size)  # ceil division
        target = -(-remaining // n_pieces)
        limit = start + min(max_size, target + target // 10)  # 10% slack for a nicer cut
        cut = _cut(text, start, limit, floor=start + target // 2)
        pieces.append((start, cut))
        start = _skip_space(text, cut, end)
    if start < end:
        pieces.append((start, end))
    return pieces


def _units(text: str, max_size: int) -> list[_Unit]:
    """Sections between headings, each split into pieces <= max_size."""
    bounds = [0, *(m.start() for m in HEADING.finditer(text)), len(text)]
    units: list[_Unit] = []
    heading: str | None = None
    for s, e in zip(bounds, bounds[1:], strict=False):
        if s == e:
            continue
        is_heading = HEADING.match(text, s) is not None
        if is_heading:
            line_end = text.find("\n", s, e)
            heading = text[s : e if line_end == -1 else line_end].strip()[:120]
        for i, (ps, pe) in enumerate(_split_span(text, s, e, max_size)):
            units.append(_Unit(ps, pe, heading, opens_section=is_heading and i == 0))
    return units


def chunk_by_structure(
    pages: list[Page], max_size: int = DEFAULT_SIZE, min_size: int = DEFAULT_MIN_SIZE
) -> list[Chunk]:
    """Chunks that follow the document's own clause structure.

    1. Split the text at section headings (HEADING), so a chunk is "one
       clause", not "1000 characters that happen to start mid-word".
    2. Split any section longer than max_size at the most natural boundary
       (paragraph > line > space), never inside a word.
    3. Merge consecutive small pieces up to max_size, so a list of one-line
       items doesn't become dozens of tiny, context-free chunks. A new section
       starts a new chunk only once the current one has min_size chars.

    No overlap: boundaries are already at natural breaks, so a sentence is
    rarely split. metadata["heading"] holds the section the chunk starts in.
    """
    if max_size <= 0 or not 0 <= min_size <= max_size:
        raise ValueError(
            f"need 0 < max_size and 0 <= min_size <= max_size, got {max_size=}, {min_size=}"
        )
    _check_one_doc(pages)
    if not pages:
        return []
    joined = _Joined(pages)
    text = joined.text
    if not text.strip():
        return []

    groups: list[list[_Unit]] = []
    queue = deque(_units(text, max_size))
    while queue:
        u = queue.popleft()
        if groups:
            current = groups[-1]
            current_len = current[-1].end - current[0].start
            if u.end - current[0].start <= max_size and not (
                u.opens_section and current_len >= min_size
            ):
                current.append(u)
                continue
            # Orphan guard: a tiny chunk (often a lone heading like
            # "2. Finance Charges*:") can't take all of u, so take u's start,
            # cut at a natural break, and push the rest back.
            room = max_size - (u.start - current[0].start)
            if current_len < min_size and room >= min_size:
                cut = _cut(text, u.start, u.start + room, floor=u.start + room // 2)
                rest = _skip_space(text, cut, u.end)
                current.append(_Unit(u.start, cut, u.heading, u.opens_section))
                if rest < u.end:
                    queue.appendleft(_Unit(rest, u.end, u.heading, opens_section=False))
                continue
        groups.append([u])

    chunks: list[Chunk] = []
    strategy = f"structure_{max_size}_{min_size}"
    for g in groups:
        raw = text[g[0].start : g[-1].end]
        body = raw.strip()
        if not body:
            continue
        first = g[0].start + (len(raw) - len(raw.lstrip()))
        last = first + len(body) - 1
        chunks.append(
            Chunk(
                doc_id=pages[0].doc_id,
                chunk_index=len(chunks),
                text=body,
                page_start=joined.page_at(first),
                page_end=joined.page_at(last),
                strategy=strategy,
                metadata={"heading": g[0].heading} if g[0].heading else {},
            )
        )
    return chunks
