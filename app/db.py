"""SQLite 接続とスキーマ定義。

ORM は使わず sqlite3 を直接使う。PoC の規模ではこれで十分で、
将来 PostgreSQL へ移す場合も SQL を書き換えるだけで済む。
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS document_types (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS guidelines (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    source_path TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ガイドラインの版。原本ファイル群のハッシュが変わるたびに新しい版を作る。
CREATE TABLE IF NOT EXISTS guideline_versions (
    id TEXT PRIMARY KEY,
    guideline_id TEXT NOT NULL REFERENCES guidelines(id),
    version TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    item_count INTEGER NOT NULL DEFAULT 0,
    parse_warnings TEXT NOT NULL DEFAULT '[]',
    is_current INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (guideline_id, file_hash)
);

CREATE TABLE IF NOT EXISTS guideline_applicability (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_type_id TEXT NOT NULL REFERENCES document_types(id),
    guideline_id TEXT NOT NULL REFERENCES guidelines(id),
    is_required INTEGER NOT NULL DEFAULT 1,
    display_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (document_type_id, guideline_id)
);

-- 検査項目は版ごとに保持する（過去の検査結果が参照する版を消さない）。
CREATE TABLE IF NOT EXISTS guideline_items (
    id TEXT PRIMARY KEY,                -- {guideline_version_id}:{item_code}
    guideline_version_id TEXT NOT NULL REFERENCES guideline_versions(id),
    guideline_id TEXT NOT NULL,
    item_code TEXT NOT NULL,            -- 全ガイドラインを通して一意（例: PRO-3-05）
    category TEXT,
    title TEXT NOT NULL,
    scope TEXT NOT NULL,                -- item / cross / legal
    requirement_type TEXT NOT NULL,     -- MUST / SHOULD / MUST NOT
    requirement TEXT NOT NULL,
    criteria TEXT,
    applicability_condition TEXT,
    review_owner TEXT NOT NULL,         -- ai / ai_assisted / human_required
    severity TEXT NOT NULL,             -- critical / high / medium / low
    keywords TEXT NOT NULL DEFAULT '[]',
    reference_chapters TEXT NOT NULL DEFAULT '[]',
    source_file TEXT,
    source_heading TEXT,
    source_reference TEXT,
    content_hash TEXT NOT NULL,
    display_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE (guideline_version_id, item_code)
);

-- Embedding は入力テキストのハッシュで共有する。
-- ガイドライン版の更新・同一文書の再アップロード時に未変更分を再利用するため。
CREATE TABLE IF NOT EXISTS embedding_cache (
    content_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    dtype TEXT NOT NULL DEFAULT 'float32',
    vector BLOB NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (content_hash, model)
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    document_type_id TEXT REFERENCES document_types(id),
    status TEXT NOT NULL,               -- parsed / embedded / error
    char_count INTEGER,
    parse_warnings TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    uploaded_at TEXT NOT NULL
);

-- 解析した段落・表・画像の並び。結果画面で原文位置を示すために保持する。
CREATE TABLE IF NOT EXISTS document_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id),
    block_no INTEGER NOT NULL,          -- 文書内の通し番号（段落番号として表示）
    kind TEXT NOT NULL,                 -- heading / paragraph / table / image
    style TEXT,
    chapter_title TEXT,
    section_title TEXT,
    table_no INTEGER,
    cells TEXT,                         -- 表の行・セル（JSON）
    text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id TEXT PRIMARY KEY,                -- {document_id}:C001
    document_id TEXT NOT NULL REFERENCES documents(id),
    seq INTEGER NOT NULL,
    label TEXT NOT NULL,                -- C001
    chapter_title TEXT,
    section_title TEXT,
    chunk_text TEXT NOT NULL,
    embedding_text TEXT NOT NULL,
    paragraph_start INTEGER NOT NULL,
    paragraph_end INTEGER NOT NULL,
    table_refs TEXT NOT NULL DEFAULT '[]',
    token_count INTEGER NOT NULL,
    content_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_results (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    document_type_id TEXT NOT NULL REFERENCES document_types(id),
    embedding_model TEXT NOT NULL,
    llm_model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    retrieval_mode TEXT NOT NULL DEFAULT 'hybrid',  -- direct / keyword / embedding / hybrid
    options TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,               -- queued / running / completed / failed
    progress TEXT,
    error TEXT,
    token_usage TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS analysis_guidelines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id TEXT NOT NULL REFERENCES analysis_results(id),
    guideline_id TEXT NOT NULL,
    guideline_name TEXT NOT NULL,
    guideline_version_id TEXT NOT NULL,
    guideline_version TEXT NOT NULL,
    guideline_file_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (analysis_id, guideline_id)
);

CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES analysis_results(id),
    guideline_item_id TEXT,             -- 横断チェックの追加指摘では NULL
    guideline_id TEXT,
    item_code TEXT NOT NULL,
    scope TEXT NOT NULL,
    requirement_type TEXT,
    review_owner TEXT,
    status TEXT NOT NULL,
    preliminary_status TEXT,            -- 後処理で補正する前の AI 判定
    applicability TEXT,
    severity TEXT NOT NULL,
    title TEXT,
    target_locations TEXT NOT NULL DEFAULT '[]',
    evidence TEXT NOT NULL DEFAULT '[]',
    evidence_rejected TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    missing_or_unclear TEXT,
    suggestion TEXT,
    confidence REAL,
    needs_human_review INTEGER NOT NULL DEFAULT 0,
    postprocess_notes TEXT NOT NULL DEFAULT '[]',
    retrieved_chunks TEXT NOT NULL DEFAULT '[]',
    duplicate_group TEXT,
    human_review_status TEXT NOT NULL DEFAULT 'unreviewed',
    human_result TEXT,
    reviewer TEXT,
    reviewed_at TEXT,
    review_note TEXT,
    display_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_items_version ON guideline_items(guideline_version_id);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON document_chunks(document_id);
CREATE INDEX IF NOT EXISTS idx_blocks_doc ON document_blocks(document_id);
CREATE INDEX IF NOT EXISTS idx_findings_analysis ON findings(analysis_id);
"""

_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_conn(path: str | None = None) -> Iterator[sqlite3.Connection]:
    """呼び出しごとに接続を開き、正常終了時に commit する。"""
    db_path = path or get_settings().database_path
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# 既存 DB に後から追加した列（CREATE TABLE IF NOT EXISTS では追加されないため）
MIGRATIONS = [
    ("document_blocks", "cells", "TEXT"),
    ("analysis_results", "retrieval_mode", "TEXT NOT NULL DEFAULT 'hybrid'"),
    ("analysis_results", "options", "TEXT NOT NULL DEFAULT '{}'"),
]


def init_db(path: str | None = None) -> None:
    db_path = path or get_settings().database_path
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with _lock, get_conn(db_path) as conn:
        conn.executescript(SCHEMA)
        for table, column, decl in MIGRATIONS:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
