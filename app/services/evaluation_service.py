"""MUST / SHOULD / legal 項目の GPT 評価（仕様書 7.2・7.3）。

検査項目を分類単位でまとめ、関連チャンクの和集合とともに1回の呼び出しで評価する（仕様書 14.2）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.schemas.finding import OWNER_LABELS, SCOPE_LABELS

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(name: str) -> str:
    common = (PROMPT_DIR / "common_rules.md").read_text(encoding="utf-8")
    return (PROMPT_DIR / name).read_text(encoding="utf-8").replace("{common_rules}", common)


@dataclass
class ChunkView:
    id: str
    label: str
    chapter_title: str
    section_title: str
    chunk_text: str
    paragraph_start: int
    paragraph_end: int
    table_refs: list[int]
    token_count: int


@dataclass
class Batch:
    kind: str  # evaluation / prohibition / recheck
    items: list[dict]
    chunk_labels: list[str]
    candidates: dict[str, list[dict]] = field(default_factory=dict)  # item_code -> 検索候補
    phrase_hits: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # item_code -> {label: [語]}


def _escape(text: str) -> str:
    # データ内の終了タグで区切りを壊されないようにする（プロンプトインジェクション対策）
    return text.replace("</chunk>", "<\\/chunk>").replace("</document_chunks>", "<\\/document_chunks>")


def format_items(items: list[dict], candidates: dict[str, list[dict]] | None = None) -> str:
    lines = ["<guideline_items>"]
    for it in items:
        lines.append(f"- item_code: {it['item_code']}")
        lines.append(
            f"  区分: {it['requirement_type']} / scope: {SCOPE_LABELS.get(it['scope'], it['scope'])}({it['scope']})"
            f" / 確認主体: {OWNER_LABELS.get(it['review_owner'], it['review_owner'])} / 重要度: {it['severity']}"
        )
        lines.append(f"  分類: {it['category']}")
        if it["title"] != it["requirement"]:
            lines.append(f"  項目名: {it['title']}")
        lines.append(f"  要求事項: {it['requirement']}")
        if it.get("criteria"):
            lines.append("  判定基準: " + it["criteria"].replace("\n", " / "))
        if it.get("applicability_condition"):
            lines.append(f"  適用条件・確認方法: {it['applicability_condition']}")
        refs = json.loads(it.get("reference_chapters") or "[]")
        if refs:
            lines.append("  主な参照箇所: " + "／".join(refs))
        kws = json.loads(it.get("keywords") or "[]")
        if kws:
            lines.append("  禁止表現例・キーワード: " + "、".join(kws))
        lines.append(f"  出典: {it.get('source_heading') or ''}")
        if candidates and candidates.get(it["item_code"]):
            lines.append("  検索上位の候補チャンク: " + ", ".join(c["label"] for c in candidates[it["item_code"]]))
    lines.append("</guideline_items>")
    return "\n".join(lines)


def format_chunks(chunks: list[ChunkView]) -> str:
    out = ["<document_chunks>"]
    for c in chunks:
        tables = f' tables="表{",".join(map(str, c.table_refs))}"' if c.table_refs else ""
        out.append(
            f'<chunk id="{c.label}" chapter="{c.chapter_title}" section="{c.section_title}" '
            f'paragraphs="P{c.paragraph_start}-P{c.paragraph_end}"{tables}>'
        )
        out.append(_escape(c.chunk_text))
        out.append("</chunk>")
    out.append("</document_chunks>")
    return "\n".join(out)


def document_header(document_type_name: str, filename: str, warnings: list[str]) -> str:
    lines = [
        "<document_info>",
        f"資料種別: {document_type_name}",
        f"ファイル名: {filename}",
        f"検査実施日: {date.today().isoformat()}",
    ]
    if warnings:
        lines.append("解析上の注意: " + " / ".join(warnings))
    lines.append("</document_info>")
    return "\n".join(lines)


def build_evaluation_input(header: str, batch: Batch, chunks: list[ChunkView], note: str = "") -> str:
    # 文書（チャンク）を先頭、検査項目を後ろに置く。
    # 同じ文書を渡すバッチ間で入力の先頭が一致し、プロンプトキャッシュが効くようにするため。
    parts = [header, format_chunks(chunks), format_items(batch.items, batch.candidates)]
    if batch.phrase_hits:
        lines = ["<candidates>"]
        for code, hits in batch.phrase_hits.items():
            for label, words in hits.items():
                lines.append(f"- {code}: {label} に「{'」「'.join(words)}」が含まれる")
        lines.append("</candidates>")
        parts.append("\n".join(lines))
    if note:
        parts.append(note)
    parts.append("上記の各 item_code について評価し、JSON で返すこと。")
    return "\n\n".join(parts)
