"""Generate synthetic credit-card statements.

    uv run python scripts/generate_statements.py            # 8 statements
    uv run python scripts/generate_statements.py -n 10

Writes:
  data/raw/statements/stmt-XX.pdf
  data/raw/statements/ground_truth.json   (correct numbers, for evals)
  data/manifest.jsonl                     (statement lines replaced; others kept)
"""

import argparse
import json
import os
import tempfile

from findocs.ingest.manifest import MANIFEST_PATH, RAW_DIR, ManifestEntry
from findocs.synthetic.render import render_pdf
from findocs.synthetic.statements import generate


def upsert_statements_in_manifest(new_entries: list[ManifestEntry]) -> None:
    kept: list[str] = []
    if MANIFEST_PATH.exists():
        for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip() and json.loads(line).get("type") != "statement":
                kept.append(line)
    lines = kept + [e.model_dump_json(exclude_none=True) for e in new_entries]
    # Atomic write: temp file + rename, so a crash never leaves half a manifest.
    fd, tmp = tempfile.mkstemp(dir=MANIFEST_PATH.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, MANIFEST_PATH)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-n", type=int, default=8, choices=range(1, 51), metavar="[1-50]")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    out_dir = RAW_DIR / "statements"
    out_dir.mkdir(parents=True, exist_ok=True)
    statements = generate(args.n, args.seed)

    entries = []
    for s in statements:
        file = f"statements/{s.id}.pdf"
        render_pdf(s, RAW_DIR / file)
        entries.append(
            ManifestEntry(
                id=s.id,
                title=f"{s.bank} credit card statement, {s.statement_date:%b %Y} (synthetic)",
                type="statement",
                bank=s.bank,
                date=s.statement_date,
                file=file,
            )
        )

    truth = {s.id: s.ground_truth() for s in statements}
    (out_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    upsert_statements_in_manifest(entries)
    print(f"Wrote {len(statements)} statements to {out_dir} and updated {MANIFEST_PATH.name}")


if __name__ == "__main__":
    main()
