"""Deterministic curriculum rules: adaptive subtopic sizing and progressive lock state.

No persistence happens here. Everything is a pure function over the current study
state so that ``study.json`` / ``roadmap.md`` files from older versions keep working.
The unlock ledger (``StudyDetail.unlocked_subitem_ids``) is the single server-owned
source of truth for what the learner is allowed to open.
"""

from __future__ import annotations

import re
from typing import Any

from app.schemas import RoadmapItem, RoadmapSubitem, StudyDetail

DEFAULT_ROLE = "core"

ROLE_BOUNDS: dict[str, tuple[int, int]] = {
    "setup": (2, 3),
    "intro": (2, 3),
    "bridge": (3, 5),
    "core": (4, 12),
    "capstone": (2, 4),
}

HARD_MAX_SUBTOPICS = 12

_ORDINAL_PREFIX_RE = re.compile(r"^\s*\d+(?:\.\d+)*\s*[·:.\-–—]\s*")
_GENERIC_TITLE_RE = re.compile(
    r"^(?:"
    r"(?:sub\s*t[oó]pico|t[oó]pico|parte|introdu[cç][aã]o|aula|se[cç][aã]o|m[oó]dulo|passo|item)"
    r"\s*(?:n[ºo°]?\s*)?\d*"
    r"|vis[aã]o\s+geral"
    r"|revis[aã]o"
    r"|checkpoint"
    r"|exemplos?\s+guiados?"
    r"|verifica[cç][aã]o\s+pr[aá]tica(?:\s*(?:e|&|/)\s*checkpoint)?"
    r")\s*$",
    re.IGNORECASE,
)
_LEADING_NUMBER_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)")
_STEP_NUMBER_RE = re.compile(r"^\s*0*(\d+)")


def _role_bounds(role: str) -> tuple[int, int]:
    return ROLE_BOUNDS.get((role or DEFAULT_ROLE).strip().lower(), ROLE_BOUNDS[DEFAULT_ROLE])


def render_sizing_rules() -> str:
    """Single prompt-ready rendering of ``ROLE_BOUNDS`` / ``HARD_MAX_SUBTOPICS``.

    Every prompt that asks an LLM for subtopics must use this function so the
    numbers can never diverge again (audit P0-2).
    """
    segments = [
        f"{role} {bounds[0]}–{bounds[1]} subtópicos"
        for role, bounds in ROLE_BOUNDS.items()
    ]
    return ", ".join(segments) + f" (nunca mais de {HARD_MAX_SUBTOPICS} por passo)"


def _is_generic_title(title: str) -> bool:
    raw = (title or "").strip()
    if not raw:
        return True
    stripped = _ORDINAL_PREFIX_RE.sub("", raw).strip()
    if not stripped:
        return True
    return bool(_GENERIC_TITLE_RE.match(stripped))


def validate_step_subtopics(title: str, role: str, subitems: list[str]) -> dict[str, Any]:
    """Validate the number and quality of subtopics for one roadmap step."""
    min_expected, max_expected = _role_bounds(role)
    clean = [item.strip() for item in subitems if isinstance(item, str)]
    count = len(clean)
    warnings: list[str] = []

    for index, item in enumerate(clean, start=1):
        if _is_generic_title(item):
            label = item.strip() or "(vazio)"
            warnings.append(
                f"Subtópico {index} de '{title}' tem título genérico: '{label}'. "
                "Use um objetivo de domínio testável."
            )

    if count < min_expected:
        warnings.append(
            f"'{title}' tem {count} subtópico(s); esperado entre {min_expected} e {max_expected} "
            f"para o papel '{role}'."
        )
    elif count > max_expected:
        warnings.append(
            f"'{title}' tem {count} subtópicos; esperado no máximo {max_expected} para o papel '{role}'."
        )

    split_suggested = count > HARD_MAX_SUBTOPICS
    if split_suggested:
        warnings.append(
            f"'{title}' tem mais de {HARD_MAX_SUBTOPICS} subtópicos: divida o passo em passos menores."
        )

    return {
        "valid": not warnings,
        "warnings": warnings,
        "split_suggested": split_suggested,
        "min_expected": min_expected,
        "max_expected": max_expected,
    }


