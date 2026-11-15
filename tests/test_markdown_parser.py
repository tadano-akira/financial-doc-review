from collections import Counter

from tests.conftest import ROOT

from app.services.guideline_extractor import (
    Manifest, extract_guideline, load_manifest, normalize_owner, normalize_requirement_type,
)
from app.services.markdown_parser import parse_markdown


def test_prospectus_guideline_structure():
    res = extract_guideline(load_manifest(ROOT / "guidelines" / "prospectus" / "manifest.yaml"))
    assert res.errors == []
    scopes = Counter(i.scope for i in res.items)
    assert scopes == {"item": 54, "cross": 11, "legal": 10}
    by_code = {i.item_code: i for i in res.items}
    # 章番号と表の # から ID を作る
    assert by_code["PRO-2-07"].category == "ファンドの目的・特色"
    assert by_code["PRO-2-07"].severity == "high"  # manifest の上書き
    assert by_code["PRO-3-05"].review_owner == "human_required"
    assert by_code["PRO-3-05"].severity == "critical"
    assert by_code["PRO-2-01"].review_owner == "ai"
    assert by_code["PRO-6-03"].reference_chapters == ["目的・特色", "投資リスク", "運用実績"]
    assert "人間が必ず行うこと" in by_code["PRO-7-01"].criteria
    # 判定区分表・付録表は検査項目にしない
    assert not any(i.category.startswith("レビューの基本方針") for i in res.items)


def test_common_guideline_item_heading_format():
    res = extract_guideline(load_manifest(ROOT / "guidelines" / "common" / "manifest.yaml"))
    assert res.errors == []
    by_code = {i.item_code: i for i in res.items}
    assert by_code["COM-001"].requirement_type == "MUST NOT"
    assert by_code["COM-001"].severity == "critical"
    assert "元本保証" in by_code["COM-001"].keywords
    assert by_code["COM-004"].requirement_type == "SHOULD"
    assert "否定文" in by_code["COM-001"].criteria


def test_spec_example_format_and_duplicate_ids(tmp_path):
    md = """# ガイドライン

## 1. 商品概要

### G001 商品の基本的な仕組み

- 区分: MUST
- 重要度: high

要求事項:
商品の基本的な仕組みを説明すること。

判定基準:
投資対象、運用方法、収益の仕組みが
読者に理解できるように記載されていること。

### G001 重複したID

- 区分: 推奨
- 重要度: unknown

要求事項:
何か。

```markdown
### G999 コードブロック内は無視
- 区分: MUST
```
"""
    (tmp_path / "g.md").write_text(md, encoding="utf-8")
    (tmp_path / "manifest.yaml").write_text("id: t\nname: t\nversion: '1'\nitem_prefix: T\nfiles: [g.md]\n", encoding="utf-8")
    m = Manifest(id="t", name="t", version="1", item_prefix="T", files=["g.md"], base_dir=tmp_path)
    res = extract_guideline(m)
    codes = [i.item_code for i in res.items]
    assert codes == ["G001", "G001-2"]
    assert res.items[0].criteria.startswith("投資対象、運用方法")
    assert res.items[1].requirement_type == "SHOULD"
    assert any("重複" in w for w in res.warnings)
    assert any("重要度" in w for w in res.warnings)


def test_normalizers():
    assert normalize_requirement_type("must_not") == "MUST NOT"
    assert normalize_requirement_type("禁止") == "MUST NOT"
    assert normalize_requirement_type("必須") == "MUST"
    assert normalize_requirement_type("???") is None
    assert normalize_owner("人間確認必須（法令・税制）") == "human_required"
    assert normalize_owner("AI補助＋人間確認") == "ai_assisted"


def test_table_parsing_keeps_columns():
    secs = parse_markdown("## 1. A\n\n| # | チェック観点 | 確認主体 |\n|---:|---|---|\n| 1 | **太字** a\\|b | AI一次確認可 |\n")
    t = secs[1].tables[0]
    assert t.rows[0] == ["1", "太字 a|b", "AI一次確認可"]
