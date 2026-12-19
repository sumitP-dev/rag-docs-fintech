"""data/manifest.jsonl: one validated record per source document.

Security: the manifest is input like any other, so every field is validated:
- `id` is a safe slug (it later becomes part of URLs and file names).
- `file` must stay inside data/raw/ — blocks path traversal (`../../.ssh/id_rsa`).
- `source_url` must be https on an allowlisted official domain, so a citation
  can never point users to a look-alike phishing site.
"""

import datetime as dt
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DATA_ROOT = Path(__file__).resolve().parents[3] / "data"
RAW_DIR = DATA_ROOT / "raw"
MANIFEST_PATH = DATA_ROOT / "manifest.jsonl"

# Official domains only. Add a bank's domain here deliberately, after checking it.
ALLOWED_SOURCE_DOMAINS = frozenset(
    {
        "rbi.org.in",
        "hdfcbank.com",
        "icicibank.com",
        "sbicard.com",
        "axisbank.com",
        "kotak.com",
        "idfcfirstbank.com",
        "aubank.in",
        # RBI-mandated .bank.in domains (banks are migrating to these). Listed one
        # by one on purpose: allowing all of "bank.in" would trust every bank.
        "hdfc.bank.in",
        "axis.bank.in",  # axisbank.com PDFs 301-redirect here (seen Dec 2026)
        "icici.bank.in",
        "idfcfirst.bank.in",
        "au.bank.in",
        "kotak.bank.in",
    }
)

DocType = Literal["rbi", "mitc", "statement"]


def is_allowed_domain(host: str) -> bool:
    """Exact domain or a real subdomain of it.

    A plain `host.endswith("rbi.org.in")` would accept `evilrbi.org.in`;
    requiring the "." boundary closes that hole.
    """
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in ALLOWED_SOURCE_DOMAINS)


def validate_source_url(url: str) -> str:
    """Single source of truth for "is this URL safe to cite and to download from".

    Used by the manifest AND by the downloader on every redirect hop.
    """
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise ValueError("URL must be a plain https URL")
    if u.port not in (None, 443):
        raise ValueError("URL must use the default https port")
    if not is_allowed_domain(u.hostname):
        raise ValueError(f"domain not in ALLOWED_SOURCE_DOMAINS: {u.hostname}")
    return url


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)  # typos in keys fail loudly

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,99}$")  # same rule as the DB CHECK
    title: str = Field(min_length=1, max_length=500)
    type: DocType
    bank: str | None = Field(default=None, max_length=100)
    date: dt.date | None = None
    source_url: str | None = None
    file: str  # path relative to data/raw/, e.g. "rbi/cc-master-direction-2022.pdf"

    @field_validator("source_url")
    @classmethod
    def _official_https_only(cls, v: str | None) -> str | None:
        return None if v is None else validate_source_url(v)

    @field_validator("file")
    @classmethod
    def _inside_raw_dir(cls, v: str) -> str:
        p = Path(v)
        if p.is_absolute() or ".." in p.parts:
            raise ValueError("file must be a relative path inside data/raw/")
        if p.suffix.lower() != ".pdf":
            raise ValueError("file must be a .pdf")
        # Belt and braces: resolve symlinks and confirm we're still in RAW_DIR.
        if not (RAW_DIR / p).resolve().is_relative_to(RAW_DIR.resolve()):
            raise ValueError("file resolves outside data/raw/")
        return v

    @model_validator(mode="after")
    def _type_rules(self) -> "ManifestEntry":
        if self.type in ("rbi", "mitc") and self.source_url is None:
            raise ValueError("public documents need a source_url for citations")
        if self.type == "mitc" and not self.bank:
            raise ValueError("mitc documents need a bank")
        if self.type == "statement" and self.source_url is not None:
            raise ValueError("statements are synthetic and have no source_url")
        return self

    @property
    def path(self) -> Path:
        return RAW_DIR / self.file


def load_manifest(path: Path = MANIFEST_PATH) -> list[ManifestEntry]:
    """Parse and validate every line. Fails on the first bad line, with its number."""
    entries: list[ManifestEntry] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = ManifestEntry.model_validate(json.loads(line))
        except Exception as e:
            raise ValueError(f"{path.name} line {lineno}: {e}") from e
        if entry.id in seen:
            raise ValueError(f"{path.name} line {lineno}: duplicate id {entry.id!r}")
        seen.add(entry.id)
        entries.append(entry)
    return entries
