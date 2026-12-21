"""Load every manifest document, chunk it, and store documents + chunks in Postgres.

    uv run python scripts/ingest_all.py                    # fixed 1000/150
    uv run python scripts/ingest_all.py --size 500 --overlap 75

Re-running is safe: each document's chunks for this strategy are replaced
atomically. Exit code 1 if any document fails.
"""

import argparse
import sys
import time

from findocs.db.connection import connect
from findocs.db.repository import replace_chunks, upsert_document
from findocs.ingest.chunking import DEFAULT_OVERLAP, DEFAULT_SIZE, chunk_fixed
from findocs.ingest.loaders import load_pdf
from findocs.ingest.manifest import load_manifest
from findocs.ingest.pdf_safety import UnsafePDFError


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--size", type=int, default=DEFAULT_SIZE)
    ap.add_argument("--overlap", type=int, default=DEFAULT_OVERLAP)
    args = ap.parse_args()

    failed, total = 0, 0
    t0 = time.perf_counter()
    with connect() as conn:
        for e in load_manifest():
            try:
                doc = load_pdf(e)
                chunks = chunk_fixed(doc.pages, size=args.size, overlap=args.overlap)
                with conn.transaction():  # one document = one all-or-nothing unit
                    upsert_document(conn, e, doc.pdf)
                    n = replace_chunks(conn, e.id, f"fixed_{args.size}_{args.overlap}", chunks)
                total += n
                print(f"✓ {e.id:<28} {n:>4} chunks")
            except (UnsafePDFError, OSError, ValueError) as err:
                failed += 1
                print(f"✗ {e.id:<28} {err}")
    print(f"\n{total} chunks stored in {time.perf_counter() - t0:.1f}s; {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