def session_id_for_subitem(subitem_id: str) -> str:
    """Stable, filesystem-safe session id for an isolated subtopic lesson."""
    return f"sub_{re.sub(r'[^a-zA-Z0-9_-]+', '_', subitem_id or '').strip('_')}"


def _display_label(item_index: int, item: RoadmapItem, sub_index: int, sub: RoadmapSubitem) -> str:
    match = _LEADING_NUMBER_RE.match(sub.title or "")
    if match and "." in match.group(1):
        return match.group(1)
    step_match = _STEP_NUMBER_RE.match(item.title or "")
    step_number = step_match.group(1) if step_match else str(item_index + 1)
    return f"{step_number}.{sub_index + 1}"


def _step_label(item_index: int, item: RoadmapItem) -> str:
    step_match = _STEP_NUMBER_RE.match(item.title or "")
    return step_match.group(1) if step_match else str(item_index + 1)


def _unlocked_ledger(study: StudyDetail) -> set[str]:
    return {
        str(unit_id).strip()
        for unit_id in (getattr(study, "unlocked_subitem_ids", None) or [])
        if str(unit_id).strip()
    }


def _unit_id(item: RoadmapItem, sub: RoadmapSubitem | None) -> str:
    return sub.id if sub is not None else item.id


def iter_curriculum_units(study: StudyDetail) -> list[tuple[RoadmapItem, RoadmapSubitem | None]]:
    """Curriculum order: each subitem, and every flat step (0 subitems) as one unit."""
    units: list[tuple[RoadmapItem, RoadmapSubitem | None]] = []
    for item in study.roadmap_items:
        if item.subitems:
            units.extend((item, sub) for sub in item.subitems)
        else:
            units.append((item, None))
    return units


def _free_state(item: RoadmapItem, sub: RoadmapSubitem | None, study: StudyDetail) -> str:
    status = (sub or item).status
    if status == "mastered":
        return "mastered"
    if sub is not None:
        if status in ("studying", "practicing") or sub.id == study.active_subitem_id:
            return "in_progress"
    elif item.id == study.active_item_id and not study.active_subitem_id:
        return "in_progress"
    return "available"


