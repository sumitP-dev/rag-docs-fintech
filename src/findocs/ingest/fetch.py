"""Download public PDFs, treating the network as hostile.

Defences:
- Redirects are followed MANUALLY and every hop is re-validated (https +
  allowlisted domain). Auto-follow would let one compromised link send us to
  any host on the internet.
- Hard size cap while streaming: we stop reading at MAX_FILE_BYTES, even if
  the server lies about (or omits) Content-Length.
- Timeouts on connect and read, so a slow server can't hang ingestion.
- Download to a temp file, run the PDF safety checks, and only then move it
  into place. A failed or malicious download never sits at the final path.
- Never sends cookies/credentials; identifies itself honestly.
- We do not attempt to get past CAPTCHAs or bot checks: if a site serves
  one, the download fails and a human fetches the file in a browser.
"""

import os
import tempfile
from pathlib import Path
from urllib.parse import urljoin

import httpx

from findocs.ingest.manifest import validate_source_url
from findocs.ingest.pdf_safety import MAX_FILE_BYTES, CheckedPDF, UnsafePDFError, check_pdf

MAX_REDIRECTS = 3
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
USER_AGENT = "findocs-fetcher/0.1 (educational RAG project; public documents only)"


class FetchError(RuntimeError):
    pass


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        follow_redirects=False,  # we follow them ourselves, validating each hop
        headers={"User-Agent": USER_AGENT, "Accept": "application/pdf"},
        verify=True,  # TLS certificate verification: never turn this off
    )


def fetch_pdf(url: str, dest: Path, client: httpx.Client) -> CheckedPDF:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        try:
            validate_source_url(current)
        except ValueError as e:
            raise FetchError(f"blocked URL {current!r}: {e}") from e

        with client.stream("GET", current) as resp:
            if resp.is_redirect:
                location = resp.headers.get("location")
                if not location:
                    raise FetchError("redirect without Location header")
                current = urljoin(current, location)  # relative redirects allowed
                continue
            if resp.status_code != 200:
                raise FetchError(f"HTTP {resp.status_code} from {current}")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_FILE_BYTES:
                raise FetchError(f"declared size {declared} exceeds {MAX_FILE_BYTES}")
            return _save_checked(resp, dest)
    raise FetchError(f"more than {MAX_REDIRECTS} redirects")


def _save_checked(resp: httpx.Response, dest: Path) -> CheckedPDF:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, suffix=".part")
    tmp = Path(tmp_name)
    try:
        received = 0
        with os.fdopen(fd, "wb") as f:
            for block in resp.iter_bytes():
                received += len(block)
                if received > MAX_FILE_BYTES:
                    raise FetchError(f"download exceeded {MAX_FILE_BYTES} bytes")
                f.write(block)
        try:
            check_pdf(tmp)  # e.g. a CAPTCHA/HTML page served as ".pdf" fails here
        except UnsafePDFError as e:
            raise FetchError(f"downloaded file failed safety checks: {e}") from e
        os.replace(tmp, dest)  # atomic: dest is either absent or a checked PDF
        return check_pdf(dest)
    finally:
        tmp.unlink(missing_ok=True)
