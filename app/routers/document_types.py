from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.repositories import document_type_repository as dt_repo
from app.repositories import guideline_repository as gl_repo
from app.routers.common import db, templates

router = APIRouter(prefix="/document-types")


@router.get("")
def list_types(request: Request, conn=Depends(db), error: str = ""):
    return templates.TemplateResponse(
        request, "document_types.html", {"types": dt_repo.list_document_types(conn), "error": error}
    )


@router.post("")
def create_type(conn=Depends(db), type_id: str = Form(...), name: str = Form(...), description: str = Form("")):
    type_id = type_id.strip()
    if not re.fullmatch(r"[a-z0-9_\-]{1,40}", type_id):
        return RedirectResponse("/document-types?error=IDは半角英小文字・数字・_・-で指定すること", 303)
    try:
        dt_repo.create_document_type(conn, type_id, name.strip(), description.strip())
        conn.commit()
    except sqlite3.IntegrityError:
        return RedirectResponse("/document-types?error=同じIDまたは名称の資料種別がある", 303)
    return RedirectResponse(f"/document-types/{type_id}", 303)


@router.get("/{type_id}")
def detail(request: Request, type_id: str, conn=Depends(db)):
    t = dt_repo.get_document_type(conn, type_id)
    if not t:
        raise HTTPException(404)
    applied = dt_repo.applied_guidelines(conn, type_id)
    applied_ids = {g["id"] for g in applied}
    available = [g for g in gl_repo.list_guidelines(conn) if g["id"] not in applied_ids and g["is_active"]]
    return templates.TemplateResponse(request, "document_type_detail.html", {"t": t, "applied": applied, "available": available})


@router.post("/{type_id}")
def update(type_id: str, conn=Depends(db), name: str = Form(...), description: str = Form(""), is_active: str = Form("")):
    if not dt_repo.get_document_type(conn, type_id):
        raise HTTPException(404)
    dt_repo.update_document_type(conn, type_id, name.strip(), description.strip(), bool(is_active))
    conn.commit()
    return RedirectResponse(f"/document-types/{type_id}", 303)


@router.get("/{type_id}/guidelines")
def applied(request: Request, type_id: str, conn=Depends(db), format: str = "html"):
    """資料種別に適用されるガイドライン一覧。アップロード画面から HTMX で呼ぶ。"""
    t = dt_repo.get_document_type(conn, type_id) if type_id else None
    rows = dt_repo.applied_guidelines(conn, type_id) if t else []
    if format == "json":
        return JSONResponse([{"id": r["id"], "name": r["name"], "version": r["version"], "item_count": r["item_count"]} for r in rows])
    return templates.TemplateResponse(request, "partials/applied_guidelines.html", {"t": t, "rows": rows})


@router.post("/{type_id}/guidelines")
def add_guideline(type_id: str, conn=Depends(db), guideline_id: str = Form(...)):
    if not dt_repo.get_document_type(conn, type_id) or not gl_repo.get_guideline(conn, guideline_id):
        raise HTTPException(404)
    order = len(dt_repo.applied_guidelines(conn, type_id))
    dt_repo.set_applicability(conn, type_id, guideline_id, order)
    conn.commit()
    return RedirectResponse(f"/document-types/{type_id}", 303)


@router.post("/{type_id}/guidelines/{guideline_id}/delete")
@router.delete("/{type_id}/guidelines/{guideline_id}")
def remove_guideline(type_id: str, guideline_id: str, conn=Depends(db)):
    dt_repo.remove_applicability(conn, type_id, guideline_id)
    conn.commit()
    return RedirectResponse(f"/document-types/{type_id}", 303)
