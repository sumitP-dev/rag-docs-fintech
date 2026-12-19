"""Downloader tests. No real network: httpx.MockTransport plays the server."""

import httpx
import pymupdf
import pytest

from findocs.ingest import fetch, pdf_safety
from findocs.ingest.fetch import FetchError, fetch_pdf

OK_URL = "https://www.hdfc.bank.in/docs/mitc.pdf"


def pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Most Important Terms and Conditions")
    data = doc.tobytes()
    doc.close()
    return data


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def test_downloads_valid_pdf(tmp_path):
    body = pdf_bytes()
    c = client_for(lambda req: httpx.Response(200, content=body))
    checked = fetch_pdf(OK_URL, tmp_path / "m.pdf", c)
    assert checked.page_count == 1
    assert (tmp_path / "m.pdf").read_bytes() == body


def test_follows_redirect_to_allowed_domain(tmp_path):
    body = pdf_bytes()

    def handler(req):
        if req.url.host == "www.axisbank.com":
            return httpx.Response(301, headers={"location": "https://www.axis.bank.in/m.pdf"})
        return httpx.Response(200, content=body)

    fetch_pdf("https://www.axisbank.com/m.pdf", tmp_path / "a.pdf", client_for(handler))
    assert (tmp_path / "a.pdf").exists()


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.com/m.pdf",  # off-allowlist host
        "http://www.hdfc.bank.in/m.pdf",  # downgrade to plain http
        "https://www.hdfc.bank.in:8443/m.pdf",  # unusual port
        "https://169.254.169.254/latest/meta-data",  # cloud metadata (SSRF)
    ],
)
def test_redirect_to_unsafe_target_blocked(tmp_path, location):
    c = client_for(lambda req: httpx.Response(302, headers={"location": location}))
    with pytest.raises(FetchError, match="blocked URL"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", c)
    assert not (tmp_path / "x.pdf").exists()


def test_redirect_loop_stopped(tmp_path):
    c = client_for(lambda req: httpx.Response(302, headers={"location": OK_URL}))
    with pytest.raises(FetchError, match="redirects"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", c)


def test_captcha_html_page_rejected_and_not_saved(tmp_path):
    html = b"<html><title>Verify you are human</title>captcha</html>"
    c = client_for(lambda req: httpx.Response(200, content=html))
    with pytest.raises(FetchError, match="safety checks"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", c)
    assert list(tmp_path.iterdir()) == []  # temp file cleaned up too


def test_oversize_stream_aborted_even_without_content_length(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_FILE_BYTES", 1000)
    monkeypatch.setattr(pdf_safety, "MAX_FILE_BYTES", 1000)

    def handler(req):
        return httpx.Response(200, content=iter([b"%PDF-" + b"x" * 600, b"y" * 600]))

    with pytest.raises(FetchError, match="exceeded"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", client_for(handler))
    assert list(tmp_path.iterdir()) == []


def test_declared_oversize_rejected_before_download(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_FILE_BYTES", 1000)
    c = client_for(lambda req: httpx.Response(200, headers={"content-length": "999999"}))
    with pytest.raises(FetchError, match="declared size"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", c)


def test_http_error_reported(tmp_path):
    c = client_for(lambda req: httpx.Response(403))
    with pytest.raises(FetchError, match="HTTP 403"):
        fetch_pdf(OK_URL, tmp_path / "x.pdf", c)


def test_initial_url_must_be_allowed(tmp_path):
    c = client_for(lambda req: httpx.Response(200, content=pdf_bytes()))
    with pytest.raises(FetchError, match="blocked URL"):
        fetch_pdf("https://random-pdf-mirror.com/mitc.pdf", tmp_path / "x.pdf", c)


def test_real_client_verifies_tls():
    # The real client must never disable certificate checks.
    with fetch.make_client() as c:
        assert c._transport._pool._ssl_context.verify_mode.name == "CERT_REQUIRED"
