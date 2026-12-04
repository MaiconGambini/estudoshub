from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app.schemas import (
    AttemptRecord,
    ChatMessage,
    CodeRunRequest,
    CodeTestCase,
    RoadmapItem,
    RoadmapSubitem,
    StudyCreateRequest,
)
from app.services.code_runner import detect_runner_capabilities, run_code_sandbox
from app.services.memory_observer import observe_study_memory
from app.services.review_scheduler import (
    build_session_summary,
    complete_review,
    compute_next_review,
    is_due,
    snooze_review,
)
from app.services.storage import StorageService, apply_eval_blocks, apply_progress_blocks, utc_now_iso


def test_attempts_jsonl_and_apply_eval_blocks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Rust Ownership V3", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-own",
                title="01 · Ownership",
                subitems=[
                    RoadmapSubitem(id="01-own--1-1", title="1.1 · Move semantics", status="studying"),
                ],
            )
        ],
    )

    pending = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-001",
            study_slug=study.slug,
            item_id="01-own",
            subitem_id="01-own--1-1",
            task_id="t-own-01",
            task_kind="code_full",
            prompt_summary="Corrigir borrow mutável",
            response_text="fn main() { let mut x = 1; }",
            outcome="pending",
            created_at=utc_now_iso(),
        ),
    )
    assert pending.id == "att-001"
    assert not storage.has_verified_correct_attempt(study.slug, item_id="01-own")

    # Apply :::eval block from tutor response
    tutor_reply = (
        "Boa tentativa!\n\n"
        ":::eval\n"
        "task_id: t-own-01\n"
        "outcome: correct\n"
        "criteria_met:\n"
        "  - Usa `let mut` corretamente\n"
        "criteria_missing:\n"
        "next_action: advance\n"
        "feedback_summary: Mutabilidade aplicada corretamente.\n"
        ":::\n"
    )
    applied, evaluated = apply_eval_blocks(
        storage,
        study.slug,
        tutor_reply,
        active_item_id="01-own",
        active_subitem_id="01-own--1-1",
    )
    assert applied is True
    assert evaluated is not None
    assert evaluated.id == "att-001"
    assert evaluated.outcome == "correct"
    assert len(evaluated.rubric_results) == 1
    assert evaluated.rubric_results[0].met is True
    assert storage.has_verified_correct_attempt(study.slug, item_id="01-own", subitem_id="01-own--1-1")

    # Review item was automatically scheduled
    queue = storage.get_review_queue(study.slug)
    assert queue.total_count == 1
    assert queue.items[0].item_id == "01-own"
    assert queue.items[0].interval_days == 1

    # Detail & summary expose attempts_count and due_reviews_count + manifest includes new files
    detail = storage.get_study(study.slug)
    assert detail.attempts_count == 1
    manifest_names = {f.name for f in detail.files_manifest}
    assert "attempts.jsonl" in manifest_names
    assert "review_queue.json" in manifest_names

    # apply_progress_blocks allows mastered when verified attempt exists
    apply_progress_blocks(
        storage,
        study.slug,
        ":::progress\nsubitem: 1.1\nstatus: mastered\n:::\n",
        "01-own",
        has_practice_evidence=False,
    )
    updated_study = storage.get_study(study.slug)
    assert updated_study.roadmap_items[0].subitems[0].status == "mastered"
    assert updated_study.roadmap_items[0].status == "mastered"


