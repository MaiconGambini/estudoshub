from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from app.schemas import (
    AttemptRecord,
    ReviewItem,
    ReviewQueueResponse,
    SessionSummaryResponse,
)

if TYPE_CHECKING:
    from app.services.storage import StorageService

_PROGRESS_INTERVALS = (1, 3, 7, 14, 30)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def compute_next_review(
    outcome: Literal["correct", "partial", "incorrect"],
    hints_used: int = 0,
    prev_interval_days: int = 1,
    prev_ease: float = 2.3,
    prev_repetitions: int = 0,
    *,
    now: datetime | None = None,
) -> tuple[int, float, int, str, str]:
    """Compute next spaced-repetition interval using a simplified, auditable SM-2 rule."""
    current = now or _utc_now()
    ease = max(1.3, min(2.8, float(prev_ease or 2.3)))
    reps = max(0, int(prev_repetitions or 0))
    hints = max(0, int(hints_used or 0))

    if outcome == "incorrect":
        interval_days = 1
        repetitions = 0
        ease = max(1.3, round(ease - 0.2, 2))
        reason = "Erro na tentativa — revisão agendada para 1 dia."
    elif outcome == "partial" or hints > 0:
        interval_days = 1 if (outcome == "partial" or reps == 0) else 2
        repetitions = reps
        ease = max(1.3, round(ease - 0.05, 2))
        if hints > 0 and outcome == "correct":
            reason = f"Acerto com {hints} dica(s) — reforço curto em {interval_days} dia(s)."
        else:
            reason = f"Acerto parcial — revisão curta em {interval_days} dia(s)."
    else:
        idx = min(reps, len(_PROGRESS_INTERVALS) - 1)
        interval_days = _PROGRESS_INTERVALS[idx]
        repetitions = reps + 1
        ease = min(2.8, round(ease + 0.1, 2))
        reason = f"Acerto independente — próxima revisão em {interval_days} dia(s)."

    due_at_iso = _format_iso(current + timedelta(days=interval_days))
    return interval_days, ease, repetitions, due_at_iso, reason


def is_due(review_item: ReviewItem, now: datetime | None = None) -> bool:
    due_dt = _parse_iso(review_item.due_at)
    if due_dt is None:
        return False
    current = now or _utc_now()
    return due_dt <= current


def _resolve_review_title(storage: StorageService, slug: str, item_id: str, subitem_id: str | None) -> str:
    try:
        study = storage.get_study(slug)
    except Exception:
        return subitem_id or item_id
    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None:
        return subitem_id or item_id
    if subitem_id:
        sub = next((s for s in item.subitems if s.id == subitem_id), None)
        if sub is not None:
            return f"{item.title} — {sub.title}"
    return item.title


def schedule_after_attempt(
    storage: StorageService,
    slug: str,
    attempt: AttemptRecord,
) -> ReviewItem | None:
    if attempt.outcome == "pending" or not attempt.item_id:
        return None

    queue = storage.get_review_queue(slug)
    items = list(queue.items)

    existing_idx = next(
        (
            i
            for i, rev in enumerate(items)
            if rev.item_id == attempt.item_id and rev.subitem_id == attempt.subitem_id
        ),
        None,
    )

    now = _utc_now()
    now_iso = _format_iso(now)
    outcome: Literal["correct", "partial", "incorrect"] = attempt.outcome  # type: ignore[assignment]

    if existing_idx is not None:
        prev = items[existing_idx]
        interval_days, ease, repetitions, due_at_iso, reason = compute_next_review(
            outcome=outcome,
            hints_used=attempt.hints_used,
            prev_interval_days=prev.interval_days,
            prev_ease=prev.ease,
            prev_repetitions=prev.repetitions,
            now=now,
        )
        updated = prev.model_copy(
            update={
                "interval_days": interval_days,
                "ease": ease,
                "repetitions": repetitions,
                "due_at": due_at_iso,
                "last_reviewed_at": now_iso,
                "last_outcome": outcome,
                "reason": reason,
            }
        )
        items[existing_idx] = updated
        target = updated
    else:
        interval_days, ease, repetitions, due_at_iso, reason = compute_next_review(
            outcome=outcome,
            hints_used=attempt.hints_used,
            now=now,
        )
        title = _resolve_review_title(storage, slug, attempt.item_id, attempt.subitem_id)
        target = ReviewItem(
            id=f"rev-{uuid4().hex[:8]}",
            study_slug=slug,
            item_id=attempt.item_id,
            subitem_id=attempt.subitem_id,
            title=title,
            reason=reason,
            interval_days=interval_days,
            ease=ease,
            repetitions=repetitions,
            due_at=due_at_iso,
            last_reviewed_at=now_iso,
            last_outcome=outcome,
        )
        items.append(target)

    storage.save_review_items(slug, items)
    return target


