"""画面・API を通した受入テスト（OpenAI はフェイク）。"""
import re
import time

from tests.conftest import SAMPLE_DOCX, requires_sample

pytestmark = requires_sample


def upload(client, doc_type="prospectus", data=None, name=None):
    data = data if data is not None else SAMPLE_DOCX.read_bytes()
    return client.post(
        "/documents/upload",
        data={"document_type_id": doc_type},
        files={"file": (name or SAMPLE_DOCX.name, data, "application/octet-stream")},
        follow_redirects=False,
    )


def run_analysis(client, doc_id, mode=None, recheck=True):
    data = {"document_id": doc_id}
    if mode:
        data.update(retrieval_mode=mode, recheck_missing="1" if recheck else "")
    r = client.post("/analysis", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text
    analysis_id = r.headers["location"].rsplit("/", 1)[-1]
    for _ in range(100):
        body = client.get(f"/analysis/{analysis_id}").json()
        if body["status"] in ("completed", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("analysis did not finish")


def test_startup_imports_guidelines_and_seed(client):
    r = client.get("/guidelines")
    assert "投資信託説明書（交付目論見書）レビューガイドライン" in r.text
    assert "共通ガイドライン" in r.text
    js = client.get("/document-types/prospectus/guidelines?format=json").json()
    assert [g["id"] for g in js] == ["prospectus", "common"]
    assert client.get("/document-types/product_description/guidelines?format=json").json()[0]["id"] == "common"


def test_full_flow_prospectus(client):
    r = upload(client)
    assert r.status_code == 303
    doc_id = r.headers["location"].rsplit("/", 1)[-1]
    page = client.get(f"/documents/{doc_id}")
    assert "チャンク" in page.text and "C001" in page.text

    body = run_analysis(client, doc_id)
    assert body["status"] == "completed", body.get("error")
    # TC013/TC016: 目論見書には2つのガイドラインがすべて適用される
    assert {g["guideline_id"] for g in body["guidelines"]} == {"prospectus", "common"}
    codes = {f["item_code"] for f in body["findings"]}
    assert "PRO-3-05" in codes and "COM-001" in codes
    assert len([c for c in codes if c.startswith("PRO-")]) == 75
    by_code = {f["item_code"]: f for f in body["findings"]}
    # 人間確認必須の項目は AI が適合を確定しない
    assert by_code["PRO-3-05"]["status"] == "uncertain"
    assert by_code["PRO-3-05"]["needs_human_review"] == 1
    assert by_code["PRO-7-01"]["status"] == "uncertain"
    # AI一次確認可の項目は根拠があれば適合
    assert by_code["PRO-2-01"]["status"] == "compliant"
    assert by_code["PRO-2-01"]["evidence"][0]["chunk_id"].startswith(doc_id)
    assert body["token_usage"]["api_call_count"] > 0

    page = client.get(f"/results/{body['id']}?status=")
    assert page.status_code == 200
    assert "PRO-3-05" in page.text

    # 人間確認の記録
    fid = by_code["PRO-3-05"]["id"]
    r = client.post(f"/results/findings/{fid}/review", data={"human_review_status": "reviewed", "human_result": "適合", "reviewer": "tester", "review_note": "条文確認"})
    assert "保存した" in r.text
    again = client.get(f"/analysis/{body['id']}").json()
    f = next(x for x in again["findings"] if x["id"] == fid)
    assert f["human_review_status"] == "reviewed" and f["reviewer"] == "tester" and f["reviewed_at"]

    ctx = client.get(f"/results/findings/{by_code['PRO-2-01']['id']}/context")
    assert "<mark>" in ctx.text


def test_document_type_switch(client):
    # TC014/TC015: 商品説明書では共通ガイドラインだけが適用される
    doc_id = upload(client, "product_description").headers["location"].rsplit("/", 1)[-1]
    body = run_analysis(client, doc_id)
    assert {g["guideline_id"] for g in body["guidelines"]} == {"common"}
    assert all(f["item_code"].startswith(("COM-", "XCHK-")) for f in body["findings"])


def test_document_type_without_guideline_is_rejected(client):
    # TC017
    client.post("/document-types", data={"type_id": "empty", "name": "運用報告書", "description": ""})
    doc_id = upload(client, "empty").headers["location"].rsplit("/", 1)[-1]
    r = client.post("/analysis", data={"document_id": doc_id}, follow_redirects=False)
    assert r.status_code == 400
    assert "有効なガイドラインが設定されていない" in r.text


def test_corrupt_upload_rejected(client):
    # TC012
    r = upload(client, data=b"PK\x03\x04garbage", name="broken.docx")
    assert r.status_code == 400
    assert "ZIP" in r.text


def test_guideline_update_keeps_old_version(client, env):
    # TC018/TC019
    doc_id = upload(client).headers["location"].rsplit("/", 1)[-1]
    first = run_analysis(client, doc_id)
    old_version = next(g for g in first["guidelines"] if g["guideline_id"] == "common")

    path = env / "guidelines" / "common" / "common-rules.md"
    path.write_text(path.read_text(encoding="utf-8").replace("照会先の明示", "照会先・連絡手段の明示"), encoding="utf-8")
    r = client.post("/guidelines/import")
    assert "新しい版を登録" in r.text

    second = run_analysis(client, doc_id)
    new_version = next(g for g in second["guidelines"] if g["guideline_id"] == "common")
    assert new_version["guideline_version_id"] != old_version["guideline_version_id"]
    assert re.match(r"0\.1 \(rev2\)", new_version["guideline_version"])
    # 過去の検査は旧版の項目を参照し続ける
    old = client.get(f"/analysis/{first['id']}").json()
    com5 = next(f for f in old["findings"] if f["item_code"] == "COM-005")
    assert com5["guideline_item_id"].startswith(old_version["guideline_version_id"])
    assert com5["title"] == "照会先の明示"
    detail = client.get(f"/guidelines/common?version={old_version['guideline_version_id']}")
    assert "照会先の明示" in detail.text


def test_retrieval_modes_and_compare(client):
    """POC007/POC012: A〜D の各方式が外部ミドルウェアなしで完走し、比較できる。"""
    doc_id = upload(client).headers["location"].rsplit("/", 1)[-1]
    embedder = client.app.state.embedder
    runs = {}
    for mode in ("direct", "keyword", "embedding", "hybrid"):
        before = embedder.texts
        body = run_analysis(client, doc_id, mode)
        assert body["status"] == "completed", (mode, body.get("error"))
        assert body["retrieval_mode"] == mode
        meta = body["token_usage"]["meta"]
        assert meta["retrieval_mode"] == mode
        if mode in ("direct", "keyword"):
            # A・B は Embedding API を呼ばない
            assert embedder.texts == before
            assert body["embedding_model"] == "-"
        runs[mode] = body
    # 2回目の Embedding 方式（hybrid）は、embedding 方式で作ったベクトルを再利用する
    # direct は全チャンクを1バッチに渡す
    assert runs["direct"]["token_usage"]["meta"]["batch_count"] > 0
    ids = ",".join(runs[m]["id"] for m in runs)
    page = client.get(f"/results/compare?ids={ids}")
    assert page.status_code == 200
    assert "基準との判定一致率" in page.text and "100.0%" in page.text
    # 評価の根拠には段落番号の位置が付く
    f = next(x for x in runs["direct"]["findings"] if x["item_code"] == "PRO-2-01")
    assert f["evidence"][0]["location"]["block_no"] >= 1


def test_embedding_reuse_across_versions(client, env):
    doc_id = upload(client).headers["location"].rsplit("/", 1)[-1]
    embedder = client.app.state.embedder
    run_analysis(client, doc_id, "hybrid")
    path = env / "guidelines" / "common" / "common-rules.md"
    path.write_text(path.read_text(encoding="utf-8").replace("照会先の明示", "照会先・連絡手段の明示"), encoding="utf-8")
    client.post("/guidelines/import")
    before = embedder.texts
    run_analysis(client, doc_id, "hybrid")
    # 未変更の検査項目・チャンクの Embedding は再利用し、変更した1項目だけ再生成する
    assert embedder.texts - before == 1


def test_rerun_and_delete(client, env):
    doc_id = upload(client).headers["location"].rsplit("/", 1)[-1]
    first = run_analysis(client, doc_id, "keyword", recheck=False)
    r = client.post(f"/analysis/{first['id']}/rerun", follow_redirects=False)
    assert r.status_code == 303
    second_id = r.headers["location"].rsplit("/", 1)[-1]
    for _ in range(100):
        second = client.get(f"/analysis/{second_id}").json()
        if second["status"] == "completed":
            break
        time.sleep(0.05)
    assert second["retrieval_mode"] == "keyword" and second["options"]["recheck_missing"] is False

    uploads = list((env / "uploads").glob("*.docx"))
    assert uploads
    r = client.post(f"/documents/{doc_id}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert client.get(f"/documents/{doc_id}").status_code == 404
    assert client.get(f"/analysis/{first['id']}").status_code == 404
    assert not (env / "uploads" / f"{doc_id}.docx").exists()


def test_logs_do_not_contain_document_text_or_key(client, caplog, monkeypatch):
    """POC011: 本文・API キーがログに出ない。"""
    import logging

    caplog.set_level(logging.DEBUG)
    doc_id = upload(client).headers["location"].rsplit("/", 1)[-1]
    run_analysis(client, doc_id, "hybrid")
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ["S&P500指数（配当込み、円換算ベース）の値動きに連動", "投資元本を割り込むことがあります", "sk-"]:
        assert secret not in text


def test_pages_render(client):
    for path in ["/", "/guidelines", "/guidelines/prospectus", "/guidelines/prospectus?scope=legal", "/document-types",
                 "/document-types/prospectus", "/documents/upload", "/results", "/healthz"]:
        assert client.get(path).status_code == 200, path
