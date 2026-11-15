import pytest

from app.services import vector_search
from app.services.keyword_search import KeywordIndex, extract_terms, find_phrases, fts5_available, keyword_rank
from app.services.retrieval import hybrid_search, search
from app.services.vector_search import cosine_matrix, rank_by_similarity


@pytest.fixture(params=["numpy", "python"])
def vec_backend(request, monkeypatch):
    """NumPy あり・なしの両方で同じ結果になることを確認する（仕様書 21.3）。"""
    if request.param == "python":
        monkeypatch.setattr(vector_search, "_np", None)
    elif vector_search._np is None:
        pytest.skip("numpy なし")
    return request.param


def test_cosine_and_rank(vec_backend):
    docs = [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]]
    ranked = rank_by_similarity([1.0, 0.1], docs)
    assert ranked[0][0] == 0
    sims = cosine_matrix(docs, docs)
    assert all(abs(sims[i][i] - 1.0) < 1e-6 for i in range(3))
    assert vector_search.backend() == vec_backend


def test_extract_terms_japanese():
    terms = extract_terms("為替ヘッジの有無・方針が明記されているか")
    assert "為替ヘッジ" in terms
    assert "有無" not in terms  # ストップワード


@pytest.mark.parametrize("backend", ["python", "fts5"])
def test_keyword_rank_prefers_matching_chunk(backend):
    if backend == "fts5" and not fts5_available():
        pytest.skip("FTS5 trigram が使えない環境")
    docs = ["為替ヘッジは行いません。為替相場の変動による影響を受けます。", "信託報酬は年率0.08％です。"]
    idx = KeywordIndex(docs, backend)
    assert idx.backend == backend
    ranked = idx.rank(extract_terms("為替ヘッジ 為替相場 信託"))
    assert ranked[0][0] == 0
    # 2文字語（trigram で照合できない語）も照合できる
    assert idx.matching_docs("信託") == [1]
    idx.close()


def test_fts5_and_python_rank_identically():
    if not fts5_available():
        pytest.skip("FTS5 trigram が使えない環境")
    docs = ["元本が保証されているものではありません。", "分配金は保証されません。為替変動リスク", "信託報酬・総経費率"]
    terms = extract_terms("元本保証 為替変動リスク 総経費率 分配金")
    assert keyword_rank(terms, docs, "fts5") == keyword_rank(terms, docs, "python")


def test_search_modes():
    texts = ["元本が保証されているものではありません。", "分配方針について", "その他"]
    vecs = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    idx = KeywordIndex(texts)
    # A 方式は検索しない
    assert search("direct", "分配", idx, [0, 1.0, 0], vecs) == []
    # B 方式はキーワードのみ（ベクトルは無視）
    b = search("keyword", "分配方針", idx, [0, 0, 1.0], vecs, top_k=1)
    assert [c.chunk_index for c in b] == [1] and b[0].vector_rank is None
    # C 方式はベクトルのみ
    c = search("embedding", "分配方針", idx, [0, 0, 1.0], vecs, top_k=1)
    assert [x.chunk_index for x in c] == [2] and c[0].keyword_rank is None
    idx.close()


def test_hybrid_includes_phrase_hits():
    texts = ["元本が保証されているものではありません。", "分配方針について", "その他"]
    vecs = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    cands = hybrid_search([0, 1.0, 0], "分配", vecs, texts, top_k=1, phrases=["保証されている"])
    assert 0 in [c.chunk_index for c in cands]  # 完全一致の候補は上位件数に関係なく入る
    assert find_phrases(["元本保証"], texts) == {}
