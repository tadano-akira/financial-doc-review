from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SAMPLE_DOCX = ROOT / "docs" / "eMAXIS_Slim_SP500_目論見書.docx"
# サンプル Word は第三者資料のためリポジトリに含めない。無い環境では該当テストを skip する
requires_sample = pytest.mark.skipif(not SAMPLE_DOCX.exists(), reason="サンプル Word（docs/*.docx）がない")


class FakeEmbedder:
    """文字 bigram のハッシュから決定的なベクトルを作る。似た文章ほど近くなる。"""

    model = "fake-embedding"

    def __init__(self):
        self.calls = 0
        self.texts = 0

    async def embed(self, texts, usage=None):
        self.calls += 1
        self.texts += len(texts)
        out = []
        for t in texts:
            v = np.zeros(64, dtype=np.float32)
            for i in range(len(t) - 1):
                v[int(hashlib.md5(t[i : i + 2].encode()).hexdigest(), 16) % 64] += 1
            out.append((v / (np.linalg.norm(v) or 1)).tolist())
        if usage is not None:
            usage.embedding_input_tokens += sum(len(t) for t in texts)
            usage.api_call_count += 1
        return out


class FakeLLM:
    """入力の item_code ごとに、最初のチャンクの冒頭を引用して compliant を返す。"""

    model = "fake-llm"

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def structured(self, purpose, instructions, user_input, schema_name, schema, usage=None):
        self.calls.append((purpose, user_input))
        codes = re.findall(r"^- item_code: (\S+)", user_input, flags=re.M)
        m = re.search(r'<chunk id="(C\d+)"[^>]*>\n(.+)', user_input)
        label, first_line = (m.group(1), m.group(2)[:30]) if m else ("C001", "")
        results = [
            {
                "item_code": c, "applicability": "applicable", "status": "compliant",
                "target_locations": [{"chunk_id": label, "chapter": "", "section": ""}],
                "evidence": [{"chunk_id": label, "quote": first_line}], "reason": "テスト", "missing_or_unclear": "",
                "suggestion": "", "confidence": 0.9, "needs_human_review": False,
            }
            for c in codes
        ]
        if usage is not None:
            usage.api_call_count += 1
        if schema_name == "consistency_check":
            return {"results": results, "additional_issues": []}
        return {"results": results}


@pytest.fixture
def env(tmp_path, monkeypatch):
    gdir = tmp_path / "guidelines"
    shutil.copytree(ROOT / "guidelines", gdir)
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "db" / "app.db"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("GUIDELINE_DIR", str(gdir))
    monkeypatch.setenv("SEED_PATH", str(ROOT / "config" / "seed.yaml"))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "fake-llm")
    monkeypatch.setenv("EMBEDDING_MODEL", "fake-embedding")
    from app.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def client(env):
    from fastapi.testclient import TestClient

    from app.main import app

    app.state.embedder = FakeEmbedder()
    app.state.llm = FakeLLM()
    with TestClient(app) as c:
        yield c
    for attr in ("embedder", "llm"):
        if hasattr(app.state, attr):
            delattr(app.state, attr)
