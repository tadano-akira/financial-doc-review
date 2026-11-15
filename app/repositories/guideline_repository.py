from __future__ import annotations

import json
import sqlite3
import uuid

from app.db import now_iso
from app.services.guideline_extractor import ExtractionResult


def upsert_guideline_version(conn: sqlite3.Connection, res: ExtractionResult, source_path: str) -> tuple[str, bool]:
    """抽出結果を登録する。原本ハッシュが同じ版が既にあれば何もしない。

    戻り値: (guideline_version_id, 新しい版を作ったか)
    """
    m = res.manifest
    now = now_iso()
    row = conn.execute("SELECT id FROM guidelines WHERE id = ?", (m.id,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO guidelines(id, name, description, source_path, is_active, created_at, updated_at) VALUES (?,?,?,?,1,?,?)",
            (m.id, m.name, m.description, source_path, now, now),
        )
    else:
        conn.execute(
            "UPDATE guidelines SET name = ?, description = ?, source_path = ?, updated_at = ? WHERE id = ?",
            (m.name, m.description, source_path, now, m.id),
        )

    existing = conn.execute(
        "SELECT id FROM guideline_versions WHERE guideline_id = ? AND file_hash = ?", (m.id, res.file_hash)
    ).fetchone()
    if existing:
        conn.execute("UPDATE guideline_versions SET is_current = (id = ?) WHERE guideline_id = ?", (existing["id"], m.id))
        return existing["id"], False

    # manifest の版番号を変えずに原本だけ更新された場合は版番号に改訂番号を付ける
    same = conn.execute(
        "SELECT COUNT(*) FROM guideline_versions WHERE guideline_id = ? AND (version = ? OR version LIKE ?)",
        (m.id, m.version, f"{m.version} (rev%"),
    ).fetchone()[0]
    version = m.version if same == 0 else f"{m.version} (rev{same + 1})"
    vid = f"{m.id}@{res.file_hash[:12]}"
    conn.execute("UPDATE guideline_versions SET is_current = 0 WHERE guideline_id = ?", (m.id,))
    conn.execute(
        "INSERT INTO guideline_versions(id, guideline_id, version, file_hash, item_count, parse_warnings, is_current, created_at) VALUES (?,?,?,?,?,?,1,?)",
        (vid, m.id, version, res.file_hash, len(res.items), json.dumps(res.warnings, ensure_ascii=False), now),
    )
    conn.executemany(
        """INSERT INTO guideline_items(id, guideline_version_id, guideline_id, item_code, category, title, scope,
           requirement_type, requirement, criteria, applicability_condition, review_owner, severity, keywords,
           reference_chapters, source_file, source_heading, source_reference, content_hash, display_order)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            (
                f"{vid}:{it.item_code}", vid, m.id, it.item_code, it.category, it.title, it.scope,
                it.requirement_type, it.requirement, it.criteria, it.applicability_condition, it.review_owner,
                it.severity, json.dumps(it.keywords, ensure_ascii=False),
                json.dumps(it.reference_chapters, ensure_ascii=False), it.source_file, it.source_heading,
                it.source_reference, it.content_hash, it.display_order,
            )
            for it in res.items
        ],
    )
    return vid, True


def list_guidelines(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT g.*, v.id AS version_id, v.version, v.file_hash, v.item_count, v.created_at AS version_created_at,
                  v.parse_warnings,
                  (SELECT COUNT(*) FROM guideline_versions x WHERE x.guideline_id = g.id) AS version_count
           FROM guidelines g LEFT JOIN guideline_versions v ON v.guideline_id = g.id AND v.is_current = 1
           ORDER BY g.id"""
    ).fetchall()


def get_guideline(conn: sqlite3.Connection, gid: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM guidelines WHERE id = ?", (gid,)).fetchone()


def list_versions(conn: sqlite3.Connection, gid: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM guideline_versions WHERE guideline_id = ? ORDER BY created_at DESC", (gid,)
    ).fetchall()


def get_current_version(conn: sqlite3.Connection, gid: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM guideline_versions WHERE guideline_id = ? AND is_current = 1", (gid,)
    ).fetchone()


def get_version(conn: sqlite3.Connection, vid: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM guideline_versions WHERE id = ?", (vid,)).fetchone()


def list_items(conn: sqlite3.Connection, version_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM guideline_items WHERE guideline_version_id = ? ORDER BY display_order", (version_id,)
    ).fetchall()


def get_item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM guideline_items WHERE id = ?", (item_id,)).fetchone()


def new_id() -> str:
    return uuid.uuid4().hex[:16]