def compute_curriculum_state(study: StudyDetail) -> dict[str, dict[str, Any]]:
    """Return derived lock state for every unit (subitem or flat step).

    ``linear_strict`` (default): a unit is reachable when it is mastered, when it
    is the first non-mastered unit in curriculum order, or when the server-owned
    ledger (``unlocked_subitem_ids``) lists it. Everything else is locked. Flat
    steps participate so ``1.2 → 2(flat) → 3.1`` blocks ``3.1`` until step 2 is
    mastered (audit P1-5). There is no implicit grandfather rule.
    """
    mode = getattr(study, "progression_mode", "linear_strict") or "linear_strict"
    active_subitem_id = getattr(study, "active_subitem_id", None)
    states: dict[str, dict[str, Any]] = {}

    if mode == "free":
        for item in study.roadmap_items:
            if item.subitems:
                for sub in item.subitems:
                    states[sub.id] = {
                        "lock_state": _free_state(item, sub, study),
                        "lock_reason": "",
                        "session_id": session_id_for_subitem(sub.id),
                    }
            else:
                states[item.id] = {
                    "lock_state": _free_state(item, None, study),
                    "lock_reason": "",
                    "session_id": "",
                }
        return states

    ledger = _unlocked_ledger(study)
    eligible_for_challenge = (
        getattr(study, "domain_profile", "general") == "programming"
        or getattr(study, "kind", "free_topic") == "local_repo"
    )
    seen_unmastered = False
    blocking_label = ""
    for item_index, item in enumerate(study.roadmap_items):
        if not item.subitems:
            step_label = _step_label(item_index, item)
            unit_id = item.id
            if item.status == "mastered":
                lock_state, lock_reason = "mastered", ""
            elif not seen_unmastered:
                seen_unmastered = True
                blocking_label = step_label
                lock_state = (
                    "in_progress"
                    if item.id == study.active_item_id and not active_subitem_id
                    else "available"
                )
                lock_reason = ""
            elif unit_id in ledger:
                lock_state = (
                    "in_progress"
                    if item.id == study.active_item_id and not active_subitem_id
                    else "available"
                )
                lock_reason = ""
            else:
                lock_state = "locked"
                lock_reason = f"Conclua {blocking_label} para desbloquear {step_label}"
            states[unit_id] = {
                "lock_state": lock_state,
                "lock_reason": lock_reason,
                "session_id": "",
            }
        else:
            for sub_index, sub in enumerate(item.subitems):
                label = _display_label(item_index, item, sub_index, sub)
                if sub.status == "mastered":
                    lock_state, lock_reason = "mastered", ""
                elif not seen_unmastered:
                    seen_unmastered = True
                    blocking_label = label
                    lock_state = (
                        "in_progress"
                        if sub.status in ("studying", "practicing") or sub.id == active_subitem_id
                        else "available"
                    )
                    lock_reason = ""
                elif sub.id in ledger:
                    lock_state = (
                        "in_progress"
                        if sub.status in ("studying", "practicing") or sub.id == active_subitem_id
                        else "available"
                    )
                    lock_reason = ""
                else:
                    lock_state = "locked"
                    lock_reason = f"Conclua {blocking_label} para desbloquear {label}"

                states[sub.id] = {
                    "lock_state": lock_state,
                    "lock_reason": lock_reason,
                    "session_id": session_id_for_subitem(sub.id),
                }

        if (
            not seen_unmastered
            and eligible_for_challenge
            and item.challenge_summary is not None
            and item.challenge_summary.status not in ("completed", "skipped")
            and item_index + 1 < len(study.roadmap_items)
        ):
            next_item = study.roadmap_items[item_index + 1]
            first_sub = next_item.subitems[0] if next_item.subitems else None
            first_id = first_sub.id if first_sub is not None else next_item.id
            first_status = first_sub.status if first_sub is not None else next_item.status
            if first_status != "mastered" and first_id not in ledger:
                seen_unmastered = True
                blocking_label = f"(ou pule) o Desafio do Módulo {_step_label(item_index, item)}"
    return states


def _find_unit(
    study: StudyDetail, unit_id: str
) -> tuple[RoadmapItem | None, RoadmapSubitem | None]:
    for item in study.roadmap_items:
        if not item.subitems:
            if item.id == unit_id:
                return item, None
            continue
        for sub in item.subitems:
            if sub.id == unit_id:
                return item, sub
    return None, None


def can_access_subitem(study: StudyDetail, subitem_id: str) -> tuple[bool, str]:
    """Return ``(allowed, reason)`` for opening an isolated subtopic session."""
    item, sub = _find_unit(study, subitem_id)
    if item is None:
        return False, f"Subtópico não encontrado: {subitem_id}"
    if sub is None and item.subitems:
        return False, f"Subtópico não encontrado: {subitem_id}"
    state = compute_curriculum_state(study).get(subitem_id) or {}
    if state.get("lock_state") == "locked":
        return False, str(state.get("lock_reason") or "Subtópico bloqueado")
    return True, ""


def find_next_subitem(
    study: StudyDetail, current_subitem_id: str
) -> tuple[RoadmapItem | None, RoadmapSubitem | None]:
    """Return the next curriculum unit (subitem or flat step) in order, or ``(None, None)``."""
    units = iter_curriculum_units(study)
    for index, (item, sub) in enumerate(units):
        if _unit_id(item, sub) == current_subitem_id:
            if index + 1 < len(units):
                return units[index + 1]
            return None, None
    return None, None
