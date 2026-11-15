"""Word アップロードの受付・解析・保存（仕様書 5章・20.6）。"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import uuid
from pathlib import Path

from app.config import Settings
from app.repositories import document_repository as doc_repo
from app.services.chunk_manager import build_chunks
from app.services.embedding_service import ensure_embeddings
from app.services.openai_client import Embedder
from app.services.upload_validation import UploadError, validate_docx
from app.services.word_parser import parse_docx

log = logging.getLogger(__name__)


def register_document(conn: sqlite3.Connection, settings: Settings, filename: str, data: bytes, document_type_id: str) -> str:
    validate_docx(filename, data, settings.max_upload_bytes)
    try:
        parsed = parse_docx(data)
    except Exception as e:  # noqa: BLE001 - python-docx の例外は多岐にわたる
        raise UploadError(f"Word 文書として解析できない: {type(e).__name__}") from e
    if not parsed.blocks:
        raise UploadError("本文を抽出できなかった")
    chunks = build_chunks(parsed.blocks, settings.chunk_target_tokens, settings.chunk_max_tokens, settings.chunk_overlap_tokens)

    doc_id = uuid.uuid4().hex[:16]
    # ファイル名は保存パスに使わず、内部IDで保存する（仕様書 13.1）
    path = Path(settings.upload_dir) / f"{doc_id}.docx"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    safe_name = Path(filename).name[:200]
    doc_repo.create_document(
        conn, doc_id, safe_name, str(path), hashlib.sha256(data).hexdigest(), len(data), document_type_id, parsed, chunks
    )
    log.info("document registered id=%s blocks=%d chunks=%d chars=%d", doc_id, len(parsed.blocks), len(chunks), parsed.char_count)
    return doc_id


async def embed_document(conn: sqlite3.Connection, embedder: Embedder, doc_id: str) -> int:
    rows = doc_repo.list_chunks(conn, doc_id)
    vecs = await ensure_embeddings(conn, embedder, [(r["content_hash"], r["embedding_text"]) for r in rows])
    doc_repo.set_status(conn, doc_id, "embedded")
    return len(vecs)


def warnings_of(doc_row) -> list[str]:
    return json.loads(doc_row["parse_warnings"] or "[]")
