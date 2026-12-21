"""Build a local HTML page showing every document as the loader sees it.

    uv run python scripts/inspect_docs.py          # writes data/processed/inspect.html
    open data/processed/inspect.html

The output is gitignored (data/processed/).
"""

from findocs.ingest.loaders import load_pdf
from findocs.ingest.manifest import DATA_ROOT, load_manifest
from findocs.viz.report import render_report

OUT = DATA_ROOT / "processed" / "inspect.html"


def main() -> None:
    docs = [load_pdf(e) for e in load_manifest()]
    render_report(docs, OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
