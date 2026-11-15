from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse

from app.repositories import document_repository as doc_repo
from app.repositories import document_type_repository as dt_repo
from app.repositories import result_repository as res_repo
from app.routers.common import db, settings, templates
from app.services.document_service import embed_document, register_document, warnings_of
from app.services.retrieval import MODES
from app.services.upload_validation import UploadError

router = APIRouter(prefix="/documents")


def _upload_page(request: Request, conn, error: str = "", selected: str = "", status_code: int = 200):
    types = dt_repo.list_document_types(conn, active_only=True)
    return templates.TemplateResponse(
        request, "upload.html", {"types": types, "error": error, "selected": selected}, status_code=status_code
    )


@router.get("/upload")
def upload_page(request: Request, conn=Depends(db), document_type_id: str = ""):
    return _upload_page(request, conn, selected=document_type_id)


@router.post("/upload")
async def upload(
    request: Request,
    conn=Depends(db),
    s=Depends(settings),
    file: UploadFile = File(...),
    document_type_id: str = Form(...),
):
    t = dt_repo.get_document_type(conn, document_type_id)
    if not t or not t["is_active"]:
        return _upload_page(request, conn, "資料種別を選択すること", document_type_id, 400)
    data = await file.read(s.max_upload_bytes + 1)
    try:
        doc_id = register_document(conn, s, file.filename or "upload.docx", data, document_type_id)
    except UploadError as e:
        return _upload_page(request, conn, str(e), document_type_id, 400)
    conn.commit()
    # Embedding は C・D 方式の検査開始時にだけ生成する（仕様書 21.4：Embedding は必須経路にしない）
    if s.embed_on_upload and request.app.state.embedder is not None:
        try:
            await embed_document(conn, request.app.state.embedder, doc_id)
        except Exception as e:  # noqa: BLE001 - 埋め込みは検査開始時に再試行される
            doc_repo.set_status(conn, doc_id, "parsed", f"Embedding 生成に失敗（検査開始時に再試行）: {type(e).__name__}")
    return RedirectResponse(f"/documents/{doc_id}", 303)


@router.post("/{doc_id}/delete")
def delete(doc_id: str, conn=Depends(db)):
    """原本ファイル・抽出データ・検査結果を削除する（仕様書 21.8）。"""
    d = doc_repo.get_document(conn, doc_id)
    if not d:
        raise HTTPException(404)
    doc_repo.delete_document(conn, doc_id)
    conn.commit()
    p = Path(d["storage_path"])
    if p.exists():
        p.unlink()
    return RedirectResponse("/documents", 303)


@router.get("")
def list_documents(request: Request, conn=Depends(db)):
    return templates.TemplateResponse(request, "documents.html", {"documents": doc_repo.list_documents(conn, limit=500)})


@router.get("/{doc_id}")
def detail(request: Request, doc_id: str, conn=Depends(db), s=Depends(settings)):
    d = doc_repo.get_document(conn, doc_id)
    if not d:
        raise HTTPException(404)
    applied = dt_repo.applied_guidelines(conn, d["document_type_id"]) if d["document_type_id"] else []
    blocks = doc_repo.list_blocks(conn, doc_id)
    outline = [b for b in blocks if b["kind"] == "heading"]
    stats = {k: sum(1 for b in blocks if b["kind"] == k) for k in ("paragraph", "table", "image", "heading")}
    return templates.TemplateResponse(
        request,
        "document.html",
        {
            "d": d, "applied": applied, "chunks": doc_repo.list_chunks(conn, doc_id), "outline": outline, "stats": stats,
            "warnings": warnings_of(d), "analyses": res_repo.list_analyses(conn, document_id=doc_id),
            "openai_enabled": s.openai_enabled, "modes": MODES, "default_mode": s.retrieval_mode,
            "default_recheck": s.recheck_missing,
            "images": [b for b in blocks if b["kind"] == "image"],
        },
    )
