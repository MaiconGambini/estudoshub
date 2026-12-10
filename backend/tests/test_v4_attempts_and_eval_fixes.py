from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import main as app_main
from app.main import app
from app.schemas import (
    AttemptRecord,
    ChatMessage,
    RoadmapItem,
    RoadmapSubitem,
    RubricCriterionResult,
    StudyCreateRequest,
)
from app.services.memory_observer import observe_study_memory
from app.services.review_scheduler import schedule_after_attempt
from app.services.storage import (
    StorageService,
    apply_eval_blocks,
    apply_progress_blocks,
    render_roadmap_md,
    utc_now_iso,
)


def _study_with_subitems(storage: StorageService, title: str):
    return storage.create_study(
        StudyCreateRequest(title=title, kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-quiz",
                title="01 · Decisão",
                subitems=[
                    RoadmapSubitem(id="01-quiz--1-1", title="1.1 · Tempo morto", status="studying"),
                    RoadmapSubitem(id="01-quiz--1-2", title="1.2 · Revisão", status="not_seen"),
                ],
            )
        ],
    )


def test_scored_quiz_is_enriched_without_duplicate_attempt_or_double_sm2(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Quiz Dedup")

    quiz = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-quiz-1",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-1",
            task_id="",
            task_kind="quiz",
            prompt_summary="Qual decisão reduz o tempo morto?",
            response_text="Acertei o quiz (marquei C)",
            quiz_options=["A", "B", "C", "D"],
            correct_answer="C",
            quiz_explanation="C reduz o tempo morto em uma jogada.",
            outcome="correct",
            created_at=utc_now_iso(),
        ),
    )
    schedule_after_attempt(storage, study.slug, quiz)
    assert storage.get_review_queue(study.slug).items[0].repetitions == 1

    eval_text = (
        "Boa!\n"
        ":::eval\n"
        "task_id: quiz-1-1\n"
        "outcome: correct\n"
        "criteria_met:\n"
        "  - Identificou a decisão de maior impacto\n"
        "criteria_missing:\n"
        "next_action: continue\n"
        "feedback_summary: Decisão correta pelo critério de tempo morto.\n"
        ":::\n"
    )
    applied, evaluated = apply_eval_blocks(
        storage,
        study.slug,
        eval_text,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="Marquei C porque reduz o tempo morto.",
    )

    assert applied is True
    assert evaluated is not None
    attempts = storage.list_attempts(study.slug)
    assert len(attempts) == 1
    saved = attempts[0]
    assert saved.id == "att-quiz-1"
    assert saved.task_kind == "quiz"
    assert saved.task_id == "quiz-1-1"
    assert saved.response_text == "Acertei o quiz (marquei C)"
    assert saved.quiz_options == ["A", "B", "C", "D"]
    assert saved.correct_answer == "C"
    assert saved.tutor_feedback == "Decisão correta pelo critério de tempo morto."
    assert [r.criterion for r in saved.rubric_results] == ["Identificou a decisão de maior impacto"]

    queue = storage.get_review_queue(study.slug)
    assert queue.total_count == 1
    assert queue.items[0].repetitions == 1


