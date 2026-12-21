"""Write documents and chunks to Postgres.

Rules:
- Parameters only (%s), never string-built SQL (ruff S608 enforces it).
- Re-ingesting is idempotent: replace_chunks swaps a document's chunks for one
  strategy inside a single transaction, so a crash mid-way leaves the OLD
  chunks intact instead of a half-written mix.
"""

import psycopg
from psycopg.types.json import Jsonb

from findocs.ingest.chunking import Chunk
from findocs.ingest.manifest import ManifestEntry
from findocs.ingest.pdf_safety import CheckedPDF


def upsert_document(conn: psycopg.Connection, entry: ManifestEntry, pdf: CheckedPDF) -> None:
    conn.execute(
        """
        INSERT INTO documents (id, title, doc_type, bank, source_url, published_date,
                               sha256, page_count)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET
            title = EXCLUDED.title, doc_type = EXCLUDED.doc_type, bank = EXCLUDED.bank,
            source_url = EXCLUDED.source_url, published_date = EXCLUDED.published_date,
            sha256 = EXCLUDED.sha256, page_count = EXCLUDED.page_count
        """,
        (
            entry.id,
            entry.title,
            entry.type,
            entry.bank,
            entry.source_url,
            entry.date,
            pdf.sha256,
            pdf.page_count,
        ),
    )


def replace_chunks(
    conn: psycopg.Connection, doc_id: str, strategy: str, chunks: list[Chunk]
) -> int:
    """Atomically replace all chunks of (doc_id, strategy). Returns rows written."""
    for c in chunks:
        # Defence in depth: never let a bug write one document's text under another's id.
        if c.doc_id != doc_id or c.strategy != strategy:
            raise ValueError(f"chunk {c.chunk_index} belongs to {c.doc_id}/{c.strategy}")
    with conn.transaction():
        conn.execute(
            "DELETE FROM chunks WHERE document_id = %s AND strategy = %s", (doc_id, strategy)
        )
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chunks (document_id, strategy, chunk_index, text,
                                    page_start, page_end, metadata)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        c.doc_id,
                        c.strategy,
                        c.chunk_index,
                        c.text,
                        c.page_start,
                        c.page_end,
                        Jsonb(c.metadata),
                    )
                    for c in chunks
                ],
            )
    return len(chunks)
