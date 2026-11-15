"""ガイドラインの登録・更新と初期データ投入（仕様書 4.5・20.4）。"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.config import Settings
from app.repositories import document_type_repository as dt_repo
from app.repositories import guideline_repository as gl_repo
from app.services.embedding_service import ensure_embeddings
from app.services.guideline_extractor import discover_manifests, extract_guideline, load_manifest
from app.services.openai_client import Embedder

log = logging.getLogger(__name__)


@dataclass
class ImportReport:
    guideline_id: str
    name: str = ""
    version_id: str = ""
    created: bool = False
    item_count: int = 0
    embedded: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


async def import_all(conn: sqlite3.Connection, settings: Settings, embedder: Embedder | None) -> list[ImportReport]:
    reports: list[ImportReport] = []
    base = Path(settings.guideline_dir)
    for manifest_path in discover_manifests(base):
        rep = ImportReport(guideline_id=manifest_path.parent.name)
        try:
            manifest = load_manifest(manifest_path)
            rep.guideline_id, rep.name = manifest.id, manifest.name
            res = extract_guideline(manifest)
            rep.warnings, rep.errors, rep.item_count = res.warnings, res.errors, len(res.items)
            if res.errors:
                reports.append(rep)
                continue
            rel = str(manifest_path.parent.relative_to(base)) if manifest_path.is_relative_to(base) else str(manifest_path.parent)
            rep.version_id, rep.created = gl_repo.upsert_guideline_version(conn, res, rel)
            conn.commit()
            if embedder is not None:
                before = len(res.items)
                vecs = await ensure_embeddings(conn, embedder, [(it.content_hash, it.embedding_text) for it in res.items])
                rep.embedded = min(len(vecs), before)
        except Exception as e:  # noqa: BLE001 - 1件の失敗で他のガイドラインを止めない
            log.exception("guideline import failed: %s", manifest_path)
            rep.errors.append(f"{type(e).__name__}: {e}")
        reports.append(rep)
    return reports


def seed_document_types(conn: sqlite3.Connection, seed_path: str) -> int:
    """資料種別が未登録の場合だけ seed.yaml から投入する。"""
    if conn.execute("SELECT COUNT(*) FROM document_types").fetchone()[0] > 0:
        return 0
    p = Path(seed_path)
    if not p.exists():
        return 0
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    n = 0
    for t in data.get("document_types", []):
        dt_repo.create_document_type(conn, t["id"], t["name"], t.get("description", ""))
        for order, gid in enumerate(t.get("guidelines", [])):
            if gl_repo.get_guideline(conn, gid):
                dt_repo.set_applicability(conn, t["id"], gid, order)
            else:
                log.warning("seed: guideline %s is not registered", gid)
        n += 1
    return n
