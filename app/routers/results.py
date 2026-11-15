from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, HTTPException, Request

from app.repositories import document_repository as doc_repo
from app.repositories import result_repository as res_repo
from app.routers.common import db, templates
from app.schemas.finding import HUMAN_REVIEW_LABELS
from app.services import report_service
from app.services.retrieval import MODES

router = APIRouter(prefix="/results")


def _filter(findings: list[dict], status: str, guideline: str, severity: str, scope: str, review: str) -> list[dict]:
    out = findings
    if status == "issues":
        out = [f for f in out if f["status"] in ("partial", "non_compliant", "missing")]
    elif status == "attention":
        out = [f for f in out if f["status"] != "compliant"]
    elif status:
        out = [f for f in out if f["status"] == status]
    if guideline == "_extra":
        out = [f for f in out if f["guideline_id"] is None]
    elif guideline:
        out = [f for f in out if f["guideline_id"] == guideline]
    if severity:
        out = [f for f in out if f["severity"] == severity]
    if scope:
        out = [f for f in out if f["scope"] == scope]
    if review == "needs":
        out = [f for f in out if f["needs_human_review"] and f["human_review_status"] != "reviewed"]
    return sorted(out, key=report_service.sort_key)


@router.get("")
def history(request: Request, conn=Depends(db)):
    return templates.TemplateResponse(request, "history.html", {"analyses": res_repo.list_analyses(conn, limit=200)})


@router.get("/compare")
def compare(request: Request, ids: str = "", conn=Depends(db)):
    """複数の検査結果を比較する（仕様書 21.4・POC007・POC009）。

    先頭の検査を基準として、項目ごとの判定一致率・指摘の差分・API利用量を並べる。
    """
    analysis_ids = [x for x in dict.fromkeys(i.strip() for i in ids.split(",")) if x][:6]
    runs = []
    for aid in analysis_ids:
        a = res_repo.get_analysis(conn, aid)
        if a and a["status"] == "completed":
            fs = res_repo.list_findings(conn, aid)
            runs.append({"a": a, "usage": json.loads(a["token_usage"] or "{}"), "findings": {f["item_code"]: f for f in fs if f["guideline_id"]},
                         "extra": [f for f in fs if not f["guideline_id"]]})
    if not runs:
        raise HTTPException(400, "比較できる完了済みの検査を ids に指定すること（カンマ区切り）")
    codes = list(dict.fromkeys(c for r in runs for c in r["findings"]))
    rows = []
    for code in codes:
        cells = [r["findings"].get(code) for r in runs]
        statuses = [c["status"] if c else None for c in cells]
        first = next(c for c in cells if c)
        rows.append({"code": code, "title": first["title"], "severity": first["severity"], "cells": cells,
                     "differs": len({s for s in statuses}) > 1})
    base = runs[0]
    for r in runs:
        same = sum(1 for c in codes if c in r["findings"] and c in base["findings"] and r["findings"][c]["status"] == base["findings"][c]["status"])
        common = sum(1 for c in codes if c in r["findings"] and c in base["findings"])
        issues = {c for c, f in r["findings"].items() if f["status"] in ("partial", "non_compliant", "missing")}
        base_issues = {c for c, f in base["findings"].items() if f["status"] in ("partial", "non_compliant", "missing")}
        fs = list(r["findings"].values())
        r["stats"] = {
            "agreement": (same / common) if common else None,
            "counts": {s: sum(1 for f in fs if f["status"] == s) for s in ("compliant", "partial", "non_compliant", "missing", "not_applicable", "uncertain")},
            "issues": len(issues), "only_here": sorted(issues - base_issues), "only_base": sorted(base_issues - issues),
            "evidence": sum(len(f["evidence"]) for f in fs), "rejected": sum(len(f["evidence_rejected"]) for f in fs),
            "validation": sum(1 for f in fs for n in f["postprocess_notes"] if n.startswith("出力検証")),
        }
    only_diff = request.query_params.get("diff") == "1"
    return templates.TemplateResponse(
        request, "compare.html",
        {"runs": runs, "rows": [x for x in rows if x["differs"]] if only_diff else rows, "ids": ",".join(analysis_ids),
         "only_diff": only_diff, "diff_count": sum(1 for x in rows if x["differs"]), "MODES": MODES},
    )


@router.get("/{analysis_id}")
def result_page(
    request: Request, analysis_id: str, conn=Depends(db),
    status: str = "attention", guideline: str = "", severity: str = "", scope: str = "", review: str = "",
):
    a = res_repo.get_analysis(conn, analysis_id)
    if not a:
        raise HTTPException(404)
    gls = [dict(g) for g in res_repo.analysis_guidelines(conn, analysis_id)]
    findings = res_repo.list_findings(conn, analysis_id) if a["status"] == "completed" else []
    ctx = {
        "a": a, "guidelines": gls, "usage": json.loads(a["token_usage"] or "{}"), "MODES": MODES,
        "siblings": [x for x in res_repo.list_analyses(conn, document_id=a["document_id"]) if x["id"] != a["id"] and x["status"] == "completed"],
        "summary": report_service.summarize(findings, gls) if findings else None,
        "findings": _filter(findings, status, guideline, severity, scope, review),
        "filters": {"status": status, "guideline": guideline, "severity": severity, "scope": scope, "review": review},
        "warnings": json.loads(a["parse_warnings"] or "[]"),
    }
    if request.headers.get("HX-Request") and request.headers.get("HX-Target") == "findings":
        return templates.TemplateResponse(request, "partials/findings.html", ctx)
    return templates.TemplateResponse(request, "results.html", ctx)


@router.get("/{analysis_id}/status")
def status_partial(request: Request, analysis_id: str, conn=Depends(db)):
    a = res_repo.get_analysis(conn, analysis_id)
    if not a:
        raise HTTPException(404)
    resp = templates.TemplateResponse(request, "partials/analysis_status.html", {"a": a})
    if a["status"] in ("completed", "failed"):
        # 完了したらページ全体を再読み込みして結果を表示する
        resp.headers["HX-Refresh"] = "true"
    return resp


@router.get("/findings/{finding_id}/context")
def finding_context(request: Request, finding_id: str, conn=Depends(db)):
    """指摘の対象チャンク原文を表示する。引用箇所は強調する。"""
    f = res_repo.get_finding(conn, finding_id)
    if not f:
        raise HTTPException(404)
    a = res_repo.get_analysis(conn, f["analysis_id"])
    chunks = {c["id"]: c for c in doc_repo.list_chunks(conn, a["document_id"])}
    ids = [l["chunk_id"] for l in f["target_locations"]] or [e["chunk_id"] for e in f["evidence"]]
    shown = [chunks[i] for i in dict.fromkeys(ids) if i in chunks]
    quotes = [e["quote"] for e in f["evidence"]]
    return templates.TemplateResponse(request, "partials/finding_context.html", {"f": f, "chunks": shown, "quotes": quotes})


@router.post("/findings/{finding_id}/review")
def review(
    request: Request, finding_id: str, conn=Depends(db),
    human_review_status: str = Form("unreviewed"), human_result: str = Form(""), reviewer: str = Form(""), review_note: str = Form(""),
):
    if human_review_status not in HUMAN_REVIEW_LABELS:
        raise HTTPException(400)
    if not res_repo.get_finding(conn, finding_id):
        raise HTTPException(404)
    res_repo.update_human_review(conn, finding_id, human_review_status, human_result.strip(), reviewer.strip()[:100], review_note.strip()[:2000])
    conn.commit()
    return templates.TemplateResponse(request, "partials/review_form.html", {"f": res_repo.get_finding(conn, finding_id), "saved": True})
