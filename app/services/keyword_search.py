"""キーワード検索（仕様書 6.3・21.3）。

日本語の分かち書き器は導入せず、漢字・カタカナ・英数字の連続を語として取り出す。

照合のバックエンドは次の2つ。
- fts5: SQLite FTS5（trigram トークナイザ）のインメモリ索引で照合する。
  trigram は2文字以下の語を照合できないため、2文字語だけは Python で照合する。
- python: すべての語を Python の部分一致で照合する。

`auto` は FTS5 trigram が使えれば fts5、使えなければ python にする。
スコアはどちらも同じ式（IDF × (1 + log 出現数)）で計算する。バックエンドで順位が変わらないようにするためである。
"""
from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from functools import lru_cache

TERM_RE = re.compile(r"[一-龥々〆ヵヶァ-ヴー０-９0-9A-Za-zＡ-Ｚａ-ｚ&＆%％]{2,}")
STOPWORDS = {
    "確認", "説明", "記載", "明示", "場合", "適用", "商品", "方法", "内容", "有無", "必要", "等",
    "観点", "可能", "記録", "判断", "人間", "提示", "抽出", "要求", "基準", "対象", "関係", "情報",
    "一律", "特性", "以下", "以上", "表示", "条件", "それぞれ", "ファンド", "明確", "適切", "相互",
    "整合", "矛盾", "具体的", "要否", "現行", "法令", "規則", "参照", "AI", "チェック", "項目",
}


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def extract_terms(text: str) -> list[str]:
    terms: list[str] = []
    for m in TERM_RE.finditer(normalize(text)):
        t = m.group(0)
        if t in STOPWORDS or t.isdigit():
            continue
        terms.append(t)
        # 長い漢字連続（複合語）は前後2文字ずつの部分語も加え、表記揺れに備える
        if len(t) >= 5 and re.fullmatch(r"[一-龥々]+", t):
            terms.extend([t[:2], t[-2:]])
    return list(dict.fromkeys(x for x in terms if x not in STOPWORDS))


@lru_cache
def fts5_available() -> bool:
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(body, tokenize='trigram')")
        conn.close()
        return True
    except sqlite3.OperationalError:
        return False


def resolve_backend(requested: str) -> str:
    if requested == "python":
        return "python"
    if requested in ("auto", "fts5") and fts5_available():
        return "fts5"
    return "python"


class KeywordIndex:
    """チャンク群に対するキーワード索引。検査1回の間だけ使う。"""

    def __init__(self, docs: list[str], backend: str = "auto"):
        self.docs = [normalize(d) for d in docs]
        self.backend = resolve_backend(backend)
        self._conn: sqlite3.Connection | None = None
        if self.backend == "fts5":
            self._conn = sqlite3.connect(":memory:")
            self._conn.execute("CREATE VIRTUAL TABLE t USING fts5(body, tokenize='trigram')")
            self._conn.executemany("INSERT INTO t(rowid, body) VALUES (?, ?)", [(i, d) for i, d in enumerate(self.docs)])

    def matching_docs(self, term: str) -> list[int]:
        t = normalize(term)
        if self._conn is not None and len(t) >= 3:
            q = '"' + t.replace('"', '""') + '"'
            return sorted(r[0] for r in self._conn.execute("SELECT rowid FROM t WHERE t MATCH ?", (q,)))
        return [i for i, d in enumerate(self.docs) if t in d]

    def rank(self, query_terms: list[str]) -> list[tuple[int, float]]:
        """スコア > 0 の文書をスコア降順で返す。"""
        n = len(self.docs)
        if not query_terms or not n:
            return []
        scores = [0.0] * n
        for term in query_terms:
            hits = self.matching_docs(term)
            if not hits:
                continue
            idf = math.log(1 + n / len(hits))
            t = normalize(term)
            for i in hits:
                c = self.docs[i].count(t) or 1
                scores[i] += idf * (1 + math.log(c))
        ranked = [(i, s) for i, s in enumerate(scores) if s > 0]
        ranked.sort(key=lambda x: -x[1])
        return ranked

    def find_phrases(self, phrases: list[str]) -> dict[int, list[str]]:
        """禁止表現例などの完全一致候補。{doc_index: [一致した表現]}"""
        hits: dict[int, list[str]] = {}
        for p in phrases:
            if not normalize(p).strip():
                continue
            for i in self.matching_docs(p):
                hits.setdefault(i, []).append(p)
        return hits

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


def keyword_rank(query_terms: list[str], docs: list[str], backend: str = "auto") -> list[tuple[int, float]]:
    idx = KeywordIndex(docs, backend)
    try:
        return idx.rank(query_terms)
    finally:
        idx.close()


def find_phrases(phrases: list[str], docs: list[str], backend: str = "auto") -> dict[int, list[str]]:
    idx = KeywordIndex(docs, backend)
    try:
        return idx.find_phrases(phrases)
    finally:
        idx.close()


def term_similarity(a: str, b: str) -> float:
    """語集合の Jaccard 係数。Embedding を使わない方式での重複候補判定に使う。"""
    sa, sb = set(extract_terms(a)), set(extract_terms(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)
