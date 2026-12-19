"""Load every document in data/manifest.jsonl and print a summary.

    uv run python scripts/load_summary.py

Exit code 1 if any document fails, so CI can use it later.
"""

import sys

from findocs.ingest.loaders import load_pdf
from findocs.ingest.manifest import load_manifest
from findocs.ingest.pdf_safety import UnsafePDFError


def main() -> int:
    entries = load_manifest()  # a bad manifest line stops everything: fix it first
    failures: list[str] = []
    hashes: dict[str, str] = {}

    print(f"{'id':<32} {'type':<10} {'pages':>5} {'empty':>5} {'chars':>9}  avg/page")
    print("-" * 78)
    for e in entries:
        try:
            doc = load_pdf(e)
        except (UnsafePDFError, OSError) as err:
            failures.append(f"{e.id}: {err}")
            print(f"{e.id:<32} {e.type:<10} FAILED  ({err})")
            continue
        if (dup := hashes.get(doc.pdf.sha256)) is not None:
            failures.append(f"{e.id}: same file content as {dup}")
        hashes[doc.pdf.sha256] = e.id
        avg = doc.total_chars // max(len(doc.pages), 1)
        print(
            f"{e.id:<32} {e.type:<10} {doc.pdf.page_count:>5} {len(doc.empty_pages):>5} "
            f"{doc.total_chars:>9,}  {avg:>7,}"
        )
        if doc.garbled_lines:
            print(f"{'':<32} ⚠ dropped {doc.garbled_lines} unreadable line(s) (broken font map)")
        if doc.empty_pages and len(doc.empty_pages) > doc.pdf.page_count // 2:
            print(f"{'':<32} ⚠ mostly empty: probably a scanned PDF (needs OCR)")

    by_type: dict[str, int] = {}
    for e in entries:
        by_type[e.type] = by_type.get(e.type, 0) + 1
    print("-" * 78)
    print(f"{len(entries)} documents: {by_type}")
    if failures:
        print(f"\n{len(failures)} problem(s):", *failures, sep="\n  - ")
        return 1
    print("All documents loaded ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
