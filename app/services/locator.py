"""根拠引用の原文位置を特定する（仕様書 21.6）。

python-docx ではページ番号を確定できないため、段落通番・表番号・行・列で位置を示す。
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = t.replace("…", "").replace("...", "")
    return re.sub(r"[\s|｜　]+", "", t)


@dataclass
class BlockView:
    block_no: int
    kind: str
    text: str
    table_no: int | None
    rows: list[dict]  # 表のみ [{"r": 行番号, "cells": [...]}]

    @classmethod
    def from_row(cls, r) -> "BlockView":
        cells = r["cells"] if "cells" in r.keys() else None
        return cls(r["block_no"], r["kind"], r["text"], r["table_no"], json.loads(cells) if cells else [])


def locate(quote: str, blocks: list[BlockView]) -> dict | None:
    """引用を含むブロックを探し、段落番号・表の行・列を返す。

    引用が複数ブロックにまたがる場合は、先頭部分を含むブロックを返す。
    """
    nq = norm(quote)
    if not nq:
        return None
    candidates = [nq, nq[:20], nq[:10]] if len(nq) > 20 else [nq]
    for probe in candidates:
        for b in blocks:
            # 見出しはチャンク本文で【】付きになっているため、その形でも照合する
            text = f"【{b.text}】" if b.kind == "heading" else b.text
            if probe not in norm(text):
                continue
            loc = {"block_no": b.block_no, "kind": b.kind, "partial": probe != nq}
            if b.kind == "table":
                loc["table_no"] = b.table_no
                for row in b.rows:
                    if probe in norm("".join(row["cells"])):
                        loc["row"] = row["r"]
                        col = next((ci for ci, c in enumerate(row["cells"], start=1) if probe in norm(c)), None)
                        if col is None:
                            # 複数セルにまたがる引用は、引用の先頭を含むセルを列とする
                            head = probe[:6]
                            col = next((ci for ci, c in enumerate(row["cells"], start=1) if head and head in norm(c)), None)
                        if col is not None:
                            loc["col"] = col
                        break
            return loc
    return None


def describe(loc: dict | None) -> str:
    if not loc:
        return ""
    if loc.get("kind") == "table":
        s = f"P{loc['block_no']} 表{loc.get('table_no')}"
        if loc.get("row"):
            s += f" 行{loc['row']}"
        if loc.get("col"):
            s += f" 列{loc['col']}"
        return s
    if loc.get("kind") == "image":
        return f"P{loc['block_no']}（画像）"
    if loc.get("kind") == "heading":
        return f"P{loc['block_no']}（見出し）"
    return f"P{loc['block_no']}"
