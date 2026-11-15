from __future__ import annotations

import asyncio
import json
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.repositories import document_repository as doc_repo
from app.repositories import document_type_repository as dt_repo
from app.repositories import result_repository as res_repo
from app.routers.common import db, require_llm, settings, templates
from app.services.analysis_runner import AnalysisRunner
from app.services.retrieval import EMBEDDING_MODES, MODES

router = APIRouter(prefix="/analysis")

# PoC では同時検査を1件に制限する（仕様書 14.1）
_run_lock = asyncio.Lock()


async def _run(runner: AnalysisRunner, analysis_id: str) -> None:
    async with _run_lock:
        await runner.run(analysis_id)


def _error(request: Request, message: str, link: str | None = None, status: int = 400):
    return templates.TemplateResponse(request, "error.html", {"message": message, "link": link}, status_code=status)


def start_analysis(request: Request, background: BackgroundTasks, conn, s, llm, document_id: str, mode: str, recheck: bool):
    d = doc_repo.get_document(conn, document_id)
    if not d:
        raise HTTPException(404, "文書が見つからない")
    if mode not in MODES:
        return _error(request, f"未知の検索方式: {mode}")
    embedder = request.app.state.embedder
    if mode in EMBEDDING_MODES and embedder is None:
        return _error(request, "この検索方式には Embedding API が必要。OPENAI_API_KEY を設定すること。")
    guidelines = [g for g in dt_repo.applied_guidelines(conn, d["document_type_id"]) if g["version_id"]]
    if not guidelines:
        # 適用ガイドラインがない資料種別は検査しない（仕様書 20.6 / TC017）
        return _error(
            request,
            f"資料種別「{d['document_type_name']}」に有効なガイドラインが設定されていない。管理者が資料種別の設定画面で適用ガイドラインを登録すること。",
            f"/document-types/{d['document_type_id']}",
        )
    analysis_id = uuid.uuid4().hex[:16]
    res_repo.create_analysis(
        conn, analysis_id, document_id, d["document_type_id"],
        s.embedding_model if mode in EMBEDDING_MODES else "-", s.llm_model, s.prompt_version, guidelines,
        retrieval_mode=mode, options={"recheck_missing": recheck, "keyword_backend": s.keyword_backend},
    )
    conn.commit()
    background.add_task(_run, AnalysisRunner(s, embedder, llm), analysis_id)
    return RedirectResponse(f"/results/{analysis_id}", 303)


@router.post("")
async def start(
    request: Request,
    background: BackgroundTasks,
    conn=Depends(db),
    s=Depends(settings),
    document_id: str = Form(...),
    retrieval_mode: str = Form(""),
    recheck_missing: str = Form(""),
    llm=Depends(require_llm),
):
    mode = retrieval_mode or s.retrieval_mode
    recheck = recheck_missing == "1" if retrieval_mode else s.recheck_missing
    return start_analysis(request, background, conn, s, llm, document_id, mode, recheck)


@router.post("/{analysis_id}/rerun")
async def rerun(request: Request, analysis_id: str, background: BackgroundTasks, conn=Depends(db), s=Depends(settings), llm=Depends(require_llm)):
    """同じ文書・同じ検索方式で再実行する（仕様書 21.5・POC009）。適用ガイドラインは現在の設定を使う。"""
    a = res_repo.get_analysis(conn, analysis_id)
    if not a:
        raise HTTPException(404)
    opts = json.loads(a["options"] or "{}")
    return start_analysis(request, background, conn, s, llm, a["document_id"], a["retrieval_mode"], bool(opts.get("recheck_missing", True)))


@router.get("/{analysis_id}")
def get_analysis(analysis_id: str, conn=Depends(db)):
    """検査状態・結果の JSON。"""
    a = res_repo.get_analysis(conn, analysis_id)
    if not a:
        raise HTTPException(404)
    body = {k: a[k] for k in a.keys() if k not in ("token_usage", "parse_warnings", "options")}
    body["options"] = json.loads(a["options"] or "{}")
    body["token_usage"] = json.loads(a["token_usage"] or "{}")
    body["guidelines"] = [dict(g) for g in res_repo.analysis_guidelines(conn, analysis_id)]
    body["findings"] = res_repo.list_findings(conn, analysis_id) if a["status"] == "completed" else []
    return JSONResponse(body)