def complete_review(
    storage: StorageService,
    slug: str,
    review_id: str,
    outcome: Literal["correct", "partial", "incorrect"],
    hints_used: int = 0,
) -> ReviewQueueResponse:
    queue = storage.get_review_queue(slug)
    items = list(queue.items)
    idx = next((i for i, item in enumerate(items) if item.id == review_id), None)
    if idx is None:
        raise FileNotFoundError(f"Review item not found: {review_id}")

    prev = items[idx]
    now = _utc_now()
    interval_days, ease, repetitions, due_at_iso, reason = compute_next_review(
        outcome=outcome,
        hints_used=hints_used,
        prev_interval_days=prev.interval_days,
        prev_ease=prev.ease,
        prev_repetitions=prev.repetitions,
        now=now,
    )
    items[idx] = prev.model_copy(
        update={
            "interval_days": interval_days,
            "ease": ease,
            "repetitions": repetitions,
            "due_at": due_at_iso,
            "last_reviewed_at": _format_iso(now),
            "last_outcome": outcome,
            "reason": reason,
        }
    )
    storage.save_review_items(slug, items)
    return storage.get_review_queue(slug)


def snooze_review(
    storage: StorageService,
    slug: str,
    review_id: str,
    days: int = 1,
) -> ReviewQueueResponse:
    queue = storage.get_review_queue(slug)
    items = list(queue.items)
    idx = next((i for i, item in enumerate(items) if item.id == review_id), None)
    if idx is None:
        raise FileNotFoundError(f"Review item not found: {review_id}")

    prev = items[idx]
    now = _utc_now()
    current_due = _parse_iso(prev.due_at)
    base = current_due if (current_due is not None and current_due > now) else now
    new_due = _format_iso(base + timedelta(days=max(1, int(days))))
    items[idx] = prev.model_copy(
        update={
            "due_at": new_due,
            "reason": f"Adiado +{max(1, int(days))}d pelo aluno.",
        }
    )
    storage.save_review_items(slug, items)
    return storage.get_review_queue(slug)


def build_session_summary(storage: StorageService, slug: str) -> SessionSummaryResponse:
    study = storage.get_study(slug)
    attempts = storage.list_attempts(slug, limit=None)
    queue = storage.get_review_queue(slug)

    total_attempts = len(attempts)
    independent_correct = sum(1 for a in attempts if a.outcome == "correct" and a.hints_used == 0)
    assisted_or_partial = sum(
        1 for a in attempts if a.outcome == "partial" or (a.outcome == "correct" and a.hints_used > 0)
    )
    incorrect_count = sum(1 for a in attempts if a.outcome == "incorrect")

    title_by_id = {it.id: it.title for it in study.roadmap_items}
    stats: dict[str, dict[str, int]] = {}
    for att in attempts:
        if not att.item_id or att.outcome == "pending":
            continue
        bucket = stats.setdefault(att.item_id, {"indep": 0, "weak": 0})
        if att.outcome == "correct" and att.hints_used == 0:
            bucket["indep"] += 1
        elif att.outcome in ("incorrect", "partial") or att.hints_used > 0:
            bucket["weak"] += 1

    strong_topics: list[str] = []
    weak_topics: list[str] = []
    for item_id, counts in stats.items():
        label = title_by_id.get(item_id, item_id)
        if counts["indep"] > 0 and counts["weak"] == 0:
            strong_topics.append(label)
        elif counts["weak"] > 0:
            weak_topics.append(label)

    due_dates = sorted(
        (dt for rev in queue.items if (dt := _parse_iso(rev.due_at)) is not None),
    )
    next_review_at = _format_iso(due_dates[0]) if due_dates else None

    if queue.due_count > 0:
        recommended = f"Você tem {queue.due_count} revisão(ões) pronta(s) na fila — pratique uma variante antes de avançar."
    elif weak_topics:
        recommended = f"Reforçar `{weak_topics[0]}` com uma nova tentativa independente."
    elif total_attempts == 0:
        recommended = "Registrar a primeira tentativa prática (quiz, checkpoint ou desafio) no passo ativo."
    else:
        recommended = "Bom ritmo! Continue praticando o próximo subitem do roadmap."

    return SessionSummaryResponse(
        study_slug=slug,
        total_attempts=total_attempts,
        independent_correct=independent_correct,
        assisted_or_partial=assisted_or_partial,
        incorrect_count=incorrect_count,
        mastered_steps=sum(1 for it in study.roadmap_items if it.status == "mastered"),
        due_reviews=queue.due_count,
        next_review_at=next_review_at,
        strong_topics=strong_topics[:5],
        weak_topics=weak_topics[:5],
        recommended_next_action=recommended,
    )
