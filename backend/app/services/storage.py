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
    CheatsheetModule,
    CheatsheetSubtopic,
    DomainStatus,
    ImageAttachment,
    KnowledgeEdge,
    KnowledgeGraph,
    KnowledgeNode,
    LearnedCard,
    LearnedCardSource,
    ProgressionMode,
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
    StudyCheatsheetResponse,
    StudyCreateRequest,
    StudyDetail,
    StudyFileInfo,
    StudySummary,
    SubitemSessionResponse,
    TutorConfig,
)
from app.services.challenge_service import (
    compute_module_challenge_summary,
    is_challenge_eligible,
)
from app.services.curriculum_validator import (
    can_access_subitem,
    compute_curriculum_state,
    iter_curriculum_units,
    session_id_for_subitem,
)
from app.services.domain_profiles import infer_domain_profile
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
_ROLE_COMMENT_RE = re.compile(r"\s*<!--\s*role:\s*([a-zA-Z_]+)\s*-->\s*$")
_VALID_STEP_ROLES = {"setup", "intro", "bridge", "core", "capstone"}

MAX_MEMORY_MD_CHARS = 12000
_QUIZ_ENRICH_WINDOW_SECONDS = 600.0
_QUIZ_ENRICH_SCAN = 8

_POSITIONAL_QUIZ_TASK_RE = re.compile(r"^quiz[-_](\d+)[-_](\d+)", re.IGNORECASE)
_STEP_TITLE_NUMBER_RE = re.compile(r"^\s*0*(\d+)")


def _is_legacy_quiz_echo(previous: "AttemptRecord", current: "AttemptRecord") -> bool:
    """True for the legacy ``quiz`` + empty ``short_answer`` eval duplicate pair."""
    if previous.task_kind != "quiz" or current.task_kind == "quiz":
        return False
    if previous.rubric_results:
        return False
    if current.outcome == "pending":
        return False
    if previous.item_id != current.item_id or previous.subitem_id != current.subitem_id:
        return False
    previous_at = _parse_utc(previous.created_at)
    current_at = _parse_utc(current.created_at)
    if previous_at is None or current_at is None:
        return False
    elapsed = (current_at - previous_at).total_seconds()
    if elapsed < 0 or elapsed > _QUIZ_ENRICH_WINDOW_SECONDS:
        return False
    current_task = (current.task_id or "").strip().lower()
    previous_task = (previous.task_id or "").strip().lower()
    if current_task and not current_task.startswith("quiz") and previous_task and current_task != previous_task:
        return False
    return True


def _expected_unit_for_task_id(
    study: "StudyDetail", task_id: str
) -> tuple["RoadmapItem | None", "RoadmapSubitem | None"]:
    """Map a ``quiz-<step>-<sub>-*`` task id to its real curriculum unit."""
    match = _POSITIONAL_QUIZ_TASK_RE.match((task_id or "").strip())
    if not match:
        return None, None
    step_number, sub_number = int(match.group(1)), int(match.group(2))
    for item in study.roadmap_items:
        title_match = _STEP_TITLE_NUMBER_RE.match(item.title or "")
        if not title_match or int(title_match.group(1)) != step_number:
            continue
        if not item.subitems:
            continue
        if 1 <= sub_number <= len(item.subitems):
            return item, item.subitems[sub_number - 1]
    return None, None


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trim_memory_md_head(content: str, max_chars: int = MAX_MEMORY_MD_CHARS) -> str:
    """Keep the newest tail of memory.md, never the stale head."""
    if len(content) <= max_chars:
        return content
    tail = content[-max_chars:]
    newline = tail.find("\n")
    if 0 <= newline < 400:
        tail = tail[newline + 1 :]
    header = content.splitlines()[0].strip() if content.startswith("# ") else ""
    trimmed = tail.lstrip()
    return f"{header}\n\n{trimmed}" if header else trimmed


