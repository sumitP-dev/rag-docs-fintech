"""Postgres connection helper.

Security: always pass user values as query *parameters* (`%s`), never with
f-strings — ruff's S608 rule flags string-built SQL.
"""

import psycopg

from findocs.config import Settings, get_settings


def connect(settings: Settings | None = None) -> psycopg.Connection:
    s = settings or get_settings()
    # Short timeout: fail fast with a clear error instead of hanging.
    return psycopg.connect(s.database_dsn(), connect_timeout=3)
