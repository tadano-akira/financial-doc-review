"""文書全体の横断チェック（仕様書 7.6）。

文書全体が上限トークン数に収まる場合は全文を渡す。
超える場合は、検査項目の「主な参照箇所」に対応する章のチャンクに絞る。
"""
from __future__ import annotations

import json

from app.schemas.finding import STATUS_LABELS
from app.services.evaluation_service import ChunkView, format_chunks, format_items

CHAPTER_ALIASES = {
    "目的・特色": ["目的", "特色"],
    "投資リスク": ["リスク"],
    "運用実績": ["運用実績", "実績"],
    "手続・手数料等": ["手続", "手数料", "費用", "税金"],
    "表紙": ["表紙", "冒頭"],
}


def select_chunks(chunks: list[ChunkView], items: list[dict], max_tokens: int) -> tuple[list[ChunkView], bool]:
    if sum(c.token_count for c in chunks) <= max_tokens:
        return chunks, True
    keys: set[str] = set()
    for it in items:
        for ref in json.loads(it.get("reference_chapters") or "[]"):
            keys.update(CHAPTER_ALIASES.get(ref, [ref]))
    picked = [c for c in chunks if any(k in (c.chapter_title or "") for k in keys)]
    out: list[ChunkView] = []
    total = 0
    for c in picked:
        if total + c.token_count > max_tokens:
            break
        out.append(c)
        total += c.token_count
    return out, False


def format_item_findings(findings: list[dict]) -> str:
    lines = ["<item_findings>"]
    for f in findings:
        reason = (f.get("reason") or "").replace("\n", " ")[:160]
        lines.append(f"- {f['item_code']} [{STATUS_LABELS.get(f['status'], f['status'])}] {reason}")
    lines.append("</item_findings>")
    return "\n".join(lines)


def build_consistency_input(header: str, items: list[dict], findings: list[dict], chunks: list[ChunkView], full: bool) -> str:
    scope_note = "文書全体を渡している。" if full else "文書が長いため、参照箇所に対応する章だけを渡している。渡していない章の記載は missing と断定せず uncertain とする。"
    return "\n\n".join(
        [
            header,
            format_chunks(chunks),
            format_items(items),
            format_item_findings(findings),
            scope_note + "上記の章横断項目を評価し、追加の横断指摘とあわせて JSON で返すこと。",
        ]
    )
