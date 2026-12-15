"""PostgreSQL access for the existing DevForge schema."""

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
pool = None


def open_db():
    global pool
    url = urlsplit(os.environ["DATABASE_URL"])
    params = dict(parse_qsl(url.query))
    schema = params.pop("schema", "public")
    params.pop("connection_limit", None)
    params.pop("pgbouncer", None)

    def configure(conn):
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        conn.commit()

    pool = ConnectionPool(
        urlunsplit(url._replace(query=urlencode(params))),
        open=True,
        min_size=0,
        max_size=12,
        configure=configure,
        timeout=30,
        check=ConnectionPool.check_connection,
        kwargs={"row_factory": dict_row, "connect_timeout": 15},
    )


@contextmanager
def database():
    with pool.connection() as conn:
        yield conn


def now():
    return datetime.now(timezone.utc)


def insert(conn, table, **fields):
    fields = {"id": uuid4().hex, **fields}
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        sql.Identifier(table),
        sql.SQL(",").join(map(sql.Identifier, fields)),
        sql.SQL(",").join(sql.Placeholder() for _ in fields),
    )
    return conn.execute(query, tuple(fields.values())).fetchone()


def owned(conn, project_id, user_id, lock=False):
    query = 'SELECT * FROM "Project" WHERE id=%s AND "ownerId"=%s'
    row = conn.execute(
        query + (" FOR UPDATE" if lock else ""), (project_id, user_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Project not found")
    return row
