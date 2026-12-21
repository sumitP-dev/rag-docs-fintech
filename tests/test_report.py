import re

import pymupdf
import pytest

from findocs.ingest import manifest as manifest_mod
from findocs.ingest.loaders import load_pdf
from findocs.ingest.manifest import ManifestEntry
from findocs.viz.report import render_report

PAYLOAD = '<script>alert("x")</script><img src=x onerror=alert(1)>'


@pytest.fixture
def malicious_doc(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest_mod, "RAW_DIR", tmp_path)
    (tmp_path / "mitc").mkdir()
    pdf = pymupdf.open()
    pdf.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), f"Annual fee {PAYLOAD}")
    pdf.save(tmp_path / "mitc" / "evil.pdf")
    entry = ManifestEntry(
        id="evil-doc",
        title=f"Evil {PAYLOAD}",
        type="mitc",
        bank="Test",
        source_url="https://www.hdfc.bank.in/x.pdf",
        file="mitc/evil.pdf",
    )
    return load_pdf(entry)


def test_pdf_text_and_titles_are_escaped(malicious_doc, tmp_path):
    out = tmp_path / "r.html"
    render_report([malicious_doc], out)
    html = out.read_text()
    assert "<script>" not in html
    assert "<img" not in html
    assert "&lt;script&gt;" in html  # shown as text, not executed


def test_csp_blocks_all_scripts(malicious_doc, tmp_path):
    out = tmp_path / "r.html"
    render_report([malicious_doc], out)
    csp = re.search(r'Content-Security-Policy" content="([^"]+)"', out.read_text()).group(1)
    assert "default-src 'none'" in csp
    assert "script-src" not in csp  # nothing re-allows scripts
    assert "Not financial advice" in out.read_text()
