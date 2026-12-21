"""Static HTML inspector for loaded documents (no server, no JavaScript).

Security: PDF text is untrusted input. Every string is passed through
html.escape, and a Content-Security-Policy forbids all scripts, so even a PDF
containing "<script>" can't run code in your browser.
"""

from html import escape
from pathlib import Path

from findocs.ingest.loaders import LoadedDocument

# No scripts, no remote loads, no forms. Inline CSS only.
CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"

STYLE = """
body{font:15px/1.5 system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}
h1{margin-bottom:.2rem} .muted{color:#666} table{border-collapse:collapse;width:100%;margin:1rem 0}
th,td{text-align:left;padding:.35rem .6rem;border-bottom:1px solid #e5e5e5} td.n{text-align:right}
details{border:1px solid #ddd;border-radius:8px;margin:.6rem 0;padding:.4rem .8rem}
summary{cursor:pointer;font-weight:600} .tag{font-size:12px;padding:1px 6px;border-radius:4px;background:#eef}
.page{border-top:1px dashed #ccc;margin-top:.6rem;padding-top:.4rem}
pre{white-space:pre-wrap;font:13px/1.45 ui-monospace,monospace;background:#fafafa;padding:.6rem;margin:.3rem 0}
.warn{color:#a15c00} .notice{background:#fff7e0;border:1px solid #f0d98a;padding:.5rem .8rem;border-radius:6px}
"""


def _doc_section(d: LoadedDocument, pdf_href: str) -> str:
    e = d.entry
    warn = ""
    if d.garbled_lines:
        warn += f' <span class="warn">⚠ {d.garbled_lines} unreadable lines dropped</span>'
    if d.empty_pages:
        warn += f' <span class="muted">empty pages: {escape(str(d.empty_pages))}</span>'
    pages = "".join(
        f'<div class="page"><a href="{escape(pdf_href)}#page={p.page_number}">'
        f"p. {p.page_number}</a> <span class='muted'>({len(p.text):,} chars)</span>"
        f"<pre>{escape(p.text)}</pre></div>"
        for p in d.pages
    )
    src = (
        f' · <a href="{escape(e.source_url)}" rel="noopener noreferrer">official source</a>'
        if e.source_url
        else ""
    )
    return (
        f'<details id="{escape(e.id)}"><summary>{escape(e.title)} '
        f'<span class="tag">{escape(e.type)}</span></summary>'
        f'<p class="muted">{escape(e.id)} · {d.pdf.page_count} pages · '
        f"{d.total_chars:,} chars · sha256 {d.pdf.sha256[:12]}…{src}{warn}</p>"
        f"{pages}</details>"
    )


def render_report(docs: list[LoadedDocument], out: Path) -> None:
    rows = "".join(
        f'<tr><td><a href="#{escape(d.entry.id)}">{escape(d.entry.id)}</a></td>'
        f"<td>{escape(d.entry.type)}</td><td>{escape(d.entry.bank or '-')}</td>"
        f'<td class="n">{d.pdf.page_count}</td><td class="n">{d.total_chars:,}</td></tr>'
        for d in docs
    )
    # PDF links are relative to the report, so they work from data/processed/.
    sections = "".join(_doc_section(d, Path("..", "raw", d.entry.file).as_posix()) for d in docs)
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<title>findocs - document inspector</title><style>{STYLE}</style></head><body>
<h1>Document inspector</h1>
<p class="muted">What the loader extracted, page by page. Local file, not shared.</p>
<p class="notice">Public documents and synthetic statements only. Not financial advice.</p>
<table><tr><th>id</th><th>type</th><th>bank</th><th>pages</th><th>chars</th></tr>{rows}</table>
{sections}
</body></html>"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
