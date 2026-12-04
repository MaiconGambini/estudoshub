from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import main as app_main  # noqa: E402
from app.adapters.base import StreamEvent, detect_ai_stage  # noqa: E402
from app.schemas import (  # noqa: E402
    AttemptRecord,
    ReviewItem,
    RoadmapItem,
    RoadmapSubitem,
    RubricCriterionResult,
    StudyCreateRequest,
    StudyDetail,
    TutorConfig,
)
from app.services.domain_profiles import get_domain_profile  # noqa: E402
from app.services.prompt_builder import build_prompts, build_side_chat_prompts  # noqa: E402
from app.services.storage import StorageService  # noqa: E402


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_body.strip().split("\n\n"):
        event_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_line = line[len("data: ") :].strip()
        if event_name and data_line:
            events.append((event_name, json.loads(data_line)))
    return events


def test_detect_ai_stage_recognizes_task_as_practicing() -> None:
    assert detect_ai_stage(":::task\nid: t-1\nkind: code_full\nprompt: Soma dois\n:::") == "practicing"


def test_domain_profiles_productive_strategies() -> None:
    prog = get_domain_profile("programming")
    assert "parsons" in prog.teaching_guidance
    assert "debug_drill" in prog.teaching_guidance
    assert "code_full" in prog.teaching_guidance

    lang = get_domain_profile("languages")
    assert "language_output" in lang.teaching_guidance
    assert "CEFR" in lang.teaching_guidance

    math = get_domain_profile("math_science")
    assert "feynman_rubric" in math.teaching_guidance
    assert "intercalação" in math.teaching_guidance

    biz = get_domain_profile("business_law_finance")
    assert "contra-argumento" in biz.teaching_guidance

    gen = get_domain_profile("general")
    assert "feynman_rubric" in gen.teaching_guidance


def test_prompt_builder_p0_notebook_attempts_reviews_and_side_chat() -> None:
    cfg = TutorConfig(qa_format="code")
    study = StudyDetail(
        slug="rust-v3",
        title="Rust V3",
        kind="free_topic",
        domain_profile="programming",
        ai_stage="practicing",
        active_item_id="01-mut",
        active_subitem_id="sub-1-1",
        roadmap_items=[
            RoadmapItem(
                id="01-mut",
                title="01 · Mutabilidade",
                status="studying",
                subitems=[
                    RoadmapSubitem(id="sub-1-1", title="1.1 · let mut", status="practicing"),
                ],
            )
        ],
    )

    long_nb = "# Passo: Mutabilidade\n" + ("X" * 2500)
    attempts = [
        AttemptRecord(
            id=f"att-{i}",
            study_slug="rust-v3",
            item_id="01-mut",
            task_id=f"t-{i}",
            task_kind="code_full",
            outcome="partial",
            hints_used=1,
            rubric_results=[
                RubricCriterionResult(criterion="Usa let mut", met=True),
                RubricCriterionResult(criterion="Trata negativos", met=False),
            ],
            created_at="2026-12-03T10:00:00Z",
        )
        for i in range(6)
    ]
    reviews = [
        ReviewItem(
            id=f"rev-{i}",
            study_slug="rust-v3",
            item_id="01-mut",
            title=f"Revisao {i}",
            reason="Acerto parcial",
            due_at="2026-12-01T00:00:00Z",
            last_outcome="partial",
        )
        for i in range(4)
    ]

    preview = build_prompts(
        config=cfg,
        study=study,
        user_message="Aqui esta minha tentativa",
        step_notebook_md=long_nb,
        recent_attempts=attempts,
        due_reviews=reviews,
    )

    sys_p = preview.system_prompt
    assert "NUNCA revele gabarito ou código pronto antes de uma tentativa real" in sys_p
    assert "Feedback formativo em 4 partes" in sys_p
    assert ":::task" in sys_p
    assert ":::eval" in sys_p
    assert "code_full" in sys_p
    assert "## Caderno do Passo Ativo (`steps/01-mut.md`)" in sys_p
    assert "truncado em 2000 caracteres" in sys_p
    assert "## Tentativas Recentes do Passo Ativo" in sys_p
    assert "Trata negativos" in sys_p
    assert "`t-4`" in sys_p
    assert "`t-5`" not in sys_p
    assert "## Revisões Espaçadas Devidas" in sys_p
    assert "variante NOVA" in sys_p
    assert "`Revisao 2`" in sys_p
    assert "`Revisao 3`" not in sys_p

    side_sys, side_user = build_side_chat_prompts(
        config=cfg,
        study=study,
        user_message="Como resolvo esse exercicio?",
        quoted_context="fn increment_twice(n: i32)",
    )
    assert "SALVAGUARDA PEDAGÓGICA" in side_sys
    assert "me dê a resposta direta" in side_sys
    assert "increment_twice" in side_user


