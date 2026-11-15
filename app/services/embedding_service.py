"""Embedding の生成と保存。入力テキストのハッシュでキャッシュする（仕様書 4.5・14.2）。

ベクトルは float32 のバイト列として SQLite の BLOB に保存する。
NumPy には依存しない（標準ライブラリの array を使う。仕様書 21.3）。
"""
from __future__ import annotations

import sqlite3
import sys
from array import array

from app.db import now_iso
from app.services.openai_client import Embedder, UsageTracker


def to_blob(vec) -> bytes:
    a = array("f", (float(x) for x in vec))
    if sys.byteorder != "little":  # pragma: no cover
        a.byteswap()
    return a.tobytes()


def from_blob(blob: bytes, dims: int) -> list[float]:
    a = array("f")
    a.frombytes(blob)
    if sys.byteorder != "little":  # pragma: no cover
        a.byteswap()
    if len(a) != dims:
        raise ValueError(f"ベクトル次元が一致しない: {len(a)} != {dims}")
    return a.tolist()


def load_vectors(conn: sqlite3.Connection, hashes: list[str], model: str) -> dict[str, list[float]]:
    """同じモデルのベクトルだけを返す。異なるモデルのベクトルは混在させない（仕様書 6.2）。"""
    out: dict[str, list[float]] = {}
    uniq = list(dict.fromkeys(hashes))
    for i in range(0, len(uniq), 500):
        part = uniq[i : i + 500]
        q = f"SELECT content_hash, dimensions, vector FROM embedding_cache WHERE model = ? AND content_hash IN ({','.join('?' * len(part))})"
        for row in conn.execute(q, [model, *part]):
            out[row["content_hash"]] = from_blob(row["vector"], row["dimensions"])
    return out


async def ensure_embeddings(
    conn: sqlite3.Connection, embedder: Embedder, entries: list[tuple[str, str]], usage: UsageTracker | None = None
) -> dict[str, list[float]]:
    """(content_hash, text) の一覧について、未生成のものだけ API で生成して保存する。"""
    hashes = [h for h, _ in entries]
    existing = load_vectors(conn, hashes, embedder.model)
    missing: dict[str, str] = {}
    for h, text in entries:
        if h not in existing and h not in missing:
            missing[h] = text
    if missing:
        keys = list(missing)
        vectors = await embedder.embed([missing[k] for k in keys], usage)
        now = now_iso()
        conn.executemany(
            "INSERT OR REPLACE INTO embedding_cache(content_hash, model, dimensions, dtype, vector, created_at) VALUES (?,?,?,?,?,?)",
            [(k, embedder.model, len(v), "float32", to_blob(v), now) for k, v in zip(keys, vectors)],
        )
        conn.commit()
        for k, v in zip(keys, vectors):
            existing[k] = [float(x) for x in v]
    return existing
