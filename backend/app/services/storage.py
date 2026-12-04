from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.schemas import (
    AiStage,
    AttemptRecord,
    ChatMessage,
    DomainStatus,
    ImageAttachment,
    KnowledgeEdge,
    KnowledgeGraph,
    KnowledgeNode,
    ReviewItem,
    ReviewQueueResponse,
    RoadmapCounts,
    RoadmapItem,
    RoadmapSubitem,
    RubricCriterionResult,
    SessionRecord,
    SessionSummary,
    SideMessage,
    SourceRecord,
    StatusOrigin,
    StepNotebook,
    StudyCreateRequest,
    StudyDetail,
    StudyFileInfo,
    StudySummary,
    TutorConfig,
)
from app.services.repo_scanner import scan_repository

STATUS_TO_SYMBOL: dict[DomainStatus, str] = {
    "not_seen": " ",
    "studying": "~",
    "practicing": "?",
    "mastered": "x",
}

SYMBOL_TO_STATUS: dict[str, DomainStatus] = {
    " ": "not_seen",
    "~": "studying",
    "?": "practicing",
    "p": "practicing",
    "P": "practicing",
    "x": "mastered",
    "X": "mastered",
}

_STATUS_RANK: dict[DomainStatus, int] = {
    "not_seen": 0,
    "studying": 1,
    "practicing": 2,
    "mastered": 3,
}