def test_v3_http_routes_attempts_reviews_summary_and_runner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    created = storage.create_study(
        StudyCreateRequest(
            title="Python Algoritmos",
            kind="free_topic",
            domain_profile="programming",
        ),
        roadmap_items_override=[
            RoadmapItem(id="01-arrays", title="01 · Arrays e HashMaps"),
        ],
    )
    client = TestClient(app_main.app)

    # 1) POST & GET /attempts (with outcome='correct' -> schedules review + updates step notebook)
    res_post = client.post(
        f"/api/studies/{created.slug}/attempts",
        json={
            "item_id": "01-arrays",
            "task_id": "t-two-sum",
            "task_kind": "code_full",
            "response_text": "def two_sum(): pass",
            "outcome": "correct",
            "hints_used": 0,
            "runner_passed": True,
        },
    )
    assert res_post.status_code == 200, res_post.text
    att = res_post.json()
    assert att["task_id"] == "t-two-sum"
    assert att["outcome"] == "correct"

    res_get = client.get(f"/api/studies/{created.slug}/attempts", params={"item_id": "01-arrays"})
    assert res_get.status_code == 200
    assert len(res_get.json()) == 1

    nb = storage.get_step_notebook(created.slug, "01-arrays")
    assert "t-two-sum" in nb.content_md

    # 2) GET /reviews, POST /complete, POST /snooze
    res_rev = client.get(f"/api/studies/{created.slug}/reviews")
    assert res_rev.status_code == 200
    rev_data = res_rev.json()
    assert rev_data["total_count"] == 1
    rev_id = rev_data["items"][0]["id"]

    res_complete = client.post(
        f"/api/studies/{created.slug}/reviews/{rev_id}/complete",
        json={"outcome": "correct", "hints_used": 0},
    )
    assert res_complete.status_code == 200
    assert res_complete.json()["items"][0]["repetitions"] >= 2

    res_snooze = client.post(
        f"/api/studies/{created.slug}/reviews/{rev_id}/snooze",
        json={"days": 3},
    )
    assert res_snooze.status_code == 200
    assert "Adiado +3d" in res_snooze.json()["items"][0]["reason"]

    # 3) GET /session-summary
    res_sum = client.get(f"/api/studies/{created.slug}/session-summary")
    assert res_sum.status_code == 200
    summary = res_sum.json()
    assert summary["total_attempts"] == 1
    assert summary["independent_correct"] == 1

    # 4) GET /runner/capabilities & POST /runner/execute
    res_caps = client.get("/api/runner/capabilities")
    assert res_caps.status_code == 200
    caps = {c["language"]: c for c in res_caps.json()["capabilities"]}
    assert caps["python"]["available"] is True

    res_run_ok = client.post(
        "/api/runner/execute",
        json={
            "language": "python",
            "code": "n = int(input())\nprint(n * 2)",
            "tests": [
                {"name": "t1", "stdin": "5\n", "expected_stdout": "10"},
                {"name": "t2", "stdin": "-3\n", "expected_stdout": "-6"},
            ],
        },
    )
    assert res_run_ok.status_code == 200
    run_ok = res_run_ok.json()
    assert run_ok["executed"] is True
    assert run_ok["passed_all"] is True
    assert len(run_ok["test_results"]) == 2

    res_run_err = client.post(
        "/api/runner/execute",
        json={
            "language": "python",
            "code": "def broken(:\n    pass",
            "tests": [{"name": "syntax", "stdin": "", "expected_stdout": ""}],
        },
    )
    assert res_run_err.status_code == 200
    run_err = res_run_err.json()
    assert run_err["executed"] is True
    assert run_err["passed_all"] is False
    assert "SyntaxError" in run_err["test_results"][0]["stderr"]


