from __future__ import annotations

import sqlite3

from app.db import now_iso


def list_document_types(conn: sqlite3.Connection, active_only: bool = False) -> list[sqlite3.Row]:
    q = """SELECT t.*, (SELECT COUNT(*) FROM guideline_applicability a
                        JOIN guidelines g ON g.id = a.guideline_id
                        WHERE a.document_type_id = t.id AND a.is_active = 1 AND g.is_active = 1) AS guideline_count
           FROM document_types t"""
    if active_only:
        q += " WHERE t.is_active = 1"
    return conn.execute(q + " ORDER BY t.created_at, t.id").fetchall()


def get_document_type(conn: sqlite3.Connection, tid: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM document_types WHERE id = ?", (tid,)).fetchone()


def create_document_type(conn: sqlite3.Connection, tid: str, name: str, description: str = "") -> None:
    now = now_iso()
    conn.execute(
        "INSERT INTO document_types(id, name, description, is_active, created_at, updated_at) VALUES (?,?,?,1,?,?)",
        (tid, name, description, now, now),
    )


def update_document_type(conn: sqlite3.Connection, tid: str, name: str, description: str, is_active: bool) -> None:
    conn.execute(
        "UPDATE document_types SET name = ?, description = ?, is_active = ?, updated_at = ? WHERE id = ?",
        (name, description, 1 if is_active else 0, now_iso(), tid),
    )


def applied_guidelines(conn: sqlite3.Connection, tid: str, active_only: bool = True) -> list[sqlite3.Row]:
    """資料種別に適用するガイドラインと現行版。"""
    q = """SELECT a.id AS applicability_id, a.is_required, a.display_order, a.is_active AS applicability_active,
                  g.id, g.name, g.description, g.is_active,
                  v.id AS version_id, v.version, v.file_hash, v.item_count
           FROM guideline_applicability a
           JOIN guidelines g ON g.id = a.guideline_id
           LEFT JOIN guideline_versions v ON v.guideline_id = g.id AND v.is_current = 1
           WHERE a.document_type_id = ?"""
    if active_only:
        q += " AND a.is_active = 1 AND g.is_active = 1"
    return conn.execute(q + " ORDER BY a.display_order, g.id", (tid,)).fetchall()


def set_applicability(conn: sqlite3.Connection, tid: str, gid: str, display_order: int = 0, is_required: bool = True) -> None:
    conn.execute(
        """INSERT INTO guideline_applicability(document_type_id, guideline_id, is_required, display_order, is_active, created_at)
           VALUES (?,?,?,?,1,?)
           ON CONFLICT(document_type_id, guideline_id) DO UPDATE SET is_active = 1, display_order = excluded.display_order,
             is_required = excluded.is_required""",
        (tid, gid, 1 if is_required else 0, display_order, now_iso()),
    )


def remove_applicability(conn: sqlite3.Connection, tid: str, gid: str) -> None:
    # 物理削除せず無効化する（過去の設定を追跡できるように）
    conn.execute(
        "UPDATE guideline_applicability SET is_active = 0 WHERE document_type_id = ? AND guideline_id = ?", (tid, gid)
    )
