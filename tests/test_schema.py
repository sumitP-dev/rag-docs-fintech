"""Schema tests against the real Postgres container (`docker compose up -d`).

Skipped automatically when the DB is not reachable. Each test runs in a
transaction that is rolled back, so the database is left untouched.
"""

import psycopg
import pytest

from findocs.db.connection import connect

pytestmark = pytest.mark.db

SHA = "a" * 64
DOC = ("rbi-cc-md-2022", "Master Direction – Credit Card", "rbi", None, "https://rbi.org.in/x", SHA)
INSERT_DOC = (
    "INSERT INTO documents (id, title, doc_type, bank, source_url, sha256) "
    "VALUES (%s, %s, %s, %s, %s, %s)"
)


@pytest.fixture
def cur():
    try:
        conn = connect()
    except Exception as e:  # no DB, or no .env
        pytest.skip(f"Postgres not available: {type(e).__name__}")
    with conn, conn.cursor() as c:
        yield c
        conn.rollback()
    conn.close()


def test_pgvector_extension_installed(cur):
    cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    assert cur.fetchone() is not None


def test_insert_document_and_chunk_generates_tsv(cur):
    cur.execute(INSERT_DOC, DOC)
    cur.execute(
        "INSERT INTO chunks (document_id, strategy, chunk_index, text, page_start, page_end) "
        "VALUES (%s, 'fixed', 0, 'Late payment charges apply', 1, 1) RETURNING tsv::text",
        (DOC[0],),
    )
    assert "late" in cur.fetchone()[0]


@pytest.mark.parametrize(
    "bad",
    [
        ("../../etc/passwd", "t", "rbi", None, None, SHA),  # path traversal in id
        ("ok-id", "t", "blog", None, None, SHA),  # unknown doc_type
        ("ok-id", "t", "rbi", None, "http://insecure", SHA),  # non-https source
        ("ok-id", "t", "rbi", None, None, "not-a-hash"),  # bad sha256
    ],
)
def test_document_constraints_reject_bad_rows(cur, bad):
    with pytest.raises(psycopg.errors.CheckViolation):
        cur.execute(INSERT_DOC, bad)


def test_embedding_dimension_enforced(cur):
    cur.execute(INSERT_DOC, DOC)
    with pytest.raises(psycopg.errors.DataException):
        cur.execute(
            "INSERT INTO chunks (document_id, strategy, chunk_index, text, page_start, page_end,"
            " embedding) VALUES (%s, 'fixed', 0, 'x', 1, 1, %s::vector)",
            (DOC[0], "[1,2,3]"),
        )


def test_page_range_must_be_valid(cur):
    cur.execute(INSERT_DOC, DOC)
    with pytest.raises(psycopg.errors.CheckViolation):
        cur.execute(
            "INSERT INTO chunks (document_id, strategy, chunk_index, text, page_start, page_end)"
            " VALUES (%s, 'fixed', 0, 'x', 5, 2)",
            (DOC[0],),
        )
