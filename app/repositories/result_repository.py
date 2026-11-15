from __future__ import annotations

import json
import sqlite3

from app.db import now_iso

JSON_FIELDS = ("target_locations", "evidence", "evidence_rejected", "postprocess_notes", "retrieved_chunks")


def create_analysis(
    conn: sqlite3.Connection, analysis_id: str, document_id: str, document_type_id: str,
    embedding_model: str, llm_model: str, prompt_version: str, guidelines: list[sqlite3.Row],
    retrieval_mode: str = "hybrid", options: dict | None = None,
) -> None:
    now = now_iso()
    conn.execute(
        """INSERT INTO analysis_results(id, document_id, document_type_id, embedding_model, llm_model, prompt_version,
           retrieval_mode, options, status, progress, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (analysis_id, document_id, document_type_id, embedding_model, llm_model, prompt_version,
         retrieval_mode, json.dumps(options or {}, ensure_ascii=False), "queued", "待機中", now),
    )
    # 検査開始時点の適用ガイドラインと版を固定する（仕様書 20.8）
    conn.executemany(
        """INSERT INTO analysis_guidelines(analysis_id, guideline_id, guideline_name, guideline_version_id,
           guideline_version, guideline_file_hash, created_at) VALUES (?,?,?,?,?,?,?)""",
        [(analysis_id, g["id"], g["name"], g["version_id"], g["version"], g["file_hash"], now) for g in guidelines],
    )


def update_progress(conn: sqlite3.Connection, analysis_id: str, status: str, progress: str) -> None:
    conn.execute("UPDATE analysis_results SET status = ?, progress = ? WHERE id = ?", (status, progress, analysis_id))
    conn.commit()


def finish_analysis(conn: sqlite3.Connection, analysis_id: str, status: str, token_usage: dict, error: str | None = None) -> None:
    conn.execute(
        "UPDATE analysis_results SET status = ?, progress = ?, error = ?, token_usage = ?, finished_at = ? WHERE id = ?",
        (status, "完了" if status == "completed" else "失敗", error, json.dumps(token_usage, ensure_ascii=False), now_iso(), analysis_id),
    )


def get_analysis(conn: sqlite3.Connection, analysis_id: str) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT a.*, d.filename, d.parse_warnings, t.name AS document_type_name
           FROM analysis_results a JOIN documents d ON d.id = a.document_id
           JOIN document_types t ON t.id = a.document_type_id WHERE a.id = ?""",
        (analysis_id,),
    ).fetchone()


def list_analyses(conn: sqlite3.Connection, limit: int = 50, document_id: str | None = None) -> list[sqlite3.Row]:
    q = """SELECT a.*, d.filename, t.name AS document_type_name,
              (SELECT COUNT(*) FROM findings f WHERE f.analysis_id = a.id) AS finding_count,
              (SELECT COUNT(*) FROM findings f WHERE f.analysis_id = a.id
                 AND f.status IN ('partial','non_compliant','missing')) AS issue_count
           FROM analysis_results a JOIN documents d ON d.id = a.document_id
           JOIN document_types t ON t.id = a.document_type_id"""
    args: list = []
    if document_id:
        q += " WHERE a.document_id = ?"
        args.append(document_id)
    q += " ORDER BY a.created_at DESC LIMIT ?"
    args.append(limit)
    return conn.execute(q, args).fetchall()


def analysis_guidelines(conn: sqlite3.Connection, analysis_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM analysis_guidelines WHERE analysis_id = ? ORDER BY id", (analysis_id,)
    ).fetchall()


def insert_findings(conn: sqlite3.Connection, rows: list[dict]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    conn.executemany(
        f"INSERT INTO findings({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
        [
            tuple(json.dumps(r[c], ensure_ascii=False) if c in JSON_FIELDS else r[c] for c in cols)
            for r in rows
        ],
    )


def list_findings(conn: sqlite3.Connection, analysis_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT f.*, i.category, i.requirement, i.criteria, i.applicability_condition, i.source_file,
                  i.source_heading, i.source_reference, ag.guideline_name, ag.guideline_version
           FROM findings f
           LEFT JOIN guideline_items i ON i.id = f.guideline_item_id
           LEFT JOIN analysis_guidelines ag ON ag.analysis_id = f.analysis_id AND ag.guideline_id = f.guideline_id
           WHERE f.analysis_id = ? ORDER BY f.display_order""",
        (analysis_id,),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for c in JSON_FIELDS:
            d[c] = json.loads(d[c]) if d.get(c) else []
        out.append(d)
    return out


def get_finding(conn: sqlite3.Connection, finding_id: str) -> dict | None:
    r = conn.execute("SELECT analysis_id FROM findings WHERE id = ?", (finding_id,)).fetchone()
    if not r:
        return None
    for f in list_findings(conn, r["analysis_id"]):
        if f["id"] == finding_id:
            return f
    return None


def update_human_review(
    conn: sqlite3.Connection, finding_id: str, status: str, result: str, reviewer: str, note: str
) -> None:
    conn.execute(
        """UPDATE findings SET human_review_status = ?, human_result = ?, reviewer = ?, review_note = ?, reviewed_at = ?
           WHERE id = ?""",
        (status, result or None, reviewer or None, note or None, now_iso() if status != "unreviewed" else None, finding_id),
    )
