from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.repositories import document_repository as doc_repo
from app.repositories import document_type_repository as dt_repo
from app.repositories import guideline_repository as gl_repo
from app.repositories import result_repository as res_repo
from app.routers.common import db, settings, templates

router = APIRouter()


@router.get("/")
def index(request: Request, conn=Depends(db), s=Depends(settings)):
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "guidelines": gl_repo.list_guidelines(conn),
            "document_types": dt_repo.list_document_types(conn),
            "analyses": res_repo.list_analyses(conn, limit=10),
            "documents": doc_repo.list_documents(conn, limit=10),
            "openai_enabled": s.openai_enabled,
            "settings": s,
        },
    )