def test_review_scheduler_sm2_complete_snooze_and_summary(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    # Pure SM-2 progression: 1 -> 3 -> 7 -> 14 -> 30
    iv1, ease1, rep1, _, _ = compute_next_review("correct", hints_used=0, prev_repetitions=0)
    assert (iv1, rep1) == (1, 1)
    iv2, ease2, rep2, _, _ = compute_next_review("correct", hints_used=0, prev_ease=ease1, prev_repetitions=rep1)
    assert (iv2, rep2) == (3, 2)
    iv3, ease3, rep3, _, _ = compute_next_review("correct", hints_used=0, prev_ease=ease2, prev_repetitions=rep2)
    assert (iv3, rep3) == (7, 3)

    # Incorrect resets repetitions=0 and interval=1
    iv_err, _, rep_err, _, _ = compute_next_review("incorrect", hints_used=0, prev_ease=ease3, prev_repetitions=rep3)
    assert (iv_err, rep_err) == (1, 0)

    # Partial or hints_used > 0 keeps interval short (1-2 days)
    iv_part, _, rep_part, _, _ = compute_next_review("partial", hints_used=0, prev_repetitions=3)
    assert iv_part in (1, 2)
    assert rep_part == 3
    iv_hint, _, _, _, _ = compute_next_review("correct", hints_used=2, prev_repetitions=3)
    assert iv_hint in (1, 2)

    # End-to-end complete_review, snooze_review, build_session_summary
    study = storage.create_study(
        StudyCreateRequest(title="Algorithms V3", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(id="01-arrays", title="01 · Arrays"),
            RoadmapItem(id="02-trees", title="02 · Trees"),
        ],
    )
    a1 = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-a1",
            study_slug=study.slug,
            item_id="01-arrays",
            task_id="t-arr",
            outcome="correct",
            hints_used=0,
            created_at=utc_now_iso(),
        ),
    )
    a2 = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-a2",
            study_slug=study.slug,
            item_id="02-trees",
            task_id="t-tree",
            outcome="incorrect",
            hints_used=1,
            created_at=utc_now_iso(),
        ),
    )
    from app.services.review_scheduler import schedule_after_attempt

    rev1 = schedule_after_attempt(storage, study.slug, a1)
    rev2 = schedule_after_attempt(storage, study.slug, a2)
    assert rev1 is not None and rev2 is not None

    # Force rev1 to be due in the past
    past_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = storage.get_review_queue(study.slug).items
    items = [it.model_copy(update={"due_at": past_iso}) if it.id == rev1.id else it for it in items]
    storage.save_review_items(study.slug, items)

    q_due = storage.get_review_queue(study.slug)
    assert q_due.due_count == 1
    assert is_due(next(it for it in q_due.items if it.id == rev1.id))

    # Snooze +3 days clears due status
    q_snoozed = snooze_review(storage, study.slug, rev1.id, days=3)
    assert q_snoozed.due_count == 0

    # Complete rev1 with independent correct -> progresses to interval 3
    q_completed = complete_review(storage, study.slug, rev1.id, outcome="correct", hints_used=0)
    completed_item = next(it for it in q_completed.items if it.id == rev1.id)
    assert completed_item.interval_days == 3
    assert completed_item.repetitions == 2

    summary = build_session_summary(storage, study.slug)
    assert summary.total_attempts == 2
    assert summary.independent_correct == 1
    assert summary.incorrect_count == 1
    assert "01 · Arrays" in summary.strong_topics
    assert "02 · Trees" in summary.weak_topics


