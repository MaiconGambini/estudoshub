from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from app.schemas import DomainStatus, RoadmapItem, SessionRecord, StudyDetail
from app.services.secret_store import get_secret_store
from app.services.storage import StorageService

MAX_JOURNEY_SUMMARY_CHARS = 600
_STATUS_RANK: dict[DomainStatus, int] = {
    "not_seen": 0,
    "studying": 1,
    "practicing": 2,
    "mastered": 3,
}


def _today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _redact(text: str) -> str:
    """Scrub secrets before any memory/step note is written to disk."""
    if not text:
        return text
    try:
        return get_secret_store().redact_text(text)
    except Exception:
        return text


def _normalize_obs(text: str) -> str:
    stripped = re.sub(r"^\[?\d{4}-\d{2}-\d{2}\]?\s*[-:]?\s*", "", text.strip())
    return re.sub(r"\s+", " ", stripped).strip().lower()


def _extract_json_payload(raw: str) -> dict[str, Any] | None:
    if not raw.strip():
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL)
    candidate = fenced.group(1) if fenced else raw
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(candidate[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


_HEADING_RE = re.compile(r"^#{2,3}\s+(.+)$")
_FENCE_LINE_RE = re.compile(r"^\s*```([a-zA-Z0-9_+-]*)\s*$")
_DECORATIVE_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF\uFE00-\uFE0F\u200D]+"
)
_CONVERSATIONAL_HEADING_RE = re.compile(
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
_GREETING_LINE_RE = re.compile(
    r"^(?:oi\b|ol[aá]\b|bom te ver|mandou bem|boa(?:[!.,\s]|$)|perfeito(?:[!.,\s]|$)|"
    r"bora\b|excelente(?:[!.,\s]|$)|show(?:[!.,\s]|$)|beleza(?:[!.,\s]|$)|tudo bem)",
    re.IGNORECASE,
)
_IGNORED_EXAMPLE_LANGS = {"mermaid", "json", "pt-br", "pt", "markdown", "md", "text", "txt"}


def _strip_directive_blocks(text: str) -> str:
    """Remove :::quiz / :::checkpoint / :::task / :::eval / :::progress blocks before parsing prose or code."""
    out: list[str] = []
    in_directive = False
    for ln in text.splitlines():
        st = ln.strip()
        if st.startswith(":::"):
            if st == ":::" and in_directive:
                in_directive = False
            elif st != ":::":
                in_directive = True
            continue
        if not in_directive:
            out.append(ln)
    return "\n".join(out)


def _balance_backticks(text: str) -> str:
    """Strip any trailing unbalanced backtick fragment so headings never end mid-code."""
    if text.count("`") % 2 == 1:
        last_bt = text.rfind("`")
        if last_bt != -1:
            # If the unbalanced backtick is near the end, drop the incomplete code span
            before = text[:last_bt].rstrip(" ,;:-(")
            after = text[last_bt + 1 :].strip()
            if before and (not after or len(after) <= 40):
                return before
            return text.replace("`", "")
    return text


def _safe_truncate_heading(text: str, max_len: int = 100) -> str:
    clean = re.sub(r"\s+", " ", text.strip())
    if len(clean) <= max_len:
        return _balance_backticks(clean)
    cut = clean[:max_len]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:-(")
    return _balance_backticks(cut)


def _clean_heading_text(raw: str) -> str:
    cleaned = _DECORATIVE_EMOJI_RE.sub("", raw.strip())
    cleaned = re.sub(r"^\d+[\.)]\s*", "", cleaned.strip())
    cleaned = cleaned.strip("*_•—:- \t")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _balance_backticks(cleaned)
    return cleaned.strip("*_ \t")


def _is_conceptual_heading(heading: str) -> bool:
    if not heading or len(heading) < 4 or len(heading) > 100:
        return False
    if _CONVERSATIONAL_HEADING_RE.match(heading):
        return False
    if _SHELL_NOISE_RE.search(heading):
        return False
    if not any(ch.isalpha() for ch in heading):
        return False
    if heading.endswith("?") or heading.endswith("!"):
        return False
    return True


def _extract_clean_code_examples(text: str) -> list[str]:
    """Extract only well-formed code fences outside directive blocks."""
    cleaned = _strip_directive_blocks(text)
    examples: list[str] = []
    in_fence = False
    fence_lang = ""
    buf: list[str] = []

    for ln in cleaned.splitlines():
        m = _FENCE_LINE_RE.match(ln)
        if m:
            if not in_fence:
                in_fence = True
                fence_lang = m.group(1).strip().lower()
                buf = []
            else:
                in_fence = False
                code_body = "\n".join(buf).strip()
                if (
                    code_body
                    and len(code_body) <= 400
                    and fence_lang not in _IGNORED_EXAMPLE_LANGS
                    and ":::" not in code_body
                    and "```" not in code_body
                ):
                    if "\n" not in code_body:
                        examples.append(f"`{code_body}`")
                    else:
                        examples.append(f"```{fence_lang}\n{code_body}\n```")
                fence_lang = ""
                buf = []
            continue
        if in_fence:
            buf.append(ln)
    return examples


def _truncate_word(text: str, max_len: int) -> str:
    clean = re.sub(r"\s+", " ", text.strip())
    if len(clean) <= max_len:
        return clean
    cut = clean[: max_len - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-(") + "…"


def _clean_attempt_summary(text: str, max_len: int = 150) -> str:
    if not text:
        return ""
    cleaned = _strip_directive_blocks(text)
    cleaned = re.sub(r"```.*?```", "", cleaned, flags=re.DOTALL)
    # Remove trailing unclosed code fence fragments (e.g. truncated prompt_summary ending with ```rust ...)
    cleaned = re.sub(r"```.*$", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"^\[Tentativa[^\]]*\]\s*", "", cleaned.strip())
    cleaned = cleaned.lstrip("|").strip()
    return _truncate_word(cleaned, max_len)


def _dedupe_preserve_order(items: list[str], limit: int | None = None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = item.strip()
        if not clean:
            continue
        norm = _normalize_obs(clean)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(clean)
        if limit is not None and len(out) >= limit:
            break
    return out


def _draft_backed_by_correct_attempt(
    msg: Any,
    next_ts: str,
    attempts: list[Any],
) -> bool:
    """True when the learner's draft on this turn produced a correct attempt."""
    start = str(getattr(msg, "created_at", "") or "")
    if not start:
        return False
    for attempt in attempts:
        if getattr(attempt, "outcome", "") != "correct":
            continue
        created = str(getattr(attempt, "created_at", "") or "")
        if not created or created < start:
            continue
        if next_ts and created >= next_ts:
            continue
        return True
    return False


def _resolve_session_focus(
    study: StudyDetail, session: SessionRecord
) -> tuple[str | None, str | None, RoadmapItem | None]:
    """Item/subitem this session is about; global pointer only for legacy ``default``."""
    item_id = session.item_id or (study.active_item_id if session.id == "default" else None)
    subitem_id = session.subitem_id or (
        study.active_subitem_id if session.id == "default" else None
    )
    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None and (session.id == "default" or not item_id):
        item = next((it for it in study.roadmap_items if it.id == study.active_item_id), None)
        if item is not None:
            item_id = item.id
            subitem_id = subitem_id or study.active_subitem_id
    return item_id, subitem_id, item


_FOCUS_TERM_RE = re.compile(
    r"\b[A-Z][\w]*(?:-[A-Z0-9][\w]*)+(?:\s+[A-Z][\w-]*)*"
    r"|\b[A-Z][\w]*(?:\s+[A-Z][\w-]*)+"
)


def _extract_focus_concept(text: str, max_len: int = 80) -> str:
    """Pull the salient technical term from a learner message without echoing terminal/shell noise."""
    cleaned = _strip_directive_blocks(text or "")
    cleaned = re.sub(r"```.*?```", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"```.*$", "", cleaned, flags=re.DOTALL)
    non_shell_lines = [
        ln for ln in cleaned.splitlines()
        if ln.strip() and not _SHELL_NOISE_RE.search(ln.strip())
    ]
    filtered = "\n".join(non_shell_lines)
    for match in _FOCUS_TERM_RE.finditer(filtered):
        candidate = re.sub(r"\s+", " ", match.group(0)).strip(" .,:;!?")
        if (
            len(candidate) >= 3
            and any(ch.isalpha() for ch in candidate)
            and not _SHELL_NOISE_RE.search(candidate)
            and not _CONVERSATIONAL_HEADING_RE.match(candidate)
        ):
            return candidate[:max_len]
    return ""


def _heuristic_observe(
    study: StudyDetail,
    session: SessionRecord,
    attempts: list[Any] | None = None,
) -> dict[str, Any]:
    messages = session.messages[-12:]
    if not messages and not attempts:
        return {
            "journey_summary": "",
            "observations": [],
            "notes": [],
            "step_concepts": [],
            "step_examples": [],
            "step_hits": [],
            "step_doubts": [],
            "recommended_status": None,
        }

    user_msgs = [m for m in messages if m.role == "user"]
    assistant_msgs = [m for m in messages if m.role == "assistant"]
    attempt_list = list(attempts or [])
    user_indices = [i for i, m in enumerate(messages) if m.role == "user"]
    _, _, active_item = _resolve_session_focus(study, session)
    topic_label = active_item.title if active_item else study.title

    observations: list[str] = []
    notes: list[str] = []
    step_concepts: list[str] = []
    step_examples: list[str] = []
    step_hits: list[str] = []
    step_doubts: list[str] = []

    for pos, umsg_index in enumerate(user_indices):
        umsg = messages[umsg_index]
        clean_u = re.sub(r"\s+", " ", umsg.content.strip())
        u_lower = clean_u.lower()
        u_preview = (clean_u[:157] + "...") if len(clean_u) > 160 else clean_u

        if "acertei o quiz" in u_lower:
            step_hits.append(f"Acertou quiz: {u_preview}")
        if "errei o quiz" in u_lower:
            step_doubts.append(f"Errou quiz: {u_preview}")

        if umsg.thinking_draft.strip():
            next_ts = (
                str(getattr(messages[user_indices[pos + 1]], "created_at", "") or "")
                if pos + 1 < len(user_indices)
                else ""
            )
            if not _draft_backed_by_correct_attempt(umsg, next_ts, attempt_list):
                draft_preview = re.sub(r"\s+", " ", umsg.thinking_draft.strip())[:140]
                step_doubts.append(f"Raciocínio/dúvida: {draft_preview}")

    if user_msgs:
        focus_concept = _extract_focus_concept(user_msgs[-1].content)
        if focus_concept:
            observations.append(f"Conceito em foco ({topic_label}): {focus_concept}")
        if user_msgs[-1].thinking_draft.strip():
            draft_preview = re.sub(r"\s+", " ", user_msgs[-1].thinking_draft.strip())[:120]
            observations.append(f"Registrou rascunho de raciocínio próprio: {draft_preview}")

    for att in attempt_list:
        if getattr(att, "task_kind", "") == "quiz":
            continue
        att_label = att.task_id or att.task_kind
        rubric = getattr(att, "rubric_results", None) or []
        met_items = [r.criterion.strip() for r in rubric if getattr(r, "met", False) and getattr(r, "criterion", "").strip()]
        missed_criteria: list[str] = []
        missed_notes: list[str] = []
        seen_notes: set[str] = set()
        for r in rubric:
            if not getattr(r, "met", True):
                crit = getattr(r, "criterion", "").strip()
                note = getattr(r, "note", "").strip()
                if crit:
                    missed_criteria.append(crit)
                if note and note.lower() != crit.lower():
                    norm_note = re.sub(r"\s+", " ", note).lower()
                    if norm_note not in seen_notes:
                        seen_notes.add(norm_note)
                        missed_notes.append(_truncate_word(note, 130))

        def _format_miss_detail() -> str:
            parts: list[str] = []
            if missed_criteria:
                parts.append("; ".join(missed_criteria[:2]))
            if missed_notes:
                parts.append(f"Obs.: {missed_notes[0]}")
            return " — ".join(parts)

        clean_prompt = _clean_attempt_summary(getattr(att, "prompt_summary", "") or "", max_len=140)
        if att.outcome == "correct":
            detail = "; ".join(met_items[:2]) if met_items else clean_prompt
            suffix = f": {detail}" if detail else ""
            step_hits.append(f"Tentativa correta ({att_label}, v{att.revision_number}){suffix}")
        elif att.outcome == "partial":
            if met_items:
                step_hits.append(f"Avanço parcial ({att_label}, v{att.revision_number}): {'; '.join(met_items[:2])}")
            miss_detail = _format_miss_detail() or clean_prompt
            if miss_detail:
                step_doubts.append(f"Ajustar ({att_label}, v{att.revision_number}): {miss_detail}")
        elif att.outcome == "incorrect":
            miss_detail = _format_miss_detail() or clean_prompt
            suffix = f": {miss_detail}" if miss_detail else ""
            step_doubts.append(f"Tentativa incorreta ({att_label}, v{att.revision_number}){suffix}")

    has_quiz_or_checkpoint = any(
        ":::quiz" in m.content or ":::checkpoint" in m.content or ":::task" in m.content for m in assistant_msgs
    )
    has_real_attempts = any(getattr(a, "outcome", "pending") != "pending" for a in (attempts or []))
    recommended_status: DomainStatus | None = None
    if study.ai_stage == "practicing" or has_real_attempts or (has_quiz_or_checkpoint and len(user_msgs) >= 2):
        recommended_status = "practicing"
        observations.append(f"Praticou verificação ativa em `{topic_label}`.")
    elif user_msgs:
        recommended_status = "studying"

    for amsg in assistant_msgs:
        prose_only = _strip_directive_blocks(amsg.content)
        in_code = False
        for ln in prose_only.splitlines():
            st = ln.strip()
            if _FENCE_LINE_RE.match(st):
                in_code = not in_code
                continue
            if in_code:
                continue
            hm = _HEADING_RE.match(st)
            if hm:
                heading_text = _clean_heading_text(hm.group(1))
                if _is_conceptual_heading(heading_text):
                    step_concepts.append(_safe_truncate_heading(heading_text, 100))

        step_examples.extend(_extract_clean_code_examples(amsg.content))

    if assistant_msgs:
        prose_last = _strip_directive_blocks(assistant_msgs[-1].content)
        first_line = ""
        in_code_last = False
        for ln in prose_last.splitlines():
            st = ln.strip()
            if _FENCE_LINE_RE.match(st):
                in_code_last = not in_code_last
                continue
            if in_code_last or not st:
                continue
            if _SHELL_NOISE_RE.search(st):
                continue
            cand = _DECORATIVE_EMOJI_RE.sub("", st.strip("#* -")).strip()
            if not cand or len(cand) < 4:
                continue
            if _GREETING_LINE_RE.match(cand) or _CONVERSATIONAL_HEADING_RE.match(cand):
                continue
            first_line = cand
            break
        if first_line:
            notes.append(f"**{topic_label}:** {_safe_truncate_heading(first_line, 180)}")

    if step_concepts:
        observations.append(
            f"Estudou conceitos de `{topic_label}`: {'; '.join(step_concepts[:3])}"
        )

    summary = f"Estudo `{study.title}` — tópico atual: {topic_label} ({len(session.messages)} mensagens na sessão)."
    return {
        "journey_summary": summary[:MAX_JOURNEY_SUMMARY_CHARS],
        "observations": _dedupe_preserve_order(observations),
        "notes": _dedupe_preserve_order(notes),
        "step_concepts": _dedupe_preserve_order(step_concepts, limit=8),
        "step_examples": _dedupe_preserve_order(step_examples, limit=3),
        "step_hits": _dedupe_preserve_order(step_hits, limit=8),
        "step_doubts": _dedupe_preserve_order(step_doubts, limit=8),
        "recommended_status": recommended_status,
    }


def _merge_memory_md(
    existing_md: str,
    study_title: str,
    journey_summary: str,
    new_observations: list[str],
    today: str,
) -> tuple[str, int]:
    existing_obs: list[str] = []
    seen_norm: set[str] = set()
    existing_summary = ""

    lines = existing_md.splitlines()
    section = ""
    summary_lines: list[str] = []
    extra_sections: list[str] = []
    in_extra = False
    skipped_title = False

    for line in lines:
        stripped = line.strip()
        if not skipped_title and stripped.startswith("# ") and not section and not in_extra:
            header_body = stripped[2:].strip().lower()
            if header_body.startswith("memória observacional") or header_body.startswith("memoria observacional"):
                skipped_title = True
                continue
            # Custom H1 header authored by the user: preserve as custom section
            skipped_title = True
            section = ""
            in_extra = True
            extra_sections.append(line)
            continue
        if stripped.startswith("# ") and not stripped.startswith("## "):
            # Additional manual H1 section anywhere in file: preserve verbatim
            section = ""
            in_extra = True
            extra_sections.append(line)
            continue
        if stripped.startswith("## "):
            heading_lower = stripped[3:].strip().lower()
            if heading_lower.startswith("resumo da jornada") or heading_lower.startswith("observações atômicas") or heading_lower.startswith("observacoes atomicas"):
                section = heading_lower
                in_extra = False
                continue
            section = ""
            in_extra = True
            extra_sections.append(line)
            continue
        if in_extra:
            extra_sections.append(line)
        elif section.startswith("resumo da jornada"):
            if stripped:
                summary_lines.append(stripped)
        elif section.startswith("observações atômicas") or section.startswith("observacoes atomicas"):
            if line.startswith("- "):
                obs_body = line[2:].strip()
                existing_obs.append(obs_body)
                seen_norm.add(_normalize_obs(obs_body))
            elif stripped:
                # Preserve nested bullets or custom prose inside observations
                if existing_obs and line[:1] in (" ", "\t"):
                    existing_obs[-1] = f"{existing_obs[-1]}\n{line}"
                else:
                    extra_sections.append(line)
        elif stripped:
            extra_sections.append(line)

    if not existing_summary and summary_lines:
        existing_summary = " ".join(summary_lines)

    final_summary = (journey_summary.strip() or existing_summary or f"Início da jornada em {study_title}.")
    if len(final_summary) > MAX_JOURNEY_SUMMARY_CHARS:
        final_summary = final_summary[: MAX_JOURNEY_SUMMARY_CHARS - 3].rstrip() + "..."

    added = 0
    for raw_obs in new_observations:
        clean = raw_obs.strip()
        if not clean:
            continue
        norm = _normalize_obs(clean)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        if not re.match(r"^\[?\d{4}-\d{2}-\d{2}\]?", clean):
            clean = f"[{today}] {clean}"
        existing_obs.append(clean)
        added += 1

    out_lines = [
        f"# Memória Observacional — {study_title}",
        "",
        "## Resumo da Jornada",
        final_summary,
        "",
        "## Observações Atômicas",
    ]
    for obs in existing_obs:
        out_lines.append(f"- {obs}")
    if extra_sections:
        out_lines.append("")
        out_lines.extend(extra_sections)
    out_lines.append("")
    return "\n".join(out_lines), added


def _merge_notes_md(existing_notes: str, new_notes: list[str]) -> str:
    clean_existing = existing_notes.rstrip()
    existing_norm = {
        re.sub(r"\s+", " ", ln.lstrip("-* ").strip().lower())
        for ln in clean_existing.splitlines()
        if ln.strip()
    }

    to_add: list[str] = []
    for note in new_notes:
        clean = note.strip()
        if not clean:
            continue
        norm = re.sub(r"\s+", " ", clean.lstrip("-* ").lower())
        if norm in existing_norm:
            continue
        existing_norm.add(norm)
        to_add.append(f"- {clean}" if not clean.startswith("- ") else clean)

    if not to_add:
        return existing_notes

    if "## Conceitos Consolidados" not in clean_existing:
        return f"{clean_existing}\n\n## Conceitos Consolidados\n" + "\n".join(to_add) + "\n"
    return f"{clean_existing}\n" + "\n".join(to_add) + "\n"


def _append_bullets_to_section(
    markdown: str,
    section_heading: str,
    new_items: list[str],
) -> str:
    if not new_items:
        return markdown

    lines = markdown.splitlines()
    heading_idx: int | None = None
    next_heading_idx: int = len(lines)

    for idx, line in enumerate(lines):
        if line.strip().lower() == section_heading.lower():
            heading_idx = idx
            for j in range(idx + 1, len(lines)):
                if lines[j].strip().startswith("## "):
                    next_heading_idx = j
                    break
            break

    if heading_idx is None:
        lines.extend(["", section_heading, ""])
        heading_idx = len(lines) - 2
        next_heading_idx = len(lines)

    existing_norm = {
        _normalize_obs(ln.lstrip("-* ").strip())
        for ln in lines[heading_idx + 1 : next_heading_idx]
        if ln.strip()
    }

    to_insert: list[str] = []
    for item in new_items:
        clean = item.strip()
        if not clean:
            continue
        norm = _normalize_obs(clean)
        if not norm or norm in existing_norm:
            continue
        existing_norm.add(norm)
        to_insert.append(clean if clean.startswith("- ") else f"- {clean}")

    if not to_insert:
        return markdown

    insert_at = next_heading_idx
    while insert_at > heading_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1

    updated_lines = lines[:insert_at] + to_insert + lines[insert_at:]
    return "\n".join(updated_lines).rstrip() + "\n"


def _append_examples_to_section(
    markdown: str,
    section_heading: str,
    examples: list[str],
) -> str:
    if not examples:
        return markdown

    lines = markdown.splitlines()
    heading_idx: int | None = None
    next_heading_idx: int = len(lines)

    for idx, line in enumerate(lines):
        if line.strip().lower() == section_heading.lower():
            heading_idx = idx
            for j in range(idx + 1, len(lines)):
                if lines[j].strip().startswith("## "):
                    next_heading_idx = j
                    break
            break

    if heading_idx is None:
        lines.extend(["", section_heading, ""])
        heading_idx = len(lines) - 2
        next_heading_idx = len(lines)

    existing_block = "\n".join(lines[heading_idx + 1 : next_heading_idx])
    existing_norm = re.sub(r"\s+", " ", existing_block).strip().lower()

    to_insert: list[str] = []
    for ex in examples:
        clean = ex.strip()
        if not clean:
            continue
        if clean.startswith("```"):
            norm_ex = re.sub(r"\s+", " ", clean).strip().lower()
            if norm_ex in existing_norm:
                continue
            existing_norm += " " + norm_ex
            to_insert.extend(clean.splitlines())
        else:
            norm_ex = re.sub(r"\s+", " ", clean.lstrip("-* ").strip()).lower()
            if not norm_ex or norm_ex in existing_norm:
                continue
            existing_norm += " " + norm_ex
            to_insert.append(clean if clean.startswith("- ") else f"- {clean}")

    if not to_insert:
        return markdown

    insert_at = next_heading_idx
    while insert_at > heading_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1

    updated_lines = lines[:insert_at] + to_insert + lines[insert_at:]
    return "\n".join(updated_lines).rstrip() + "\n"


def _upsert_review_status_line(
    markdown: str,
    section_heading: str,
    status_line: str,
) -> str:
    """Replace any previous auto-generated review/observation status line in-place instead of spamming bullets."""
    clean = status_line.strip()
    if not clean:
        return markdown
    bullet = clean if clean.startswith("- ") else f"- {clean}"

    lines = markdown.splitlines()
    heading_idx: int | None = None
    next_heading_idx: int = len(lines)

    for idx, line in enumerate(lines):
        if line.strip().lower() == section_heading.lower():
            heading_idx = idx
            for j in range(idx + 1, len(lines)):
                if lines[j].strip().startswith("## "):
                    next_heading_idx = j
                    break
            break

    if heading_idx is None:
        lines.extend(["", section_heading, bullet])
        return "\n".join(lines).rstrip() + "\n"

    kept: list[str] = []
    for ln in lines[heading_idx + 1 : next_heading_idx]:
        low = ln.strip().lower()
        if (
            "observação registrada." in low
            or "observacao registrada." in low
            or low.startswith("- última atualização:")
            or low.startswith("- ultima atualizacao:")
        ):
            continue
        kept.append(ln)

    while kept and not kept[-1].strip():
        kept.pop()
    kept.append(bullet)

    tail = lines[next_heading_idx:]
    updated_lines = lines[: heading_idx + 1] + kept + ([""] if tail else []) + tail
    return "\n".join(updated_lines).rstrip() + "\n"


def _merge_step_notebook(
    existing_md: str,
    *,
    concepts: list[str],
    hits: list[str],
    doubts: list[str],
    evidence_line: str,
    examples: list[str] | None = None,
) -> str:
    updated = existing_md
    updated = _append_bullets_to_section(updated, "## Conceitos Aprendidos", concepts)
    if examples:
        updated = _append_examples_to_section(updated, "## Exemplos Salvos", examples)
    updated = _append_bullets_to_section(updated, "## Prática (Acertos)", hits)
    updated = _append_bullets_to_section(updated, "## Prática (Erros e Dúvidas)", doubts)
    if evidence_line.strip():
        updated = _upsert_review_status_line(updated, "## Evidências e Próxima Revisão", evidence_line)
    return updated


async def observe_study_memory(
    *,
    slug: str,
    storage: StorageService,
    registry: Any,
    session_id: str = "default",
    use_llm: bool = True,
) -> dict[str, Any]:
    study = storage.get_study(slug)
    config = storage.get_config()
    session = storage.get_session(slug, session_id)

    if not session.messages:
        return {
            "memory_md": study.memory_md,
            "notes_md": study.notes_md,
            "observations_added": 0,
            "roadmap_updated": False,
        }

    extracted: dict[str, Any] | None = None
    focus_item_id, focus_subitem_id, focus_item = _resolve_session_focus(study, session)
    if use_llm:
        provider = config.fast_provider or config.primary_provider
        model = config.fast_model or config.primary_model

        try:
            adapter = registry.get(provider)
            if adapter.status().available:
                recent = session.messages[-12:]
                transcript = "\n".join(f"[{m.role}] {m.content[:500]}" for m in recent)
                sys_prompt = (
                    "Você é o observador de memória do EstudosHub. Extraia observações atômicas e limpas sobre o aprendizado do aluno "
                    "e retorne APENAS um JSON válido com as chaves: "
                    "`journey_summary` (string <= 600 chars), `observations` (lista de strings curtas), "
                    "`notes` (lista de conceitos consolidados), "
                    "`step_concepts` (lista de conceitos técnicos reais aprendidos neste passo — NUNCA inclua saudações, 'Sua vez', 'Feedback' ou frases de conversa), "
                    "`step_hits` (lista objetiva de acertos em exercícios/quizzes), "
                    "`step_doubts` (lista objetiva de erros conceituais ou pontos a reforçar — NUNCA copie falas informais do chat ou código bruto), "
                    "`recommended_status` ('studying' | 'practicing' | 'mastered' | null)."
                )
                usr_prompt = (
                    f"Estudo: {study.title} (domínio: {study.domain_profile})\n"
                    f"Tópico ativo: {focus_item_id or 'N/A'} (status atual: {focus_item.status if focus_item else 'N/A'})\n"
                    f"Memória atual:\n{study.memory_md[-1000:]}\n\n"
                    f"Mensagens recentes:\n{transcript}"
                )
                chunks: list[str] = []
                async for ev in adapter.stream_turn(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    model=model,
                    effort="low",
                    cwd=study.source_path or None,
                    timeout_seconds=60.0,
                ):
                    if ev.type == "token":
                        chunks.append(ev.text)
                    elif ev.type == "done" and ev.text and not chunks:
                        chunks.append(ev.text)
                extracted = _extract_json_payload("".join(chunks))
        except Exception:
            extracted = None

    active_attempts = (
        storage.list_attempts(slug, item_id=focus_item_id, limit=40)
        if focus_item_id
        else []
    )
    if focus_subitem_id:
        scoped_attempts = [
            attempt
            for attempt in active_attempts
            if attempt.subitem_id in (None, focus_subitem_id)
        ]
        if scoped_attempts:
            active_attempts = scoped_attempts[:20]
    else:
        active_attempts = active_attempts[:20]
    if extracted is None:
        extracted = _heuristic_observe(study, session, attempts=active_attempts)

    def _as_str_list(val: Any) -> list[str]:
        if not isinstance(val, list):
            return []
        return [str(x).strip() for x in val if isinstance(x, str) and x.strip()]

    today = _today_str()
    raw_summary = extracted.get("journey_summary")
    new_memory_md, observations_added = _merge_memory_md(
        existing_md=study.memory_md,
        study_title=study.title,
        journey_summary=raw_summary if isinstance(raw_summary, str) else "",
        new_observations=_as_str_list(extracted.get("observations")),
        today=today,
    )
    raw_notes = _as_str_list(extracted.get("notes"))
    clean_notes = [
        n
        for n in raw_notes
        if not _GREETING_LINE_RE.match(_DECORATIVE_EMOJI_RE.sub("", n.split(":", 1)[-1]).strip("*_ "))
    ]
    new_notes_md = _merge_notes_md(study.notes_md, clean_notes)

    new_memory_md = _redact(new_memory_md)
    new_notes_md = _redact(new_notes_md)
    storage.update_memory_md(slug, new_memory_md)
    if new_notes_md != study.notes_md:
        storage.update_notes_md(slug, new_notes_md)

    # Enrich the focused step notebook (steps/<item>.md) without overwriting manual notes
    if focus_item_id and any(it.id == focus_item_id for it in study.roadmap_items):
        notebook = storage.get_step_notebook(slug, focus_item_id)
        step_concepts = [
            _safe_truncate_heading(c, 100)
            for raw_c in _as_str_list(extracted.get("step_concepts"))
            for c in [_clean_heading_text(raw_c)]
            if _is_conceptual_heading(c)
        ]
        step_examples = _as_str_list(extracted.get("step_examples"))
        step_hits = _as_str_list(extracted.get("step_hits"))
        step_doubts = _as_str_list(extracted.get("step_doubts"))
        queue = storage.get_review_queue(slug)
        step_review = next(
            (r for r in queue.items if r.item_id == focus_item_id),
            None,
        )
        correct_count = sum(1 for a in active_attempts if a.outcome == "correct")
        total_count = len(active_attempts)
        attempts_part = (
            f" · Tentativas: {correct_count} corretas / {total_count} totais"
            if total_count > 0
            else ""
        )
        next_rev_suffix = (
            f" · Próxima revisão: {step_review.due_at[:10]} ({step_review.interval_days}d)"
            if step_review is not None
            else ""
        )
        evidence_line = f"Última atualização: {today}{attempts_part}{next_rev_suffix}"
        merged_step = _merge_step_notebook(
            notebook.content_md,
            concepts=step_concepts,
            examples=step_examples,
            hits=step_hits,
            doubts=step_doubts,
            evidence_line=evidence_line,
        )
        if merged_step != notebook.content_md:
            storage.update_step_notebook(slug, focus_item_id, _redact(merged_step))

    roadmap_updated = False
    rec_status = extracted.get("recommended_status")
    if focus_item_id and isinstance(rec_status, str) and rec_status in _STATUS_RANK:
        # Guardrail: never promote to 'mastered' without verified student attempt evidence
        has_practice_evidence = storage.has_verified_correct_attempt(
            slug, item_id=focus_item_id
        )
        if rec_status == "mastered" and not has_practice_evidence:
            rec_status = "practicing"

        active_item = next((it for it in study.roadmap_items if it.id == focus_item_id), None)
        if (
            rec_status == "mastered"
            and active_item is not None
            and active_item.subitems
            and any(sub.status != "mastered" for sub in active_item.subitems)
        ):
            # Steps with subitems derive their status from the rollup, never from the observer.
            rec_status = "practicing"

        if active_item and _STATUS_RANK[rec_status] > _STATUS_RANK[active_item.status]:
            storage.patch_roadmap_item(
                slug,
                focus_item_id,
                status=rec_status,
                status_origin="observed",
            )
            roadmap_updated = True

    storage.rebuild_knowledge_graph(slug)

    return {
        "memory_md": new_memory_md,
        "notes_md": new_notes_md,
        "observations_added": observations_added,
        "roadmap_updated": roadmap_updated,
    }


async def observe_session_memory(
    storage: StorageService,
    registry: Any,
    slug: str,
    *,
    session_id: str = "default",
    use_llm: bool = True,
) -> dict[str, Any]:
    return await observe_study_memory(
        slug=slug,
        storage=storage,
        registry=registry,
        session_id=session_id,
        use_llm=use_llm,
    )
