"""ガイドライン Markdown から検査項目を構造化する。

対応する書式は2種類。

1. 表形式（目論見書ガイドライン v1 の書式）
   `## N. 章名` の下に「チェック観点 / 確認項目 / 確認事項」列を持つ表がある。
   列名から scope（個別 / 章横断 / 法令）と確認主体を判定する。
2. 項目見出し形式（仕様書 4.4 の書式）
   `### G001 項目名` の下に「- 区分: MUST」「要求事項:」「判定基準:」等を書く。

AI にガイドラインを自由解釈させず、書式に沿って機械的に抽出する（仕様書 4.1）。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.services.markdown_parser import MdSection, MdTable, parse_markdown

CHECK_COLUMNS = ("チェック観点", "確認項目", "確認事項")
OWNER_MAP = {
    "AI一次確認可": "ai",
    "AI補助＋人間確認": "ai_assisted",
    "AI補助+人間確認": "ai_assisted",
}
SEVERITIES = ("critical", "high", "medium", "low")
ITEM_HEADING_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*\d)\s+(.+)$")
CHAPTER_NO_RE = re.compile(r"^(\d+)[\.．]?\s*(.*)$")
LABEL_RE = re.compile(r"^(要求事項|禁止事項|判定基準|適用条件|禁止表現例|キーワード|確認主体|出典)\s*[:：]\s*(.*)$")
META_RE = re.compile(r"^[-*]\s*(区分|重要度|確認主体|出典)\s*[:：]\s*(.+)$")


@dataclass
class Manifest:
    id: str
    name: str
    version: str
    item_prefix: str
    files: list[str]
    description: str = ""
    default_requirement_type: str = "MUST"
    severity_by_owner: dict[str, str] = field(
        default_factory=lambda: {"ai": "medium", "ai_assisted": "medium", "human_required": "high"}
    )
    chapter_scopes: dict[str, str] = field(default_factory=dict)
    item_overrides: dict[str, dict] = field(default_factory=dict)
    base_dir: Path = Path(".")


@dataclass
class ExtractedItem:
    item_code: str
    category: str
    title: str
    scope: str
    requirement_type: str
    requirement: str
    criteria: str
    applicability_condition: str
    review_owner: str
    severity: str
    keywords: list[str]
    reference_chapters: list[str]
    source_file: str
    source_heading: str
    source_reference: str
    display_order: int = 0

    @property
    def embedding_text(self) -> str:
        parts = [f"{self.category} / {self.title}", f"要求: {self.requirement}"]
        if self.criteria:
            parts.append(f"判定基準: {self.criteria}")
        if self.applicability_condition:
            parts.append(f"適用条件: {self.applicability_condition}")
        if self.keywords:
            parts.append("キーワード: " + "、".join(self.keywords))
        return "\n".join(parts)

    @property
    def content_hash(self) -> str:
        payload = "\x1f".join(
            [
                self.item_code, self.category, self.title, self.scope, self.requirement_type,
                self.requirement, self.criteria, self.applicability_condition, self.review_owner,
                self.severity, ",".join(self.keywords), ",".join(self.reference_chapters),
            ]
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class ExtractionResult:
    manifest: Manifest
    items: list[ExtractedItem]
    warnings: list[str]
    errors: list[str]
    file_hash: str


def normalize_requirement_type(raw: str) -> str | None:
    s = raw.strip().upper().replace("_", " ")
    s = re.sub(r"\s+", " ", s)
    if s in ("MUST NOT", "MUSTNOT") or raw.strip() in ("禁止", "禁止事項"):
        return "MUST NOT"
    if s == "MUST" or raw.strip() in ("必須", "必須記載事項"):
        return "MUST"
    if s == "SHOULD" or raw.strip() in ("推奨", "推奨事項"):
        return "SHOULD"
    return None


def normalize_owner(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    if s in OWNER_MAP:
        return OWNER_MAP[s]
    if s.startswith("人間確認必須"):
        return "human_required"
    if "AI補助" in s:
        return "ai_assisted"
    if s.startswith("AI"):
        return "ai"
    return None


def load_manifest(path: Path) -> Manifest:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("id", "name", "version", "item_prefix", "files"):
        if key not in data:
            raise ValueError(f"manifest に {key} がありません: {path}")
    m = Manifest(
        id=str(data["id"]),
        name=str(data["name"]),
        version=str(data["version"]),
        item_prefix=str(data["item_prefix"]),
        files=[str(f) for f in data["files"]],
        description=str(data.get("description", "")),
        default_requirement_type=str(data.get("default_requirement_type", "MUST")),
        chapter_scopes={str(k): str(v) for k, v in (data.get("chapter_scopes") or {}).items()},
        item_overrides={str(k): dict(v) for k, v in (data.get("item_overrides") or {}).items()},
        base_dir=path.parent,
    )
    if data.get("severity_by_owner"):
        m.severity_by_owner.update({str(k): str(v) for k, v in data["severity_by_owner"].items()})
    return m


def discover_manifests(guideline_dir: Path) -> list[Path]:
    return sorted(guideline_dir.glob("*/manifest.yaml"))


def compute_files_hash(manifest: Manifest) -> str:
    h = hashlib.sha256()
    for name in manifest.files:
        p = manifest.base_dir / name
        h.update(name.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    # manifest 側の上書き設定も版に含める
    h.update((manifest.base_dir / "manifest.yaml").read_bytes())
    return h.hexdigest()


def _col(header: list[str], *names: str) -> int | None:
    for i, h in enumerate(header):
        for n in names:
            if n in h:
                return i
    return None


def _chapter_of(section: MdSection) -> tuple[str, str]:
    """パンくずから最上位の番号付き章（例: '3', '投資リスク'）を探す。"""
    for title in section.path:
        m = CHAPTER_NO_RE.match(title)
        if m and m.group(2):
            return m.group(1), m.group(2).strip()
    return "", section.path[0] if section.path else ""


def _extract_table_items(
    manifest: Manifest, file_name: str, section: MdSection, table: MdTable, warnings: list[str]
) -> list[ExtractedItem]:
    check_idx = _col(table.header, *CHECK_COLUMNS)
    if check_idx is None:
        return []
    no_idx = _col(table.header, "#")
    cond_idx = _col(table.header, "適用条件")
    viewpoint_idx = _col(table.header, "確認観点")
    owner_idx = _col(table.header, "確認主体")
    refs_idx = _col(table.header, "主な参照箇所")
    ai_idx = _col(table.header, "AIが行ってよいこと")
    human_idx = _col(table.header, "人間が必ず行うこと")

    chapter_no, chapter_title = _chapter_of(section)
    if human_idx is not None:
        scope = "legal"
    elif refs_idx is not None:
        scope = "cross"
    else:
        scope = "item"
    scope = manifest.chapter_scopes.get(chapter_no, scope)

    items: list[ExtractedItem] = []
    for row_pos, row in enumerate(table.rows, start=1):
        check = row[check_idx].strip()
        if not check:
            continue
        raw_no = row[no_idx].strip() if no_idx is not None else ""
        row_no = int(raw_no) if raw_no.isdigit() else row_pos
        code = f"{manifest.item_prefix}-{chapter_no or 'X'}-{row_no:02d}"

        criteria_parts: list[str] = []
        condition = ""
        if cond_idx is not None:
            condition = row[cond_idx].strip()
        if viewpoint_idx is not None:
            criteria_parts.append(row[viewpoint_idx].strip())
        if ai_idx is not None:
            criteria_parts.append(f"AIが行ってよいこと: {row[ai_idx].strip()}")
        if human_idx is not None:
            criteria_parts.append(f"人間が必ず行うこと: {row[human_idx].strip()}")

        owner_raw = row[owner_idx].strip() if owner_idx is not None else ""
        owner = normalize_owner(owner_raw)
        if scope == "legal":
            owner = "human_required"
        if owner is None:
            owner = "ai_assisted"
            warnings.append(f"{code}: 確認主体「{owner_raw}」を解釈できないため ai_assisted とした")

        refs: list[str] = []
        if refs_idx is not None:
            refs = [r.strip() for r in re.split(r"[／/、,]", row[refs_idx]) if r.strip()]

        items.append(
            ExtractedItem(
                item_code=code,
                category=chapter_title,
                title=check,
                scope=scope,
                requirement_type=manifest.default_requirement_type,
                requirement=check,
                criteria="\n".join(p for p in criteria_parts if p),
                applicability_condition=condition,
                review_owner=owner,
                severity=manifest.severity_by_owner.get(owner, "medium"),
                keywords=[],
                reference_chapters=refs,
                source_file=file_name,
                source_heading=" > ".join(section.path),
                source_reference=f"{file_name}:{table.line_no} 表 #{row_no}",
            )
        )
    return items


def _extract_heading_item(
    manifest: Manifest, file_name: str, section: MdSection, warnings: list[str]
) -> ExtractedItem | None:
    m = ITEM_HEADING_RE.match(section.title)
    if not m:
        return None
    meta: dict[str, str] = {}
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for raw in section.lines:
        line = raw.strip()
        mm = META_RE.match(line)
        if mm and current is None:
            meta[mm.group(1)] = mm.group(2).strip()
            continue
        lm = LABEL_RE.match(line)
        if lm:
            current = lm.group(1)
            blocks.setdefault(current, [])
            if lm.group(2):
                blocks[current].append(lm.group(2))
            continue
        if current and line:
            blocks[current].append(line.lstrip("-* ").strip())
    if "区分" not in meta:
        return None  # 番号付きの見出しだが検査項目ではない

    code = m.group(1)
    rtype = normalize_requirement_type(meta["区分"])
    if rtype is None:
        warnings.append(f"{code}: 区分「{meta['区分']}」を解釈できないため {manifest.default_requirement_type} とした")
        rtype = manifest.default_requirement_type
    severity = meta.get("重要度", "").lower()
    owner = normalize_owner(meta.get("確認主体", "") or (blocks.get("確認主体") or [""])[0]) or "ai_assisted"
    if severity not in SEVERITIES:
        if severity:
            warnings.append(f"{code}: 重要度「{severity}」を解釈できないため既定値とした")
        severity = manifest.severity_by_owner.get(owner, "medium")
    requirement = " ".join(blocks.get("要求事項", []) or blocks.get("禁止事項", []))
    keywords_raw = " ".join(blocks.get("禁止表現例", []) + blocks.get("キーワード", []))
    keywords = [k.strip("「」\"' ") for k in re.split(r"[、,，]", keywords_raw) if k.strip("「」\"' ")]
    chapter_no, chapter_title = _chapter_of(section)
    parent = section.path[-2] if len(section.path) >= 2 else ""
    category = CHAPTER_NO_RE.sub(r"\2", parent).strip() or chapter_title
    return ExtractedItem(
        item_code=code,
        category=category,
        title=m.group(2).strip(),
        scope="item",
        requirement_type=rtype,
        requirement=requirement,
        criteria=" ".join(blocks.get("判定基準", [])),
        applicability_condition=" ".join(blocks.get("適用条件", [])),
        review_owner=owner,
        severity=severity,
        keywords=keywords,
        reference_chapters=[],
        source_file=file_name,
        source_heading=" > ".join(section.path),
        source_reference=meta.get("出典", f"{file_name}:{section.line_no}"),
    )


def _apply_override(item: ExtractedItem, override: dict, warnings: list[str]) -> None:
    for key, value in override.items():
        if key == "requirement_type":
            rt = normalize_requirement_type(str(value))
            if rt:
                item.requirement_type = rt
        elif key == "severity" and str(value) in SEVERITIES:
            item.severity = str(value)
        elif key in ("scope", "review_owner", "applicability_condition", "criteria", "title"):
            setattr(item, key, str(value))
        elif key == "keywords":
            item.keywords = [str(v) for v in value]
        else:
            warnings.append(f"{item.item_code}: 未対応の上書き設定 {key}")


def extract_guideline(manifest: Manifest) -> ExtractionResult:
    warnings: list[str] = []
    errors: list[str] = []
    items: list[ExtractedItem] = []
    for file_name in manifest.files:
        path = manifest.base_dir / file_name
        if not path.exists():
            errors.append(f"ファイルがありません: {file_name}")
            continue
        sections = parse_markdown(path.read_text(encoding="utf-8"))
        for sec in sections:
            heading_item = _extract_heading_item(manifest, file_name, sec, warnings)
            if heading_item:
                items.append(heading_item)
                continue
            for table in sec.tables:
                items.extend(_extract_table_items(manifest, file_name, sec, table, warnings))

    seen: dict[str, int] = {}
    for item in items:
        if item.item_code in seen:
            seen[item.item_code] += 1
            new_code = f"{item.item_code}-{seen[item.item_code]}"
            warnings.append(f"検査項目IDが重複したため {item.item_code} を {new_code} に変更した")
            item.item_code = new_code
        else:
            seen[item.item_code] = 1
    for code in manifest.item_overrides:
        if code not in seen:
            warnings.append(f"上書き設定の対象 {code} が見つからない")
    for order, item in enumerate(items):
        item.display_order = order
        if item.item_code in manifest.item_overrides:
            _apply_override(item, manifest.item_overrides[item.item_code], warnings)
        if not item.requirement:
            errors.append(f"{item.item_code}: 要求事項が空")

    if not items and not errors:
        errors.append("検査項目を1件も抽出できなかった。書式を確認すること")
    return ExtractionResult(
        manifest=manifest,
        items=items,
        warnings=warnings,
        errors=errors,
        file_hash=compute_files_hash(manifest) if not any("ファイルがありません" in e for e in errors) else "",
    )