class _EvalCorrectAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="stage", stage="explaining")
        yield StreamEvent(
            type="token",
            text=(
                "Boa tentativa!\n\n"
                ":::eval\n"
                "task_id: t-1\n"
                "outcome: correct\n"
                "criteria_met:\n"
                "  - Uso correto de let mut\n"
                "next_action: advance\n"
                "feedback_summary: Tudo certo!\n"
                ":::\n\n"
                ":::progress\n"
                "subitem: 1.1\n"
                "status: mastered\n"
                "next_subitem: 1.2\n"
                ":::\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


class _EvalIncorrectAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="stage", stage="practicing")
        yield StreamEvent(
            type="token",
            text=(
                "Ainda faltou um detalhe.\n\n"
                ":::eval\n"
                "task_id: t-2\n"
                "outcome: incorrect\n"
                "criteria_missing:\n"
                "  - Faltou mutabilidade\n"
                "next_action: revise\n"
                "feedback_summary: Revise let mut.\n"
                ":::\n\n"
                ":::progress\n"
                "subitem: 1.1\n"
                "status: mastered\n"
                ":::\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


class _TextPraiseOnlyAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="stage", stage="explaining")
        yield StreamEvent(
            type="token",
            text=(
                "Correto! Perfeito! Excelente explicacao.\n\n"
                ":::progress\n"
                "subitem: 1.1\n"
                "status: mastered\n"
                ":::\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


def test_stream_chat_eval_correct_vs_incorrect_and_no_praise_bypass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    # Case 1: :::eval correct -> promotes subitem to mastered, schedules review, emits eval_applied=True
    study1 = storage.create_study(
        StudyCreateRequest(title="Rust Eval Ok", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[RoadmapItem(id="01-cargo", title="01 · Cargo")],
    )
    detail1 = storage.set_step_subitems(created_slug := study1.slug, "01-cargo", ["1.1 · Cargo", "1.2 · Mut"])
    sub1_1 = detail1.roadmap_items[0].subitems[0].id
    sub1_2 = detail1.roadmap_items[0].subitems[1].id

    monkeypatch.setattr(
        app_main,
        "get_registry",
        lambda: type("R", (), {"get": lambda self, p: _EvalCorrectAdapter()})(),
    )
    client = TestClient(app_main.app)
    res1 = client.post(
        f"/api/studies/{created_slug}/sessions/default/stream",
        json={
            "message": "Minha resposta da task t-1",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "active_item_id": "01-cargo",
            "active_subitem_id": sub1_1,
        },
    )
    assert res1.status_code == 200
    done1 = [d for name, d in _parse_sse_events(res1.text) if name == "done"][0]
    assert done1["eval_applied"] is True
    assert "due_reviews_count" in done1
    updated1 = storage.get_study(created_slug)
    assert updated1.roadmap_items[0].subitems[0].status == "mastered"
    assert updated1.active_subitem_id == sub1_2
    assert storage.get_review_queue(created_slug).total_count == 1

    # Case 2: :::eval incorrect -> MUST NOT promote subitem to mastered even if :::progress requests mastered
    study2 = storage.create_study(
        StudyCreateRequest(title="Rust Eval Fail", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[RoadmapItem(id="01-cargo", title="01 · Cargo")],
    )
    detail2 = storage.set_step_subitems(study2.slug, "01-cargo", ["1.1 · Cargo", "1.2 · Mut"])
    sub2_1 = detail2.roadmap_items[0].subitems[0].id

    monkeypatch.setattr(
        app_main,
        "get_registry",
        lambda: type("R", (), {"get": lambda self, p: _EvalIncorrectAdapter()})(),
    )
    res2 = client.post(
        f"/api/studies/{study2.slug}/sessions/default/stream",
        json={
            "message": "Minha tentativa errada",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "active_item_id": "01-cargo",
            "active_subitem_id": sub2_1,
        },
    )
    assert res2.status_code == 200
    done2 = [d for name, d in _parse_sse_events(res2.text) if name == "done"][0]
    assert done2["eval_applied"] is True
    assert done2["due_reviews_count"] >= 0
    updated2 = storage.get_study(study2.slug)
    assert updated2.roadmap_items[0].subitems[0].status != "mastered"

    # Case 3: Textual praise alone ("Correto! Perfeito!") without :::eval or practice evidence -> MUST NOT promote
    study3 = storage.create_study(
        StudyCreateRequest(title="Rust Praise Only", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[RoadmapItem(id="01-cargo", title="01 · Cargo")],
    )
    detail3 = storage.set_step_subitems(study3.slug, "01-cargo", ["1.1 · Cargo"])
    sub3_1 = detail3.roadmap_items[0].subitems[0].id

    monkeypatch.setattr(
        app_main,
        "get_registry",
        lambda: type("R", (), {"get": lambda self, p: _TextPraiseOnlyAdapter()})(),
    )
    res3 = client.post(
        f"/api/studies/{study3.slug}/sessions/default/stream",
        json={
            "message": "Entendi, obrigado!",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "active_item_id": "01-cargo",
            "active_subitem_id": sub3_1,
        },
    )
    assert res3.status_code == 200
    done3 = [d for name, d in _parse_sse_events(res3.text) if name == "done"][0]
    assert done3["eval_applied"] is False
    updated3 = storage.get_study(study3.slug)
    assert updated3.roadmap_items[0].subitems[0].status != "mastered"
