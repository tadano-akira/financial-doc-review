"""ガイドラインの抽出結果を確認する（DB・API 不要）。

使い方: python scripts/check_guideline.py guidelines/prospectus/manifest.yaml
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app.services.guideline_extractor import extract_guideline, load_manifest  # noqa: E402

res = extract_guideline(load_manifest(Path(sys.argv[1])))
for it in res.items:
    print(f"{it.item_code:10} {it.scope:6} {it.requirement_type:8} {it.review_owner:14} {it.severity:8} [{it.category}] {it.title[:50]}")
print("scope:", dict(Counter(i.scope for i in res.items)), "total:", len(res.items))
print("warnings:", res.warnings)
print("errors:", res.errors)
