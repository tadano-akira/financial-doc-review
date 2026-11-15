"""ガイドライン Markdown の構造解析。

見出し階層・表・本文行をそのまま保持した中間表現を作る。
検査項目への変換は guideline_extractor が行う。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass
class MdTable:
    header: list[str]
    rows: list[list[str]]
    line_no: int


@dataclass
class MdSection:
    level: int
    title: str
    line_no: int
    lines: list[str] = field(default_factory=list)  # 表を除く本文行
    tables: list[MdTable] = field(default_factory=list)
    path: list[str] = field(default_factory=list)  # 上位見出しを含むパンくず


def split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # エスケープされたパイプは区切りとして扱わない
    cells = re.split(r"(?<!\\)\|", s)
    return [_clean_cell(c) for c in cells]


def _clean_cell(cell: str) -> str:
    c = cell.strip().replace("\\|", "|")
    c = re.sub(r"\*\*(.+?)\*\*", r"\1", c)
    c = re.sub(r"<br\s*/?>", "\n", c)
    return c.strip()


def parse_markdown(text: str) -> list[MdSection]:
    """Markdown を見出し単位のセクション列に分解する。

    見出し前の本文は level 0 のセクションに入れる。
    コードブロック内の見出し・表は解析対象にしない。
    """
    lines = text.splitlines()
    root = MdSection(level=0, title="", line_no=0)
    sections = [root]
    stack: list[MdSection] = []
    current = root
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if FENCE_RE.match(line):
            in_fence = not in_fence
            current.lines.append(line)
            i += 1
            continue
        if in_fence:
            current.lines.append(line)
            i += 1
            continue

        m = HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            title = m.group(2).strip()
            while stack and stack[-1].level >= level:
                stack.pop()
            sec = MdSection(
                level=level,
                title=title,
                line_no=i + 1,
                path=[s.title for s in stack] + [title],
            )
            stack.append(sec)
            sections.append(sec)
            current = sec
            i += 1
            continue

        # 表：ヘッダー行の次が区切り行
        if line.lstrip().startswith("|") and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1].strip()):
            header = split_row(line)
            rows: list[list[str]] = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                row = split_row(lines[j])
                # 列数をヘッダーに揃える
                row = (row + [""] * len(header))[: len(header)]
                rows.append(row)
                j += 1
            current.tables.append(MdTable(header=header, rows=rows, line_no=i + 1))
            i = j
            continue

        current.lines.append(line)
        i += 1
    return sections
