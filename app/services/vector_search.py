"""コサイン類似度による候補検索（仕様書 6.3・6.4・21.3）。

類似度は順位付けにのみ使い、適合・不適合の判定には使わない。
NumPy は必須依存にしない（仕様書 21.3）。import できれば使い、できなければ純 Python で計算する。
ベクトルは Python の list[float] として受け渡す。
"""
from __future__ import annotations

import math
import os

try:  # pragma: no cover - 環境依存
    if os.environ.get("DISABLE_NUMPY") == "1":
        raise ImportError
    import numpy as _np
except ImportError:  # pragma: no cover
    _np = None

Vector = list[float]


def backend() -> str:
    return "numpy" if _np is not None else "python"


def _norm(v: Vector) -> float:
    return math.sqrt(sum(x * x for x in v)) or 1e-12


def cosine(a: Vector, b: Vector) -> float:
    return sum(x * y for x, y in zip(a, b)) / (_norm(a) * _norm(b))


def cosine_matrix(queries: list[Vector], docs: list[Vector]) -> list[list[float]]:
    if not queries or not docs:
        return [[] for _ in queries]
    if _np is not None:
        q = _np.asarray(queries, dtype=_np.float32)
        d = _np.asarray(docs, dtype=_np.float32)
        q = q / _np.clip(_np.linalg.norm(q, axis=1, keepdims=True), 1e-12, None)
        d = d / _np.clip(_np.linalg.norm(d, axis=1, keepdims=True), 1e-12, None)
        return (q @ d.T).tolist()
    dn = [(v, _norm(v)) for v in docs]
    out = []
    for qv in queries:
        qn = _norm(qv)
        out.append([sum(x * y for x, y in zip(qv, v)) / (qn * n) for v, n in dn])
    return out


def rank_by_similarity(query: Vector, docs: list[Vector]) -> list[tuple[int, float]]:
    sims = cosine_matrix([query], docs)[0]
    return sorted(((i, float(s)) for i, s in enumerate(sims)), key=lambda x: -x[1])
