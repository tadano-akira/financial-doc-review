"""OpenAI API との境界（仕様書 3.3）。

サービス層はこのモジュール経由でのみ API を呼ぶ。
テストでは FakeLLM / FakeEmbedder に差し替える。
API キー・本文はログに出さない。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.config import Settings

log = logging.getLogger(__name__)

# USD / 1M tokens（input, cached_input, output）。openai-query-app の料金表と同じ値
LLM_PRICES: dict[str, tuple[float, float, float]] = {
    "gpt-5.5": (5.00, 0.50, 30.00),
    "gpt-5.4": (2.50, 0.25, 15.00),
    "gpt-5.4-mini": (0.75, 0.075, 4.50),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
}
EMBEDDING_PRICES: dict[str, float] = {"text-embedding-3-small": 0.02, "text-embedding-3-large": 0.13}


@dataclass
class UsageTracker:
    """検査1回分の API 利用量（仕様書 14.3）。"""

    embedding_input_tokens: int = 0
    llm_input_tokens: int = 0
    llm_cached_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_reasoning_tokens: int = 0
    api_call_count: int = 0
    api_error_count: int = 0
    api_latency_ms_total: int = 0
    calls: list[dict] = field(default_factory=list)

    def estimated_cost(self, llm_model: str, embedding_model: str) -> float | None:
        p = LLM_PRICES.get(llm_model)
        e = EMBEDDING_PRICES.get(embedding_model)
        if p is None or e is None:
            return None
        uncached = max(self.llm_input_tokens - self.llm_cached_input_tokens, 0)
        return round(
            uncached / 1e6 * p[0]
            + self.llm_cached_input_tokens / 1e6 * p[1]
            + self.llm_output_tokens / 1e6 * p[2]
            + self.embedding_input_tokens / 1e6 * e,
            4,
        )

    def to_dict(self, llm_model: str, embedding_model: str, processing_time_s: float | None = None) -> dict:
        return {
            "embedding_input_tokens": self.embedding_input_tokens,
            "llm_input_tokens": self.llm_input_tokens,
            "llm_cached_input_tokens": self.llm_cached_input_tokens,
            "llm_output_tokens": self.llm_output_tokens,
            "llm_reasoning_tokens": self.llm_reasoning_tokens,
            "api_call_count": self.api_call_count,
            "api_error_count": self.api_error_count,
            "api_latency_ms_total": self.api_latency_ms_total,
            "processing_time_s": processing_time_s,
            "model_name": llm_model,
            "embedding_model": embedding_model,
            "estimated_cost_usd": self.estimated_cost(llm_model, embedding_model),
            "calls": self.calls,
        }


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str], usage: UsageTracker | None = None) -> list[list[float]]: ...


class LLM(Protocol):
    model: str

    async def structured(
        self, purpose: str, instructions: str, user_input: str, schema_name: str, schema: dict,
        usage: UsageTracker | None = None,
    ) -> dict: ...


class LLMError(RuntimeError):
    pass


def _client(settings: Settings):
    from openai import AsyncOpenAI

    if not settings.openai_api_key:
        raise LLMError("OPENAI_API_KEY が設定されていない")
    return AsyncOpenAI(api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds, max_retries=3)


class OpenAIEmbedder:
    BATCH = 96

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.embedding_model
        self._c = None

    async def embed(self, texts: list[str], usage: UsageTracker | None = None) -> list[list[float]]:
        if self._c is None:
            self._c = _client(self.settings)
        out: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            batch = texts[i : i + self.BATCH]
            started = time.perf_counter()
            res = await self._c.embeddings.create(model=self.model, input=batch)
            latency = round((time.perf_counter() - started) * 1000)
            out.extend(d.embedding for d in sorted(res.data, key=lambda d: d.index))
            if usage is not None:
                usage.embedding_input_tokens += res.usage.prompt_tokens
                usage.api_call_count += 1
                usage.api_latency_ms_total += latency
                usage.calls.append({"purpose": "embedding", "n": len(batch), "tokens": res.usage.prompt_tokens, "latency_ms": latency})
            log.info("embedding model=%s n=%d tokens=%d latency_ms=%d", self.model, len(batch), res.usage.prompt_tokens, latency)
        return out


class OpenAILLM:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.llm_model
        self._c = None

    async def structured(
        self, purpose: str, instructions: str, user_input: str, schema_name: str, schema: dict,
        usage: UsageTracker | None = None,
    ) -> dict:
        if self._c is None:
            self._c = _client(self.settings)
        kwargs: dict[str, Any] = dict(
            model=self.model,
            instructions=instructions,
            input=user_input,
            store=False,
            max_output_tokens=self.settings.llm_max_output_tokens,
            text={"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}},
        )
        if self.settings.llm_reasoning_effort:
            kwargs["reasoning"] = {"effort": self.settings.llm_reasoning_effort}
        started = time.perf_counter()
        try:
            resp = await self._c.responses.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - 種別だけ記録し、本文は記録しない
            latency = round((time.perf_counter() - started) * 1000)
            if usage is not None:
                usage.api_error_count += 1
                usage.calls.append({"purpose": purpose, "error": type(e).__name__, "latency_ms": latency})
            log.warning("llm error purpose=%s type=%s latency_ms=%d", purpose, type(e).__name__, latency)
            raise LLMError(f"{type(e).__name__}: {getattr(e, 'message', str(e))[:300]}") from e
        latency = round((time.perf_counter() - started) * 1000)
        u = getattr(resp, "usage", None)
        in_t = getattr(u, "input_tokens", 0) or 0
        out_t = getattr(u, "output_tokens", 0) or 0
        cached = getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
        reasoning = getattr(getattr(u, "output_tokens_details", None), "reasoning_tokens", 0) or 0
        if usage is not None:
            usage.llm_input_tokens += in_t
            usage.llm_cached_input_tokens += cached
            usage.llm_output_tokens += out_t
            usage.llm_reasoning_tokens += reasoning
            usage.api_call_count += 1
            usage.api_latency_ms_total += latency
            usage.calls.append({"purpose": purpose, "input_tokens": in_t, "output_tokens": out_t, "latency_ms": latency})
        log.info("llm purpose=%s model=%s in=%d out=%d latency_ms=%d status=%s", purpose, self.model, in_t, out_t, latency, getattr(resp, "status", ""))
        if getattr(resp, "status", "completed") == "incomplete":
            raise LLMError(f"応答が途中で打ち切られた: {getattr(resp, 'incomplete_details', None)}")
        try:
            return json.loads(resp.output_text)
        except (json.JSONDecodeError, TypeError) as e:
            raise LLMError("構造化出力の JSON を解析できない") from e


async def gather_limited(limit: int, coros):
    sem = asyncio.Semaphore(limit)

    async def run(c):
        async with sem:
            return await c

    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=True)
