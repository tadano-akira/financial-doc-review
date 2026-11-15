from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, get_settings
from app.db import get_conn, init_db
from app.routers import analysis, dashboard, document_types, documents, guidelines, results
from app.services.guideline_service import import_all, seed_document_types
from app.services.openai_client import OpenAIEmbedder, OpenAILLM

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# openai / httpx のデバッグログには送信本文が含まれうるため、INFO 未満を出さない（仕様書 21.8）
for _name in ("openai", "httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    if not hasattr(app.state, "embedder"):
        app.state.embedder = OpenAIEmbedder(settings) if settings.openai_enabled else None
    if not hasattr(app.state, "llm"):
        app.state.llm = OpenAILLM(settings) if settings.openai_enabled else None
    if not settings.openai_enabled:
        log.warning("OPENAI_API_KEY が未設定。ガイドライン登録・Word解析は可能だが、検査は実行できない")
    with get_conn() as conn:
        if conn.execute("SELECT COUNT(*) FROM guidelines").fetchone()[0] == 0:
            reports = await import_all(conn, settings, app.state.embedder if settings.embed_on_import else None)
            for r in reports:
                log.info("guideline import id=%s items=%d created=%s errors=%s", r.guideline_id, r.item_count, r.created, r.errors)
        n = seed_document_types(conn, settings.seed_path)
        if n:
            log.info("seeded %d document types", n)
    yield


app = FastAPI(title="Financial Document Review", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
for r in (dashboard, document_types, guidelines, documents, analysis, results):
    app.include_router(r.router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
