from __future__ import annotations

import json
import sqlite3

from app.db import now_iso
from app.services.chunk_manager import Chunk
from app.services.word_parser import ParsedDocument


def create_document(
    conn: sqlite3.Connection, doc_id: str, filename: str, storage_path: str, file_hash: str, file_size: int,
    document_type_id: str, parsed: ParsedDocument, chunks: list[Chunk],
) -> None:
    conn.execute(
        """INSERT INTO documents(id, filename, storage_path, file_hash, file_size, document_type_id, status, char_count,
           parse_warnings, uploaded_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (doc_id, filename, storage_path, file_hash, file_size, document_type_id, "parsed", parsed.char_count,
         json.dumps(parsed.warnings, ensure_ascii=False), now_iso()),
    )
    conn.executemany(
        """INSERT INTO document_blocks(document_id, block_no, kind, style, chapter_title, section_title, table_no, cells, text)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        [
            (doc_id, b.block_no, b.kind, b.style, b.chapter_title, b.section_title, b.table_no,
             json.dumps(b.cells, ensure_ascii=False) if b.cells else None, b.text)
            for b in parsed.blocks
        ],
    )
    conn.executemany(
        """INSERT INTO document_chunks(id, document_id, seq, label, chapter_title, section_title, chunk_text, embedding_text,
           paragraph_start, paragraph_end, table_refs, token_count, content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            (f"{doc_id}:{c.label}", doc_id, c.seq, c.label, c.chapter_title, c.section_title, c.chunk_text,
             c.embedding_text, c.paragraph_start, c.paragraph_end, json.dumps(c.table_refs), c.token_count, c.content_hash)
            for c in chunks
        ],
    )


def get_document(conn: sqlite3.Connection, doc_id: str) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT d.*, t.name AS document_type_name FROM documents d
           LEFT JOIN document_types t ON t.id = d.document_type_id WHERE d.id = ?""",
        (doc_id,),
    ).fetchone()


def list_documents(conn: sqlite3.Connection, limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT d.*, t.name AS document_type_name FROM documents d
           LEFT JOIN document_types t ON t.id = d.document_type_id ORDER BY d.uploaded_at DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def list_chunks(conn: sqlite3.Connection, doc_id: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM document_chunks WHERE document_id = ? ORDER BY seq", (doc_id,)).fetchall()


def list_blocks(conn: sqlite3.Connection, doc_id: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM document_blocks WHERE document_id = ? ORDER BY block_no", (doc_id,)).fetchall()


def delete_document(conn: sqlite3.Connection, doc_id: str) -> int:
    """文書と、その文書に紐づく抽出データ・検査結果を削除する（仕様書 21.8）。

    Embedding キャッシュは他の文書と共有しうるため、
    どの文書からも参照されなくなったチャンクのベクトルだけを消す。
    戻り値は削除した検査の件数。
    """
    hashes = {r["content_hash"] for r in conn.execute("SELECT content_hash FROM document_chunks WHERE document_id = ?", (doc_id,))}
    analyses = [r["id"] for r in conn.execute("SELECT id FROM analysis_results WHERE document_id = ?", (doc_id,))]
    for aid in analyses:
        conn.execute("DELETE FROM findings WHERE analysis_id = ?", (aid,))
        conn.execute("DELETE FROM analysis_guidelines WHERE analysis_id = ?", (aid,))
    conn.execute("DELETE FROM analysis_results WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM document_blocks WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    for h in hashes:
        if not conn.execute("SELECT 1 FROM document_chunks WHERE content_hash = ? LIMIT 1", (h,)).fetchone():
            conn.execute("DELETE FROM embedding_cache WHERE content_hash = ?", (h,))
    return len(analyses)


def set_status(conn: sqlite3.Connection, doc_id: str, status: str, error: str | None = None) -> None:
    conn.execute("UPDATE documents SET status = ?, error = ? WHERE id = ?", (status, error, doc_id))
