"""Durable, isolated PostgreSQL job and artifact storage for Game Creator."""
from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


def database_url() -> str:
    value = (os.getenv("VELORA_GAME_CREATOR_DATABASE_URL") or os.getenv("VELORA_SOLAR_DATABASE_URL") or "").strip()
    if not value:
        raise RuntimeError("game creator database not configured")
    return value


@lru_cache(maxsize=3)
def initialize(url: str) -> None:
    with psycopg.connect(url, connect_timeout=10) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(724366140)")
        connection.execute("CREATE SCHEMA IF NOT EXISTS velora_game_creator")
        connection.execute("""CREATE TABLE IF NOT EXISTS velora_game_creator.jobs (
            id UUID PRIMARY KEY, tenant TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            request_hash TEXT NOT NULL, kind TEXT NOT NULL, game_id UUID NOT NULL,
            version INTEGER NOT NULL, source_version INTEGER, request_json JSONB NOT NULL,
            state TEXT NOT NULL DEFAULT 'queued', error_code TEXT, attempts INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE(tenant,idempotency_key), UNIQUE(game_id,version)
        )""")
        connection.execute("""CREATE TABLE IF NOT EXISTS velora_game_creator.games (
            game_id UUID NOT NULL, version INTEGER NOT NULL, tenant TEXT NOT NULL,
            parent_version INTEGER, spec JSONB NOT NULL, metadata JSONB NOT NULL,
            preview_html BYTEA NOT NULL, zip_data BYTEA NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(game_id,version)
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS game_creator_jobs_ready ON velora_game_creator.jobs(state,updated_at)")


def connect():
    url = database_url()
    initialize(url)
    return psycopg.connect(url, connect_timeout=10, row_factory=dict_row)


def _fingerprint(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def enqueue_generate(payload: dict, key: str) -> tuple[dict, bool]:
    request = {"kind": "generate", **payload}
    digest = _fingerprint(request)
    job_id, game_id = str(uuid4()), str(uuid4())
    with connect() as connection:
        connection.execute("SET LOCAL statement_timeout='15s'")
        current = connection.execute(
            "SELECT * FROM velora_game_creator.jobs WHERE tenant=%s AND idempotency_key=%s",
            ("ai-poker", key),
        ).fetchone()
        if current:
            if current["request_hash"] != digest:
                raise ValueError("idempotency_key_conflict")
            return current, False
        count = connection.execute(
            "SELECT COUNT(*) AS n FROM velora_game_creator.jobs WHERE tenant=%s AND created_at>now()-interval '1 hour'",
            ("ai-poker",),
        ).fetchone()["n"]
        if count >= 30:
            raise ValueError("hourly_job_limit")
        row = connection.execute("""INSERT INTO velora_game_creator.jobs
            (id,tenant,idempotency_key,request_hash,kind,game_id,version,request_json)
            VALUES (%s,%s,%s,%s,'generate',%s,1,%s::jsonb)
            ON CONFLICT (tenant,idempotency_key) DO NOTHING RETURNING *""",
            (job_id, "ai-poker", key, digest, game_id, json.dumps(request)),
        ).fetchone()
        if not row:
            row = connection.execute("SELECT * FROM velora_game_creator.jobs WHERE tenant=%s AND idempotency_key=%s",
                                     ("ai-poker", key)).fetchone()
            if not row or row["request_hash"] != digest:
                raise ValueError("idempotency_key_conflict")
            return row, False
        connection.execute("SELECT pg_notify('velora_game_creator_jobs', %s)", (job_id,))
        return row, True


def enqueue_correction(game_id: str, source_version: int, instruction: str, key: str) -> tuple[dict, bool]:
    request = {"kind": "correct", "game_id": game_id, "source_version": source_version,
               "instruction": instruction}
    digest = _fingerprint(request)
    with connect() as connection:
        connection.execute("SET LOCAL statement_timeout='15s'")
        current = connection.execute(
            "SELECT * FROM velora_game_creator.jobs WHERE tenant=%s AND idempotency_key=%s",
            ("ai-poker", key),
        ).fetchone()
        if current:
            if current["request_hash"] != digest:
                raise ValueError("idempotency_key_conflict")
            return current, False
        connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (game_id,))
        base = connection.execute("""SELECT 1 FROM velora_game_creator.games
            WHERE game_id=%s AND version=%s AND tenant='ai-poker'""", (game_id, source_version)).fetchone()
        if not base:
            raise ValueError("source_version_not_found")
        count = connection.execute(
            "SELECT COUNT(*) AS n FROM velora_game_creator.jobs WHERE tenant=%s AND created_at>now()-interval '1 hour'",
            ("ai-poker",),
        ).fetchone()["n"]
        if count >= 30:
            raise ValueError("hourly_job_limit")
        next_version = connection.execute("""SELECT COALESCE(MAX(version),0)+1 AS version
            FROM velora_game_creator.jobs WHERE game_id=%s""", (game_id,)).fetchone()["version"]
        job_id = str(uuid4())
        row = connection.execute("""INSERT INTO velora_game_creator.jobs
            (id,tenant,idempotency_key,request_hash,kind,game_id,version,source_version,request_json)
            VALUES (%s,%s,%s,%s,'correct',%s,%s,%s,%s::jsonb)
            ON CONFLICT (tenant,idempotency_key) DO NOTHING RETURNING *""",
            (job_id, "ai-poker", key, digest, game_id, next_version, source_version, json.dumps(request)),
        ).fetchone()
        if not row:
            row = connection.execute("SELECT * FROM velora_game_creator.jobs WHERE tenant=%s AND idempotency_key=%s",
                                     ("ai-poker", key)).fetchone()
            if not row or row["request_hash"] != digest:
                raise ValueError("idempotency_key_conflict")
            return row, False
        connection.execute("SELECT pg_notify('velora_game_creator_jobs', %s)", (job_id,))
        return row, True


def claim_job() -> dict | None:
    with connect() as connection:
        row = connection.execute("""SELECT * FROM velora_game_creator.jobs WHERE
            state='queued' OR (state='running' AND updated_at < now()-interval '3 minutes')
            ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1""").fetchone()
        if not row:
            return None
        if row["attempts"] >= 3:
            connection.execute("""UPDATE velora_game_creator.jobs SET state='failed',
                error_code='retry_exhausted',updated_at=now() WHERE id=%s""", (row["id"],))
            return None
        connection.execute("""UPDATE velora_game_creator.jobs SET state='running',
            attempts=attempts+1,updated_at=now() WHERE id=%s""", (row["id"],))
        return row


def get_job(job_id: str) -> dict | None:
    with connect() as connection:
        return connection.execute("SELECT * FROM velora_game_creator.jobs WHERE id=%s AND tenant='ai-poker'",
                                  (job_id,)).fetchone()


def get_game(game_id: str, version: int, *, include_data: bool = False) -> dict | None:
    columns = "*" if include_data else "game_id,version,tenant,parent_version,spec,metadata,created_at"
    with connect() as connection:
        return connection.execute(f"""SELECT {columns} FROM velora_game_creator.games
            WHERE game_id=%s AND version=%s AND tenant='ai-poker'""", (game_id, version)).fetchone()


def save_result(job: dict, spec: dict, metadata: dict, page: bytes, archive: bytes) -> None:
    with connect() as connection:
        connection.execute("SET LOCAL statement_timeout='30s'")
        used = connection.execute("""SELECT COALESCE(SUM(octet_length(preview_html)+octet_length(zip_data)),0) AS bytes
            FROM velora_game_creator.games WHERE tenant='ai-poker'""").fetchone()["bytes"]
        if used + len(page) + len(archive) > 400 * 1024 * 1024:
            raise ValueError("artifact_storage_limit")
        connection.execute("""INSERT INTO velora_game_creator.games
            (game_id,version,tenant,parent_version,spec,metadata,preview_html,zip_data)
            VALUES (%s,%s,'ai-poker',%s,%s::jsonb,%s::jsonb,%s,%s)""",
            (job["game_id"], job["version"], job["source_version"],
             json.dumps(spec, ensure_ascii=False), json.dumps(metadata, ensure_ascii=False), page, archive),
        )
        connection.execute("""UPDATE velora_game_creator.jobs SET state='succeeded',
            updated_at=now(),error_code=NULL WHERE id=%s""", (job["id"],))


def fail_job(job_id: str, code: str) -> None:
    with connect() as connection:
        connection.execute("""UPDATE velora_game_creator.jobs SET state='failed',
            error_code=%s,updated_at=now() WHERE id=%s""", (code, job_id))
