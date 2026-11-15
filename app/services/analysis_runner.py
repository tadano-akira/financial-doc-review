"""検査の実行（仕様書 7.1・20.6・21.4）。

1. 検査時点で固定したガイドライン版の検査項目を読み込む
2. 検索方式に応じて候補チャンクを選ぶ
   - A direct   : 検索しない。文書全体を渡す
   - B keyword  : キーワード検索
   - C embedding: Embedding 検索（Embedding API を使うのはこの方式と D だけ）
   - D hybrid   : B と C の統合
3. 分類単位のバッチで MUST/SHOULD/legal と MUST NOT を評価する
4. （B〜D・任意）欠落・根拠なしの項目を全文で再確認する
5. 章横断チェックを行う（どの方式でも文書全体を渡す）
6. 出力検証・引用検証・位置特定・ルール補正・重複候補をして保存する
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from collections import OrderedDict

from app.config import Settings
from app.db import get_conn, now_iso
from app.repositories import document_repository as doc_repo
from app.repositories import guideline_repository as gl_repo
from app.repositories import result_repository as res_repo
from app.schemas.finding import CONSISTENCY_SCHEMA, EVALUATION_SCHEMA
from app.services import report_service
from app.services.consistency_checker import build_consistency_input, select_chunks
from app.services.embedding_service import ensure_embeddings
from app.services.evaluation_service import Batch, ChunkView, build_evaluation_input, document_header, load_prompt
from app.services.keyword_search import KeywordIndex, extract_terms
from app.services.locator import BlockView
from app.services.openai_client import LLM, Embedder, LLMError, UsageTracker, gather_limited
from app.services.retrieval import EMBEDDING_MODES, MODES, search
from app.services.vector_search import backend as vector_backend

log = logging.getLogger(__name__)


def _chunk_views(rows) -> list[ChunkView]:
    return [
        ChunkView(
            id=r["id"], label=r["label"], chapter_title=r["chapter_title"] or "", section_title=r["section_title"] or "",
            chunk_text=r["chunk_text"], paragraph_start=r["paragraph_start"], paragraph_end=r["paragraph_end"],
            table_refs=json.loads(r["table_refs"] or "[]"), token_count=r["token_count"],
        )
        for r in rows
    ]


def _make_batches(items: list[dict], max_items: int) -> list[list[dict]]:
    groups: "OrderedDict[tuple, list[dict]]" = OrderedDict()
    for it in items:
        groups.setdefault((it["guideline_id"], it["category"]), []).append(it)
    out: list[list[dict]] = []
    for members in groups.values():
        for i in range(0, len(members), max_items):
            out.append(members[i : i + max_items])
    return out


def _query_text(it: dict) -> str:
    kws = json.loads(it["keywords"] or "[]")
    return f"{it['title']} {it['requirement']} {it['criteria'] or ''} {it['applicability_condition'] or ''} {' '.join(kws)}"


class AnalysisRunner:
    def __init__(self, settings: Settings, embedder: Embedder | None, llm: LLM, db_path: str | None = None):
        self.settings = settings
        self.embedder = embedder
        self.llm = llm
        self.db_path = db_path
        self.usage = UsageTracker()
        self.meta: dict = {}

    async def run(self, analysis_id: str) -> None:
        started = time.perf_counter()
        with get_conn(self.db_path) as conn:
            try:
                await self._run(conn, analysis_id)
                status, error = "completed", None
                if self.usage.api_error_count:
                    error = f"API呼び出しエラーが {self.usage.api_error_count} 件あった。該当項目は要確認として記録した。同じ条件で再実行できる"
            except Exception as e:  # noqa: BLE001 - 失敗理由を検査結果に残す
                log.exception("analysis failed id=%s", analysis_id)
                status, error = "failed", f"{type(e).__name__}: {str(e)[:500]}"
            usage = self.usage.to_dict(self.settings.llm_model, self.settings.embedding_model, round(time.perf_counter() - started, 1))
            if not self.meta.get("embedding_used"):
                usage["embedding_model"] = None
            usage["meta"] = self.meta
            res_repo.finish_analysis(conn, analysis_id, status, usage, error)
            log.info("analysis finished id=%s status=%s mode=%s seconds=%.1f", analysis_id, status, self.meta.get("retrieval_mode"), time.perf_counter() - started)

    async def _run(self, conn, analysis_id: str) -> None:
        analysis = res_repo.get_analysis(conn, analysis_id)
        if analysis is None:
            raise ValueError("検査が見つからない")
        mode = analysis["retrieval_mode"] or "hybrid"
        if mode not in MODES:
            raise ValueError(f"未知の検索方式: {mode}")
        options = json.loads(analysis["options"] or "{}")
        recheck_enabled = bool(options.get("recheck_missing", True)) and mode != "direct"
        res_repo.update_progress(conn, analysis_id, "running", "検査項目と文書を読み込み中")

        items: list[dict] = []
        for g in res_repo.analysis_guidelines(conn, analysis_id):
            items.extend(dict(r) for r in gl_repo.list_items(conn, g["guideline_version_id"]))
        if not items:
            raise ValueError("適用ガイドラインに検査項目がない")
        chunk_rows = doc_repo.list_chunks(conn, analysis["document_id"])
        chunks = _chunk_views(chunk_rows)
        if not chunks:
            raise ValueError("文書のチャンクがない")
        hashes = {r["id"]: r["content_hash"] for r in chunk_rows}
        emb_texts = {r["id"]: r["embedding_text"] for r in chunk_rows}
        by_label = {c.label: c for c in chunks}
        blocks = [BlockView.from_row(b) for b in doc_repo.list_blocks(conn, analysis["document_id"])]
        blocks_by_label = {c.label: [b for b in blocks if c.paragraph_start <= b.block_no <= c.paragraph_end] for c in chunks}
        image_labels = {lb for lb, bs in blocks_by_label.items() if any(b.kind == "image" for b in bs)}
        header = document_header(analysis["document_type_name"], analysis["filename"], json.loads(analysis["parse_warnings"] or "[]"))
        texts = [c.chunk_text for c in chunks]
        full_tokens = sum(c.token_count for c in chunks)

        index = KeywordIndex(texts, self.settings.keyword_backend)
        self.meta.update(
            retrieval_mode=mode, keyword_backend=index.backend, vector_backend=vector_backend(),
            recheck_enabled=recheck_enabled, chunk_count=len(chunks), item_count=len(items),
            document_tokens=full_tokens, embedding_used=mode in EMBEDDING_MODES,
        )
        try:
            # Embedding（C・D のみ）
            vectors: dict[str, list[float]] = {}
            chunk_vecs: list[list[float]] | None = None
            if mode in EMBEDDING_MODES:
                if self.embedder is None:
                    raise ValueError("この検索方式には Embedding API（OPENAI_API_KEY）が必要")
                res_repo.update_progress(conn, analysis_id, "running", f"Embedding を準備中（チャンク {len(chunks)} 件・検査項目 {len(items)} 件）")
                entries = [(it["content_hash"], _item_embedding_text(it)) for it in items]
                entries += [(hashes[c.id], emb_texts[c.id]) for c in chunks]
                vectors = await ensure_embeddings(conn, self.embedder, entries, self.usage)
                chunk_vecs = [vectors[hashes[c.id]] for c in chunks]

            # 候補検索
            res_repo.update_progress(conn, analysis_id, "running", f"関連箇所を検索中（{MODES[mode]}）")
            candidates: dict[str, list[dict]] = {}
            phrase_hits: dict[str, dict[str, list[str]]] = {}
            direct_labels = self._direct_labels(chunks, index, items) if mode == "direct" else []
            for it in items:
                if it["scope"] == "cross" or mode == "direct":
                    continue
                kws = json.loads(it["keywords"] or "[]")
                cands = search(mode, _query_text(it), index, vectors.get(it["content_hash"]), chunk_vecs, self.settings.retrieval_top_k, kws)
                candidates[it["item_code"]] = [
                    {"chunk_id": chunks[c.chunk_index].id, "label": chunks[c.chunk_index].label, "score": round(c.score, 4),
                     "vector_rank": c.vector_rank, "vector_sim": None if c.vector_sim is None else round(c.vector_sim, 4),
                     "keyword_rank": c.keyword_rank, "phrase_hits": c.phrase_hits}
                    for c in cands
                ]
                hits = {chunks[c.chunk_index].label: c.phrase_hits for c in cands if c.phrase_hits}
                if hits:
                    phrase_hits[it["item_code"]] = hits
            if mode == "direct":
                # 方式Aでも禁止表現の一致箇所は候補として示す（評価対象は全文）
                for it in items:
                    kws = json.loads(it["keywords"] or "[]")
                    if kws:
                        h = index.find_phrases(kws)
                        if h:
                            phrase_hits[it["item_code"]] = {chunks[i].label: w for i, w in h.items()}
        finally:
            index.close()

        # 個別評価
        normal = [it for it in items if it["scope"] in ("item", "legal") and it["requirement_type"] != "MUST NOT"]
        prohibited = [it for it in items if it["scope"] != "cross" and it["requirement_type"] == "MUST NOT"]
        batches: list[Batch] = []
        for kind, group in (("evaluation", normal), ("prohibition", prohibited)):
            for members in _make_batches(group, self.settings.batch_max_items):
                if mode == "direct":
                    batches.append(Batch(kind, members, direct_labels, {}, {it["item_code"]: phrase_hits[it["item_code"]] for it in members if it["item_code"] in phrase_hits}))
                else:
                    batches.append(self._batch(kind, members, candidates, phrase_hits))
        self.meta["batch_count"] = len(batches)
        results: dict[str, dict] = {}
        await self._evaluate_batches(conn, analysis_id, header, batches, by_label, results)

        # 欠落・根拠なしを全文で再確認（B〜D の任意工程）
        recheck = [it for it in normal + prohibited if it["item_code"] in results and _needs_recheck(it, results[it["item_code"]], by_label)]
        self.meta["recheck_candidates"] = len(recheck)
        if recheck_enabled and recheck and full_tokens <= self.settings.consistency_max_doc_tokens:
            res_repo.update_progress(conn, analysis_id, "running", f"欠落候補 {len(recheck)} 件を全文で再確認中")
            rbatches = [
                Batch("recheck", members, [c.label for c in chunks], {},
                      {k: phrase_hits[k] for k in phrase_hits if k in {m["item_code"] for m in members}})
                for members in _make_batches(recheck, self.settings.batch_max_items * 2)
            ]
            first = {it["item_code"]: results[it["item_code"]] for it in recheck}
            await self._evaluate_batches(conn, analysis_id, header, rbatches, by_label, results)
            for code, prev in first.items():
                if results.get(code, {}).get("_error"):
                    results[code] = {**prev, "_recheck": {"before": prev.get("status"), "error": results[code]["_error"]}}
                elif code in results:
                    results[code]["_recheck"] = {"before": prev.get("status")}
            self.meta["rechecked"] = len(recheck)

        # 章横断
        cross_items = [it for it in items if it["scope"] == "cross"]
        extra_issues: list[dict] = []
        if cross_items:
            res_repo.update_progress(conn, analysis_id, "running", f"章横断チェック中（{len(cross_items)} 項目）")
            prelim = [
                {"item_code": it["item_code"], "status": results.get(it["item_code"], {}).get("status", "uncertain"),
                 "reason": results.get(it["item_code"], {}).get("reason", "")}
                for it in normal + prohibited
            ]
            selected, full = select_chunks(chunks, cross_items, self.settings.consistency_max_doc_tokens)
            text = build_consistency_input(header, cross_items, prelim, selected, full)
            try:
                out = await self.llm.structured(
                    "consistency_check", load_prompt("consistency_check.md"), text, "consistency_check", CONSISTENCY_SCHEMA, self.usage
                )
                codes = {it["item_code"] for it in cross_items}
                for r in out.get("results", []) if isinstance(out, dict) else []:
                    if isinstance(r, dict) and r.get("item_code") in codes:
                        results[r["item_code"]] = {**r, "_retrieved": [{"chunk_id": c.id, "label": c.label} for c in selected], "_kind": "consistency"}
                extra_issues = [x for x in (out.get("additional_issues", []) if isinstance(out, dict) else []) if isinstance(x, dict)]
            except LLMError as e:
                for it in cross_items:
                    results[it["item_code"]] = _error_result(it["item_code"], str(e))

        # 後処理・保存
        res_repo.update_progress(conn, analysis_id, "running", "結果を集計中")
        findings = self._build_findings(analysis_id, items, results, extra_issues, candidates, by_label, blocks_by_label, image_labels)
        item_texts = {it["content_hash"]: _item_embedding_text(it) for it in items}
        item_vecs = {it["content_hash"]: vectors[it["content_hash"]] for it in items if it["content_hash"] in vectors}
        report_service.mark_duplicates(findings, item_vecs, item_texts)
        for f in findings:
            f.pop("content_hash", None)
        self.meta["validation_error_count"] = sum(
            1 for f in findings for n in f["postprocess_notes"] if n.startswith("出力検証")
        )
        res_repo.insert_findings(conn, findings)
        conn.commit()

    def _direct_labels(self, chunks: list[ChunkView], index: KeywordIndex, items: list[dict]) -> list[str]:
        """方式A：文書全体を渡す。上限を超える場合は、検査項目全体との関連度が高いチャンクから上限まで渡す。"""
        limit = self.settings.consistency_max_doc_tokens
        if sum(c.token_count for c in chunks) <= limit:
            self.meta["direct_truncated"] = False
            return [c.label for c in chunks]
        terms: list[str] = []
        for it in items:
            terms.extend(extract_terms(_query_text(it)))
        ranked = [i for i, _ in index.rank(list(dict.fromkeys(terms)))]
        ranked += [i for i in range(len(chunks)) if i not in ranked]
        picked, total = [], 0
        for i in ranked:
            if total + chunks[i].token_count > limit:
                continue
            picked.append(i)
            total += chunks[i].token_count
        self.meta["direct_truncated"] = True
        return [chunks[i].label for i in sorted(picked)]

    def _batch(self, kind: str, members: list[dict], candidates: dict, phrase_hits: dict) -> Batch:
        scored: dict[str, float] = {}
        for it in members:
            for c in candidates.get(it["item_code"], []):
                scored[c["label"]] = max(scored.get(c["label"], 0.0), c["score"])
        labels = sorted(scored, key=lambda lb: -scored[lb])[: self.settings.batch_max_chunks]
        for it in members:
            for lb in phrase_hits.get(it["item_code"], {}):
                if lb not in labels:
                    labels.append(lb)
        labels.sort()
        return Batch(
            kind, members, labels,
            {it["item_code"]: candidates.get(it["item_code"], []) for it in members},
            {it["item_code"]: phrase_hits[it["item_code"]] for it in members if it["item_code"] in phrase_hits},
        )

    async def _evaluate_batches(self, conn, analysis_id: str, header: str, batches: list[Batch], by_label, results: dict) -> None:
        done = 0
        total = len(batches)
        labels_all = set(by_label)

        async def run_one(b: Batch):
            nonlocal done
            prompt = load_prompt("prohibition_check.md" if any(i["requirement_type"] == "MUST NOT" for i in b.items) else "evaluation.md")
            note = ""
            if b.kind == "recheck":
                note = ("<note>これらの項目は、検索で絞り込んだ候補では根拠が見つからなかった。"
                        "今回は文書全文を渡している。全文を読み直して再評価すること。"
                        "全文にも記載がない場合だけ missing とする。</note>")
            text = build_evaluation_input(header, b, [by_label[lb] for lb in b.chunk_labels if lb in by_label], note)
            try:
                out = await self.llm.structured(b.kind, prompt, text, "evaluation", EVALUATION_SCHEMA, self.usage)
                raw = out.get("results", []) if isinstance(out, dict) else []
                ret = {}
                for r in raw:
                    if isinstance(r, dict) and r.get("item_code"):
                        ret[r["item_code"]] = {**r, "_validation": report_service.validate_result(r, labels_all)}
            except LLMError as e:
                ret = {it["item_code"]: _error_result(it["item_code"], str(e)) for it in b.items}
            done += 1
            res_repo.update_progress(conn, analysis_id, "running", f"GPT評価中（{b.kind} {done}/{total} バッチ）")
            return b, ret

        outs = await gather_limited(self.settings.llm_concurrency, [run_one(b) for b in batches])
        for o in outs:
            if isinstance(o, Exception):
                raise o
            b, ret = o
            for it in b.items:
                code = it["item_code"]
                if code in ret:
                    results[code] = {**ret[code], "_retrieved": [{"label": lb} for lb in b.chunk_labels], "_kind": b.kind}
                elif code not in results:
                    results[code] = _error_result(code, "評価結果が返らなかった（評価漏れ）")
            unknown = set(ret) - {it["item_code"] for it in b.items}
            if unknown:
                self.meta.setdefault("unknown_item_codes", []).extend(sorted(unknown))

    def _build_findings(self, analysis_id, items, results, extra_issues, candidates, by_label, blocks_by_label, image_labels) -> list[dict]:
        now = now_iso()
        findings: list[dict] = []
        scope_rank = {"item": 0, "legal": 1, "cross": 2}
        first_gid = items[0]["guideline_id"]
        ordered = sorted(enumerate(items), key=lambda x: (x[1]["guideline_id"] != first_gid, scope_rank.get(x[1]["scope"], 3), x[0]))
        for order, (_, it) in enumerate(ordered):
            r = results.get(it["item_code"]) or _error_result(it["item_code"], "評価結果がない（評価漏れ）")
            evidence, rejected = report_service.verify_evidence(r.get("evidence", []), by_label, blocks_by_label)
            status, needs, notes = report_service.apply_rules(it, r, evidence, rejected)
            for v in r.get("_validation", []):
                notes.append(f"出力検証: {v}")
                needs = True
            if r.get("_error"):
                notes.append(f"評価エラー: {r['_error']}")
            if r.get("_recheck"):
                notes.append(f"検索候補で根拠が見つからず、全文で再確認した（再確認前: {r['_recheck'].get('before')}）")
            locs = report_service.normalize_locations(r.get("target_locations", []), evidence, by_label)
            img = report_service.image_note([l["label"] for l in locs], image_labels)
            if img and status != "compliant":
                notes.append(img)
                needs = True
            retrieved = candidates.get(it["item_code"]) or r.get("_retrieved", [])
            findings.append(
                {
                    "id": uuid.uuid4().hex[:16], "analysis_id": analysis_id, "guideline_item_id": it["id"],
                    "guideline_id": it["guideline_id"], "item_code": it["item_code"], "scope": it["scope"],
                    "requirement_type": it["requirement_type"], "review_owner": it["review_owner"],
                    "status": status, "preliminary_status": r.get("status"), "applicability": r.get("applicability"),
                    "severity": it["severity"], "title": it["title"], "target_locations": locs,
                    "evidence": evidence, "evidence_rejected": rejected, "reason": r.get("reason", ""),
                    "missing_or_unclear": r.get("missing_or_unclear", ""), "suggestion": r.get("suggestion", ""),
                    "confidence": _float(r.get("confidence")), "needs_human_review": 1 if needs else 0,
                    "postprocess_notes": notes, "retrieved_chunks": retrieved, "duplicate_group": None,
                    "display_order": order, "created_at": now, "content_hash": it["content_hash"],
                }
            )
        base = len(findings)
        for n, issue in enumerate(extra_issues, start=1):
            evidence, rejected = report_service.verify_evidence(issue.get("evidence", []), by_label, blocks_by_label)
            r = {"status": "non_compliant", "confidence": issue.get("confidence"), "needs_human_review": True, "severity": issue.get("severity")}
            status, _, notes = report_service.apply_rules(None, r, evidence, rejected)
            if not evidence:
                status = "uncertain"
            elif issue.get("issue_type") == "overall_gap":
                status = "partial"
            locs = report_service.normalize_locations(issue.get("target_locations", []), evidence, by_label)
            img = report_service.image_note([l["label"] for l in locs], image_labels)
            if img:
                notes.append(img)
            findings.append(
                {
                    "id": uuid.uuid4().hex[:16], "analysis_id": analysis_id, "guideline_item_id": None, "guideline_id": None,
                    "item_code": f"XCHK-{n:02d}", "scope": "cross_extra", "requirement_type": None, "review_owner": "ai_assisted",
                    "status": status, "preliminary_status": issue.get("issue_type"), "applicability": "applicable",
                    "severity": issue.get("severity") if issue.get("severity") in ("critical", "high", "medium", "low") else "medium",
                    "title": issue.get("title", ""), "target_locations": locs,
                    "evidence": evidence, "evidence_rejected": rejected, "reason": issue.get("reason", ""),
                    "missing_or_unclear": "", "suggestion": issue.get("suggestion", ""),
                    "confidence": _float(issue.get("confidence")), "needs_human_review": 1,
                    "postprocess_notes": notes, "retrieved_chunks": [], "duplicate_group": None,
                    "display_order": base + n, "created_at": now, "content_hash": None,
                }
            )
        return findings


def _item_embedding_text(it: dict) -> str:
    from app.services.guideline_extractor import ExtractedItem

    return ExtractedItem(
        item_code=it["item_code"], category=it["category"] or "", title=it["title"], scope=it["scope"],
        requirement_type=it["requirement_type"], requirement=it["requirement"], criteria=it["criteria"] or "",
        applicability_condition=it["applicability_condition"] or "", review_owner=it["review_owner"],
        severity=it["severity"], keywords=json.loads(it["keywords"] or "[]"),
        reference_chapters=json.loads(it["reference_chapters"] or "[]"), source_file="", source_heading="", source_reference="",
    ).embedding_text


def _needs_recheck(item: dict, r: dict, by_label) -> bool:
    if r.get("_error") or item["requirement_type"] == "MUST NOT":
        return False
    status = r.get("status")
    if status == "missing":
        return True
    if status in ("compliant", "partial", "non_compliant"):
        ok, _ = report_service.verify_evidence(r.get("evidence", []), by_label)
        return not ok
    return False


def _error_result(code: str, message: str) -> dict:
    return {
        "item_code": code, "applicability": "needs_human", "status": "uncertain", "target_locations": [], "evidence": [],
        "reason": "自動評価を完了できなかったため、要確認とした。", "missing_or_unclear": message, "suggestion": "",
        "confidence": 0.0, "needs_human_review": True, "_error": message,
    }


def _float(v) -> float | None:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return None