_CHECKBOX_RE = re.compile(r"^(\s*[-*]\s+\[)([ ~?pPxX])(\]\s+)(.+?)\s*$")
_ID_TITLE_RE = re.compile(r"^`([^`]+)`\s*\|\s*(.+)$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_data_dir() -> Path:
    env_dir = os.environ.get("EXTUDOS_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    # Default: <repo_root>/data
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "data"


def slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")
    return slug or "study"


_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _validate_safe_id(value: str, label: str) -> str:
    if (
        not value
        or value in {".", ".."}
        or value.startswith(".")
        or value.endswith(".")
        or "/" in value
        or "\\" in value
        or ".." in value
        or ":" in value
        or "\x00" in value
        or not _SAFE_ID_RE.match(value)
    ):
        raise ValueError(f"Invalid {label}: {value}")
    return value


def _compute_counts(items: list[RoadmapItem]) -> RoadmapCounts:
    counts = RoadmapCounts(total=len(items))
    for item in items:
        if item.status == "mastered":
            counts.mastered += 1
        elif item.status == "practicing":
            counts.practicing += 1
        elif item.status == "studying":
            counts.studying += 1
        else:
            counts.not_seen += 1
    return counts


def _is_indented_line(line: str) -> bool:
    indent = line[: len(line) - len(line.lstrip(" \t"))]
    return ("\t" in indent) or (len(indent) >= 2)


def _is_safe_id(value: str) -> bool:
    return bool(value) and not any(ch in value for ch in ("/", "\\", "..", ":", "\x00"))


def _make_safe_subitem_id(
    parent_id: str,
    sub_title: str,
    seen_sub_ids: set[str],
    explicit_id: str | None = None,
) -> str:
    if explicit_id and _is_safe_id(explicit_id) and explicit_id not in seen_sub_ids:
        seen_sub_ids.add(explicit_id)
        return explicit_id
    base = slugify(sub_title)
    candidate = f"{parent_id}--{base}"[:80].strip("-") or f"{parent_id}--sub"[:80]
    sub_id = candidate
    idx = 2
    while sub_id in seen_sub_ids:
        suffix = f"-{idx}"
        sub_id = f"{candidate[: 80 - len(suffix)]}{suffix}"
        idx += 1
    seen_sub_ids.add(sub_id)
    return sub_id


def render_roadmap_md(title: str, items: list[RoadmapItem]) -> str:
    lines = [
        f"# Roadmap — {title}",
        "",
        "<!-- Status: [ ] not_seen | [~] studying | [?] practicing | [x] mastered -->",
        "",
    ]
    for item in items:
        symbol = STATUS_TO_SYMBOL[item.status]
        lines.append(f"- [{symbol}] `{item.id}` | {item.title}")
        for sub in item.subitems:
            sub_symbol = STATUS_TO_SYMBOL[sub.status]
            lines.append(f"  - [{sub_symbol}] `{sub.id}` | {sub.title}")
    lines.append("")
    return "\n".join(lines)


def parse_roadmap_md(
    content: str,
    known_files: dict[str, list[str]] | None = None,
) -> list[RoadmapItem]:
    known_files = known_files or {}
    items: list[RoadmapItem] = []
    seen_ids: set[str] = set()
    seen_sub_ids: set[str] = set()

    for line in content.splitlines():
        m = _CHECKBOX_RE.match(line)
        if not m:
            continue
        symbol = m.group(2)
        rest = m.group(4).strip()
        status = SYMBOL_TO_STATUS.get(symbol, "not_seen")
        is_indented = _is_indented_line(line)

        id_match = _ID_TITLE_RE.match(rest)
        if is_indented and items:
            raw_id = id_match.group(1).strip() if id_match else None
            sub_title = id_match.group(2).strip() if id_match else rest
            sub_id = _make_safe_subitem_id(items[-1].id, sub_title, seen_sub_ids, explicit_id=raw_id)
            items[-1].subitems.append(
                RoadmapSubitem(
                    id=sub_id,
                    title=sub_title,
                    status=status,
                )
            )
            continue

        if id_match:
            item_id = id_match.group(1).strip()
            item_title = id_match.group(2).strip()
        else:
            item_title = rest
            base_id = slugify(item_title)
            item_id = base_id
            idx = 2
            while item_id in seen_ids:
                item_id = f"{base_id}-{idx}"
                idx += 1

        seen_ids.add(item_id)
        seen_sub_ids = set()
        items.append(
            RoadmapItem(
                id=item_id,
                title=item_title,
                status=status,
                files=list(known_files.get(item_id, [])),
            )
        )
    return items


def update_roadmap_md_status(
    content: str,
    item_id: str,
    new_status: DomainStatus,
    subitem_id: str | None = None,
) -> tuple[str, bool]:
    """Update only the checkbox of item_id (or subitem_id) in roadmap.md, preserving all manual edits."""
    new_symbol = STATUS_TO_SYMBOL[new_status]
    lines = content.splitlines(keepends=False)
    updated = False
    out_lines: list[str] = []
    seen_parent_ids: set[str] = set()
    seen_sub_ids: set[str] = set()
    current_parent_id: str | None = None

    for line in lines:
        m = _CHECKBOX_RE.match(line)
        if m and not updated:
            is_indented = _is_indented_line(line)
            rest = m.group(4).strip()
            id_match = _ID_TITLE_RE.match(rest)

            if is_indented and current_parent_id is not None:
                raw_id = id_match.group(1).strip() if id_match else None
                sub_title = id_match.group(2).strip() if id_match else rest
                parsed_sub_id = _make_safe_subitem_id(
                    current_parent_id, sub_title, seen_sub_ids, explicit_id=raw_id
                )
                if subitem_id is not None and current_parent_id == item_id and parsed_sub_id == subitem_id:
                    line = f"{m.group(1)}{new_symbol}{m.group(3)}{m.group(4)}"
                    updated = True
            else:
                if id_match:
                    parsed_id = id_match.group(1).strip()
                else:
                    base_id = slugify(rest)
                    parsed_id = base_id
                    idx = 2
                    while parsed_id in seen_parent_ids:
                        parsed_id = f"{base_id}-{idx}"
                        idx += 1
                seen_parent_ids.add(parsed_id)
                current_parent_id = parsed_id
                seen_sub_ids = set()

                if subitem_id is None and parsed_id == item_id:
                    line = f"{m.group(1)}{new_symbol}{m.group(3)}{m.group(4)}"
                    updated = True
        out_lines.append(line)

    result = "\n".join(out_lines)
    if content.endswith("\n") or not result.endswith("\n"):
        result += "\n"
    return result, updated


def render_step_notebook_template(title: str) -> str:
    return (
        f"# Passo: {title}\n\n"
        "## Conceitos Aprendidos\n\n"
        "## Exemplos Salvos\n\n"
        "## Prática (Acertos)\n\n"
        "## Prática (Erros e Dúvidas)\n\n"
        "## Evidências e Próxima Revisão\n"
    )


def _extract_step_concepts_and_evidence(content_md: str) -> tuple[list[str], int]:
    concepts: list[str] = []
    evidence_count = 0
    section = ""
    evidence_sections = {
        "conceitos aprendidos",
        "prática (acertos)",
        "pratica (acertos)",
        "prática (erros e dúvidas)",
        "pratica (erros e duvidas)",
        "evidências e próxima revisão",
        "evidencias e proxima revisao",
    }

    for line in content_md.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped[3:].strip().lower()
            continue
        if stripped.startswith("- ") or stripped.startswith("* "):
            bullet_text = stripped[2:].strip()
            if not bullet_text:
                continue
            if section in ("conceitos aprendidos", "conceitos"):
                concepts.append(bullet_text)
            if section in evidence_sections:
                evidence_count += 1

    return concepts, evidence_count


def _count_practice_evidence(content_md: str) -> int:
    """Count only genuine practice items (quiz/checkpoint hits or doubts), never concept notes or boilerplate."""
    practice_count = 0
    section = ""
    practice_sections = {
        "prática (acertos)",
        "pratica (acertos)",
        "prática (erros e dúvidas)",
        "pratica (erros e duvidas)",
    }

    for line in content_md.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped[3:].strip().lower()
            continue
        if section in practice_sections and (stripped.startswith("- ") or stripped.startswith("* ")):
            bullet_text = stripped[2:].strip()
            if bullet_text and "observação registrada" not in bullet_text.lower() and "observacao registrada" not in bullet_text.lower():
                practice_count += 1
    return practice_count


def _file_info(sdir: Path, rel_path: str, name: str | None = None) -> StudyFileInfo:
    path = sdir / rel_path
    exists = path.exists() and path.is_file()
    size_bytes = path.stat().st_size if exists else 0
    updated_at = (
        datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if exists
        else ""
    )
    return StudyFileInfo(
        name=name or path.name,
        rel_path=rel_path.replace("\\", "/"),
        abs_path=str(path.resolve()),
        exists=exists,
        size_bytes=size_bytes,
        updated_at=updated_at,
    )


class StorageService:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._explicit_data_dir = data_dir

    @property
    def data_dir(self) -> Path:
        return self._explicit_data_dir if self._explicit_data_dir is not None else get_data_dir()

    @property
    def config_path(self) -> Path:
        return self.data_dir / "tutor.config.json"

    @property
    def studies_dir(self) -> Path:
        return self.data_dir / "studies"

    def _ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.studies_dir.mkdir(parents=True, exist_ok=True)

    # --- Global Config ---

    def get_config(self) -> TutorConfig:
        self._ensure_dirs()
        if not self.config_path.exists():
            cfg = TutorConfig()
            self.save_config(cfg)
            return cfg
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        return TutorConfig.model_validate(raw)

    def save_config(self, config: TutorConfig) -> TutorConfig:
        self._ensure_dirs()
        self.config_path.write_text(
            json.dumps(config.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return config

    # --- Studies ---

    def _study_dir(self, slug: str) -> Path:
        _validate_safe_id(slug, "study slug")
        return self.studies_dir / slug

    def _read_study_meta(self, slug: str) -> dict[str, Any]:
        sdir = self._study_dir(slug)
        meta_path = sdir / "study.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"Study not found: {slug}")
        return json.loads(meta_path.read_text(encoding="utf-8"))

    def _write_study_meta(self, slug: str, meta: dict[str, Any]) -> None:
        sdir = self._study_dir(slug)
        (sdir / "study.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def _build_files_manifest(self, sdir: Path) -> list[StudyFileInfo]:
        manifest = [
            _file_info(sdir, "roadmap.md"),
            _file_info(sdir, "memory.md"),
            _file_info(sdir, "notes.md"),
            _file_info(sdir, "sources.json"),
            _file_info(sdir, "knowledge.jsonl"),
            _file_info(sdir, "attempts.jsonl"),
            _file_info(sdir, "review_queue.json"),
            _file_info(sdir, "sessions/default.json", name="sessions/default.json"),
        ]
        steps_dir = sdir / "steps"
        if steps_dir.is_dir():
            for step_file in sorted(steps_dir.glob("*.md"), key=lambda p: p.name.lower()):
                manifest.append(_file_info(sdir, f"steps/{step_file.name}", name=f"steps/{step_file.name}"))
        return manifest

    def list_studies(self) -> list[StudySummary]:
        self._ensure_dirs()
        summaries: list[StudySummary] = []
        for entry in sorted(self.studies_dir.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or not (entry / "study.json").exists():
                continue
            summaries.append(self._build_summary(entry.name))
        summaries.sort(key=lambda s: s.updated_at, reverse=True)
        return summaries

    def _build_summary(self, slug: str) -> StudySummary:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_md = (sdir / "roadmap.md").read_text(encoding="utf-8") if (sdir / "roadmap.md").exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        default_origin = "disk_scan" if meta.get("kind") == "local_repo" else "template"
        return StudySummary(
            slug=meta["slug"],
            title=meta["title"],
            kind=meta["kind"],
            source_path=meta.get("source_path", ""),
            domain_profile=meta.get("domain_profile", "general"),
            research_mode=meta.get("research_mode", "model_only"),
            data_dir=str(sdir.resolve()),
            ai_stage=meta.get("ai_stage", "probing"),
            active_item_id=meta.get("active_item_id"),
            active_subitem_id=meta.get("active_subitem_id"),
            roadmap_origin=meta.get("roadmap_origin", default_origin),
            counts=_compute_counts(items),
            due_reviews_count=self.get_review_queue(slug).due_count,
            attempts_count=self._count_attempts(slug),
            updated_at=meta["updated_at"],
        )

    def create_study(
        self,
        req: StudyCreateRequest,
        *,
        roadmap_items_override: list[RoadmapItem] | None = None,
        roadmap_origin: str | None = None,
    ) -> StudyDetail:
        self._ensure_dirs()
        base_slug = slugify(req.title)
        slug = base_slug
        idx = 2
        while self._study_dir(slug).exists():
            slug = f"{base_slug}-{idx}"
            idx += 1

        if roadmap_items_override is not None:
            roadmap_items = list(roadmap_items_override)
            resolved_origin = roadmap_origin or ("disk_scan" if req.kind == "local_repo" else "awaiting_plan")
        elif req.kind == "local_repo":
            if not req.source_path:
                raise ValueError("source_path is required when kind is 'local_repo'")
            roadmap_items = scan_repository(req.source_path)
            resolved_origin = roadmap_origin or "disk_scan"
        else:
            roadmap_items = []
            resolved_origin = roadmap_origin or "awaiting_plan"

        now = utc_now_iso()
        active_item_id = roadmap_items[0].id if roadmap_items else None
        active_subitem_id = (
            roadmap_items[0].subitems[0].id
            if (roadmap_items and roadmap_items[0].subitems)
            else None
        )
        if roadmap_items:
            roadmap_items[0].status = "studying"

        sdir = self._study_dir(slug)
        (sdir / "sessions").mkdir(parents=True, exist_ok=True)
        (sdir / "steps").mkdir(parents=True, exist_ok=True)

        item_files = {item.id: item.files for item in roadmap_items if item.files}
        item_status_origins: dict[str, StatusOrigin] = {item.id: "initial" for item in roadmap_items}
        meta = {
            "slug": slug,
            "title": req.title.strip(),
            "kind": req.kind,
            "source_path": req.source_path,
            "topic_description": req.topic_description,
            "domain_profile": req.domain_profile,
            "research_mode": req.research_mode,
            "created_at": now,
            "updated_at": now,
            "active_item_id": active_item_id,
            "active_subitem_id": active_subitem_id,
            "ai_stage": "probing",
            "roadmap_origin": resolved_origin,
            "preferred_provider": req.provider,
            "preferred_model": req.model,
            "preferred_effort": req.effort,
            "item_files": item_files,
            "item_status_origins": item_status_origins,
        }
        self._write_study_meta(slug, meta)

        roadmap_md = render_roadmap_md(meta["title"], roadmap_items)
        memory_md = f"# Memória Observacional — {meta['title']}\n\n"
        notes_md = f"# Notas — {meta['title']}\n\n"

        (sdir / "roadmap.md").write_text(roadmap_md, encoding="utf-8")
        (sdir / "memory.md").write_text(memory_md, encoding="utf-8")
        (sdir / "notes.md").write_text(notes_md, encoding="utf-8")
        (sdir / "sources.json").write_text("[]\n", encoding="utf-8")

        default_session = SessionRecord(
            id="default",
            study_slug=slug,
            ai_stage="probing",
            messages=[],
            side_messages=[],
        )
        self.save_session(default_session, title="Sessão principal")
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def get_study(self, slug: str) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_md = (sdir / "roadmap.md").read_text(encoding="utf-8") if (sdir / "roadmap.md").exists() else ""
        memory_md = (sdir / "memory.md").read_text(encoding="utf-8") if (sdir / "memory.md").exists() else ""
        notes_md = (sdir / "notes.md").read_text(encoding="utf-8") if (sdir / "notes.md").exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        sessions = self.list_sessions(slug)
        sources = self.list_sources(slug)
        default_origin = "disk_scan" if meta.get("kind") == "local_repo" else "awaiting_plan"
        return StudyDetail(
            slug=meta["slug"],
            title=meta["title"],
            kind=meta["kind"],
            source_path=meta.get("source_path", ""),
            topic_description=meta.get("topic_description", ""),
            domain_profile=meta.get("domain_profile", "general"),
            research_mode=meta.get("research_mode", "model_only"),
            data_dir=str(sdir.resolve()),
            sources_count=len(sources),
            due_reviews_count=self.get_review_queue(slug).due_count,
            attempts_count=self._count_attempts(slug),
            files_manifest=self._build_files_manifest(sdir),
            ai_stage=meta.get("ai_stage", "probing"),
            active_item_id=meta.get("active_item_id"),
            active_subitem_id=meta.get("active_subitem_id"),
            roadmap_origin=meta.get("roadmap_origin", default_origin),
            preferred_provider=meta.get("preferred_provider"),
            preferred_model=meta.get("preferred_model"),
            preferred_effort=meta.get("preferred_effort", "medium"),
            roadmap_items=items,
            roadmap_md=roadmap_md,
            memory_md=memory_md,
            notes_md=notes_md,
            sessions=sessions,
        )

    def delete_study(self, slug: str) -> None:
        sdir = self._study_dir(slug)
        resolved = sdir.resolve()
        studies_root = self.studies_dir.resolve()
        if resolved == studies_root or not resolved.is_relative_to(studies_root):
            raise ValueError(f"Invalid study path: {slug}")
        if not sdir.exists() or not (sdir / "study.json").is_file():
            raise FileNotFoundError(f"Study not found: {slug}")
        shutil.rmtree(resolved)

    def patch_roadmap_item(
        self,
        slug: str,
        item_id: str,
        status: DomainStatus | None = None,
        active: bool | None = None,
        active_subitem_id: str | None = None,
        status_origin: StatusOrigin = "manual",
    ) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        roadmap_md = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        target_item = next((it for it in items if it.id == item_id), None)
        if target_item is None:
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")

        if status is not None:
            roadmap_md, found = update_roadmap_md_status(roadmap_md, item_id, status)
            if not found:
                raise FileNotFoundError(f"Roadmap item not found in markdown: {item_id}")
            roadmap_path.write_text(roadmap_md, encoding="utf-8")
            origins = dict(meta.get("item_status_origins") or {})
            origins[item_id] = status_origin
            meta["item_status_origins"] = origins

        prev_active = meta.get("active_item_id")
        if active:
            meta["active_item_id"] = item_id

        if active_subitem_id is not None:
            if active_subitem_id == "":
                meta["active_subitem_id"] = None
            else:
                if not any(sub.id == active_subitem_id for sub in target_item.subitems):
                    raise FileNotFoundError(f"Roadmap subitem not found: {active_subitem_id}")
                meta["active_subitem_id"] = active_subitem_id
        elif active:
            if prev_active != item_id:
                meta["active_subitem_id"] = target_item.subitems[0].id if target_item.subitems else None
            else:
                cur_sub = meta.get("active_subitem_id")
                if cur_sub and not any(sub.id == cur_sub for sub in target_item.subitems):
                    meta["active_subitem_id"] = target_item.subitems[0].id if target_item.subitems else None

        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        if status is not None:
            self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def patch_roadmap_subitem(
        self,
        slug: str,
        item_id: str,
        subitem_id: str,
        *,
        status: DomainStatus | None = None,
        active: bool | None = None,
        status_origin: StatusOrigin = "manual",
    ) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        roadmap_md = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))

        parent_item = next((it for it in items if it.id == item_id), None)
        if parent_item is None:
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")
        target_sub = next((sub for sub in parent_item.subitems if sub.id == subitem_id), None)
        if target_sub is None:
            raise FileNotFoundError(f"Roadmap subitem not found: {subitem_id}")

        if status is not None:
            roadmap_md, found = update_roadmap_md_status(
                roadmap_md, item_id, status, subitem_id=subitem_id
            )
            if not found:
                raise FileNotFoundError(f"Roadmap subitem not found in markdown: {subitem_id}")
            target_sub.status = status
            origins = dict(meta.get("item_status_origins") or {})

            # Rollup to parent item
            parent_target: DomainStatus | None = None
            if status in ("studying", "practicing") and parent_item.status == "not_seen":
                parent_target = status
            if parent_item.subitems and all(s.status == "mastered" for s in parent_item.subitems):
                if parent_item.status != "mastered":
                    has_step_evidence = self.has_verified_correct_attempt(slug, item_id=item_id)
                    parent_target = "mastered" if has_step_evidence else "practicing"

            if parent_target is not None and _STATUS_RANK[parent_target] > _STATUS_RANK[parent_item.status]:
                roadmap_md, parent_ok = update_roadmap_md_status(roadmap_md, item_id, parent_target)
                if parent_ok:
                    origins[item_id] = status_origin

            roadmap_path.write_text(roadmap_md, encoding="utf-8")
            meta["item_status_origins"] = origins

        if active:
            meta["active_item_id"] = item_id
            meta["active_subitem_id"] = subitem_id

        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        if status is not None:
            self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def set_step_subitems(self, slug: str, item_id: str, titles: list[str]) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        roadmap_md = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        if not any(it.id == item_id for it in items):
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")

        clean_titles = [t.strip() for t in titles if t and t.strip()]
        seen_sub_ids: set[str] = set()
        new_subitems: list[RoadmapSubitem] = []
        for title in clean_titles:
            sub_id = _make_safe_subitem_id(item_id, title, seen_sub_ids)
            new_subitems.append(RoadmapSubitem(id=sub_id, title=title, status="not_seen"))

        lines = roadmap_md.splitlines(keepends=False)
        out_lines: list[str] = []
        seen_parent_ids: set[str] = set()
        i = 0
        replaced = False
        while i < len(lines):
            line = lines[i]
            m = _CHECKBOX_RE.match(line)
            if m and not _is_indented_line(line) and not replaced:
                rest = m.group(4).strip()
                id_match = _ID_TITLE_RE.match(rest)
                if id_match:
                    parsed_id = id_match.group(1).strip()
                else:
                    base_id = slugify(rest)
                    parsed_id = base_id
                    idx = 2
                    while parsed_id in seen_parent_ids:
                        parsed_id = f"{base_id}-{idx}"
                        idx += 1
                seen_parent_ids.add(parsed_id)

                out_lines.append(line)
                i += 1
                if parsed_id == item_id:
                    # Skip existing indented subitem lines directly under this step
                    while i < len(lines):
                        next_line = lines[i]
                        if _CHECKBOX_RE.match(next_line) and _is_indented_line(next_line):
                            i += 1
                            continue
                        break
                    for sub in new_subitems:
                        out_lines.append(f"  - [ ] `{sub.id}` | {sub.title}")
                    replaced = True
                continue

            out_lines.append(line)
            i += 1

        new_content = "\n".join(out_lines)
        if roadmap_md.endswith("\n") or not new_content.endswith("\n"):
            new_content += "\n"
        roadmap_path.write_text(new_content, encoding="utf-8")

        if meta.get("active_item_id") == item_id:
            meta["active_subitem_id"] = new_subitems[0].id if new_subitems else None

        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def update_roadmap_md(self, slug: str, content: str) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        items = parse_roadmap_md(content, meta.get("item_files", {}))

        if items:
            if meta.get("roadmap_origin") in (None, "", "awaiting_plan"):
                meta["roadmap_origin"] = "approved"
            if not meta.get("active_item_id") or not any(
                it.id == meta.get("active_item_id") for it in items
            ):
                meta["active_item_id"] = items[0].id
            if all(it.status == "not_seen" for it in items):
                updated_content, ok = update_roadmap_md_status(content, items[0].id, "studying")
                if ok:
                    content = updated_content

        roadmap_path.write_text(content, encoding="utf-8")
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def update_memory_md(self, slug: str, content: str) -> str:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        (sdir / "memory.md").write_text(content, encoding="utf-8")
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        return content

    def update_notes_md(self, slug: str, content: str) -> str:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        (sdir / "notes.md").write_text(content, encoding="utf-8")
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        return content

    def update_ai_stage(
        self,
        slug: str,
        ai_stage: AiStage,
        active_item_id: str | None = None,
        active_subitem_id: str | None = None,
    ) -> None:
        meta = self._read_study_meta(slug)
        meta["ai_stage"] = ai_stage
        if active_item_id is not None:
            meta["active_item_id"] = active_item_id
        if active_subitem_id is not None:
            meta["active_subitem_id"] = active_subitem_id
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)

    # --- Step Notebooks (steps/<item_id>.md) ---

    def _step_path(self, slug: str, item_id: str) -> Path:
        _validate_safe_id(item_id, "step item_id")
        return self._study_dir(slug) / "steps" / f"{item_id}.md"

    def get_step_notebook(self, slug: str, item_id: str) -> StepNotebook:
        _validate_safe_id(item_id, "step item_id")
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_md = (sdir / "roadmap.md").read_text(encoding="utf-8") if (sdir / "roadmap.md").exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        item = next((it for it in items if it.id == item_id), None)
        if item is None:
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")

        spath = self._step_path(slug, item_id)
        if not spath.exists():
            spath.parent.mkdir(parents=True, exist_ok=True)
            spath.write_text(render_step_notebook_template(item.title), encoding="utf-8")

        content_md = spath.read_text(encoding="utf-8")
        _, evidence_count = _extract_step_concepts_and_evidence(content_md)
        origins: dict[str, StatusOrigin] = meta.get("item_status_origins") or {}
        updated_at = datetime.fromtimestamp(spath.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        return StepNotebook(
            item_id=item.id,
            title=item.title,
            status=item.status,
            status_origin=origins.get(item.id, "initial"),
            file_path=str(spath.resolve()),
            content_md=content_md,
            evidence_count=evidence_count,
            updated_at=updated_at,
        )

    def update_step_notebook(self, slug: str, item_id: str, content: str) -> StepNotebook:
        _validate_safe_id(item_id, "step item_id")
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_md = (sdir / "roadmap.md").read_text(encoding="utf-8") if (sdir / "roadmap.md").exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        if not any(it.id == item_id for it in items):
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")

        spath = self._step_path(slug, item_id)
        spath.parent.mkdir(parents=True, exist_ok=True)
        spath.write_text(content, encoding="utf-8")
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_step_notebook(slug, item_id)

    # --- Sources (sources.json + sources/<id>.txt) ---

    def _sources_json_path(self, slug: str) -> Path:
        return self._study_dir(slug) / "sources.json"

    def _source_text_path(self, slug: str, source_id: str) -> Path:
        _validate_safe_id(source_id, "source_id")
        return self._study_dir(slug) / "sources" / f"{source_id}.txt"

    def list_sources(self, slug: str) -> list[SourceRecord]:
        self._read_study_meta(slug)
        path = self._sources_json_path(slug)
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [SourceRecord.model_validate(item) for item in raw]

    def add_source(self, slug: str, source: SourceRecord, full_text: str) -> SourceRecord:
        meta = self._read_study_meta(slug)
        _validate_safe_id(source.id, "source_id")

        txt_path = self._source_text_path(slug, source.id)
        txt_path.parent.mkdir(parents=True, exist_ok=True)
        txt_path.write_text(full_text, encoding="utf-8")

        sources = [s for s in self.list_sources(slug) if s.id != source.id]
        sources.append(source)
        self._sources_json_path(slug).write_text(
            json.dumps([s.model_dump(mode="json") for s in sources], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        return source

    def delete_source(self, slug: str, source_id: str) -> None:
        meta = self._read_study_meta(slug)
        _validate_safe_id(source_id, "source_id")
        sources = self.list_sources(slug)
        remaining = [s for s in sources if s.id != source_id]
        if len(remaining) == len(sources):
            raise FileNotFoundError(f"Source not found: {source_id}")

        self._sources_json_path(slug).write_text(
            json.dumps([s.model_dump(mode="json") for s in remaining], indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        txt_path = self._source_text_path(slug, source_id)
        if txt_path.exists():
            txt_path.unlink()
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)

    def read_source_text(self, slug: str, source_id: str) -> str:
        self._read_study_meta(slug)
        txt_path = self._source_text_path(slug, source_id)
        if not txt_path.exists():
            raise FileNotFoundError(f"Source text not found: {source_id}")
        return txt_path.read_text(encoding="utf-8")

    # --- Knowledge Graph (knowledge.jsonl) ---

    def _knowledge_path(self, slug: str) -> Path:
        return self._study_dir(slug) / "knowledge.jsonl"

    def rebuild_knowledge_graph(self, slug: str) -> KnowledgeGraph:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_md = (sdir / "roadmap.md").read_text(encoding="utf-8") if (sdir / "roadmap.md").exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        origins: dict[str, StatusOrigin] = meta.get("item_status_origins") or {}

        nodes: list[KnowledgeNode] = []
        edges: list[KnowledgeEdge] = []
        seen_node_ids: set[str] = set()

        prev_step_id: str | None = None
        for item in items:
            spath = self._step_path(slug, item.id)
            concepts: list[str] = []
            evidence_count = 0
            if spath.exists():
                concepts, evidence_count = _extract_step_concepts_and_evidence(spath.read_text(encoding="utf-8"))

            step_origin: StatusOrigin = origins.get(item.id, "initial")
            nodes.append(
                KnowledgeNode(
                    id=item.id,
                    label=item.title,
                    kind="step",
                    step_id=item.id,
                    status=item.status,
                    status_origin=step_origin,
                    evidence_count=evidence_count,
                )
            )
            seen_node_ids.add(item.id)

            if prev_step_id is not None:
                edges.append(KnowledgeEdge(from_id=prev_step_id, to_id=item.id, relation="sequência"))
            prev_step_id = item.id

            prev_sub_id: str | None = None
            for sub in item.subitems:
                sub_node_id = sub.id
                if sub_node_id in seen_node_ids:
                    sub_node_id = f"{item.id}--{sub.id}"[:80]
                if sub_node_id not in seen_node_ids:
                    seen_node_ids.add(sub_node_id)
                    nodes.append(
                        KnowledgeNode(
                            id=sub_node_id,
                            label=sub.title,
                            kind="subitem",
                            step_id=item.id,
                            parent_id=item.id,
                            status=sub.status,
                            status_origin=step_origin,
                            evidence_count=1 if sub.status != "not_seen" else 0,
                        )
                    )
                edges.append(KnowledgeEdge(from_id=item.id, to_id=sub_node_id, relation="contains"))
                if prev_sub_id is not None:
                    edges.append(KnowledgeEdge(from_id=prev_sub_id, to_id=sub_node_id, relation="next_subitem"))
                prev_sub_id = sub_node_id

            for concept_text in concepts:
                concept_slug = slugify(concept_text)[:48]
                concept_id = f"concept-{concept_slug}"
                if concept_id in seen_node_ids:
                    concept_id = f"concept-{item.id}-{concept_slug}"[:64]
                if concept_id not in seen_node_ids:
                    seen_node_ids.add(concept_id)
                    nodes.append(
                        KnowledgeNode(
                            id=concept_id,
                            label=concept_text,
                            kind="concept",
                            step_id=item.id,
                            parent_id=item.id,
                            status=item.status,
                            status_origin="observed",
                            evidence_count=1,
                        )
                    )
                edges.append(KnowledgeEdge(from_id=item.id, to_id=concept_id, relation="parte de"))

        kpath = self._knowledge_path(slug)
        lines: list[str] = []
        for node in nodes:
            lines.append(json.dumps({"record_type": "node", **node.model_dump(mode="json")}, ensure_ascii=False))
        for edge in edges:
            lines.append(json.dumps({"record_type": "edge", **edge.model_dump(mode="json")}, ensure_ascii=False))
        kpath.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

        return KnowledgeGraph(nodes=nodes, edges=edges, file_path=str(kpath.resolve()))

    def get_knowledge_graph(self, slug: str) -> KnowledgeGraph:
        self._read_study_meta(slug)
        kpath = self._knowledge_path(slug)
        if not kpath.exists():
            return self.rebuild_knowledge_graph(slug)

        nodes: list[KnowledgeNode] = []
        edges: list[KnowledgeEdge] = []
        for line in kpath.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            rec = json.loads(stripped)
            rtype = rec.pop("record_type", None)
            if rtype == "node":
                nodes.append(KnowledgeNode.model_validate(rec))
            elif rtype == "edge":
                edges.append(KnowledgeEdge.model_validate(rec))
        return KnowledgeGraph(nodes=nodes, edges=edges, file_path=str(kpath.resolve()))

    # --- Sessions ---

    def _session_path(self, slug: str, session_id: str) -> Path:
        _validate_safe_id(session_id, "session id")
        return self._study_dir(slug) / "sessions" / f"{session_id}.json"

    def list_sessions(self, slug: str) -> list[SessionSummary]:
        sdir = self._study_dir(slug) / "sessions"
        if not sdir.exists():
            return []
        out: list[SessionSummary] = []
        for path in sorted(sdir.glob("*.json"), key=lambda p: p.name.lower()):
            raw = json.loads(path.read_text(encoding="utf-8"))
            updated = raw.get("updated_at") or datetime.fromtimestamp(
                path.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            title = raw.get("title") or ("Sessão principal" if path.stem == "default" else path.stem)
            out.append(SessionSummary(id=path.stem, title=title, updated_at=updated))
        return out

    def get_session(self, slug: str, session_id: str) -> SessionRecord:
        self._read_study_meta(slug)
        spath = self._session_path(slug, session_id)
        if not spath.exists():
            if session_id == "default":
                rec = SessionRecord(id="default", study_slug=slug, ai_stage="probing")
                self.save_session(rec, title="Sessão principal")
                return rec
            raise FileNotFoundError(f"Session not found: {session_id}")
        raw = json.loads(spath.read_text(encoding="utf-8"))
        return SessionRecord.model_validate(raw)

    def save_session(self, session: SessionRecord, title: str | None = None) -> SessionRecord:
        spath = self._session_path(session.study_slug, session.id)
        spath.parent.mkdir(parents=True, exist_ok=True)
        existing_title = title
        if existing_title is None and spath.exists():
            try:
                existing_title = json.loads(spath.read_text(encoding="utf-8")).get("title")
            except Exception:
                existing_title = None
        payload = session.model_dump(mode="json")
        payload["title"] = existing_title or ("Sessão principal" if session.id == "default" else session.id)
        payload["updated_at"] = utc_now_iso()
        spath.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return session

    def append_chat_message(self, slug: str, session_id: str, msg: ChatMessage) -> SessionRecord:
        session = self.get_session(slug, session_id)
        session.messages.append(msg)
        self.save_session(session)
        return session

    def append_side_message(self, slug: str, session_id: str, msg: SideMessage) -> SessionRecord:
        session = self.get_session(slug, session_id)
        session.side_messages.append(msg)
        self.save_session(session)
        return session

    # ── V3: Attempts Ledger & Spaced Repetition Queue ────────────────────────

    def _attempts_path(self, slug: str) -> Path:
        return self._study_dir(slug) / "attempts.jsonl"

    def _count_attempts(self, slug: str) -> int:
        path = self._attempts_path(slug)
        if not path.exists():
            return 0
        return sum(1 for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip())

    def append_attempt(self, slug: str, attempt: AttemptRecord) -> AttemptRecord:
        self._read_study_meta(slug)
        path = self._attempts_path(slug)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(attempt.model_dump_json() + "\n")
        return attempt

    def list_attempts(
        self,
        slug: str,
        item_id: str | None = None,
        limit: int | None = 50,
    ) -> list[AttemptRecord]:
        self._read_study_meta(slug)
        path = self._attempts_path(slug)
        if not path.exists():
            return []
        records: list[AttemptRecord] = []
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                rec = AttemptRecord.model_validate_json(line)
            except Exception:
                continue
            if item_id is not None and rec.item_id != item_id:
                continue
            records.append(rec)
        records.reverse()
        if limit is None:
            return records
        return records[: max(1, limit)]

    def update_attempt(self, slug: str, attempt_id: str, **fields: Any) -> AttemptRecord:
        self._read_study_meta(slug)
        path = self._attempts_path(slug)
        if not path.exists():
            raise FileNotFoundError(f"Attempt not found: {attempt_id}")

        records: list[AttemptRecord] = []
        updated_rec: AttemptRecord | None = None
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                rec = AttemptRecord.model_validate_json(line)
            except Exception:
                continue
            if rec.id == attempt_id and updated_rec is None:
                rec = rec.model_copy(update=fields)
                updated_rec = rec
            records.append(rec)

        if updated_rec is None:
            raise FileNotFoundError(f"Attempt not found: {attempt_id}")

        payload = "\n".join(r.model_dump_json() for r in records)
        path.write_text((payload + "\n") if payload else "", encoding="utf-8")
        return updated_rec

    def has_verified_correct_attempt(
        self,
        slug: str,
        item_id: str | None = None,
        subitem_id: str | None = None,
    ) -> bool:
        path = self._attempts_path(slug)
        if not path.exists():
            return False
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                rec = AttemptRecord.model_validate_json(line)
            except Exception:
                continue
            if item_id is not None and rec.item_id != item_id:
                continue
            if subitem_id is not None and rec.subitem_id != subitem_id:
                continue
            if rec.outcome == "correct" or rec.runner_passed is True:
                return True
        return False

    def _review_queue_path(self, slug: str) -> Path:
        return self._study_dir(slug) / "review_queue.json"

    def get_review_queue(self, slug: str) -> ReviewQueueResponse:
        from app.services.review_scheduler import is_due

        self._read_study_meta(slug)
        path = self._review_queue_path(slug)
        if not path.exists():
            return ReviewQueueResponse(due_count=0, total_count=0, items=[])
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return ReviewQueueResponse(due_count=0, total_count=0, items=[])

        raw_items = raw.get("items", []) if isinstance(raw, dict) else raw
        items: list[ReviewItem] = []
        for entry in raw_items:
            try:
                items.append(ReviewItem.model_validate(entry))
            except Exception:
                continue
        items.sort(key=lambda r: r.due_at)
        due_count = sum(1 for r in items if is_due(r))
        return ReviewQueueResponse(due_count=due_count, total_count=len(items), items=items)

    def save_review_items(self, slug: str, items: list[ReviewItem]) -> ReviewQueueResponse:
        self._read_study_meta(slug)
        path = self._review_queue_path(slug)
        payload = [item.model_dump() for item in items]
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return self.get_review_queue(slug)

    # --- Image Attachments ---

    def attachments_dir(self, slug: str) -> Path:
        return self._study_dir(slug) / "attachments"

    def save_attachment(
        self,
        slug: str,
        filename: str,
        raw_bytes: bytes,
        mime_type: str = "image/png",
    ) -> ImageAttachment:
        self._read_study_meta(slug)
        allowed_mimes = {
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
            "image/webp": ".webp",
            "image/gif": ".gif",
        }
        clean_mime = mime_type.strip().lower()
        if clean_mime not in allowed_mimes:
            raise ValueError(f"Tipo de imagem não suportado: {mime_type}")
        if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
            raise ValueError("Imagem vazia ou excede o limite de 8 MB.")

        ext = allowed_mimes[clean_mime]
        att_id = f"img_{uuid4().hex[:10]}"
        safe_name = f"{att_id}{ext}"
        adir = self.attachments_dir(slug)
        adir.mkdir(parents=True, exist_ok=True)
        dest = adir / safe_name
        dest.write_bytes(raw_bytes)
        return ImageAttachment(
            id=att_id,
            filename=safe_name,
            mime_type=clean_mime,
            abs_path=str(dest.resolve()),
            url=f"/api/studies/{slug}/attachments/{safe_name}",
        )

    def get_attachment_path(self, slug: str, filename: str) -> tuple[Path, str]:
        self._read_study_meta(slug)
        if not filename or "/" in filename or "\\" in filename or ".." in filename or ":" in filename:
            raise ValueError("Nome de anexo inválido.")
        path = (self.attachments_dir(slug) / filename).resolve()
        root = self.attachments_dir(slug).resolve()
        if root not in path.parents or not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Anexo não encontrado: {filename}")
        ext_map = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }
        return path, ext_map.get(path.suffix.lower(), "application/octet-stream")

    def resolve_attachments(self, slug: str, attachment_ids: list[str]) -> list[ImageAttachment]:
        adir = self.attachments_dir(slug)
        if not adir.exists():
            return []
        found: list[ImageAttachment] = []
        for aid in attachment_ids[:4]:
            if not aid or "/" in aid or "\\" in aid or ".." in aid or ":" in aid:
                continue
            for ext, mime in ((".png", "image/png"), (".jpg", "image/jpeg"), (".webp", "image/webp"), (".gif", "image/gif")):
                candidate = adir / f"{aid}{ext}"
                if candidate.exists() and candidate.is_file():
                    found.append(
                        ImageAttachment(
                            id=aid,
                            filename=candidate.name,
                            mime_type=mime,
                            abs_path=str(candidate.resolve()),
                            url=f"/api/studies/{slug}/attachments/{candidate.name}",
                        )
                    )
                    break
        return found


_PROGRESS_BLOCK_RE = re.compile(r":::progress\s*\r?\n(.*?)\r?\n:::", re.DOTALL)
_EVAL_BLOCK_RE = re.compile(r":::eval\s*\r?\n(.*?)\r?\n:::", re.DOTALL)


def _resolve_subitem(subitems: list[RoadmapSubitem], ref: str) -> RoadmapSubitem | None:
    clean_ref = ref.strip()
    if not clean_ref:
        return None
    for sub in subitems:
        if sub.id == clean_ref:
            return sub
    ref_lower = clean_ref.lower()
    boundary_re = re.compile(rf"^{re.escape(ref_lower)}(?:\s|[·:.\-\)]|$)")
    for sub in subitems:
        if boundary_re.match(sub.title.lower()):
            return sub
    ref_slug = slugify(clean_ref)
    if ref_slug:
        slug_re = re.compile(rf"(?:^|--|-){re.escape(ref_slug)}(?:-|$)")
        for sub in subitems:
            if slug_re.search(sub.id):
                return sub
    return None


def apply_progress_blocks(
    storage: StorageService,
    slug: str,
    full_text: str,
    active_item_id: str | None,
    has_practice_evidence: bool = False,
) -> str | None:
    """Parse :::progress ... ::: blocks and update subitem statuses + active_subitem_id."""
    study = storage.get_study(slug)
    if not active_item_id or not full_text:
        return study.active_subitem_id

    active_item = next((it for it in study.roadmap_items if it.id == active_item_id), None)
    if active_item is None or not active_item.subitems:
        return study.active_subitem_id

    matches = list(_PROGRESS_BLOCK_RE.finditer(full_text))
    if not matches:
        return study.active_subitem_id

    for m in matches:
        block = m.group(1)
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            fields[key.strip().lower()] = val.strip()

        sub_ref = fields.get("subitem", "")
        raw_status = fields.get("status", "").lower()
        next_ref = fields.get("next_subitem", "")

        if sub_ref and raw_status in ("not_seen", "studying", "practicing", "mastered"):
            target_sub = _resolve_subitem(active_item.subitems, sub_ref)
            if target_sub is not None:
                applied_status: DomainStatus = raw_status  # type: ignore[assignment]
                if applied_status == "mastered":
                    has_real_attempt = storage.has_verified_correct_attempt(
                        slug, item_id=active_item_id, subitem_id=target_sub.id
                    )
                    if not (has_practice_evidence or has_real_attempt):
                        applied_status = "practicing"
                study = storage.patch_roadmap_subitem(
                    slug,
                    active_item_id,
                    target_sub.id,
                    status=applied_status,
                    status_origin="observed",
                )
                active_item = next((it for it in study.roadmap_items if it.id == active_item_id), active_item)

        if next_ref:
            next_sub = _resolve_subitem(active_item.subitems, next_ref)
            if next_sub is not None:
                next_status: DomainStatus | None = "studying" if next_sub.status == "not_seen" else None
                study = storage.patch_roadmap_subitem(
                    slug,
                    active_item_id,
                    next_sub.id,
                    status=next_status,
                    active=True,
                    status_origin="observed",
                )
                active_item = next((it for it in study.roadmap_items if it.id == active_item_id), active_item)

    return study.active_subitem_id


def _parse_eval_block(block: str) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "task_id": "",
        "outcome": "",
        "criteria_met": [],
        "criteria_missing": [],
        "next_action": "",
        "feedback_summary": "",
    }
    current_list_key: str | None = None
    for raw_line in block.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("- ") and current_list_key in ("criteria_met", "criteria_missing"):
            item = stripped[2:].strip()
            if item:
                fields[current_list_key].append(item)
            continue
        if ":" in stripped:
            key, val = stripped.split(":", 1)
            k = key.strip().lower()
            v = val.strip()
            if k in ("criteria_met", "criteria_missing"):
                current_list_key = k
                if v and v not in ("[]", "none", "nenhum"):
                    fields[k].append(v)
            else:
                current_list_key = None
                if k in fields:
                    fields[k] = v
    return fields


def apply_eval_blocks(
    storage: StorageService,
    slug: str,
    full_text: str,
    active_item_id: str | None = None,
    active_subitem_id: str | None = None,
) -> tuple[bool, AttemptRecord | None]:
    """Parse :::eval ... ::: blocks, update/create AttemptRecord, and schedule spaced review."""
    if not full_text:
        return False, None
    matches = list(_EVAL_BLOCK_RE.finditer(full_text))
    if not matches:
        return False, None

    from app.services.review_scheduler import schedule_after_attempt

    applied_any = False
    last_attempt: AttemptRecord | None = None

    for m in matches:
        parsed = _parse_eval_block(m.group(1))
        outcome = str(parsed.get("outcome") or "").lower()
        if outcome not in ("correct", "partial", "incorrect"):
            continue

        task_id = str(parsed.get("task_id") or "").strip()
        feedback_summary = str(parsed.get("feedback_summary") or "").strip()
        rubric_results: list[RubricCriterionResult] = []
        for crit in parsed.get("criteria_met", []):
            rubric_results.append(RubricCriterionResult(criterion=crit, met=True))
        for crit in parsed.get("criteria_missing", []):
            rubric_results.append(RubricCriterionResult(criterion=crit, met=False, note=feedback_summary))

        attempts = storage.list_attempts(slug, limit=100)
        pending_target: AttemptRecord | None = None
        if task_id:
            pending_target = next(
                (
                    a
                    for a in attempts
                    if a.outcome == "pending"
                    and a.task_id == task_id
                    and (not active_item_id or a.item_id in (None, active_item_id))
                ),
                None,
            )
        if pending_target is None and active_item_id:
            pending_target = next(
                (a for a in attempts if a.outcome == "pending" and a.item_id == active_item_id),
                None,
            )
        if pending_target is None and not active_item_id and not task_id:
            pending_target = next((a for a in attempts if a.outcome == "pending"), None)

        if pending_target is not None:
            update_fields: dict[str, Any] = {
                "outcome": outcome,
                "rubric_results": rubric_results,
            }
            if task_id and not pending_target.task_id:
                update_fields["task_id"] = task_id
            if active_item_id and not pending_target.item_id:
                update_fields["item_id"] = active_item_id
            if active_subitem_id and not pending_target.subitem_id:
                update_fields["subitem_id"] = active_subitem_id
            attempt = storage.update_attempt(slug, pending_target.id, **update_fields)
        else:
            attempt = storage.append_attempt(
                slug,
                AttemptRecord(
                    id=f"att-{uuid4().hex[:8]}",
                    study_slug=slug,
                    item_id=active_item_id,
                    subitem_id=active_subitem_id,
                    task_id=task_id,
                    task_kind="short_answer",
                    prompt_summary=feedback_summary[:180],
                    outcome=outcome,  # type: ignore[arg-type]
                    rubric_results=rubric_results,
                    created_at=utc_now_iso(),
                ),
            )

        schedule_after_attempt(storage, slug, attempt)

        # Auto-advance step/subitem when tutor confirms mastery (outcome == "correct" + next_action == "advance")
        next_action = str(parsed.get("next_action") or "").strip().lower()
        target_item_id = attempt.item_id or active_item_id
        target_sub_id = attempt.subitem_id or active_subitem_id
        if outcome == "correct" and next_action == "advance" and target_item_id:
            try:
                cur_study = storage.get_study(slug)
                idx_item = next(
                    (i for i, it in enumerate(cur_study.roadmap_items) if it.id == target_item_id),
                    None,
                )
                if idx_item is not None:
                    cur_item = cur_study.roadmap_items[idx_item]
                    if cur_item.subitems:
                        idx_sub = next(
                            (j for j, s in enumerate(cur_item.subitems) if s.id == target_sub_id),
                            None,
                        )
                        if idx_sub is not None:
                            cur_study = storage.patch_roadmap_subitem(
                                slug,
                                cur_item.id,
                                cur_item.subitems[idx_sub].id,
                                status="mastered",
                                status_origin="observed",
                            )
                            if idx_sub + 1 < len(cur_item.subitems):
                                nxt_sub = cur_item.subitems[idx_sub + 1]
                                storage.patch_roadmap_subitem(
                                    slug,
                                    cur_item.id,
                                    nxt_sub.id,
                                    status="studying" if nxt_sub.status == "not_seen" else None,
                                    active=True,
                                    status_origin="observed",
                                )
                            elif idx_item + 1 < len(cur_study.roadmap_items):
                                nxt_item = cur_study.roadmap_items[idx_item + 1]
                                storage.patch_roadmap_item(
                                    slug,
                                    nxt_item.id,
                                    status="studying" if nxt_item.status == "not_seen" else None,
                                    active=True,
                                    status_origin="observed",
                                )
                    else:
                        # Passo sem subtópicos: promove a mastered e avança foco para o próximo passo
                        cur_study = storage.patch_roadmap_item(
                            slug,
                            cur_item.id,
                            status="mastered",
                            status_origin="observed",
                        )
                        if idx_item + 1 < len(cur_study.roadmap_items):
                            nxt_item = cur_study.roadmap_items[idx_item + 1]
                            storage.patch_roadmap_item(
                                slug,
                                nxt_item.id,
                                status="studying" if nxt_item.status == "not_seen" else None,
                                active=True,
                                status_origin="observed",
                            )
            except Exception:
                pass

        applied_any = True
        last_attempt = attempt

    return applied_any, last_attempt
