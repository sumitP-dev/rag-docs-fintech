"""Download every public document in data/manifest.jsonl that isn't on disk yet.

    uv run python scripts/fetch_documents.py

Uses the hardened downloader (findocs.ingest.fetch). Sites that serve a
CAPTCHA (e.g. rbidocs.rbi.org.in) will fail here by design: download those
in a browser and save them at the manifest's `file` path.
"""

import sys

from findocs.ingest.fetch import FetchError, fetch_pdf, make_client
from findocs.ingest.manifest import load_manifest


def main() -> int:
    todo = [e for e in load_manifest() if e.source_url and not e.path.exists()]
    if not todo:
        print("Nothing to fetch: every public document is already on disk.")
        return 0
    failed = 0
    with make_client() as client:
        for e in todo:
            url = e.source_url or ""  # always set: filtered above
            try:
                c = fetch_pdf(url, e.path, client)
                print(f"✓ {e.id:<28} {c.page_count:>4} pages  {c.size_bytes / 1024:>7.0f} KB")
            except FetchError as err:
                failed += 1
                print(f"✗ {e.id:<28} {err}")
    print(f"\n{len(todo) - failed}/{len(todo)} downloaded.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
