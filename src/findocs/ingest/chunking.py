"""Split loaded pages into chunks for embedding and retrieval.

Why chunk at all? An embedding squeezes a text into one vector. A whole
60-page MITC as one vector is a blur: "late fee" and "lounge access" average
out. Small chunks keep each vector about one idea, so a question about late
fees lands on the late-fee paragraph. Too small, though, and a chunk loses the
context it needs ("Rs. 500" — for what?). Chunk size is that tradeoff.
"""

import bisect
from dataclasses import dataclass, field

from findocs.ingest.loaders import Page

# Defaults, in characters. ~4 chars ≈ 1 token for English, so 1000 chars ≈
# 250 tokens. bge-small-en-v1.5 reads at most 512 tokens and SILENTLY drops
# the rest, so chunks must stay well under ~2000 chars or their tails vanish.
DEFAULT_SIZE = 1000
DEFAULT_OVERLAP = 150  # ~15%: a sentence cut at a boundary appears whole in one chunk

PAGE_SEPARATOR = "\n\n"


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
    if len({p.doc_id for p in pages}) > 1:
        raise ValueError("chunk_fixed takes the pages of exactly one document")
    if not pages:
        return []

    # 2. Join pages, remembering where each page starts in the joined text.
    #    Separator chars sit before the next page's start, so bisect assigns
    #    them to the previous page, as the contract requires.
    starts: list[int] = []
    numbers: list[int] = []
    offset = 0
    for p in pages:
        starts.append(offset)
        numbers.append(p.page_number)
        offset += len(p.text) + len(PAGE_SEPARATOR)
    text = PAGE_SEPARATOR.join(p.text for p in pages)
    if not text.strip():
        return []

    def page_at(char_offset: int) -> int:
        return numbers[bisect.bisect_right(starts, char_offset) - 1]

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
