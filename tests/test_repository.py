"""Repository tests against the real Postgres container. Skipped without a DB.

Each test runs inside an outer transaction that is rolled back, so nothing is
left behind (replace_chunks' own transaction becomes a savepoint inside it).
"""

from pathlib import Path

import psycopg
import pytest

from findocs.db.connection import connect
from findocs.db.repository import replace_chunks, upsert_document
from findocs.ingest.chunking import Chunk
from findocs.ingest.manifest import ManifestEntry
from findocs.ingest.pdf_safety import CheckedPDF

pytestmark = pytest.mark.db

ENTRY = ManifestEntry(
    id="test-repo-doc",
    title="Repo test MITC",
    type="mitc",
    bank="Test Bank",
    source_url="https://www.hdfc.bank.in/x.pdf",
    file="mitc/x.pdf",
)
PDF = CheckedPDF(path=Path("x.pdf"), sha256="b" * 64, size_bytes=10, page_count=3)
STRATEGY = "fixed_100_10"


def chunk(i: int, text: str = "Late fee is Rs. 500", **kw) -> Chunk:
    values = dict(
        doc_id=ENTRY.id, chunk_index=i, text=text, page_start=1, page_end=1, strategy=STRATEGY
    )
    return Chunk(**(values | kw))


@pytest.fixture
def conn():
    try:
        c = connect()
    except Exception as e:
        pytest.skip(f"Postgres not available: {type(e).__name__}")
    with c.transaction(force_rollback=True):
        yield c
    c.close()


def rows(conn):
    return conn.execute(
        "SELECT chunk_index, text, metadata FROM chunks WHERE document_id = %s ORDER BY 1",
        (ENTRY.id,),
    ).fetchall()


def test_roundtrip(conn):
    upsert_document(conn, ENTRY, PDF)
    n = replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0), chunk(1, metadata={"k": "v"})])
    assert n == 2
    assert rows(conn) == [(0, "Late fee is Rs. 500", {}), (1, "Late fee is Rs. 500", {"k": "v"})]


def test_reingest_replaces_instead_of_duplicating(conn):
    upsert_document(conn, ENTRY, PDF)
    replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0), chunk(1), chunk(2)])
    upsert_document(conn, ENTRY, PDF)  # second ingest of the same document
    replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0, "new text")])
    assert rows(conn) == [(0, "new text", {})]


def test_sql_injection_text_is_stored_as_data(conn):
    evil = "x'); DROP TABLE chunks; --"
    upsert_document(conn, ENTRY, PDF)
    replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0, evil)])
    assert rows(conn)[0][1] == evil  # stored verbatim, table still exists


def test_failed_replace_keeps_old_chunks(conn):
    upsert_document(conn, ENTRY, PDF)
    replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0, "old")])
    bad = [chunk(0, "new"), chunk(1, "new", page_start=5, page_end=2)]  # violates CHECK
    with pytest.raises(psycopg.errors.CheckViolation):
        replace_chunks(conn, ENTRY.id, STRATEGY, bad)
    assert rows(conn) == [(0, "old", {})]  # atomic: nothing half-replaced


def test_chunk_from_another_document_rejected(conn):
    upsert_document(conn, ENTRY, PDF)
    with pytest.raises(ValueError, match="belongs to"):
        replace_chunks(conn, ENTRY.id, STRATEGY, [chunk(0, doc_id="other-doc")])
