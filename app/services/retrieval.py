"""候補箇所の検索方式（仕様書 6.3・21.4）。

| 方式 | mode | 内容 |
|---|---|---|
| A | direct | 検索しない。文書全体（上限超過時は関連度の高い章から上限まで）を渡す |
| B | keyword | キーワード検索のみ |
| C | embedding | Embedding のコサイン類似度のみ |
| D | hybrid | B と C を Reciprocal Rank Fusion で統合 |

禁止表現例の完全一致はどの方式でも候補に加える（B〜D）。文脈評価に必ず回すためである。
"""
from __future__ import annotations

from dataclasses import dataclass

from app.services.keyword_search import KeywordIndex, extract_terms
from app.services.vector_search import Vector, rank_by_similarity

RRF_K = 60
MODES = {
    "direct": "A：直接評価（検索なし・全文）",
    "keyword": "B：キーワード検索",
    "embedding": "C：Embedding検索",
    "hybrid": "D：ハイブリッド（B＋C）",
}
EMBEDDING_MODES = ("embedding", "hybrid")


@dataclass
class Candidate:
    chunk_index: int
    score: float
    vector_rank: int | None
    vector_sim: float | None
    keyword_rank: int | None
    phrase_hits: list[str]


def search(
    mode: str,
    query_text: str,
    index: KeywordIndex,
    query_vec: Vector | None = None,
    chunk_vecs: list[Vector] | None = None,
    top_k: int = 5,
    phrases: list[str] | None = None,
) -> list[Candidate]:
    fused: dict[int, float] = {}
    vrank: dict[int, tuple[int, float]] = {}
    krank: dict[int, int] = {}
    if mode in EMBEDDING_MODES and query_vec is not None and chunk_vecs:
        for r, (i, sim) in enumerate(rank_by_similarity(query_vec, chunk_vecs)):
            vrank[i] = (r + 1, sim)
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r + 1)
    if mode in ("keyword", "hybrid"):
        for r, (i, _) in enumerate(index.rank(extract_terms(query_text))):
            krank[i] = r + 1
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r + 1)
    hits = index.find_phrases(phrases or []) if mode != "direct" else {}
    for i in hits:
        fused[i] = fused.get(i, 0.0) + 1.0
    order = sorted(fused, key=lambda i: -fused[i])
    limit = max(top_k, len(hits))
    return [
        Candidate(
            chunk_index=i,
            score=fused[i],
            vector_rank=vrank.get(i, (None, None))[0],
            vector_sim=vrank.get(i, (None, None))[1],
            keyword_rank=krank.get(i),
            phrase_hits=hits.get(i, []),
        )
        for i in order[:limit]
    ]


def hybrid_search(query_vec, query_text, chunk_vecs, chunk_texts, top_k=5, phrases=None) -> list[Candidate]:
    """互換用：D 方式で検索する。"""
    idx = KeywordIndex(chunk_texts)
    try:
        vecs = [list(v) for v in chunk_vecs] if chunk_vecs is not None else None
        qv = list(query_vec) if query_vec is not None else None
        return search("hybrid", query_text, idx, qv, vecs, top_k, phrases)
    finally:
        idx.close()
