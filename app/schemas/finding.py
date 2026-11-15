"""LLM の構造化出力スキーマ（Responses API の strict JSON Schema）。

strict モードでは全プロパティを required にし、additionalProperties を false にする必要がある。
"""
from __future__ import annotations

STATUSES = ["compliant", "partial", "non_compliant", "missing", "not_applicable", "uncertain"]
ISSUE_STATUSES = ("partial", "non_compliant", "missing")
STATUS_LABELS = {
    "compliant": "適合",
    "partial": "一部不足",
    "non_compliant": "不適合",
    "missing": "欠落",
    "not_applicable": "適用外",
    "uncertain": "要確認",
}
SEVERITY_LABELS = {"critical": "critical", "high": "high", "medium": "medium", "low": "low"}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
OWNER_LABELS = {"ai": "AI一次確認可", "ai_assisted": "AI補助＋人間確認", "human_required": "人間確認必須"}
SCOPE_LABELS = {"item": "個別", "cross": "章横断", "legal": "法令・規制", "cross_extra": "横断追加指摘"}
HUMAN_REVIEW_LABELS = {"unreviewed": "未確認", "in_review": "確認中", "reviewed": "人間確認済み"}
HUMAN_RESULTS = ["適合", "不適合", "要修正", "対象外", "確認継続"]

_LOCATION = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "chunk_id": {"type": "string", "description": "C001 形式のチャンクID"},
        "chapter": {"type": "string"},
        "section": {"type": "string"},
    },
    "required": ["chunk_id", "chapter", "section"],
}

_EVIDENCE = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "chunk_id": {"type": "string", "description": "引用元のチャンクID（C001 形式）"},
        "quote": {"type": "string", "description": "チャンク本文からの一字一句そのままの抜き出し"},
    },
    "required": ["chunk_id", "quote"],
}

_RESULT = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "item_code": {"type": "string"},
        "applicability": {"type": "string", "enum": ["applicable", "not_applicable_candidate", "needs_human"]},
        "status": {"type": "string", "enum": STATUSES},
        "target_locations": {"type": "array", "items": _LOCATION},
        "evidence": {"type": "array", "items": _EVIDENCE},
        "reason": {"type": "string"},
        "missing_or_unclear": {"type": "string"},
        "suggestion": {"type": "string"},
        "confidence": {"type": "number"},
        "needs_human_review": {"type": "boolean"},
    },
    "required": [
        "item_code", "applicability", "status", "target_locations", "evidence", "reason",
        "missing_or_unclear", "suggestion", "confidence", "needs_human_review",
    ],
}

EVALUATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"results": {"type": "array", "items": _RESULT}},
    "required": ["results"],
}

_ADDITIONAL_ISSUE = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string"},
        "issue_type": {"type": "string", "enum": ["contradiction", "numeric_mismatch", "unit_or_period_confusion", "overall_gap", "other"]},
        "severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
        "target_locations": {"type": "array", "items": _LOCATION},
        "evidence": {"type": "array", "items": _EVIDENCE},
        "reason": {"type": "string"},
        "suggestion": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["title", "issue_type", "severity", "target_locations", "evidence", "reason", "suggestion", "confidence"],
}

CONSISTENCY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "results": {"type": "array", "items": _RESULT},
        "additional_issues": {"type": "array", "items": _ADDITIONAL_ISSUE},
    },
    "required": ["results", "additional_issues"],
}
