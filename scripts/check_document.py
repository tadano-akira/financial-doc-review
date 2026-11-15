"""Word の解析・チャンク分割結果を確認する（DB・API 不要）。

使い方: python scripts/check_document.py path/to/file.docx
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.services.chunk_manager import build_chunks  # noqa: E402
from app.services.word_parser import parse_docx  # noqa: E402

doc = parse_docx(Path(sys.argv[1]).read_bytes())
print("title:", doc.title, "blocks:", len(doc.blocks), "chars:", doc.char_count)
print("warnings:", doc.warnings)
chunks = build_chunks(doc.blocks)
for c in chunks:
    print(f"{c.label} tok={c.token_count:4} P{c.paragraph_start}-{c.paragraph_end} tables={c.table_refs} [{c.chapter_title}] {c.section_title[:60]}")
