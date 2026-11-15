import io
import zipfile

import docx
import pytest

from tests.conftest import SAMPLE_DOCX, requires_sample

from app.services.chunk_manager import build_chunks
from app.services.tokenizer import count_tokens
from app.services.upload_validation import OLE_MAGIC, UploadError, validate_docx
from app.services.word_parser import COVER_CHAPTER, parse_docx

MAX = 20 * 1024 * 1024


@requires_sample
def test_sample_document_structure():
    doc = parse_docx(SAMPLE_DOCX.read_bytes())
    assert doc.title == "投資信託説明書（交付目論見書）"
    chapters = list(dict.fromkeys(b.chapter_title for b in doc.blocks))
    assert chapters == [COVER_CHAPTER, "ファンドの目的・特色", "投資リスク", "運用実績（2026年4月30日現在）", "手続・手数料等"]
    tables = [b for b in doc.blocks if b.kind == "table"]
    assert len(tables) == 21
    # 表は行単位のテキストになり、セル内容を保持する（TC010）
    assert any("為替変動リスク" in t.text for t in tables)
    assert any("画像" in w for w in doc.warnings)
    assert sum(1 for b in doc.blocks if b.kind == "image") == 2


@requires_sample
def test_chunks_respect_chapters_and_limits():
    doc = parse_docx(SAMPLE_DOCX.read_bytes())
    chunks = build_chunks(doc.blocks, target=700, max_tokens=1200)
    assert 10 <= len(chunks) <= 40
    for c in chunks:
        assert c.token_count <= 1300
        assert len({b.chapter_title for b in c.blocks}) == 1
        assert c.embedding_text.startswith("章: ")
    # 全ブロックの本文がどこかのチャンクに含まれる
    joined = "\n".join(c.chunk_text for c in chunks)
    for b in doc.blocks:
        if b.kind == "paragraph":
            assert b.text in joined


def test_long_table_split_keeps_header():
    from app.services.word_parser import Block

    rows = "\n".join(f"| 項目{i} | " + "内容" * 40 + " |" for i in range(60))
    block = Block(1, "table", "| 項目 | 内容 |\n" + rows, chapter_title="章", section_title="節", table_no=1)
    chunks = build_chunks([block], target=300, max_tokens=500)
    assert len(chunks) > 1
    assert all(c.chunk_text.startswith("| 項目 | 内容 |") for c in chunks)
    assert all(count_tokens(c.chunk_text) < 600 for c in chunks)


def test_document_without_heading_styles_warns():
    d = docx.Document()
    d.add_paragraph("第1章 商品概要")
    d.add_paragraph("本商品は株式に投資します。")
    d.add_paragraph("1. リスク")
    d.add_paragraph("元本は保証されません。")
    buf = io.BytesIO()
    d.save(buf)
    doc = parse_docx(buf.getvalue())
    assert any("見出しスタイル" in w for w in doc.warnings)
    assert {b.chapter_title for b in doc.blocks if b.kind == "paragraph"} == {"第1章 商品概要"}


@pytest.mark.parametrize(
    "name,data,msg",
    [
        ("a.pdf", b"%PDF", "拡張子"),
        ("a.docx", b"", "空"),
        ("a.docx", OLE_MAGIC + b"0" * 100, "パスワード"),
        ("a.docx", b"not a zip", "ZIP"),
        ("a.docx", b"PK\x03\x04broken", "ZIP"),
    ],
)
def test_upload_validation_rejects(name, data, msg):
    with pytest.raises(UploadError, match=msg):
        validate_docx(name, data, MAX)


def test_upload_validation_requires_word_structure():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "x")
    with pytest.raises(UploadError, match="word/document.xml"):
        validate_docx("a.docx", buf.getvalue(), MAX)


@requires_sample
def test_upload_validation_accepts_sample():
    validate_docx(SAMPLE_DOCX.name, SAMPLE_DOCX.read_bytes(), MAX)