def _parse_utc(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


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


def _unit_status(item: RoadmapItem, sub: RoadmapSubitem | None) -> DomainStatus:
    return (sub or item).status


def _unit_identifier(item: RoadmapItem, sub: RoadmapSubitem | None) -> str:
    return sub.id if sub is not None else item.id


def _seed_unlocked_ids(items: list[RoadmapItem]) -> list[str]:
    """Legacy-safe ledger seed: keep every unit already touched + the live frontier.

    Used once for ``study.json`` files written before ``unlocked_subitem_ids``
    existed, so in-flight studies keep their progress without re-enabling the
    implicit grandfather rule.
    """
    seeded: list[str] = []
    frontier_taken = False
    for item in items:
        units: list[tuple[RoadmapItem, RoadmapSubitem | None]] = (
            [(item, sub) for sub in item.subitems] if item.subitems else [(item, None)]
        )
        for parent, sub in units:
            unit_id = _unit_identifier(parent, sub)
            status = _unit_status(parent, sub)
            if status in ("studying", "practicing", "mastered") and unit_id not in seeded:
                seeded.append(unit_id)
            if status != "mastered" and not frontier_taken:
                if unit_id not in seeded:
                    seeded.append(unit_id)
                frontier_taken = True
    return seeded


def _merge_unlocked_ids(existing: list[str] | None, items: list[RoadmapItem]) -> list[str]:
    """Union of the persisted ledger (only ids that still exist) and the seed."""
    valid: set[str] = set()
    for item in items:
        if item.subitems:
            valid.update(sub.id for sub in item.subitems)
        else:
            valid.add(item.id)

    merged: list[str] = []
    for unit_id in existing or []:
        if unit_id in valid and unit_id not in merged:
            merged.append(unit_id)
    for unit_id in _seed_unlocked_ids(items):
        if unit_id not in merged:
            merged.append(unit_id)
    return merged


def _strip_role_comment(text: str) -> tuple[str, str]:
    match = _ROLE_COMMENT_RE.search(text)
    if not match:
        return text.strip(), "core"
    candidate = match.group(1).strip().lower()
    role = candidate if candidate in _VALID_STEP_ROLES else "core"
    return text[: match.start()].strip(), role


def render_roadmap_md(title: str, items: list[RoadmapItem]) -> str:
    lines = [
        f"# Roadmap — {title}",
        "",
        "<!-- Status: [ ] not_seen | [~] studying | [?] practicing | [x] mastered -->",
        "",
    ]
    for item in items:
        symbol = STATUS_TO_SYMBOL[item.status]
        lines.append(f"- [{symbol}] `{item.id}` | {item.title} <!-- role: {item.role} -->")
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
        rest, line_role = _strip_role_comment(m.group(4))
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
                role=line_role,  # type: ignore[arg-type]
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


def _normalize_title(title: str) -> str:
    cleaned = re.sub(r"^\s*\d+(?:\.\d+)*\s*[·:.\-–—]\s*", "", (title or "").strip())
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _max_status(current: DomainStatus, previous: DomainStatus) -> DomainStatus:
    return current if _STATUS_RANK[current] >= _STATUS_RANK[previous] else previous


def _merge_roadmap_progress(content: str, old_items: list[RoadmapItem]) -> str:
    """Rewrite an approved roadmap's checkboxes so existing progress is never wiped.

    Matching is by explicit id first, then by normalized title (audit P1-9).
    """
    new_items = parse_roadmap_md(content)
    if not new_items:
        return content

    old_by_key: dict[tuple[str, str], RoadmapItem] = {}
    for old in old_items:
        old_by_key.setdefault(("id", old.id), old)
        old_by_key.setdefault(("title", _normalize_title(old.title)), old)

    target_status: list[DomainStatus] = []
    target_role: list[str] = []
    target_subs: list[list[DomainStatus]] = []
    for new in new_items:
        old = old_by_key.get(("id", new.id)) or old_by_key.get(("title", _normalize_title(new.title)))
        target_status.append(_max_status(new.status, old.status if old else "not_seen"))
        target_role.append(old.role if old else new.role)
        old_subs_by_key: dict[tuple[str, str], RoadmapSubitem] = {}
        if old:
            for old_sub in old.subitems:
                old_subs_by_key.setdefault(("id", old_sub.id), old_sub)
                old_subs_by_key.setdefault(("title", _normalize_title(old_sub.title)), old_sub)
        sub_statuses: list[DomainStatus] = []
        for new_sub in new.subitems:
            old_sub = old_subs_by_key.get(("id", new_sub.id)) or old_subs_by_key.get(
                ("title", _normalize_title(new_sub.title))
            )
            sub_statuses.append(
                _max_status(new_sub.status, old_sub.status if old_sub else "not_seen")
            )
        target_subs.append(sub_statuses)

    item_index = -1
    sub_index = -1
    out: list[str] = []
    for line in content.splitlines():
        match = _CHECKBOX_RE.match(line)
        if not match:
            out.append(line)
            continue
        current_symbol = match.group(2)
        if _is_indented_line(line):
            if 0 <= item_index < len(target_subs) and sub_index + 1 < len(target_subs[item_index]):
                sub_index += 1
                status = target_subs[item_index][sub_index]
                if status != SYMBOL_TO_STATUS.get(current_symbol):
                    line = f"{match.group(1)}{STATUS_TO_SYMBOL[status]}{match.group(3)}{match.group(4)}"
            out.append(line)
            continue

        item_index += 1
        sub_index = -1
        if item_index >= len(new_items):
            out.append(line)
            continue
        status = target_status[item_index]
        role = target_role[item_index]
        if status != SYMBOL_TO_STATUS.get(current_symbol):
            line = f"{match.group(1)}{STATUS_TO_SYMBOL[status]}{match.group(3)}{match.group(4)}"
        if _ROLE_COMMENT_RE.search(line):
            line = _ROLE_COMMENT_RE.sub(f" <!-- role: {role} -->", line)
        elif role:
            line = line.rstrip() + f" <!-- role: {role} -->"
        out.append(line)

    result = "\n".join(out)
    if content.endswith("\n") or not result.endswith("\n"):
        result += "\n"
    return result


def render_step_notebook_template(title: str) -> str:
    return (
        f"# Passo: {title}\n\n"
        "## Conceitos Aprendidos\n\n"
        "## Exemplos Salvos\n\n"
        "## Prática (Acertos)\n\n"
        "## Prática (Erros e Dúvidas)\n\n"
        "## Evidências e Próxima Revisão\n"
    )


_DECORATIVE_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\uFE00-\uFE0F\u200D]+"
)
_CONVERSATIONAL_CONCEPT_RE = re.compile(
    r"^(?:"
    r"sua vez|sua v\d+|feedback|pista|dica|"
    r"o que voc[eê] acertou|o que fechou|"
    r"onde (?:ficou vago|diverge|errou|o c[oó]digo trava|ainda falta)|"
    r"previs[aã]o leve|por que acontece|"
    r"os \d+ (?:pontos|ajustes)|ajustes?|fechamento|[uú]ltimo check|"
    r"hora de escrever|bora\b|opa\b|massa\b|perfeito\b|excelente\b|"
    r"boa pergunta|mandou bem|vamos validar|pr[oó]ximo passo|resumo r[aá]pido|item \d+\b"
    r")",
    re.IGNORECASE,
)
_SHELL_NOISE_RE = re.compile(
    r"(?:^PS\s+[A-Z]:|Mode\s+LastWriteTime|Cargo\.toml|^[d-][a-z-]{4,5}\s+\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
_GREETING_TEXT_RE = re.compile(
    r"^(?:oi\b|ol[aá]\b|bom te ver|mandou bem|boa(?:[!.,\s]|$)|perfeito(?:[!.,\s]|$)|"
    r"bora\b|excelente(?:[!.,\s]|$)|show(?:[!.,\s]|$)|beleza(?:[!.,\s]|$)|tudo bem)",
    re.IGNORECASE,
)


def _clean_concept_heading(raw: str) -> str:
    cleaned = _DECORATIVE_EMOJI_RE.sub("", (raw or "").strip())
    cleaned = re.sub(r"^\d+[\.)]\s*", "", cleaned.strip())
    cleaned = cleaned.strip("*_•—:- \t")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned.count("`") % 2 == 1:
        last_bt = cleaned.rfind("`")
        if last_bt != -1:
            before = cleaned[:last_bt].rstrip(" ,;:-(")
            after = cleaned[last_bt + 1 :].strip()
            if before and (not after or len(after) <= 40):
                cleaned = before
            else:
                cleaned = cleaned.replace("`", "")
    return cleaned.strip("*_ \t")


def _is_clean_concept_heading(heading: str) -> bool:
    if not heading or len(heading) < 4 or len(heading) > 100:
        return False
    if _CONVERSATIONAL_CONCEPT_RE.match(heading):
        return False
    if _SHELL_NOISE_RE.search(heading):
        return False
    if _GREETING_TEXT_RE.match(heading):
        return False
    if not any(ch.isalpha() for ch in heading):
        return False
    if heading.endswith("?") or heading.endswith("!"):
        return False
    return True


def _strip_subitem_prefix(title: str) -> str:
    cleaned = _DECORATIVE_EMOJI_RE.sub("", (title or "").strip())
    cleaned = re.sub(r"^\d+(?:\.\d+)*\s*[·:.\-–—]\s*", "", cleaned).strip()
    return cleaned or title.strip()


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

    def study_dir_path(self, slug: str) -> Path:
        """Absolute study directory (validated slug)."""
        return self._study_dir(slug)

    def read_study_meta(self, slug: str) -> dict[str, Any]:
        return self._read_study_meta(slug)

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
        course_dir = sdir / "course"
        if course_dir.is_dir():
            for course_name in ("chunks.jsonl", "manifest.json"):
                manifest.append(_file_info(sdir, f"course/{course_name}", name=f"course/{course_name}"))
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
            progression_mode=meta.get("progression_mode", "linear_strict"),
            counts=_compute_counts(items),
            due_reviews_count=self.get_review_queue(slug).due_count,
            attempts_count=self._count_attempts(slug),
            updated_at=meta["updated_at"],
        )

    def _resolve_domain_profile(self, req: StudyCreateRequest) -> str:
        raw = req.domain_profile
        if isinstance(raw, str) and raw.strip() and raw.strip() != "auto":
            return raw.strip()
        resolved = infer_domain_profile(
            title=req.title.strip(),
            goal=req.topic_description,
            explicit=req.domain_profile,
            kind=req.kind,
        )
        return resolved.strip() or "general"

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

        resolved_domain_profile = self._resolve_domain_profile(req)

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
            "domain_profile": resolved_domain_profile,
            "research_mode": req.research_mode,
            "created_at": now,
            "updated_at": now,
            "active_item_id": active_item_id,
            "active_subitem_id": active_subitem_id,
            "ai_stage": "probing",
            "roadmap_origin": resolved_origin,
            "progression_mode": "linear_strict",
            "unlocked_subitem_ids": _seed_unlocked_ids(roadmap_items),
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

    def _apply_curriculum_state(self, detail: StudyDetail) -> StudyDetail:
        """Enrich subtopics with derived lock/session fields (never persisted)."""
        states = compute_curriculum_state(detail)
        for item in detail.roadmap_items:
            for sub in item.subitems:
                state = states.get(sub.id)
                if not state:
                    continue
                sub.lock_state = state["lock_state"]  # type: ignore[assignment]
                sub.lock_reason = str(state.get("lock_reason") or "")
                sub.session_id = str(state.get("session_id") or session_id_for_subitem(sub.id))
        return detail

    def _normalize_active_frontier(self, detail: StudyDetail, meta: dict[str, Any]) -> bool:
        """Move a stale pointer (mastered / locked / dangling) onto the unlocked frontier."""
        units = iter_curriculum_units(detail)
        if not units:
            return False
        states = compute_curriculum_state(detail)

        frontier: tuple[RoadmapItem, RoadmapSubitem | None] | None = None
        for item, sub in units:
            if frontier is None and _unit_status(item, sub) != "mastered":
                frontier = (item, sub)

        probe_id = detail.active_subitem_id or detail.active_item_id
        probe_state = states.get(probe_id or "")
        active_item = next(
            (it for it in detail.roadmap_items if it.id == detail.active_item_id), None
        )
        if (
            detail.active_subitem_id is None
            and active_item is not None
            and not active_item.subitems
            and (states.get(active_item.id) or {}).get("lock_state") != "locked"
        ):
            # Flat steps have only an item-level pointer, moved by advance_frontier;
            # a read must never steal the learner's focus.
            return False
        if probe_state is not None:
            needs_move = probe_state.get("lock_state") in ("locked", "mastered")
        else:
            # Dangling pointer, or an item-level pointer on a step that has subitems.
            needs_move = True

        if frontier is None:
            # Everything mastered: only repair a dangling pointer.
            if not needs_move:
                return False
            target_item, target_sub = units[-1]
        else:
            frontier_unit_id = frontier[1].id if frontier[1] is not None else frontier[0].id
            frontier_state = (states.get(frontier_unit_id) or {}).get("lock_state")
            if frontier_state == "locked":
                # Frontier is gated behind a pending module coding challenge:
                # never move the active pointer onto a locked unit.
                if probe_state is not None and probe_state.get("lock_state") != "locked":
                    return False
                last_unlocked = next(
                    (
                        (it, sub)
                        for it, sub in reversed(units)
                        if (states.get(sub.id if sub is not None else it.id) or {}).get("lock_state") != "locked"
                    ),
                    None,
                )
                if last_unlocked is None:
                    return False
                target_item, target_sub = last_unlocked
            else:
                if (
                    needs_move
                    and frontier[1] is None
                    and detail.active_subitem_id is not None
                    and probe_state is not None
                    and probe_state.get("lock_state") != "locked"
                ):
                    # Frontier is a flat step but the pointer is a valid subitem: keep
                    # the learner's subitem focus (explicit advancement moves it).
                    needs_move = False
                if not needs_move:
                    return False
                target_item, target_sub = frontier

        new_item_id = target_item.id
        new_sub_id = target_sub.id if target_sub is not None else None
        detail.active_item_id = new_item_id
        detail.active_subitem_id = new_sub_id
        if meta.get("active_item_id") == new_item_id and meta.get("active_subitem_id") == new_sub_id:
            return False
        meta["active_item_id"] = new_item_id
        meta["active_subitem_id"] = new_sub_id
        return True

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
        meta_dirty = False

        # Course modules declare a domain profile per module in course/manifest.json.
        if meta.get("kind") == "course":
            module_profiles = self.course_module_profiles(slug)
            for item in items:
                override = module_profiles.get(item.id)
                if override:
                    item.module_profile = override  # type: ignore[assignment]

        if "unlocked_subitem_ids" not in meta:
            meta["unlocked_subitem_ids"] = _seed_unlocked_ids(items)
            meta_dirty = True

        # Legacy studies that never resolved a real profile get one inferred once.
        if not meta.get("domain_profile") or meta.get("domain_profile") == "general":
            inferred = infer_domain_profile(
                title=str(meta.get("title", "")),
                goal=str(meta.get("topic_description", "")),
                kind=str(meta.get("kind", "free_topic")),
            )
            if inferred and inferred != "general":
                meta["domain_profile"] = inferred
                meta_dirty = True

        detail = StudyDetail(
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
            progression_mode=meta.get("progression_mode", "linear_strict"),
            unlocked_subitem_ids=[str(unit) for unit in (meta.get("unlocked_subitem_ids") or [])],
            preferred_provider=meta.get("preferred_provider"),
            preferred_model=meta.get("preferred_model"),
            preferred_effort=meta.get("preferred_effort", "medium"),
            tutor_preferences=[
                str(p).strip()
                for p in (meta.get("tutor_preferences") or [])
                if isinstance(p, str) and p.strip()
            ],
            roadmap_items=items,
            roadmap_md=roadmap_md,
            memory_md=memory_md,
            notes_md=notes_md,
            sessions=sessions,
        )
        if is_challenge_eligible(detail):
            for item in detail.roadmap_items:
                item.challenge_summary = compute_module_challenge_summary(self, detail, item)
        if self._normalize_active_frontier(detail, meta):
            meta_dirty = True
        if meta_dirty:
            self._write_study_meta(slug, meta)
        return self._apply_curriculum_state(detail)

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

        if status is not None or active:
            gate_mode = meta.get("progression_mode", "linear_strict")
            if gate_mode != "free":
                gate_study = StudyDetail(
                    slug=slug,
                    title=meta.get("title", ""),
                    kind=meta.get("kind", "free_topic"),
                    domain_profile=meta.get("domain_profile", "general"),
                    progression_mode=gate_mode,
                    active_item_id=meta.get("active_item_id"),
                    active_subitem_id=meta.get("active_subitem_id"),
                    unlocked_subitem_ids=[str(x) for x in (meta.get("unlocked_subitem_ids") or [])],
                    roadmap_items=items,
                )
                if is_challenge_eligible(gate_study):
                    for it in gate_study.roadmap_items:
                        it.challenge_summary = compute_module_challenge_summary(self, gate_study, it)
                allowed, reason = can_access_subitem(gate_study, subitem_id)
                if not allowed:
                    raise PermissionError(reason)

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
        if status == "mastered":
            detail, _, _ = self.advance_frontier(slug, completed_unit_id=subitem_id)
            return detail
        return self.get_study(slug)

    def advance_frontier(
        self, slug: str, *, completed_unit_id: str | None = None
    ) -> tuple[StudyDetail, dict[str, Any] | None, dict[str, Any] | None]:
        """Single frontier-advancement path after any unit becomes ``mastered``.

        Adds the next curriculum unit (subitem or flat step) to the server-owned
        ledger, moves ``active_item_id`` / ``active_subitem_id`` onto it and
        persists ``study.json``. Returns ``(detail, completed_info, unlocked_info)``.
        """
        detail = self.get_study(slug)
        units = iter_curriculum_units(detail)

        completed_info: dict[str, Any] | None = None
        if completed_unit_id:
            for item, sub in units:
                if _unit_identifier(item, sub) == completed_unit_id and _unit_status(item, sub) == "mastered":
                    completed_info = {
                        "id": completed_unit_id,
                        "title": (sub or item).title,
                        "item_id": item.id,
                    }
                    break

        frontier: tuple[RoadmapItem, RoadmapSubitem | None] | None = next(
            ((item, sub) for item, sub in units if _unit_status(item, sub) != "mastered"),
            None,
        )
        if frontier is None:
            return detail, completed_info, None

        frontier_item, frontier_sub = frontier
        frontier_id = _unit_identifier(frontier_item, frontier_sub)
        frontier_sub_id = frontier_sub.id if frontier_sub is not None else None

        meta = self._read_study_meta(slug)
        ledger = [str(x) for x in (meta.get("unlocked_subitem_ids") or [])]

        if (
            completed_info is not None
            and is_challenge_eligible(detail)
            and detail.progression_mode == "linear_strict"
            and frontier_id not in ledger
        ):
            completed_item_id = completed_info.get("item_id")
            if completed_item_id and frontier_item.id != completed_item_id:
                completed_item = next(
                    (it for it in detail.roadmap_items if it.id == completed_item_id),
                    None,
                )
                if (
                    completed_item is not None
                    and completed_item.challenge_summary is not None
                    and completed_item.challenge_summary.status not in ("completed", "skipped")
                ):
                    all_mastered = (
                        all(s.status == "mastered" for s in completed_item.subitems)
                        if completed_item.subitems
                        else completed_item.status == "mastered"
                    )
                    if all_mastered:
                        return detail, completed_info, None

        if frontier_sub is None and frontier_item.status == "not_seen":
            # A flat step becomes the live step as soon as it is unlocked.
            detail = self.patch_roadmap_item(
                slug, frontier_item.id, status="studying", status_origin="observed"
            )
            meta = self._read_study_meta(slug)
            ledger = [str(x) for x in (meta.get("unlocked_subitem_ids") or [])]

        changed = False
        if frontier_id not in ledger:
            ledger.append(frontier_id)
            meta["unlocked_subitem_ids"] = ledger
            changed = True
        if meta.get("active_item_id") != frontier_item.id or meta.get("active_subitem_id") != frontier_sub_id:
            meta["active_item_id"] = frontier_item.id
            meta["active_subitem_id"] = frontier_sub_id
            changed = True
        if changed:
            self._write_study_meta(slug, meta)
            detail = self.get_study(slug)

        unlocked_info = {
            "id": frontier_id,
            "title": (frontier_sub or frontier_item).title,
            "item_id": frontier_item.id,
            "session_id": session_id_for_subitem(frontier_id) if frontier_sub is not None else "",
        }
        return detail, completed_info, unlocked_info

    def unlock_next_module_after_challenge(
        self, slug: str, item_id: str
    ) -> dict[str, Any] | None:
        """Unlock the first unit of the module following ``item_id`` after its challenge is completed or skipped."""
        detail = self.get_study(slug)
        item_idx = next(
            (idx for idx, it in enumerate(detail.roadmap_items) if it.id == item_id),
            None,
        )
        if item_idx is None:
            return None
        current_item = detail.roadmap_items[item_idx]
        if (
            current_item.challenge_summary is None
            or not current_item.challenge_summary.eligible
            or current_item.challenge_summary.status == "locked"
        ):
            raise PermissionError("Conclua os subtópicos do módulo antes de liberar o próximo módulo.")
        if item_idx + 1 >= len(detail.roadmap_items):
            return None

        next_item = detail.roadmap_items[item_idx + 1]
        next_sub = next_item.subitems[0] if next_item.subitems else None
        next_unit_id = next_sub.id if next_sub is not None else next_item.id
        next_sub_id = next_sub.id if next_sub is not None else None

        if next_sub is None and next_item.status == "not_seen":
            self.patch_roadmap_item(
                slug, next_item.id, status="studying", status_origin="observed"
            )

        meta = self._read_study_meta(slug)
        ledger = [str(x) for x in (meta.get("unlocked_subitem_ids") or [])]
        changed = False
        if next_unit_id not in ledger:
            ledger.append(next_unit_id)
            meta["unlocked_subitem_ids"] = ledger
            changed = True
        if (
            meta.get("active_item_id") != next_item.id
            or meta.get("active_subitem_id") != next_sub_id
        ):
            meta["active_item_id"] = next_item.id
            meta["active_subitem_id"] = next_sub_id
            changed = True
        if changed:
            self._write_study_meta(slug, meta)

        return {
            "id": next_unit_id,
            "title": (next_sub or next_item).title,
            "item_id": next_item.id,
            "session_id": session_id_for_subitem(next_unit_id) if next_sub is not None else "",
        }

    # ── V4: Progression Policy, Isolated Subitem Sessions & Placement ────────

    def set_progression_mode(self, slug: str, mode: ProgressionMode) -> StudyDetail:
        meta = self._read_study_meta(slug)
        meta["progression_mode"] = mode
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        return self.get_study(slug)

    def _build_carryover_summary(self, slug: str, subitem_id: str) -> str:
        """Deterministic <=2500 char summary of already mastered subtopics."""
        study = self.get_study(slug)
        flattened = [
            (item, sub) for item in study.roadmap_items for sub in item.subitems
        ]
        target_index = next(
            (i for i, (_, sub) in enumerate(flattened) if sub.id == subitem_id),
            None,
        )
        if target_index is None:
            return ""
        previous_mastered = [
            (item, sub)
            for item, sub in flattened[:target_index]
            if sub.status == "mastered"
        ]
        if not previous_mastered:
            return ""

        try:
            attempts = self.list_attempts(slug, limit=400)
        except Exception:
            attempts = []

        lines: list[str] = ["## O que veio antes", ""]
        for _, prev_sub in previous_mastered[-3:]:
            lines.append(f"- {prev_sub.title}")
            related = [
                attempt
                for attempt in attempts
                if attempt.subitem_id == prev_sub.id and attempt.outcome == "correct"
            ]
            related.sort(key=lambda attempt: attempt.created_at)
            for attempt in related[-2:]:
                met = "; ".join(
                    criterion.criterion
                    for criterion in attempt.rubric_results
                    if criterion.met
                )
                if met:
                    lines.append(f"  - Dominado: {met}")
                elif attempt.tutor_feedback:
                    lines.append(f"  - {attempt.tutor_feedback}")
                elif attempt.task_id:
                    lines.append(f"  - Praticou: {attempt.task_id}")

        notebook_item_id = previous_mastered[-1][0].id
        try:
            notebook = self.get_step_notebook(slug, notebook_item_id).content_md.strip()
        except Exception:
            notebook = ""
        if notebook:
            lines.extend(["", "### Caderno do passo (trecho)", notebook[:600]])

        summary = "\n".join(lines).strip()
        return summary[:2500].rstrip()

    def get_or_create_subitem_session(
        self, slug: str, subitem_id: str
    ) -> SubitemSessionResponse:
        study = self.get_study(slug)
        target_item: RoadmapItem | None = None
        target_sub: RoadmapSubitem | None = None
        for item in study.roadmap_items:
            for sub in item.subitems:
                if sub.id == subitem_id:
                    target_item, target_sub = item, sub
                    break
            if target_sub is not None:
                break
        if target_item is None or target_sub is None:
            raise FileNotFoundError(f"Roadmap subitem not found: {subitem_id}")

        allowed, reason = can_access_subitem(study, subitem_id)
        if not allowed:
            raise PermissionError(reason)

        session_id = session_id_for_subitem(target_sub.id)
        spath = self._session_path(slug, session_id)
        if spath.exists():
            session = self.get_session(slug, session_id)
        else:
            carryover = self._build_carryover_summary(slug, target_sub.id)
            session = SessionRecord(
                id=session_id,
                study_slug=slug,
                ai_stage="explaining",
                messages=[],
                side_messages=[],
                item_id=target_item.id,
                subitem_id=target_sub.id,
                carryover_summary=carryover,
            )
            self.save_session(session, title=f"Aula · {target_sub.title}")

        refreshed = self.get_study(slug)
        refreshed_sub = next(
            (sub for item in refreshed.roadmap_items for sub in item.subitems if sub.id == subitem_id),
            target_sub,
        )
        return SubitemSessionResponse(
            session=session,
            item_id=target_item.id,
            subitem_id=target_sub.id,
            carryover_summary=session.carryover_summary or "",
            lock_state=refreshed_sub.lock_state,
        )

    def _mark_subitem_placed_out(
        self, slug: str, subitem_id: str, evidence_summary: str = ""
    ) -> tuple[StudyDetail, dict[str, Any] | None, dict[str, Any] | None]:
        study = self.get_study(slug)
        target_item: RoadmapItem | None = None
        target_sub: RoadmapSubitem | None = None
        for item in study.roadmap_items:
            for sub in item.subitems:
                if sub.id == subitem_id:
                    target_item, target_sub = item, sub
                    break
            if target_sub is not None:
                break
        if target_item is None or target_sub is None:
            raise FileNotFoundError(f"Roadmap subitem not found: {subitem_id}")

        allowed, reason = can_access_subitem(study, subitem_id)
        if not allowed:
            raise PermissionError(reason)

        evidence = (evidence_summary or "").strip()
        self.append_attempt(
            slug,
            AttemptRecord(
                id=f"att-{uuid4().hex[:8]}",
                study_slug=slug,
                item_id=target_item.id,
                subitem_id=target_sub.id,
                task_id=f"placement-{slugify(target_sub.title)}"[:80],
                task_kind="short_answer",
                prompt_summary="Teste de nivelamento: já domino este subtópico.",
                response_text=evidence[:2000],
                outcome="correct",
                tutor_feedback=(
                    f"Placement: {evidence}"
                    if evidence
                    else "Marcado como dominado por teste de nivelamento (placement)."
                ),
                created_at=utc_now_iso(),
            ),
        )
        self.patch_roadmap_subitem(
            slug,
            target_item.id,
            target_sub.id,
            status="mastered",
            status_origin="observed",
        )
        return self.advance_frontier(slug, completed_unit_id=subitem_id)

    def mark_subitem_placed_out(
        self, slug: str, subitem_id: str, evidence_summary: str = ""
    ) -> StudyDetail:
        detail, _, _ = self._mark_subitem_placed_out(slug, subitem_id, evidence_summary)
        return detail

    def mark_subitem_placed_out_with_transition(
        self, slug: str, subitem_id: str, evidence_summary: str = ""
    ) -> tuple[StudyDetail, dict[str, Any] | None, dict[str, Any] | None]:
        """Placement that reports ``(detail, completed_info, unlocked_info)``.

        Callers that render the unlock banner use this; legacy callers keep
        ``mark_subitem_placed_out``.
        """
        return self._mark_subitem_placed_out(slug, subitem_id, evidence_summary)

    def set_step_subitems(
        self, slug: str, item_id: str, titles: list[str], *, force: bool = False
    ) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        roadmap_md = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))
        parent_item = next((it for it in items if it.id == item_id), None)
        if parent_item is None:
            raise FileNotFoundError(f"Roadmap item not found: {item_id}")

        existing_by_id = {sub.id: sub for sub in parent_item.subitems}
        existing_by_title = {
            _normalize_title(sub.title): sub for sub in parent_item.subitems
        }

        clean_titles: list[str] = []
        seen_titles: set[str] = set()
        for title in titles:
            candidate = (title or "").strip()
            key = _normalize_title(candidate)
            if not candidate or key in seen_titles:
                continue
            seen_titles.add(key)
            clean_titles.append(candidate)

        seen_sub_ids: set[str] = set()
        new_subitems: list[RoadmapSubitem] = []
        matched_ids: set[str] = set()
        for title in clean_titles:
            key = _normalize_title(title)
            match = existing_by_id.get(title) or existing_by_title.get(key)
            if match is not None:
                matched_ids.add(match.id)
                new_subitems.append(
                    RoadmapSubitem(
                        id=match.id,
                        title=title,
                        status="not_seen" if force else match.status,
                    )
                )
                seen_sub_ids.add(match.id)
            else:
                sub_id = _make_safe_subitem_id(item_id, title, seen_sub_ids)
                new_subitems.append(RoadmapSubitem(id=sub_id, title=title, status="not_seen"))

        if not force:
            # Never drop a unit that already carries progress (audit P1-10).
            for old_sub in parent_item.subitems:
                if old_sub.id in matched_ids:
                    continue
                if old_sub.status != "not_seen" and old_sub.id not in seen_sub_ids:
                    new_subitems.append(
                        RoadmapSubitem(id=old_sub.id, title=old_sub.title, status=old_sub.status)
                    )
                    seen_sub_ids.add(old_sub.id)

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
                        out_lines.append(
                            f"  - [{STATUS_TO_SYMBOL[sub.status]}] `{sub.id}` | {sub.title}"
                        )
                    replaced = True
                continue

            out_lines.append(line)
            i += 1

        new_content = "\n".join(out_lines)
        if roadmap_md.endswith("\n") or not new_content.endswith("\n"):
            new_content += "\n"
        roadmap_path.write_text(new_content, encoding="utf-8")

        rebuilt_items = parse_roadmap_md(new_content, meta.get("item_files", {}))
        meta["unlocked_subitem_ids"] = _merge_unlocked_ids(
            meta.get("unlocked_subitem_ids"), rebuilt_items
        )

        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def update_roadmap_md(self, slug: str, content: str, *, force: bool = False) -> StudyDetail:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        roadmap_path = sdir / "roadmap.md"
        previous_md = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""
        previous_items = parse_roadmap_md(previous_md, meta.get("item_files", {}))

        if not force and previous_items and any(
            item.status != "not_seen" or any(sub.status != "not_seen" for sub in item.subitems)
            for item in previous_items
        ):
            content = _merge_roadmap_progress(content, previous_items)

        items = parse_roadmap_md(content, meta.get("item_files", {}))

        if items:
            if meta.get("roadmap_origin") in (None, "", "awaiting_plan"):
                meta["roadmap_origin"] = "approved"
            if not meta.get("active_item_id") or not any(
                it.id == meta.get("active_item_id") for it in items
            ):
                meta["active_item_id"] = items[0].id
            active_item = next(
                (it for it in items if it.id == meta.get("active_item_id")), items[0]
            )
            current_sub_id = meta.get("active_subitem_id")
            if not current_sub_id or not any(
                sub.id == current_sub_id for it in items for sub in it.subitems
            ):
                first_unmastered = next(
                    (sub for sub in active_item.subitems if sub.status != "mastered"),
                    None,
                )
                target_sub = first_unmastered or (
                    active_item.subitems[0] if active_item.subitems else None
                )
                meta["active_subitem_id"] = target_sub.id if target_sub else None
            if all(it.status == "not_seen" for it in items):
                updated_content, ok = update_roadmap_md_status(content, items[0].id, "studying")
                if ok:
                    content = updated_content

        meta["unlocked_subitem_ids"] = _merge_unlocked_ids(
            meta.get("unlocked_subitem_ids"), items
        )
        roadmap_path.write_text(content, encoding="utf-8")
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

    def update_memory_md(self, slug: str, content: str) -> str:
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        content = _trim_memory_md_head(content)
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

    # --- Course artifacts (course/chunks.jsonl + course/manifest.json) ---

    def course_dir(self, slug: str) -> Path:
        return self._study_dir(slug) / "course"

    def load_course_chunks(self, slug: str) -> list[dict[str, Any]]:
        self._read_study_meta(slug)
        path = self.course_dir(slug) / "chunks.jsonl"
        if not path.exists():
            return []
        chunks: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                chunks.append(payload)
        return chunks

    def save_course_chunks(self, slug: str, chunks: list[dict[str, Any]]) -> Path:
        path = self.course_dir(slug) / "chunks.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "".join(json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in chunks)
        path.write_text(body, encoding="utf-8")
        return path

    def read_course_manifest(self, slug: str) -> dict[str, Any] | None:
        path = self.course_dir(slug) / "manifest.json"
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None

    def course_module_profiles(self, slug: str) -> dict[str, str]:
        """Map roadmap item id → domain profile override declared in course/manifest.json."""
        manifest = self.read_course_manifest(slug)
        if not manifest:
            return {}
        overrides: dict[str, str] = {}
        declared = manifest.get("module_profiles")
        if isinstance(declared, dict):
            for item_id, profile in declared.items():
                clean_id = str(item_id or "").strip()
                clean_profile = str(profile or "").strip()
                if clean_id and clean_profile:
                    overrides[clean_id] = clean_profile
        for module in manifest.get("modules") or []:
            if not isinstance(module, dict):
                continue
            item_id = str(module.get("id") or "").strip()
            profile = str(module.get("profile") or "").strip()
            if item_id and profile and item_id not in overrides:
                overrides[item_id] = profile
        return overrides

    def write_course_artifacts(
        self,
        slug: str,
        *,
        roadmap_md: str,
        steps: dict[str, str],
        chunks: list[dict[str, Any]],
        manifest: dict[str, Any],
        extra_meta: dict[str, Any] | None = None,
    ) -> StudyDetail:
        """Replace roadmap/steps/course files and refresh derived study metadata."""
        meta = self._read_study_meta(slug)
        sdir = self._study_dir(slug)
        items = parse_roadmap_md(roadmap_md, meta.get("item_files", {}))

        (sdir / "roadmap.md").write_text(roadmap_md, encoding="utf-8")

        steps_dir = sdir / "steps"
        steps_dir.mkdir(parents=True, exist_ok=True)
        for item_id, content in steps.items():
            _validate_safe_id(item_id, "item_id")
            (steps_dir / f"{item_id}.md").write_text(content, encoding="utf-8")

        self.save_course_chunks(slug, chunks)
        (self.course_dir(slug) / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        meta["item_files"] = {item.id: item.files for item in items if item.files}
        meta["item_status_origins"] = {item.id: "initial" for item in items}
        meta["unlocked_subitem_ids"] = _merge_unlocked_ids(
            meta.get("unlocked_subitem_ids"), items
        )
        meta["active_item_id"] = items[0].id if items else None
        meta["active_subitem_id"] = items[0].subitems[0].id if (items and items[0].subitems) else None
        # Course roadmaps are generated/imported already approved: the UI must not
        # show the plan-approval gate for them.
        meta["roadmap_origin"] = "course_builder"
        for key, value in (extra_meta or {}).items():
            meta[key] = value
        meta["updated_at"] = utc_now_iso()
        self._write_study_meta(slug, meta)
        self.rebuild_knowledge_graph(slug)
        return self.get_study(slug)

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
        learned_cards = self.list_learned_cards(slug)
        cards_by_step: dict[str, list[LearnedCard]] = {}
        for card in learned_cards:
            cards_by_step.setdefault(card.step_id, []).append(card)

        for item in items:
            spath = self._step_path(slug, item.id)
            raw_concepts: list[str] = []
            evidence_count = 0
            if spath.exists():
                raw_concepts, evidence_count = _extract_step_concepts_and_evidence(spath.read_text(encoding="utf-8"))
            concepts = [
                cleaned
                for raw_c in raw_concepts
                for cleaned in [_clean_concept_heading(raw_c)]
                if _is_clean_concept_heading(cleaned)
            ]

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

            step_cards = cards_by_step.get(item.id, [])
            card_concept_norms: set[str] = set()
            for card in step_cards:
                card_concept_norms.add(slugify(card.concept))
                concept_slug = slugify(card.concept)[:48]
                concept_id = f"concept-{slugify(card.subitem_id)[:24]}-{concept_slug}"[:64]
                if concept_id in seen_node_ids:
                    concept_id = f"concept-{item.id}-{concept_slug}"[:64]
                if concept_id not in seen_node_ids:
                    seen_node_ids.add(concept_id)
                    parent_ref = card.subitem_id if card.subitem_id in seen_node_ids else item.id
                    nodes.append(
                        KnowledgeNode(
                            id=concept_id,
                            label=card.concept,
                            kind="concept",
                            step_id=item.id,
                            parent_id=parent_ref,
                            status="mastered",
                            status_origin="observed",
                            evidence_count=max(1, len(card.evidence_attempt_ids)),
                            one_liner=card.one_liner,
                            mental_model=card.mental_model,
                            example=card.example,
                            example_language=card.example_language,
                            gotcha=card.gotcha,
                            tags=list(card.tags),
                        )
                    )
                    edges.append(KnowledgeEdge(from_id=parent_ref, to_id=concept_id, relation="parte de"))

            for concept_text in concepts:
                concept_slug = slugify(concept_text)[:48]
                if not concept_slug or concept_slug in card_concept_norms:
                    continue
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

    # --- LearnedCards (learned_cards.json) & Study Cheatsheet ---

    def _learned_cards_path(self, slug: str) -> Path:
        return self._study_dir(slug) / "learned_cards.json"

    def list_learned_cards(self, slug: str) -> list[LearnedCard]:
        self._read_study_meta(slug)
        cpath = self._learned_cards_path(slug)
        if not cpath.exists():
            return []
        try:
            raw = json.loads(cpath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(raw, list):
            return []
        cards: list[LearnedCard] = []
        for entry in raw:
            if isinstance(entry, dict):
                try:
                    cards.append(LearnedCard.model_validate(entry))
                except Exception:
                    continue
        return cards

    def _write_learned_cards(self, slug: str, cards: list[LearnedCard]) -> None:
        cpath = self._learned_cards_path(slug)
        tmp = cpath.with_name(f"learned_cards.json.tmp.{uuid4().hex[:8]}")
        payload = [card.model_dump(mode="json") for card in cards]
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, cpath)

    def _upsert_learned_card_in_list(
        self,
        existing: list[LearnedCard],
        card: LearnedCard,
    ) -> list[LearnedCard]:
        key = (card.subitem_id, slugify(card.concept))
        out = list(existing)
        for idx, cur in enumerate(out):
            if (cur.subitem_id, slugify(cur.concept)) == key:
                merged_ev = list(dict.fromkeys([*cur.evidence_attempt_ids, *card.evidence_attempt_ids]))
                prefer_new = card.source in ("takeaway_block", "drill_pass", "manual") or cur.source == "fallback"
                updated = LearnedCard(
                    id=cur.id,
                    subitem_id=cur.subitem_id,
                    step_id=card.step_id or cur.step_id,
                    concept=card.concept if prefer_new and card.concept else cur.concept,
                    one_liner=card.one_liner if (prefer_new and card.one_liner) or not cur.one_liner else cur.one_liner,
                    mental_model=card.mental_model or cur.mental_model,
                    example=card.example or cur.example,
                    example_language=card.example_language or cur.example_language,
                    gotcha=card.gotcha or cur.gotcha,
                    tags=card.tags or cur.tags,
                    source=card.source if prefer_new else cur.source,
                    mastered_at=cur.mastered_at or card.mastered_at or utc_now_iso(),
                    evidence_attempt_ids=merged_ev,
                )
                out[idx] = updated
                return out
        out.append(card)
        return out

    def apply_takeaway_blocks(
        self,
        slug: str,
        assistant_text: str,
        item_id: str | None = None,
        subitem_id: str | None = None,
        source: LearnedCardSource = "takeaway_block",
        evidence_attempt_ids: list[str] | None = None,
    ) -> list[LearnedCard]:
        parsed_blocks = parse_takeaway_blocks(assistant_text)
        if not parsed_blocks:
            return []

        study = self.get_study(slug)
        resolved_sub_id = subitem_id or study.active_subitem_id or ""
        resolved_item_id = item_id or study.active_item_id or ""
        if resolved_sub_id and not resolved_item_id:
            for it in study.roadmap_items:
                if any(sub.id == resolved_sub_id for sub in it.subitems):
                    resolved_item_id = it.id
                    break
        if not resolved_item_id and study.roadmap_items:
            resolved_item_id = study.roadmap_items[0].id
        if not resolved_sub_id and resolved_item_id:
            parent_item = next((it for it in study.roadmap_items if it.id == resolved_item_id), None)
            if parent_item and parent_item.subitems:
                resolved_sub_id = parent_item.subitems[0].id

        cards = self.list_learned_cards(slug)
        upserted: list[LearnedCard] = []
        now_iso = utc_now_iso()
        ev_ids = list(evidence_attempt_ids or [])

        for block in parsed_blocks:
            concept = block.get("concept", "").strip() or "Conceito"
            one_liner = block.get("one_liner", "").strip() or concept
            card_id = f"card-{slugify(resolved_sub_id or resolved_item_id)[:24]}-{slugify(concept)[:32]}"[:64]
            card = LearnedCard(
                id=card_id,
                subitem_id=resolved_sub_id,
                step_id=resolved_item_id,
                concept=concept,
                one_liner=one_liner,
                mental_model=block.get("mental_model", "").strip(),
                example=block.get("example", "").strip(),
                example_language=block.get("example_language", "").strip(),
                gotcha=block.get("gotcha", "").strip(),
                tags=list(block.get("tags") or []),
                source=source,
                mastered_at=now_iso,
                evidence_attempt_ids=ev_ids,
            )
            cards = self._upsert_learned_card_in_list(cards, card)
            upserted.append(card)

        self._write_learned_cards(slug, cards)
        self.rebuild_knowledge_graph(slug)
        return upserted

    def _synthesize_fallback_card(
        self,
        study: StudyDetail,
        item: RoadmapItem,
        sub: RoadmapSubitem,
        attempts: list[AttemptRecord],
        step_concepts: list[str] | None = None,
        attempt_id: str = "",
    ) -> LearnedCard:
        concept = _strip_subitem_prefix(sub.title)
        sub_attempts = [
            att
            for att in attempts
            if att.item_id == item.id and att.subitem_id in (sub.id, None) and att.outcome == "correct"
        ]
        if attempt_id:
            exact = [att for att in attempts if att.id == attempt_id]
            if exact:
                sub_attempts = exact + [a for a in sub_attempts if a.id != attempt_id]

        met_criteria: list[str] = []
        example = ""
        example_language = ""
        evidence_ids: list[str] = [attempt_id] if attempt_id else []

        for att in sub_attempts:
            if att.id and att.id not in evidence_ids:
                evidence_ids.append(att.id)
            for res in att.rubric_results:
                crit = (res.criterion or "").strip()
                if res.met and crit and _is_clean_concept_heading(crit) and crit not in met_criteria:
                    met_criteria.append(crit)
            if not example and (att.response_text or "").strip():
                resp = att.response_text.strip()
                if "```" in resp:
                    fence_m = re.search(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", resp, re.DOTALL)
                    if fence_m:
                        example_language = fence_m.group(1).strip().lower()
                        example = fence_m.group(2).strip()[:400]
                elif att.task_kind in ("code_full", "code_drill", "debug_drill", "parsons"):
                    example = resp[:400]

        clean_concepts = [
            c for c in (step_concepts or [])
            if _is_clean_concept_heading(_clean_concept_heading(c))
        ]
        if met_criteria:
            one_liner = "; ".join(met_criteria[:2])
        elif clean_concepts:
            one_liner = f"Conceito dominado em {item.title}: {clean_concepts[0]}."
        else:
            one_liner = f"Domínio verificado em {concept} ({item.title})."

        card_id = f"card-{slugify(sub.id)[:24]}-{slugify(concept)[:32]}"[:64]
        return LearnedCard(
            id=card_id,
            subitem_id=sub.id,
            step_id=item.id,
            concept=concept,
            one_liner=one_liner,
            mental_model="",
            example=example,
            example_language=example_language,
            gotcha="",
            tags=[],
            source="fallback",
            mastered_at=utc_now_iso(),
            evidence_attempt_ids=[eid for eid in evidence_ids if eid],
        )

    def ensure_fallback_learned_card(
        self,
        slug: str,
        item_id: str,
        subitem_id: str,
        attempt_id: str = "",
    ) -> LearnedCard | None:
        cards = self.list_learned_cards(slug)
        if any(c.subitem_id == subitem_id for c in cards):
            return None

        study = self.get_study(slug)
        item = next((it for it in study.roadmap_items if it.id == item_id), None)
        if item is None:
            return None
        sub = next((s for s in item.subitems if s.id == subitem_id), None)
        if sub is None:
            return None

        attempts = self.list_attempts(slug, item_id=item_id, limit=30)
        spath = self._step_path(slug, item_id)
        step_concepts: list[str] = []
        if spath.exists():
            raw_c, _ = _extract_step_concepts_and_evidence(spath.read_text(encoding="utf-8"))
            step_concepts = [
                cleaned
                for rc in raw_c
                for cleaned in [_clean_concept_heading(rc)]
                if _is_clean_concept_heading(cleaned)
            ]

        card = self._synthesize_fallback_card(
            study=study,
            item=item,
            sub=sub,
            attempts=attempts,
            step_concepts=step_concepts,
            attempt_id=attempt_id,
        )
        cards = self._upsert_learned_card_in_list(cards, card)
        self._write_learned_cards(slug, cards)
        self.rebuild_knowledge_graph(slug)
        return card

    def get_study_cheatsheet(self, slug: str) -> StudyCheatsheetResponse:
        study = self.get_study(slug)
        persisted = self.list_learned_cards(slug)
        cards_by_sub: dict[str, list[LearnedCard]] = {}
        for card in persisted:
            cards_by_sub.setdefault(card.subitem_id, []).append(card)

        all_attempts: list[AttemptRecord] | None = None
        modules: list[CheatsheetModule] = []
        total_cards = 0
        mastered_subtopics = 0
        total_subtopics = 0

        for item in study.roadmap_items:
            subtopics: list[CheatsheetSubtopic] = []
            step_concepts: list[str] | None = None
            item_mastered = 0

            for sub in item.subitems:
                total_subtopics += 1
                if sub.status == "mastered":
                    item_mastered += 1
                    mastered_subtopics += 1

                sub_cards = list(cards_by_sub.get(sub.id, []))
                if not sub_cards and sub.status == "mastered":
                    if all_attempts is None:
                        all_attempts = self.list_attempts(slug, limit=200)
                    if step_concepts is None:
                        spath = self._step_path(slug, item.id)
                        if spath.exists():
                            raw_c, _ = _extract_step_concepts_and_evidence(spath.read_text(encoding="utf-8"))
                            step_concepts = [
                                cleaned
                                for rc in raw_c
                                for cleaned in [_clean_concept_heading(rc)]
                                if _is_clean_concept_heading(cleaned)
                            ]
                        else:
                            step_concepts = []
                    sub_cards = [
                        self._synthesize_fallback_card(
                            study=study,
                            item=item,
                            sub=sub,
                            attempts=all_attempts,
                            step_concepts=step_concepts,
                        )
                    ]

                total_cards += len(sub_cards)
                subtopics.append(
                    CheatsheetSubtopic(
                        subitem_id=sub.id,
                        title=sub.title,
                        status=sub.status,
                        cards=sub_cards,
                    )
                )

            modules.append(
                CheatsheetModule(
                    step_id=item.id,
                    title=item.title,
                    status=item.status,
                    mastered_count=item_mastered,
                    total_count=len(item.subitems),
                    subtopics=subtopics,
                )
            )

        return StudyCheatsheetResponse(
            study_slug=study.slug,
            study_title=study.title,
            domain_profile=study.domain_profile,
            total_cards=total_cards,
            mastered_subtopics=mastered_subtopics,
            total_subtopics=total_subtopics,
            generated_at=utc_now_iso(),
            modules=modules,
        )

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

    def _rebuild_review_queue_from_attempts(
        self, slug: str, attempts: list[AttemptRecord], study: StudyDetail
    ) -> list[ReviewItem]:
        """Recompute SM-2 state from scratch for the deduplicated attempt history."""
        from app.services.review_scheduler import compute_next_review

        state: dict[tuple[str, str | None], dict[str, Any]] = {}
        for attempt in attempts:
            if attempt.outcome not in ("correct", "partial", "incorrect") or not attempt.item_id:
                continue
            key = (attempt.item_id, attempt.subitem_id)
            previous = state.get(key)
            interval, ease, repetitions, due_at, reason = compute_next_review(
                outcome=attempt.outcome,  # type: ignore[arg-type]
                hints_used=attempt.hints_used,
                prev_interval_days=previous["interval_days"] if previous else 1,
                prev_ease=previous["ease"] if previous else 2.3,
                prev_repetitions=previous["repetitions"] if previous else 0,
                now=_parse_utc(attempt.created_at) or datetime.now(timezone.utc),
            )
            state[key] = {
                "interval_days": interval,
                "ease": ease,
                "repetitions": repetitions,
                "due_at": due_at,
                "reason": reason,
                "last_reviewed_at": attempt.created_at,
                "last_outcome": attempt.outcome,
            }

        items: list[ReviewItem] = []
        for index, ((item_id, subitem_id), payload) in enumerate(state.items(), start=1):
            item = next((it for it in study.roadmap_items if it.id == item_id), None)
            title = item.title if item else item_id
            if item is not None and subitem_id:
                sub = next((s for s in item.subitems if s.id == subitem_id), None)
                if sub is not None:
                    title = f"{item.title} — {sub.title}"
            items.append(
                ReviewItem(
                    id=f"rev-legacy-{index:03d}",
                    study_slug=slug,
                    item_id=item_id,
                    subitem_id=subitem_id,
                    title=title,
                    **payload,
                )
            )
        return items

    def repair_legacy_study_data(self, slug: str) -> dict[str, Any]:
        """Idempotently repair a study written by pre-lock/legacy code paths.

        - deduplicates legacy ``(quiz + empty short_answer eval)`` pairs,
        - reattributes positional ``quiz-<step>-<sub>-*`` attempts,
        - rebuilds ``review_queue.json`` from the deduplicated history,
        - normalizes ``domain_profile``, ``unlocked_subitem_ids`` and the active pointer.
        """
        self._read_study_meta(slug)
        study = self.get_study(slug)
        path = self._attempts_path(slug)

        records: list[AttemptRecord] = []
        if path.exists():
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line:
                    continue
                try:
                    records.append(AttemptRecord.model_validate_json(line))
                except Exception:
                    continue

        deduped: list[AttemptRecord] = []
        duplicates_removed = 0
        for attempt in records:
            if deduped and _is_legacy_quiz_echo(deduped[-1], attempt):
                previous = deduped[-1]
                deduped[-1] = previous.model_copy(
                    update={
                        "rubric_results": attempt.rubric_results or previous.rubric_results,
                        "tutor_feedback": attempt.tutor_feedback or previous.tutor_feedback,
                        "response_text": previous.response_text or attempt.response_text,
                        "task_id": previous.task_id or attempt.task_id,
                    }
                )
                duplicates_removed += 1
                continue
            deduped.append(attempt)

        reattributed = 0
        for index, attempt in enumerate(deduped):
            if not attempt.task_id:
                continue
            expected_item, expected_sub = _expected_unit_for_task_id(study, attempt.task_id)
            if expected_item is None or expected_sub is None:
                continue
            if attempt.item_id == expected_item.id and attempt.subitem_id == expected_sub.id:
                continue
            deduped[index] = attempt.model_copy(
                update={"item_id": expected_item.id, "subitem_id": expected_sub.id}
            )
            reattributed += 1

        payload = "\n".join(record.model_dump_json() for record in deduped)
        if path.exists() or deduped:
            path.write_text((payload + "\n") if payload else "", encoding="utf-8")

        review_items = self._rebuild_review_queue_from_attempts(slug, deduped, study)
        self.save_review_items(slug, review_items)

        meta = self._read_study_meta(slug)
        if not meta.get("domain_profile") or meta.get("domain_profile") == "general":
            inferred = infer_domain_profile(
                title=str(meta.get("title", "")),
                goal=str(meta.get("topic_description", "")),
                kind=str(meta.get("kind", "free_topic")),
            )
            if inferred:
                meta["domain_profile"] = inferred
        meta["unlocked_subitem_ids"] = _merge_unlocked_ids(
            meta.get("unlocked_subitem_ids"), study.roadmap_items
        )
        self._write_study_meta(slug, meta)
        detail = self.get_study(slug)
        self.rebuild_knowledge_graph(slug)

        return {
            "slug": slug,
            "attempts_kept": len(deduped),
            "duplicates_removed": duplicates_removed,
            "reattributed": reattributed,
            "review_items": len(review_items),
            "domain_profile": detail.domain_profile,
            "active_item_id": detail.active_item_id,
            "active_subitem_id": detail.active_subitem_id,
            "unlocked_subitem_ids": list(detail.unlocked_subitem_ids),
        }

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


_TAKEAWAY_BLOCK_RE = re.compile(
    r"^[ \t]*:::takeaway\s*\r?\n(.*?)\r?\n[ \t]*:::[ \t]*$",
    re.MULTILINE | re.DOTALL,
)


def parse_takeaway_blocks(text: str) -> list[dict[str, Any]]:
    """Parse ``:::takeaway`` blocks into structured card dicts.

    Supports YAML-style block scalars (``|`` / ``|-``) for ``example``/``code_snippet``,
    single-line key:value fields, and ``tags: [a, b]`` or bullet lists.
    """
    if not text:
        return []

    results: list[dict[str, Any]] = []
    alias_to_canonical = {
        "concept": "concept",
        "topic": "concept",
        "one_liner": "one_liner",
        "one-liner": "one_liner",
        "summary": "one_liner",
        "resumo": "one_liner",
        "mental_model": "mental_model",
        "example": "example",
        "code_snippet": "example",
        "snippet": "example",
        "code": "example",
        "example_language": "example_language",
        "language": "example_language",
        "gotcha": "gotcha",
        "armadilha": "gotcha",
        "tags": "tags",
    }
    known_keys = set(alias_to_canonical.keys())

    for match in _TAKEAWAY_BLOCK_RE.finditer(text):
        raw_block = match.group(1)
        lines = raw_block.splitlines()
        parsed: dict[str, Any] = {
            "concept": "",
            "one_liner": "",
            "mental_model": "",
            "example": "",
            "example_language": "",
            "gotcha": "",
            "tags": [],
        }
        i = 0
        while i < len(lines):
            raw_line = lines[i]
            stripped = raw_line.strip()
            if not stripped:
                i += 1
                continue
            if ":" not in stripped:
                i += 1
                continue

            k, v = stripped.split(":", 1)
            key = k.strip().lower()
            if key not in known_keys:
                i += 1
                continue
            canonical = alias_to_canonical[key]
            val = v.strip()

            if canonical != "tags" and val in ("|", "|-", "|+", ">", ">-", ">+"):
                is_folded = val.startswith(">")
                block_lines: list[str] = []
                i += 1
                base_indent: int | None = None
                while i < len(lines):
                    nxt = lines[i]
                    nxt_stripped = nxt.strip()
                    if nxt_stripped and not nxt[0].isspace() and ":" in nxt_stripped:
                        maybe_k = nxt_stripped.split(":", 1)[0].strip().lower()
                        if maybe_k in known_keys:
                            break
                    if nxt_stripped:
                        indent = len(nxt) - len(nxt.lstrip(" \t"))
                        if base_indent is None:
                            base_indent = indent
                        block_lines.append(nxt[base_indent:] if len(nxt) >= base_indent else nxt_stripped)
                    else:
                        block_lines.append("")
                    i += 1
                while block_lines and not block_lines[-1].strip():
                    block_lines.pop()
                if is_folded:
                    joined = " ".join(ln.strip() for ln in block_lines if ln.strip()).strip()
                else:
                    joined = "\n".join(block_lines).strip()
                if canonical == "concept":
                    joined = _clean_concept_heading(joined) or joined
                parsed[canonical] = joined
                continue

            if canonical == "tags":
                if val.startswith("[") and val.endswith("]"):
                    inner = val[1:-1]
                    parsed["tags"] = [
                        t.strip().strip('"').strip("'")
                        for t in inner.split(",")
                        if t.strip().strip('"').strip("'")
                    ]
                elif val:
                    parsed["tags"] = [
                        t.strip().strip('"').strip("'")
                        for t in val.split(",")
                        if t.strip().strip('"').strip("'")
                    ]
                else:
                    tags_list: list[str] = []
                    i += 1
                    while i < len(lines):
                        nxt_st = lines[i].strip()
                        if nxt_st.startswith("- "):
                            tag_val = nxt_st[2:].strip().strip('"').strip("'")
                            if tag_val:
                                tags_list.append(tag_val)
                            i += 1
                        else:
                            break
                    parsed["tags"] = tags_list
                    continue
                i += 1
                continue

            clean_val = val.strip().strip('"').strip("'")
            if canonical == "concept":
                clean_val = _clean_concept_heading(clean_val) or clean_val
            parsed[canonical] = clean_val
            i += 1

        if parsed["concept"] or parsed["one_liner"]:
            results.append(parsed)

    return results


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
    scoped_subitem_id: str | None = None,
) -> str | None:
    """Apply ``:::progress`` study/practice signals to the scoped subitem only.

    The tutor may only move the *current* subtopic between ``studying`` and
    ``practicing``. ``next_subitem`` is ignored (the server owns advancement),
    ``status: mastered`` is ignored (mastery needs real attempt evidence), and
    an already ``mastered`` subitem is never downgraded (e.g., when ``:::eval``
    and ``:::progress`` appear in the same turn). A locked subitem can never be
    touched (audit P0-1).
    """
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

        sub_ref = fields.get("subitem", "").strip()
        raw_status = fields.get("status", "").strip().lower()
        if raw_status not in ("studying", "practicing"):
            continue

        target_sub = _resolve_subitem(active_item.subitems, sub_ref) if sub_ref else None
        if target_sub is None:
            continue
        if scoped_subitem_id is not None and target_sub.id != scoped_subitem_id:
            continue
        if target_sub.status == "mastered":
            continue
        allowed, _ = can_access_subitem(study, target_sub.id)
        if not allowed:
            continue
        if target_sub.status == raw_status:
            continue

        study = storage.patch_roadmap_subitem(
            slug,
            active_item_id,
            target_sub.id,
            status=raw_status,  # type: ignore[arg-type]
            status_origin="observed",
        )
        active_item = next((it for it in study.roadmap_items if it.id == active_item_id), active_item)

    return study.active_subitem_id


_PREFERENCE_BLOCK_RE = re.compile(r"^[ \t]*:::preference\s*\r?\n(.*?)\r?\n[ \t]*:::[ \t]*$", re.MULTILINE | re.DOTALL)
MAX_TUTOR_PREFERENCES = 15
MAX_TUTOR_PREFERENCE_CHARS = 280


def apply_preference_blocks(
    storage: StorageService,
    slug: str,
    full_text: str,
) -> list[str]:
    """Persist ``:::preference`` blocks emitted by the tutor into study.json.

    Allows the student to adjust the tutor's teaching style for all upcoming
    subtopics of a study via normal chat, without touching application code.
    """
    if not full_text:
        return []
    matches = list(_PREFERENCE_BLOCK_RE.finditer(full_text))
    if not matches:
        return []

    meta = storage._read_study_meta(slug)
    current: list[str] = [
        str(p).strip()
        for p in (meta.get("tutor_preferences") or [])
        if isinstance(p, str) and p.strip()
    ]
    changed = False
    added: list[str] = []

    for m in matches:
        block = m.group(1)
        action = "add"
        rule = ""
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if ":" in line:
                k, v = line.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip('"').strip("'")
                if key == "action" and val.lower() in ("add", "remove", "clear"):
                    action = val.lower()
                elif key in ("rule", "preference", "text", "instruction"):
                    rule = val
            elif not rule:
                rule = line

        rule = re.sub(r"\s+", " ", rule).strip()[:MAX_TUTOR_PREFERENCE_CHARS]
        if action == "clear":
            if current:
                current = []
                changed = True
            continue
        if not rule:
            continue
        if action == "remove":
            lowered = rule.lower()
            next_list = [p for p in current if p.lower() != lowered and lowered not in p.lower()]
            if len(next_list) != len(current):
                current = next_list
                changed = True
            continue
        # action == "add"
        if not any(p.lower() == rule.lower() for p in current):
            current.append(rule)
            if len(current) > MAX_TUTOR_PREFERENCES:
                current = current[-MAX_TUTOR_PREFERENCES:]
            added.append(rule)
            changed = True

    if changed:
        meta["tutor_preferences"] = current
        meta["updated_at"] = utc_now_iso()
        storage._write_study_meta(slug, meta)
    return added


_PLACEHOLDER_CRITERIA = {
    "",
    "nenhum crítico",
    "nenhum critico",
    "nenhum",
    "none",
    "n/a",
    "na",
    "-",
    "—",
}


def _is_placeholder_criterion(text: str) -> bool:
    cleaned = re.sub(r"[`*_\[\]()]", "", (text or "").strip())
    return re.sub(r"\s+", " ", cleaned).strip().lower() in _PLACEHOLDER_CRITERIA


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
            if item and not _is_placeholder_criterion(item):
                fields[current_list_key].append(item)
            continue
        if ":" in stripped:
            key, val = stripped.split(":", 1)
            k = key.strip().lower()
            v = val.strip()
            if k in ("criteria_met", "criteria_missing"):
                current_list_key = k
                if v and not _is_placeholder_criterion(v):
                    fields[k].append(v)
            else:
                current_list_key = None
                if k in fields:
                    fields[k] = v
    return fields


_POSITIONAL_TASK_ID_RE = re.compile(r"^quiz[-_]?\d+$", re.IGNORECASE)


def _is_positional_task_id(task_id: str) -> bool:
    """True for auto ids the frontend invents (``quiz-0``, ``quiz_3``, empty).

    ``QuizCard`` submits the visual block position while the tutor's ``:::eval``
    emits a semantic id, so positional ids must never block enrichment.
    """
    clean = (task_id or "").strip()
    return not clean or _POSITIONAL_TASK_ID_RE.match(clean) is not None


def _find_recent_unscored_quiz(
    attempts: list[AttemptRecord],
    *,
    task_id: str,
    active_item_id: str | None,
    active_subitem_id: str | None,
) -> AttemptRecord | None:
    now = datetime.now(timezone.utc)
    for attempt in attempts[:_QUIZ_ENRICH_SCAN]:
        if attempt.task_kind != "quiz" or attempt.outcome == "pending":
            continue
        if attempt.rubric_results:
            continue
        if (
            task_id
            and attempt.task_id
            and not _is_positional_task_id(attempt.task_id)
            and attempt.task_id != task_id
        ):
            continue
        if active_item_id and attempt.item_id not in (None, active_item_id):
            continue
        if active_subitem_id and attempt.subitem_id not in (None, active_subitem_id):
            continue
        created = _parse_utc(attempt.created_at)
        if created is not None and (now - created).total_seconds() > _QUIZ_ENRICH_WINDOW_SECONDS:
            continue
        return attempt
    return None


def apply_eval_blocks(
    storage: StorageService,
    slug: str,
    full_text: str,
    active_item_id: str | None = None,
    active_subitem_id: str | None = None,
    user_response_text: str = "",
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
    learner_response = (user_response_text or "").strip()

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
            rubric_results.append(RubricCriterionResult(criterion=crit, met=False, note=""))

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

        previous_same_task = next(
            (
                a
                for a in attempts
                if task_id
                and a.task_id == task_id
                and (not active_item_id or a.item_id in (None, active_item_id))
            ),
            None,
        )
        recent_quiz = _find_recent_unscored_quiz(
            attempts,
            task_id=task_id,
            active_item_id=active_item_id,
            active_subitem_id=active_subitem_id,
        )
        schedule_review = True

        if pending_target is not None:
            update_fields: dict[str, Any] = {
                "outcome": outcome,
                "rubric_results": rubric_results,
                "tutor_feedback": feedback_summary,
            }
            if learner_response and not pending_target.response_text:
                update_fields["response_text"] = learner_response
            if task_id and not pending_target.task_id:
                update_fields["task_id"] = task_id
            if active_item_id and not pending_target.item_id:
                update_fields["item_id"] = active_item_id
            if active_subitem_id and not pending_target.subitem_id:
                update_fields["subitem_id"] = active_subitem_id
            attempt = storage.update_attempt(slug, pending_target.id, **update_fields)
        elif recent_quiz is not None:
            update_fields = {
                "outcome": outcome,
                "rubric_results": rubric_results,
                "tutor_feedback": feedback_summary,
            }
            if task_id and (
                not recent_quiz.task_id or _is_positional_task_id(recent_quiz.task_id)
            ) and recent_quiz.task_id != task_id:
                update_fields["task_id"] = task_id
            if active_item_id and not recent_quiz.item_id:
                update_fields["item_id"] = active_item_id
            if active_subitem_id and not recent_quiz.subitem_id:
                update_fields["subitem_id"] = active_subitem_id
            attempt = storage.update_attempt(slug, recent_quiz.id, **update_fields)
            schedule_review = False
        else:
            revision_number = 1
            if task_id:
                revision_number = (
                    max((a.revision_number for a in attempts if a.task_id == task_id), default=0) + 1
                )
            inherited = previous_same_task
            attempt = storage.append_attempt(
                slug,
                AttemptRecord(
                    id=f"att-{uuid4().hex[:8]}",
                    study_slug=slug,
                    item_id=active_item_id,
                    subitem_id=active_subitem_id,
                    task_id=task_id,
                    task_kind=inherited.task_kind if inherited else "short_answer",
                    prompt_summary=(
                        inherited.prompt_summary
                        if inherited and inherited.prompt_summary
                        else feedback_summary[:180]
                    ),
                    response_text=learner_response,
                    revision_number=revision_number,
                    outcome=outcome,  # type: ignore[arg-type]
                    rubric_results=rubric_results,
                    question_title=inherited.question_title if inherited else "",
                    question_text=inherited.question_text if inherited else "",
                    question_language=inherited.question_language if inherited else "",
                    quiz_options=list(inherited.quiz_options) if inherited else [],
                    correct_answer=inherited.correct_answer if inherited else "",
                    quiz_explanation=inherited.quiz_explanation if inherited else "",
                    tutor_feedback=feedback_summary,
                    created_at=utc_now_iso(),
                ),
            )

        if schedule_review:
            schedule_after_attempt(storage, slug, attempt)

        # Auto-advance only through the server-owned frontier: a locked unit can
        # never be mastered by an LLM-issued :::eval block (audit P0-1e).
        next_action = str(parsed.get("next_action") or "").strip().lower()
        target_item_id = attempt.item_id or active_item_id
        target_sub_id = attempt.subitem_id or active_subitem_id
        if outcome == "correct" and next_action == "advance" and target_item_id:
            try:
                cur_study = storage.get_study(slug)
                if target_sub_id:
                    item, sub = next(
                        (
                            (it, s)
                            for it in cur_study.roadmap_items
                            for s in it.subitems
                            if s.id == target_sub_id
                        ),
                        (None, None),
                    )
                    if item is not None and sub is not None:
                        allowed, _ = can_access_subitem(cur_study, target_sub_id)
                        if allowed and sub.status != "mastered":
                            storage.patch_roadmap_subitem(
                                slug,
                                item.id,
                                sub.id,
                                status="mastered",
                                status_origin="observed",
                            )
                else:
                    flat_item = next(
                        (it for it in cur_study.roadmap_items if it.id == target_item_id),
                        None,
                    )
                    if flat_item is not None and not flat_item.subitems:
                        state = compute_curriculum_state(cur_study).get(target_item_id) or {}
                        if state.get("lock_state") != "locked" and flat_item.status != "mastered":
                            storage.patch_roadmap_item(
                                slug,
                                flat_item.id,
                                status="mastered",
                                status_origin="observed",
                            )
                            storage.advance_frontier(slug, completed_unit_id=flat_item.id)
            except Exception:
                pass

        applied_any = True
        last_attempt = attempt

    return applied_any, last_attempt
