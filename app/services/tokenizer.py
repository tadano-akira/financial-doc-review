"""トークン数の計測。日本語は文字数とトークン数が比例しないため実測する（仕様書 5.4）。"""
from __future__ import annotations

from functools import lru_cache

import tiktoken


@lru_cache
def _encoding():
    # text-embedding-3-* は cl100k_base
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text, disallowed_special=()))


def tail_tokens(text: str, n: int) -> str:
    """末尾 n トークン分のテキストを返す（オーバーラップ用）。"""
    enc = _encoding()
    ids = enc.encode(text, disallowed_special=())
    if len(ids) <= n:
        return text
    return enc.decode(ids[-n:])
