"""LLM 出力の検証・後処理と、結果画面用の集計（仕様書 7.8・8.3・20.8・21.5〜21.7）。

- 構造化出力をアプリ側でも検証する（必須項目欠落・未知の判定値・未知の項目ID・未知のチャンクID）。
- 引用が原文に存在するかを検証し、存在しない引用は根拠から外す。位置（段落・表の行・列）を付ける。
- 根拠のない適合判定、法令項目への AI の適合判定などをルールで補正する。
- 未解析の画像を含む箇所が根拠・対象の場合は人間確認とする。
- 複数ガイドラインからの同一内容の指摘を重複候補としてまとめる。
"""
from __future__ import annotations

from collections import Counter, defaultdict

from app.schemas.finding import ISSUE_STATUSES, SEVERITY_ORDER, STATUSES
from app.services.evaluation_service import ChunkView
from app.services.keyword_search import term_similarity
from app.services.locator import BlockView, describe, locate, norm
from app.services.vector_search import cosine_matrix

DUPLICATE_SIMILARITY = 0.80  # Embedding 使用時
DUPLICATE_TERM_SIMILARITY = 0.45  # Embedding を使わない方式での語集合 Jaccard

RESULT_FIELDS = (
    "item_code", "applicability", "status", "target_locations", "evidence", "reason",
    "missing_or_unclear", "suggestion", "confidence", "needs_human_review",
)
APPLICABILITY = ("applicable", "not_applicable_candidate", "needs_human")


def validate_result(r: dict, chunk_labels: set[str]) -> list[str]:
    """1件の評価結果を検証し、問題点を返す。問題があっても例外にはせず、後処理で補正する。"""
    errors: list[str] = []
    if not isinstance(r, dict):
        return ["結果がオブジェクトではない"]
    missing = [f for f in RESULT_FIELDS if f not in r]
    if missing:
        errors.append("必須項目の欠落: " + ", ".join(missing))
    if r.get("status") not in STATUSES:
        errors.append(f"未知の判定値: {r.get('status')!r}")
    if "applicability" in r and r.get("applicability") not in APPLICABILITY:
        errors.append(f"未知の適用判断: {r.get('applicability')!r}")
    conf = r.get("confidence")
    if conf is not None and not (isinstance(conf, (int, float)) and 0 <= conf <= 1):
        errors.append(f"確信度が範囲外: {conf!r}")
    bad = sorted(
        {x.get("chunk_id", "") for key in ("evidence", "target_locations") for x in (r.get(key) or []) if isinstance(x, dict)}
        - chunk_labels
    )
    if bad:
        errors.append("存在しないチャンクIDの参照: " + ", ".join(b or "(空)" for b in bad))
    return errors


def verify_evidence(
    evidence: list[dict], chunks_by_label: dict[str, ChunkView], blocks_by_label: dict[str, list[BlockView]] | None = None
) -> tuple[list[dict], list[dict]]:
    """引用を原文と照合する。戻り値は (採用した根拠, 不採用の引用)。"""
    ok: list[dict] = []
    rejected: list[dict] = []
    norm_chunks = {label: norm(c.chunk_text) for label, c in chunks_by_label.items()}
    for ev in evidence or []:
        if not isinstance(ev, dict):
            continue
        quote = (ev.get("quote") or "").strip()
        label = (ev.get("chunk_id") or "").strip()
        nq = norm(quote)
        if len(nq) < 4:
            rejected.append({**ev, "reject_reason": "引用が短すぎる"})
            continue
        found = label if label in norm_chunks and nq in norm_chunks[label] else None
        if found is None:
            # チャンクIDの取り違えは許容し、別チャンクで見つかれば付け替える
            found = next((lb for lb, t in norm_chunks.items() if nq in t), None)
        if found is None:
            rejected.append({**ev, "reject_reason": "原文に一致する文字列がない"})
            continue
        c = chunks_by_label[found]
        loc = locate(quote, blocks_by_label.get(found, [])) if blocks_by_label else None
        ok.append(
            {
                "chunk_id": c.id,
                "label": c.label,
                "quote": quote,
                "chapter": c.chapter_title,
                "section": c.section_title,
                "paragraphs": f"P{c.paragraph_start}-P{c.paragraph_end}",
                "location": loc,
                "location_text": describe(loc) or f"P{c.paragraph_start}-P{c.paragraph_end}",
            }
        )
    uniq: dict[tuple[str, str], dict] = {}
    for e in ok:
        uniq.setdefault((e["label"], norm(e["quote"])), e)
    return list(uniq.values()), rejected


def normalize_locations(locs: list[dict], evidence: list[dict], chunks_by_label: dict[str, ChunkView]) -> list[dict]:
    labels = [l.get("chunk_id", "") for l in (locs or []) if isinstance(l, dict)] + [e["label"] for e in evidence]
    out = []
    for lb in dict.fromkeys(labels):
        c = chunks_by_label.get(lb)
        if c:
            out.append({"chunk_id": c.id, "label": c.label, "chapter": c.chapter_title, "section": c.section_title,
                        "paragraphs": f"P{c.paragraph_start}-P{c.paragraph_end}"})
    return out


