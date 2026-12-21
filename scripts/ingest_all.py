"""Load every manifest document, chunk it, and store documents + chunks in Postgres.

    uv run python scripts/ingest_all.py                         # fixed 1000/150
    uv run python scripts/ingest_all.py --size 500 --overlap 75
    uv run python scripts/ingest_all.py --strategy structure    # clause-aware

Re-running is safe: each document's chunks for this strategy are replaced
atomically. Exit code 1 if any document fails.
"""

import argparse
import sys
import time

from findocs.db.connection import connect
from findocs.db.repository import replace_chunks, upsert_document
from findocs.ingest.chunking import (
    DEFAULT_MIN_SIZE,
    DEFAULT_OVERLAP,
    DEFAULT_SIZE,
    chunk_by_structure,
    chunk_fixed,
)
from findocs.ingest.loaders import load_pdf
from findocs.ingest.manifest import load_manifest
from findocs.ingest.pdf_safety import UnsafePDFError


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--strategy", choices=["fixed", "structure"], default="fixed")
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE, help="max chunk size (chars)")
    ap.add_argument("--overlap", type=int, default=DEFAULT_OVERLAP, help="fixed only")
    ap.add_argument("--min-size", type=int, default=DEFAULT_MIN_SIZE, help="structure only")
    args = ap.parse_args()

    def chunk(pages):
        if args.strategy == "structure":
            return chunk_by_structure(pages, max_size=args.size, min_size=args.min_size)
        return chunk_fixed(pages, size=args.size, overlap=args.overlap)

    failed, total = 0, 0
    t0 = time.perf_counter()
    with connect() as conn:
        for e in load_manifest():
            try:
                doc = load_pdf(e)
                chunks = chunk(doc.pages)
                if not chunks:
                    raise ValueError("no chunks produced")
                with conn.transaction():  # one document = one all-or-nothing unit
                    upsert_document(conn, e, doc.pdf)
                    n = replace_chunks(conn, e.id, chunks[0].strategy, chunks)
                total += n
                print(f"✓ {e.id:<28} {n:>4} chunks")
            except (UnsafePDFError, OSError, ValueError) as err:
                failed += 1
                print(f"✗ {e.id:<28} {err}")
    print(f"\n{total} chunks stored in {time.perf_counter() - t0:.1f}s; {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
