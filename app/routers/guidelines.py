from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

from app.repositories import guideline_repository as gl_repo
from app.routers.common import db, settings, templates
from app.services.guideline_service import import_all

router = APIRouter(prefix="/guidelines")


@router.get("")
def list_guidelines(request: Request, conn=Depends(db), s=Depends(settings)):
    return templates.TemplateResponse(
        request, "guidelines.html", {"guidelines": gl_repo.list_guidelines(conn), "reports": None, "guideline_dir": s.guideline_dir}
    )


@router.post("/import")
async def import_guidelines(request: Request, conn=Depends(db), s=Depends(settings)):
    """guidelines ディレクトリの Markdown を読み込み、変更があれば新しい版として登録する。"""
    reports = await import_all(conn, s, request.app.state.embedder if s.embed_on_import else None)
    return templates.TemplateResponse(
        request, "guidelines.html", {"guidelines": gl_repo.list_guidelines(conn), "reports": reports, "guideline_dir": s.guideline_dir}
    )


@router.get("/{guideline_id}")
def detail(request: Request, guideline_id: str, conn=Depends(db), version: str = "", scope: str = ""):
    g = gl_repo.get_guideline(conn, guideline_id)
    if not g:
        raise HTTPException(404)
    versions = gl_repo.list_versions(conn, guideline_id)
    v = gl_repo.get_version(conn, version) if version else gl_repo.get_current_version(conn, guideline_id)
    if v is None or v["guideline_id"] != guideline_id:
        raise HTTPException(404)
    items = gl_repo.list_items(conn, v["id"])
    if scope:
        items = [i for i in items if i["scope"] == scope]
    return templates.TemplateResponse(
        request,
        "guideline_detail.html",
        {"g": g, "v": v, "versions": versions, "items": items, "scope": scope, "warnings": json.loads(v["parse_warnings"] or "[]")},
    )


@router.post("/{guideline_id}/toggle")
def toggle(guideline_id: str, conn=Depends(db)):
    from fastapi.responses import RedirectResponse

    conn.execute("UPDATE guidelines SET is_active = 1 - is_active WHERE id = ?", (guideline_id,))
    conn.commit()
    return RedirectResponse(f"/guidelines/{guideline_id}", 303)
