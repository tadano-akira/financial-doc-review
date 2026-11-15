"""DOCX の解析。見出し・段落・表・画像を文書順に抽出する。

Word 原本は読み取りのみ行い、変更しない（仕様書 8.4）。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from io import BytesIO

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

COVER_CHAPTER = "表紙・冒頭"
# 見出しスタイルがない文書向けの補助判定（誤認識の可能性があるため警告を出す）
FALLBACK_HEADING_RE = re.compile(r"^(第[0-9０-９一二三四五六七八九十]+[章節]|[0-9０-９]+[\.．]\s*\S|【[^】]{1,30}】$)")


@dataclass
class Block:
    block_no: int
    kind: str  # heading / paragraph / table / image
    text: str
    style: str = ""
    chapter_title: str = ""
    section_title: str = ""
    table_no: int | None = None
    heading_level: int | None = None
    # 表の場合のみ: [{"r": 元の行番号(1始まり), "cells": [セル文字列, ...]}]
    cells: list[dict] | None = None


@dataclass
class ParsedDocument:
    blocks: list[Block]
    warnings: list[str] = field(default_factory=list)
    title: str = ""

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


def _heading_level(p: Paragraph) -> int | None:
    name = (p.style.name if p.style is not None else "") or ""
    if name == "Title":
        return 0
    m = re.match(r"^(Heading|見出し)\s*(\d)$", name)
    if m:
        return int(m.group(2))
    # outlineLvl が段落書式に直接設定されている文書
    ppr = p._p.pPr
    if ppr is not None:
        lvl = ppr.find(qn("w:outlineLvl"))
        if lvl is not None:
            try:
                return int(lvl.get(qn("w:val"))) + 1
            except (TypeError, ValueError):
                return None
    return None


def _table_rows(table: Table) -> list[dict]:
    """表を行・セル単位で取り出す。横方向の結合セルの重複は除き、空行は捨てる。"""
    rows: list[dict] = []
    for r, row in enumerate(table.rows, start=1):
        cells: list[str] = []
        prev = None
        for cell in row.cells:
            if prev is not None and cell._tc is prev:
                continue
            prev = cell._tc
            cells.append(re.sub(r"\s*\n\s*", " ", cell.text.strip()))
        if any(cells):
            rows.append({"r": r, "cells": cells})
    return rows


def table_text(rows: list[dict]) -> str:
    return "\n".join("| " + " | ".join(row["cells"]) + " |" for row in rows)


def _iter_body(doc: DocxDocument):
    for el in doc.element.body.iterchildren():
        tag = el.tag.split("}")[-1]
        if tag == "p":
            yield Paragraph(el, doc)
        elif tag == "tbl":
            yield Table(el, doc)


def parse_docx(data: bytes) -> ParsedDocument:
    doc = docx.Document(BytesIO(data))
    blocks: list[Block] = []
    warnings: list[str] = []
    chapter = COVER_CHAPTER
    section = ""
    title = ""
    table_no = 0
    image_count = 0
    textbox_count = 0
    has_heading_style = False
    no = 0

    items = list(_iter_body(doc))
    for obj in items:
        if isinstance(obj, Paragraph) and _heading_level(obj) in (1, 2):
            has_heading_style = True
            break

    for obj in items:
        if isinstance(obj, Table):
            table_no += 1
            rows = _table_rows(obj)
            if not rows:
                continue
            no += 1
            blocks.append(Block(no, "table", table_text(rows), "Table", chapter, section, table_no=table_no, cells=rows))
            continue

        p: Paragraph = obj
        el = p._p
        text = p.text.strip()
        drawings = el.findall(".//" + qn("w:drawing")) + el.findall(".//" + qn("w:pict"))
        textboxes = el.findall(".//" + qn("w:txbxContent"))
        if textboxes:
            textbox_count += len(textboxes)
        level = _heading_level(p)
        style = p.style.name if p.style is not None else ""

        if not has_heading_style and text and level is None and len(text) <= 40 and FALLBACK_HEADING_RE.match(text):
            level = 1 if re.match(r"^第.+章", text) else 2

        if level is not None and text:
            no += 1
            if level == 0:
                title = title or text
                blocks.append(Block(no, "heading", text, style, chapter, section, heading_level=0))
                continue
            if level == 1:
                chapter, section = text, ""
            elif level == 2:
                section = text
            blocks.append(Block(no, "heading", text, style, chapter, section, heading_level=level))
            continue

        if drawings:
            image_count += len(drawings)
            no += 1
            blocks.append(Block(no, "image", f"[画像{image_count}: 画像内の文字・グラフは未解析]", style, chapter, section))
        if text:
            no += 1
            blocks.append(Block(no, "paragraph", text, style, chapter, section))

    if not has_heading_style:
        warnings.append("見出しスタイル（Heading 1/2）が見つからない。番号付き行から章・節を推定したため、構造を確認すること")
    if image_count:
        warnings.append(f"画像・図形が{image_count}件ある。画像内の文字・グラフの数値は解析対象外（前後のキャプションのみ評価）")
    if textbox_count:
        warnings.append(f"テキストボックスが{textbox_count}件ある。本文順序と異なる可能性があり、抽出を保証しない")

    header_texts = []
    for s in doc.sections:
        for part in (s.header, s.footer):
            t = " ".join(p.text.strip() for p in part.paragraphs if p.text.strip())
            if t:
                header_texts.append(t)
    if header_texts:
        warnings.append("ヘッダー・フッターに文字がある。検査対象には含めていない")
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/footnotes.xml" in names:
                fn = zf.read("word/footnotes.xml").decode("utf-8", "ignore")
                if len(re.findall(r"<w:footnote [^>]*w:id=\"[1-9]", fn)) > 0:
                    warnings.append("脚注がある。脚注本文は検査対象に含めていない")
    except zipfile.BadZipFile:
        pass

    return ParsedDocument(blocks=blocks, warnings=warnings, title=title)