def test_progress_next_subitem_does_not_hijack_unmastered_subitem(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Progress Guard")

    hijack = ":::progress\nnext_subitem: 1.2\n:::\n"
    assert apply_progress_blocks(storage, study.slug, hijack, "01-quiz") == "01-quiz--1-1"
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[1].status == "not_seen"
    assert after.active_subitem_id == "01-quiz--1-1"

    studying_only = ":::progress\nsubitem: 1.1\nstatus: studying\nnext_subitem: 1.2\n:::\n"
    assert apply_progress_blocks(storage, study.slug, studying_only, "01-quiz") == "01-quiz--1-1"
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[0].status == "studying"
    assert after.active_subitem_id == "01-quiz--1-1"

    storage.patch_roadmap_subitem(study.slug, "01-quiz", "01-quiz--1-1", status="mastered")
    # Servers own advancement: next_subitem is ignored even after mastery; the
    # frontier advancement already moved the pointer to 1.2.
    assert apply_progress_blocks(storage, study.slug, hijack, "01-quiz") == "01-quiz--1-2"
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[1].status == "not_seen"
    assert after.active_subitem_id == "01-quiz--1-2"


def test_chat_revisions_increment_and_preserve_answer_and_clean_notes(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Revision Numbering")

    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-rev-1",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-1",
            task_id="passo-01-soma",
            task_kind="code_full",
            prompt_summary="Implemente somar(a, b)",
            question_text="Implemente somar(a, b) em Rust",
            question_language="rust",
            response_text="fn somar(a: i32, b: i32) -> i32 { a }",
            revision_number=1,
            outcome="partial",
            created_at=utc_now_iso(),
        ),
    )

    v2_text = (
        ":::eval\n"
        "task_id: passo-01-soma\n"
        "outcome: partial\n"
        "criteria_met:\n"
        "  - Compilou\n"
        "criteria_missing:\n"
        "  - Retornou a soma\n"
        "  - Criou teste\n"
        "feedback_summary: Faltou retornar a soma e criar teste.\n"
        ":::\n"
    )
    _, v2 = apply_eval_blocks(
        storage,
        study.slug,
        v2_text,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="fn somar(a: i32, b: i32) -> i32 { a + b }",
    )
    assert v2 is not None
    assert v2.revision_number == 2
    assert v2.task_kind == "code_full"
    assert v2.question_text == "Implemente somar(a, b) em Rust"
    assert v2.question_language == "rust"
    assert v2.prompt_summary == "Implemente somar(a, b)"
    assert v2.response_text == "fn somar(a: i32, b: i32) -> i32 { a + b }"
    assert v2.tutor_feedback == "Faltou retornar a soma e criar teste."
    assert all(c.note == "" for c in v2.rubric_results if not c.met)

    v3_text = ":::eval\ntask_id: passo-01-soma\noutcome: correct\nfeedback_summary: Agora sim.\n:::\n"
    _, v3 = apply_eval_blocks(
        storage,
        study.slug,
        v3_text,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="fn somar(a: i32, b: i32) -> i32 { a + b }",
    )
    assert v3 is not None
    assert v3.revision_number == 3
    assert v3.response_text == "fn somar(a: i32, b: i32) -> i32 { a + b }"
    assert len(storage.list_attempts(study.slug)) == 3


def test_memory_observer_does_not_log_correct_quiz_draft_as_doubt(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Draft Classification", kind="free_topic"),
        roadmap_items_override=[RoadmapItem(id="01-base", title="01 · Base", status="studying")],
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="u-quiz",
            role="user",
            content="Acertei o quiz de 1.1!",
            thinking_draft="Comparei o tempo morto de cada jogada antes de marcar C.",
            created_at="2026-12-07T10:00:00Z",
        ),
    )
    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-quiz-correct",
            study_slug=study.slug,
            item_id="01-base",
            task_id="quiz-1-1",
            task_kind="quiz",
            prompt_summary="Qual decisão reduz o tempo morto?",
            response_text="Marquei C",
            outcome="correct",
            created_at="2026-12-07T10:00:05Z",
        ),
    )

    asyncio.run(
        observe_study_memory(
            slug=study.slug,
            storage=storage,
            registry=None,
            session_id="default",
            use_llm=False,
        )
    )

    notebook = storage.get_step_notebook(study.slug, "01-base").content_md
    assert "Comparei o tempo morto" not in notebook
    assert "Raciocínio/dúvida" not in notebook
    errors_section = notebook.split("## Prática (Erros e Dúvidas)")
    assert len(errors_section) == 1 or "Erros e Dúvidas" not in errors_section[1]


