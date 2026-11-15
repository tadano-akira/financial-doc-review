from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    llm_model: str = "gpt-5.5"
    llm_reasoning_effort: str = "medium"
    llm_concurrency: int = 4
    llm_max_output_tokens: int = 16000
    llm_timeout_seconds: float = 300.0

    database_path: str = str(BASE_DIR / "data" / "db" / "app.db")
    upload_dir: str = str(BASE_DIR / "data" / "uploads")
    report_dir: str = str(BASE_DIR / "data" / "reports")
    guideline_dir: str = str(BASE_DIR / "guidelines")
    seed_path: str = str(BASE_DIR / "config" / "seed.yaml")

    max_upload_size_mb: int = 20

    # チャンク分割（トークン数は cl100k_base で計測）
    chunk_target_tokens: int = 700
    chunk_max_tokens: int = 1200
    chunk_overlap_tokens: int = 100

    # 検索方式の既定値（仕様書 21.4）: direct / keyword / embedding / hybrid
    retrieval_mode: str = "direct"
    # キーワード照合: auto（FTS5 trigram が使えれば FTS5）/ fts5 / python
    keyword_backend: str = "auto"
    # B〜D 方式で、欠落・根拠なしの項目を全文で再確認するか（既定値）
    recheck_missing: bool = True
    # 事前 Embedding（既定はしない。C・D 方式の検査時に未生成分だけ作る）
    embed_on_upload: bool = False
    embed_on_import: bool = False

    # 検索
    retrieval_top_k: int = 5
    batch_max_items: int = 6
    batch_max_chunks: int = 12
    # 横断チェックで文書全体を渡す上限。超える場合は参照章に絞る
    consistency_max_doc_tokens: int = 60000

    prompt_version: str = "2026-11-15.1"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def openai_enabled(self) -> bool:
        return bool(self.openai_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