def apply_rules(item: dict | None, result: dict, evidence: list[dict], rejected: list[dict]) -> tuple[str, bool, list[str]]:
    """判定ステータスを補正する。戻り値は (status, needs_human_review, 補正メモ)。"""
    status = result.get("status") if result.get("status") in STATUSES else "uncertain"
    needs = bool(result.get("needs_human_review"))
    notes: list[str] = []
    if result.get("status") not in STATUSES:
        notes.append(f"未知の判定値（{result.get('status')!r}）のため要確認とした")
    rtype = item["requirement_type"] if item else None
    owner = item["review_owner"] if item else "ai_assisted"
    scope = item["scope"] if item else "cross_extra"
    severity = item["severity"] if item else result.get("severity", "medium")

    if rejected:
        notes.append(f"原文と一致しない引用 {len(rejected)} 件を根拠から除外した")
        needs = True

    if rtype == "MUST NOT":
        if status == "missing":
            status = "compliant"
            notes.append("禁止事項で該当表現が見つからないため、欠落ではなく抵触なしとした")
        if status in ("non_compliant", "partial") and not evidence:
            status = "uncertain"
            notes.append("抵触の根拠となる原文引用がないため要確認とした")
    elif status in ("compliant", "partial", "non_compliant") and not evidence:
        status = "uncertain"
        notes.append("原文の根拠引用がないため、適合・不足の判定を保留して要確認とした")

    if scope == "legal" and status not in ("missing", "uncertain"):
        notes.append(f"法令・規制のクリティカルチェックのため、AI判定（{result.get('status')}）を確定せず要確認とした")
        status = "uncertain"
    elif owner == "human_required" and status == "compliant":
        status = "uncertain"
        notes.append("人間確認必須の項目のため、AIの適合判定を確定せず要確認とした（記載は確認済み）")

    if owner == "human_required" or scope == "legal":
        needs = True
    if severity == "critical":
        needs = True
    if status in ("not_applicable", "uncertain"):
        needs = True
    try:
        if float(result.get("confidence", 1.0)) < 0.6:
            needs = True
    except (TypeError, ValueError):
        needs = True
    return status, needs, notes


def image_note(labels: list[str], image_labels: set[str]) -> str | None:
    hit = [lb for lb in dict.fromkeys(labels) if lb in image_labels]
    if hit:
        return f"対象箇所（{', '.join(hit)}）に未解析の画像・図表があるため、人間確認対象とした"
    return None


def mark_duplicates(findings: list[dict], item_vectors: dict[str, list[float]], item_texts: dict[str, str] | None = None) -> None:
    """異なるガイドラインから出た類似の指摘に同じ duplicate_group を付ける（仕様書 20.8）。

    Embedding があればコサイン類似度、なければ語集合の Jaccard 係数で判定する。
    """
    item_texts = item_texts or {}
    issues = [f for f in findings if f["status"] in ISSUE_STATUSES and f.get("content_hash")]
    if len(issues) < 2:
        return
    use_vec = all(f["content_hash"] in item_vectors for f in issues)
    if use_vec:
        sims = cosine_matrix([item_vectors[f["content_hash"]] for f in issues], [item_vectors[f["content_hash"]] for f in issues])
        threshold = DUPLICATE_SIMILARITY
    else:
        texts = [item_texts.get(f["content_hash"], f.get("title") or "") for f in issues]
        sims = [[term_similarity(a, b) for b in texts] for a in texts]
        threshold = DUPLICATE_TERM_SIMILARITY
    parent = list(range(len(issues)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(issues)):
        for j in range(i + 1, len(issues)):
            if issues[i]["guideline_id"] != issues[j]["guideline_id"] and sims[i][j] >= threshold:
                parent[find(i)] = find(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(issues)):
        groups[find(i)].append(i)
    n = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        n += 1
        for m in members:
            issues[m]["duplicate_group"] = f"D{n:02d}"


def summarize(findings: list[dict], guidelines: list[dict]) -> dict:
    total = Counter(f["status"] for f in findings)
    by_guideline = []
    for g in guidelines:
        fs = [f for f in findings if f["guideline_id"] == g["guideline_id"]]
        by_guideline.append({**g, "counts": Counter(f["status"] for f in fs), "total": len(fs)})
    extra = [f for f in findings if f["guideline_id"] is None]
    return {
        "total": len(findings),
        "counts": total,
        "by_guideline": by_guideline,
        "extra_count": len(extra),
        "needs_review": sum(1 for f in findings if f["needs_human_review"]),
        "reviewed": sum(1 for f in findings if f["human_review_status"] == "reviewed"),
        "duplicates": len({f["duplicate_group"] for f in findings if f.get("duplicate_group")}),
    }


STATUS_PRIORITY = {"non_compliant": 0, "missing": 1, "partial": 2, "uncertain": 3, "not_applicable": 4, "compliant": 5}


def sort_key(f: dict) -> tuple:
    return (STATUS_PRIORITY.get(f["status"], 9), SEVERITY_ORDER.get(f["severity"], 9), f["display_order"])
