"""ルーター共通：テンプレート環境と依存関係。"""
from __future__ import annotations

import json
from typing import Iterator

from fastapi import HTTPException, Request
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from app.config import BASE_DIR, get_settings
from app.db import get_conn
from app.schemas.finding import (
    HUMAN_RESULTS, HUMAN_REVIEW_LABELS, OWNER_LABELS, SCOPE_LABELS, STATUS_LABELS, STATUSES,
)

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
templates.env.globals.update(
    STATUS_LABELS=STATUS_LABELS,
    STATUSES=STATUSES,
    OWNER_LABELS=OWNER_LABELS,
    SCOPE_LABELS=SCOPE_LABELS,
    HUMAN_REVIEW_LABELS=HUMAN_REVIEW_LABELS,
    HUMAN_RESULTS=HUMAN_RESULTS,
)


def _highlight(text: str, quotes: list[str]) -> Markup:
    """原文中の引用箇所を <mark> で強調する。HTML はエスケープしてから処理する。"""
    out = str(escape(text))
    for q in sorted({q.strip() for q in quotes if q and q.strip()}, key=len, reverse=True):
        eq = str(escape(q))
        if eq in out:
            out = out.replace(eq, f"<mark>{eq}</mark>")
    return Markup(out)


templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []
templates.env.filters["highlight"] = _highlight
templates.env.filters["dt"] = lambda s: (s or "").replace("T", " ")[:19]


def db() -> Iterator:
    with get_conn() as conn:
        yield conn


def require_embedder(request: Request):
    e = getattr(request.app.state, "embedder", None)
    if e is None:
        raise HTTPException(503, "OPENAI_API_KEY が設定されていないため実行できない")
    return e


def require_llm(request: Request):
    llm = getattr(request.app.state, "llm", None)
    if llm is None:
        raise HTTPException(503, "OPENAI_API_KEY が設定されていないため実行できない")
    return llm


def settings():
    return get_settings()
