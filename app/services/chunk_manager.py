"""章・節構造を保ったチャンク分割（仕様書 5.4・5.5）。

- 章をまたいで結合しない。
- 短い節は同じ章の中で目標サイズまでまとめる。
- 長い節は段落（ブロック）境界で分割し、直前のブロックをオーバーラップとして持ち越す。
- 最大サイズを超える単一ブロック（大きな表など）は行単位で分割する。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from itertools import groupby

from app.services.tokenizer import count_tokens
from app.services.word_parser import Block


@dataclass
class Chunk:
    seq: int
    chapter_title: str
    section_titles: list[str]
    blocks: list[Block]
    overlap_blocks: list[Block] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"C{self.seq:03d}"

    @property
    def section_title(self) -> str:
        return " / ".join(t for t in self.section_titles if t)

    @property
    def chunk_text(self) -> str:
        lines: list[str] = []
        for b in self.overlap_blocks + self.blocks:
            if b.kind == "heading":
                lines.append(f"【{b.text}】")
            else:
                lines.append(b.text)
        return "\n".join(lines)

    @property
    def embedding_text(self) -> str:
        head = f"章: {self.chapter_title}"
        if self.section_title:
            head += f"\n節: {self.section_title}"
        return f"{head}\n{self.chunk_text}"

    @property
    def paragraph_start(self) -> int:
        return (self.overlap_blocks or self.blocks)[0].block_no

    @property
    def paragraph_end(self) -> int:
        return self.blocks[-1].block_no

    @property
    def table_refs(self) -> list[int]:
        return sorted({b.table_no for b in self.overlap_blocks + self.blocks if b.table_no})

    @property
    def token_count(self) -> int:
        return count_tokens(self.embedding_text)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embedding_text.encode("utf-8")).hexdigest()


def _split_large_block(block: Block, limit: int) -> list[Block]:
    lines = block.text.split("\n")
    parts: list[Block] = []
    buf: list[str] = []
    header = lines[0] if block.kind == "table" else None
    for line in lines:
        candidate = "\n".join(buf + [line])
        if buf and count_tokens(candidate) > limit:
            parts.append(Block(**{**block.__dict__, "text": "\n".join(buf)}))
            # 表は各断片にヘッダー行を付け、列の意味が失われないようにする
            buf = [header, line] if header and line != header else [line]
        else:
            buf.append(line)
    if buf:
        parts.append(Block(**{**block.__dict__, "text": "\n".join(buf)}))
    return parts


def build_chunks(blocks: list[Block], target: int = 700, max_tokens: int = 1200, overlap: int = 100) -> list[Chunk]:
    chunks: list[Chunk] = []

    def emit(chapter: str, blks: list[Block], overlap_blks: list[Block] | None = None) -> None:
        if not any(b.kind != "heading" for b in blks):
            return
        sections: list[str] = []
        for b in blks:
            if b.section_title and b.section_title not in sections:
                sections.append(b.section_title)
        chunks.append(Chunk(len(chunks) + 1, chapter, sections, blks, overlap_blks or []))

    for chapter, chapter_iter in groupby(blocks, key=lambda b: b.chapter_title):
        chapter_blocks = list(chapter_iter)
        sections = [list(g) for _, g in groupby(chapter_blocks, key=lambda b: b.section_title)]
        cur: list[Block] = []
        cur_tokens = 0
        for sec in sections:
            sec_tokens = sum(count_tokens(b.text) for b in sec)
            if sec_tokens > max_tokens:
                if cur:
                    emit(chapter, cur)
                    cur, cur_tokens = [], 0
                _split_section(chapter, sec, target, max_tokens, overlap, emit)
                continue
            if cur and cur_tokens + sec_tokens > target:
                emit(chapter, cur)
                cur, cur_tokens = [], 0
            cur.extend(sec)
            cur_tokens += sec_tokens
        if cur:
            emit(chapter, cur)
    return chunks


def _split_section(chapter: str, sec: list[Block], target: int, max_tokens: int, overlap: int, emit) -> None:
    expanded: list[Block] = []
    for b in sec:
        if count_tokens(b.text) > max_tokens:
            expanded.extend(_split_large_block(b, target))
        else:
            expanded.append(b)
    cur: list[Block] = []
    cur_tokens = 0
    carry: list[Block] = []
    for b in expanded:
        t = count_tokens(b.text)
        if cur and cur_tokens + t > target:
            emit(chapter, cur, carry)
            last = cur[-1]
            carry = [last] if last.kind != "heading" and count_tokens(last.text) <= int(overlap * 1.5) else []
            cur, cur_tokens = [], 0
        cur.append(b)
        cur_tokens += t
    if cur:
        emit(chapter, cur, carry)