def test_code_runner_python_tests_timeout_sanitized_env_and_fallback(monkeypatch) -> None:
    caps = detect_runner_capabilities()
    py_cap = next(c for c in caps.capabilities if c.language == "python")
    assert py_cap.available is True

    # Passing and failing test cases
    req_pass = CodeRunRequest(
        language="python",
        code="n = int(input())\nprint(n * 2)\n",
        tests=[
            CodeTestCase(name="positivo", stdin="5\n", expected_stdout="10"),
            CodeTestCase(name="negativo", stdin="-3\n", expected_stdout="-6"),
        ],
    )
    res_pass = run_code_sandbox(req_pass)
    assert res_pass.executed is True
    assert res_pass.passed_all is True
    assert len(res_pass.test_results) == 2
    assert all(t.passed for t in res_pass.test_results)

    req_fail = CodeRunRequest(
        language="python",
        code="print('errado')\n",
        tests=[CodeTestCase(name="esperado", stdin="", expected_stdout="certo")],
    )
    res_fail = run_code_sandbox(req_fail)
    assert res_fail.executed is True
    assert res_fail.passed_all is False
    assert res_fail.test_results[0].passed is False

    # Sanitized environment: SECRET_TOKEN must NOT be inherited
    monkeypatch.setenv("SECRET_TOKEN", "super-secret-value-123")
    res_env = run_code_sandbox(
        CodeRunRequest(
            language="python",
            code="import os\nprint(os.environ.get('SECRET_TOKEN', 'MISSING'))\n",
        )
    )
    assert res_env.executed is True
    assert res_env.stdout.strip() == "MISSING"

    # Timeout kills infinite loop cleanly
    with patch("app.services.code_runner.EXEC_TIMEOUT_SECONDS", 0.4):
        res_to = run_code_sandbox(
            CodeRunRequest(
                language="python",
                code="while True:\n    pass\n",
            )
        )
    assert res_to.executed is True
    assert res_to.timed_out is True

    # Honest fallback when runtime is unavailable
    with patch("app.services.code_runner._resolve_runtime", return_value=None):
        res_missing = run_code_sandbox(CodeRunRequest(language="rust", code="fn main() {}"))
    assert res_missing.executed is False
    assert res_missing.error is not None
    assert "Runtime" in res_missing.error


async def test_memory_observer_reflects_attempts_and_next_review(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Python Tests V3", kind="free_topic"),
        roadmap_items_override=[RoadmapItem(id="01-funcs", title="01 · Funções")],
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(id="u1", role="user", content="Enviei minha solução", created_at=utc_now_iso()),
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(id="a1", role="assistant", content="### Funções\nVamos revisar.", created_at=utc_now_iso()),
    )

    a_ok = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-ok",
            study_slug=study.slug,
            item_id="01-funcs",
            task_id="t-fn-1",
            prompt_summary="Somar dois números",
            outcome="correct",
            created_at=utc_now_iso(),
        ),
    )
    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-err",
            study_slug=study.slug,
            item_id="01-funcs",
            task_id="t-fn-2",
            prompt_summary="Caso de borda vazio",
            outcome="incorrect",
            created_at=utc_now_iso(),
        ),
    )
    from app.services.review_scheduler import schedule_after_attempt

    rev = schedule_after_attempt(storage, study.slug, a_ok)
    assert rev is not None

    await observe_study_memory(
        slug=study.slug,
        storage=storage,
        registry=None,
        use_llm=False,
    )
    nb = storage.get_step_notebook(study.slug, "01-funcs")
    assert "Tentativa correta (t-fn-1" in nb.content_md
    assert "Tentativa incorreta (t-fn-2" in nb.content_md
    assert f"Próxima revisão: {rev.due_at[:10]}" in nb.content_md



def test_apply_eval_blocks_auto_advances_step_without_subitems(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Auto Advance Eval", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(id="01-base", title="01 · Base", status="practicing"),
            RoadmapItem(id="02-own", title="02 · Ownership", status="not_seen"),
        ],
    )
    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-p1",
            study_slug=study.slug,
            item_id="01-base",
            task_id="t-p1",
            task_kind="code_full",
            outcome="pending",
            created_at=utc_now_iso(),
        ),
    )

    eval_text = (
        "Excelente!\n"
        ":::eval\n"
        "task_id: t-p1\n"
        "outcome: correct\n"
        "criteria_met:\n"
        "  - Fechou o passo 01\n"
        "next_action: advance\n"
        "feedback_summary: Pronto para o Passo 02.\n"
        ":::\n"
    )
    applied, att = apply_eval_blocks(storage, study.slug, eval_text, active_item_id="01-base")
    assert applied is True
    assert att is not None and att.outcome == "correct"

    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].status == "mastered"
    assert after.roadmap_items[1].status == "studying"
    assert after.active_item_id == "02-own"