def test_create_attempt_endpoint_persists_question_metadata(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "API Wiring")

    client = TestClient(app)
    response = client.post(
        f"/api/studies/{study.slug}/attempts",
        json={
            "item_id": "01-quiz",
            "subitem_id": "01-quiz--1-1",
            "task_id": "quiz-1-1",
            "task_kind": "quiz",
            "prompt_summary": "Qual decisão reduz o tempo morto?",
            "response_text": "Marquei C",
            "outcome": "correct",
            "question_title": "Decisão de maior impacto",
            "question_text": "Qual decisão reduz o tempo morto?",
            "question_language": "pt-BR",
            "quiz_options": ["A", "B", "C", "D"],
            "correct_answer": "C",
            "quiz_explanation": "C reduz o tempo morto.",
            "tutor_feedback": "Correto.",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["question_title"] == "Decisão de maior impacto"
    assert body["quiz_options"] == ["A", "B", "C", "D"]
    assert body["correct_answer"] == "C"
    assert body["tutor_feedback"] == "Correto."

    stored = storage.list_attempts(study.slug)[0]
    assert stored.question_text == "Qual decisão reduz o tempo morto?"
    assert stored.quiz_explanation == "C reduz o tempo morto."


def test_positional_quiz_task_id_is_enriched_not_duplicated(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Quiz Posicional")

    quiz = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-quiz-pos",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-1",
            task_id="quiz-0",
            task_kind="quiz",
            prompt_summary="Qual decisão reduz o tempo morto?",
            response_text="Marquei C",
            quiz_options=["A", "B", "C", "D"],
            correct_answer="C",
            outcome="correct",
            created_at=utc_now_iso(),
        ),
    )
    schedule_after_attempt(storage, study.slug, quiz)
    assert storage.get_review_queue(study.slug).items[0].repetitions == 1

    eval_text = (
        "Boa!\n"
        ":::eval\n"
        "task_id: quiz-1-1-tempo-morto\n"
        "outcome: correct\n"
        "feedback_summary: Decisão correta pelo critério de tempo morto.\n"
        ":::\n"
    )
    applied, evaluated = apply_eval_blocks(
        storage,
        study.slug,
        eval_text,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="Marquei C porque reduz o tempo morto.",
    )

    assert applied is True
    assert evaluated is not None
    attempts = storage.list_attempts(study.slug)
    assert len(attempts) == 1
    assert attempts[0].id == "att-quiz-pos"
    assert attempts[0].task_id == "quiz-1-1-tempo-morto"
    assert attempts[0].quiz_options == ["A", "B", "C", "D"]
    assert storage.get_review_queue(study.slug).items[0].repetitions == 1


def test_roadmap_edit_restores_missing_active_subitem(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Foco Persistido", kind="free_topic"))
    assert study.active_subitem_id is None

    content = render_roadmap_md(
        "Foco Persistido",
        [
            RoadmapItem(
                id="01-foco",
                title="01 · Foco",
                subitems=[
                    RoadmapSubitem(id="01-foco--1-1", title="1.1 · Feito", status="mastered"),
                    RoadmapSubitem(id="01-foco--1-2", title="1.2 · Próximo"),
                ],
            )
        ],
    )
    updated = storage.update_roadmap_md(study.slug, content)
    assert updated.active_item_id == "01-foco"
    assert updated.active_subitem_id == "01-foco--1-2"


def test_course_artifacts_mark_roadmap_as_course_builder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Curso Aprovado", kind="course"))
    assert storage.read_study_meta(study.slug)["roadmap_origin"] == "awaiting_plan"

    updated = storage.write_course_artifacts(
        study.slug,
        roadmap_md=render_roadmap_md(
            "Curso Aprovado",
            [RoadmapItem(id="m01", title="Módulo 1", subitems=[RoadmapSubitem(id="m01--l01", title="1.1")])],
        ),
        steps={"m01": "# Passo\n"},
        chunks=[],
        manifest={"modules": []},
    )
    assert updated.roadmap_origin == "course_builder"


class _ReviewFocusAdapter:
    provider_id = "claude"
    label = "Claude"

    async def stream_turn(self, **_: object):
        yield SimpleNamespace(type="token", text="Revisão concluída.", stage=None, meta=None)
        yield SimpleNamespace(type="done", text="", stage=None, meta=None)


class _ReviewFocusRegistry:
    def get(self, provider: str) -> _ReviewFocusAdapter:
        return _ReviewFocusAdapter()


def test_mastered_review_chat_keeps_unmastered_frontier(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Revisão Sem Retrocesso")
    storage.patch_roadmap_subitem(study.slug, "01-quiz", "01-quiz--1-1", status="mastered")
    storage.patch_roadmap_subitem(study.slug, "01-quiz", "01-quiz--1-2", active=True)
    assert storage.get_study(study.slug).active_subitem_id == "01-quiz--1-2"

    sub_session = storage.get_or_create_subitem_session(study.slug, "01-quiz--1-1")
    monkeypatch.setattr(app_main, "get_registry", lambda: _ReviewFocusRegistry())
    client = TestClient(app)

    with client.stream(
        "POST",
        f"/api/studies/{study.slug}/sessions/{sub_session.session.id}/stream",
        json={
            "message": "Quero revisar 1.1",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "action": "chat",
        },
    ) as resp:
        assert resp.status_code == 200
        "".join(resp.iter_text())

    refreshed = storage.get_study(study.slug)
    assert refreshed.active_item_id == "01-quiz"
    assert refreshed.active_subitem_id == "01-quiz--1-2"


# ── Post-audit 1 regressions: evidence, locks and legacy repair ──────────────


def test_criteria_missing_placeholder_is_filtered(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Critérios vazios")

    eval_text = (
        ":::eval\n"
        "task_id: quiz-1-1\n"
        "outcome: correct\n"
        "criteria_met:\n"
        "  - Identificou a decisão de maior impacto\n"
        "criteria_missing:\n"
        "  - (Nenhum crítico)\n"
        "  - nenhum\n"
        "  - none\n"
        "  - n/a\n"
        "  - []\n"
        "feedback_summary: Decisão correta.\n"
        ":::\n"
    )
    applied, attempt = apply_eval_blocks(
        storage,
        study.slug,
        eval_text,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="Marquei C porque reduz o tempo morto.",
    )
    assert applied is True
    assert attempt is not None
    assert [r.criterion for r in attempt.rubric_results] == [
        "Identificou a decisão de maior impacto"
    ]
    assert all(r.met for r in attempt.rubric_results)


def test_eval_cannot_master_locked_subitem(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Eval Lock")

    locked_eval = (
        ":::eval\n"
        "task_id: quiz-1-2\n"
        "outcome: correct\n"
        "next_action: advance\n"
        "feedback_summary: Dominou.\n"
        ":::\n"
    )
    applied, _ = apply_eval_blocks(
        storage,
        study.slug,
        locked_eval,
        "01-quiz",
        "01-quiz--1-2",
        user_response_text="resposta",
    )
    assert applied is True
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[1].status == "not_seen"
    assert after.roadmap_items[0].subitems[1].lock_state == "locked"

    frontier_eval = locked_eval.replace("quiz-1-2", "quiz-1-1")
    apply_eval_blocks(
        storage,
        study.slug,
        frontier_eval,
        "01-quiz",
        "01-quiz--1-1",
        user_response_text="resposta",
    )
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[0].status == "mastered"
    assert after.active_subitem_id == "01-quiz--1-2"


def test_repair_legacy_study_data_dedupes_quiz_pairs(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Reparo Legado")

    quiz = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-legacy-quiz",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-1",
            task_id="",
            task_kind="quiz",
            prompt_summary="Qual decisão reduz o tempo morto?",
            response_text="Marquei C",
            outcome="correct",
            created_at="2026-12-01T10:00:00Z",
        ),
    )
    schedule_after_attempt(storage, study.slug, quiz)
    echo = storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-legacy-echo",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-1",
            task_id="quiz-1-1",
            task_kind="short_answer",
            outcome="correct",
            rubric_results=[
                RubricCriterionResult(criterion="Identificou o tempo morto", met=True)
            ],
            created_at="2026-12-01T10:00:03Z",
        ),
    )
    schedule_after_attempt(storage, study.slug, echo)
    assert storage.get_review_queue(study.slug).items[0].repetitions == 2

    result = storage.repair_legacy_study_data(study.slug)
    assert result["duplicates_removed"] == 1
    assert result["attempts_kept"] == 1

    attempts = storage.list_attempts(study.slug, limit=10)
    assert len(attempts) == 1
    kept = attempts[0]
    assert kept.id == "att-legacy-quiz"
    assert kept.task_kind == "quiz"
    assert [r.criterion for r in kept.rubric_results] == ["Identificou o tempo morto"]
    assert kept.task_id == "quiz-1-1"
    assert storage.get_review_queue(study.slug).items[0].repetitions == 1

    again = storage.repair_legacy_study_data(study.slug)
    assert again["duplicates_removed"] == 0
    assert again["attempts_kept"] == 1


def test_repair_legacy_study_data_reattributes_positional_quiz(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Reatribuição")

    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-misplaced",
            study_slug=study.slug,
            item_id="01-quiz",
            subitem_id="01-quiz--1-2",
            task_id="quiz-1-1-tempo-morto",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-01T11:00:00Z",
        ),
    )

    result = storage.repair_legacy_study_data(study.slug)
    assert result["reattributed"] == 1
    attempts = storage.list_attempts(study.slug, limit=10)
    assert attempts[0].subitem_id == "01-quiz--1-1"


def test_progress_block_never_downgrades_just_mastered_subitem(
    tmp_path: Path, monkeypatch
) -> None:
    """E2E regression: :::eval advance + :::progress practicing in the same turn must keep mastered."""
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Sem Downgrade")
    turn_text = (
        ":::eval\n"
        "task_id: checkpoint-1-1\n"
        "outcome: correct\n"
        "criteria_met:\n"
        "- Dominou o conceito\n"
        "feedback_summary: Correto!\n"
        "next_action: advance\n"
        ":::\n\n"
        ":::progress\n"
        "subitem: 01-quiz--1-1\n"
        "status: practicing\n"
        ":::\n"
    )
    applied, _ = apply_eval_blocks(
        storage, study.slug, turn_text, "01-quiz", "01-quiz--1-1", user_response_text="ok"
    )
    assert applied is True
    apply_progress_blocks(
        storage,
        study.slug,
        turn_text,
        "01-quiz",
        has_practice_evidence=True,
        scoped_subitem_id="01-quiz--1-1",
    )
    refreshed = storage.get_study(study.slug)
    assert refreshed.roadmap_items[0].subitems[0].status == "mastered"
    assert refreshed.roadmap_items[0].subitems[0].lock_state == "mastered"
    assert refreshed.roadmap_items[0].subitems[1].lock_state != "locked"

