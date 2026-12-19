import json

import pytest
from pydantic import ValidationError

from findocs.ingest.manifest import ManifestEntry, is_allowed_domain, load_manifest

GOOD_RBI = {
    "id": "rbi-cc-md-2022",
    "title": "Master Direction – Credit Card and Debit Card",
    "type": "rbi",
    "date": "2022-04-21",
    "source_url": "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12300",
    "file": "rbi/cc-md-2022.pdf",
}


def entry(**overrides):
    return ManifestEntry.model_validate(GOOD_RBI | overrides)


def test_valid_entry_parses():
    e = entry()
    assert e.path.name == "cc-md-2022.pdf"


@pytest.mark.parametrize(
    "host, ok",
    [
        ("rbi.org.in", True),
        ("www.rbi.org.in", True),
        ("RBI.ORG.IN", True),
        ("evilrbi.org.in", False),  # suffix trick
        ("rbi.org.in.evil.com", False),  # prefix trick
        ("hdfcbank.com.phish.io", False),
        ("rbidocs.rbi.org.in", True),
        ("www.hdfc.bank.in", True),
        ("phish.bank.in", False),  # .bank.in is not trusted wholesale
    ],
)
def test_domain_allowlist(host, ok):
    assert is_allowed_domain(host) is ok


@pytest.mark.parametrize(
    "url",
    [
        "http://www.rbi.org.in/x",  # not https
        "https://evilrbi.org.in/x",  # look-alike domain
        "https://rbi.org.in@evil.com/x",  # userinfo trick: real host is evil.com
        "javascript:alert(1)",
        "file:///etc/passwd",
    ],
)
def test_bad_source_urls_rejected(url):
    with pytest.raises(ValidationError):
        entry(source_url=url)


@pytest.mark.parametrize(
    "path",
    ["../../.ssh/id_rsa.pdf", "/etc/passwd.pdf", "rbi/../../secret.pdf", "rbi/notes.txt"],
)
def test_bad_file_paths_rejected(path):
    with pytest.raises(ValidationError):
        entry(file=path)


@pytest.mark.parametrize("bad_id", ["Has Caps", "../x", "a/b", "", "-leading-dash"])
def test_bad_ids_rejected(bad_id):
    with pytest.raises(ValidationError):
        entry(id=bad_id)


def test_unknown_keys_rejected():
    with pytest.raises(ValidationError):
        entry(sourceurl="typo")


def test_type_rules():
    with pytest.raises(ValidationError, match="source_url"):
        entry(source_url=None)
    with pytest.raises(ValidationError, match="bank"):
        entry(type="mitc", file="mitc/x.pdf")
    with pytest.raises(ValidationError, match="synthetic"):
        entry(type="statement", file="statements/s.pdf")
    ok = entry(type="statement", source_url=None, file="statements/s.pdf")
    assert ok.type == "statement"


def test_load_manifest_reports_line_number_and_duplicates(tmp_path):
    m = tmp_path / "manifest.jsonl"
    m.write_text(json.dumps(GOOD_RBI) + "\n\n" + json.dumps(GOOD_RBI | {"type": "x"}) + "\n")
    with pytest.raises(ValueError, match="line 3"):
        load_manifest(m)
    m.write_text(json.dumps(GOOD_RBI) + "\n" + json.dumps(GOOD_RBI) + "\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_manifest(m)
