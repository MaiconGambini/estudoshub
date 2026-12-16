from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.adapters.base import StreamEvent
from app.schemas import (
    AttemptRecord,
    RoadmapItem,
    RoadmapSubitem,
    RubricCriterionResult,
    StudyCreateRequest,
    StudyDetail,
)
from app.services.challenge_service import infer_challenge_language, is_challenge_eligible
from app.services.storage import StorageService, utc_now_iso


def _two_module_items() -> list[RoadmapItem]:
    return [
        RoadmapItem(
            id="01-fundamentos",
            title="01 · Fundamentos",
            subitems=[
                RoadmapSubitem(id="01-fundamentos--1-1", title="1.1 · Variáveis e tipos", status="not_seen"),
                RoadmapSubitem(id="01-fundamentos--1-2", title="1.2 · Funções e escopo", status="not_seen"),
            ],
        ),
        RoadmapItem(
            id="02-estruturas",
            title="02 · Estruturas",
            subitems=[
                RoadmapSubitem(id="02-estruturas--2-1", title="2.1 · Listas e dicionários", status="not_seen"),
                RoadmapSubitem(id="02-estruturas--2-2", title="2.2 · Iteradores", status="not_seen"),
            ],
        ),
    ]


def _create_prog_study(
    storage: StorageService,
    title: str = "Python Arena",
    *,
    kind: str = "free_topic",
    domain_profile: str = "programming",
) -> StudyDetail:
    return storage.create_study(
        StudyCreateRequest(
            title=title,
            kind=kind,  # type: ignore[arg-type]
            domain_profile=domain_profile,  # type: ignore[arg-type]
        ),
        roadmap_items_override=_two_module_items(),
    )


def _master_subitem(storage: StorageService, slug: str, item_id: str, subitem_id: str) -> StudyDetail:
    storage.append_attempt(
        slug,
        AttemptRecord(
            id=f"att_{subitem_id}",
            study_slug=slug,
            item_id=item_id,
            subitem_id=subitem_id,
            task_kind="code_full",
            outcome="correct",
            rubric_results=[RubricCriterionResult(criterion="Corretude", met=True)],
            created_at=utc_now_iso(),
        )
    )
    return storage.patch_roadmap_subitem(
        slug, item_id, subitem_id, status="mastered", status_origin="observed"
    )


def _parse_sse_events(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    current_event = "message"
    for line in raw_body.splitlines():
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            payload = line.split(":", 1)[1].strip()
            events.append((current_event, json.loads(payload)))
    return events


def test_challenge_eligibility_and_language_inference(tmp_path: Path) -> None:
    storage = StorageService(data_dir=tmp_path)

    prog = _create_prog_study(storage, "Python Mastery", domain_profile="programming")
    assert is_challenge_eligible(prog) is True
    assert infer_challenge_language(prog) == "python"
    assert prog.roadmap_items[0].challenge_summary is not None
    assert prog.roadmap_items[0].challenge_summary.status == "locked"

    rust_study = _create_prog_study(storage, "Rust Basics", kind="local_repo", domain_profile="programming")
    assert infer_challenge_language(rust_study) == "rust"

    js_study = _create_prog_study(storage, "TypeScript & React", domain_profile="programming")
    assert infer_challenge_language(js_study) == "javascript"

    gen = _create_prog_study(storage, "História Antiga", kind="free_topic", domain_profile="general")
    assert is_challenge_eligible(gen) is False
    assert gen.roadmap_items[0].challenge_summary is None

    course = _create_prog_study(storage, "Onboarding Corp", kind="course", domain_profile="platform_course")
    assert is_challenge_eligible(course) is False
    assert course.roadmap_items[0].challenge_summary is None


def test_module_gate_and_skip_unlock_next_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Python Gate")

    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-1")
    after_m1 = _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-2")

    # Module 01 challenge is now unlocked, while Module 02.1 remains gated!
    m1_summary = after_m1.roadmap_items[0].challenge_summary
    assert m1_summary is not None
    assert m1_summary.status == "available"

    m2_first = after_m1.roadmap_items[1].subitems[0]
    assert m2_first.lock_state == "locked"
    assert "Desafio do Módulo" in m2_first.lock_reason

    client = TestClient(app_main.app)
    skip_resp = client.post(f"/api/studies/{study.slug}/challenges/01-fundamentos/skip")
    assert skip_resp.status_code == 200
    body = skip_resp.json()
    assert body["challenge_set"]["status"] == "skipped"
    assert body["unlocked_next_module"]["id"] == "02-estruturas--2-1"

    refreshed = storage.get_study(study.slug)
    assert refreshed.roadmap_items[0].challenge_summary is not None
    assert refreshed.roadmap_items[0].challenge_summary.status == "skipped"
    assert refreshed.roadmap_items[1].subitems[0].lock_state in ("available", "in_progress")


def test_non_retroactive_lock_on_already_unlocked_module(tmp_path: Path) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Rust Legacy")

    # Simulate legacy study where 01.* are mastered and 02.1 is already in unlocked_subitem_ids
    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-1")
    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-2")

    meta = storage._read_study_meta(study.slug)
    ledger = list(meta.get("unlocked_subitem_ids") or [])
    ledger.append("02-estruturas--2-1")
    meta["unlocked_subitem_ids"] = ledger
    storage._write_study_meta(study.slug, meta)

    loaded = storage.get_study(study.slug)
    assert loaded.roadmap_items[0].challenge_summary is not None
    assert loaded.roadmap_items[0].challenge_summary.status == "available"
    assert loaded.roadmap_items[1].subitems[0].lock_state in ("available", "in_progress")
    assert loaded.roadmap_items[1].subitems[1].lock_state == "locked"
    assert "2.1" in loaded.roadmap_items[1].subitems[1].lock_reason


def test_full_python_arena_flow_run_submit_masking_hints_draft_and_unlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Python Full Flow")
    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-1")
    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-2")

    client = TestClient(app_main.app)

    # 404 before generation
    r_missing = client.get(f"/api/studies/{study.slug}/challenges/01-fundamentos")
    assert r_missing.status_code == 404

    # Generate deterministic challenge set (no provider/model passed)
    r_gen = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/generate",
        json={},
    )
    assert r_gen.status_code == 200
    cset = r_gen.json()
    assert cset["language"] == "python"
    assert len(cset["problems"]) == 3
    assert [p["difficulty"] for p in cset["problems"]] == ["easy", "medium", "hard"]
    assert [p["status"] for p in cset["problems"]] == ["available", "locked", "locked"]

    # Hidden test cases must be masked
    easy_tcs = cset["problems"][0]["test_cases"]
    hidden_tcs = [tc for tc in easy_tcs if tc["hidden"]]
    assert len(hidden_tcs) == 2
    for tc in hidden_tcs:
        assert tc["stdin"] == ""
        assert tc["expected_stdout"] == ""
        assert tc["input_display"] == "Caso oculto"
        assert tc["expected_display"] == "Oculto"

    # Cannot submit locked p_medium -> 409
    r_locked = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_medium/run",
        json={"code": "print(1)", "mode": "submit"},
    )
    assert r_locked.status_code == 409

    # Draft persistence
    r_draft = client.put(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/draft",
        json={"code": "# rascunho\nprint(0)"},
    )
    assert r_draft.status_code == 200
    assert r_draft.json()["problems"][0]["user_code"] == "# rascunho\nprint(0)"

    # Hint reveal
    r_hint = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/hint"
    )
    assert r_hint.status_code == 200
    assert r_hint.json()["hints_revealed"] == 1
    assert r_hint.json()["total_hints"] == 3

    # Run mode: only visible test cases (3)
    easy_solution = "import sys\nprint(sum(int(x) for x in sys.stdin.read().split()))\n"
    r_run = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/run",
        json={"code": easy_solution, "mode": "run"},
    )
    assert r_run.status_code == 200
    run_body = r_run.json()
    assert run_body["mode"] == "run"
    assert run_body["passed_all"] is True
    assert run_body["total_count"] == 3
    assert run_body["problem_status"] == "available"

    # Submit failing only on hidden test (passes visible 1+2+3+4=10, 10-3+5=12, 42=42, fails 0 0 0 0 -> 0)
    cheat_code = (
        "import sys\n"
        "s = sys.stdin.read().strip()\n"
        "if s == '1 2 3 4': print(10)\n"
        "elif s == '10 -3 5': print(12)\n"
        "elif s == '42': print(42)\n"
        "else: print(999)\n"
    )
    r_fail = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/run",
        json={"code": cheat_code, "mode": "submit"},
    )
    assert r_fail.status_code == 200
    fail_body = r_fail.json()
    assert fail_body["passed_all"] is False
    assert fail_body["passed_count"] == 3
    assert fail_body["total_count"] == 5
    assert fail_body["hidden_failed"] == 2
    assert fail_body["ai_feedback"] != ""
    # Hidden test_results must not leak expected_stdout
    for tr in fail_body["test_results"]:
        if tr["name"].startswith("Caso oculto"):
            assert tr["expected_stdout"] == ""
            assert tr["stdout"] == ""

    # Submit real easy solution -> unlocks medium
    r_easy = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/run",
        json={"code": easy_solution, "mode": "submit"},
    )
    assert r_easy.status_code == 200
    assert r_easy.json()["passed_all"] is True
    assert r_easy.json()["problem_status"] == "solved"
    assert r_easy.json()["unlocked_next_difficulty"] == "medium"

    # Submit medium solution -> unlocks hard
    medium_solution = (
        "import sys\n"
        "vals = sorted({int(x) for x in sys.stdin.read().split()}, reverse=True)\n"
        "print(vals[1] if len(vals) >= 2 else 'NONE')\n"
    )
    r_med = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_medium/run",
        json={"code": medium_solution, "mode": "submit"},
    )
    assert r_med.status_code == 200
    assert r_med.json()["passed_all"] is True
    assert r_med.json()["unlocked_next_difficulty"] == "hard"

    # Submit hard solution -> completes challenge & unlocks module 02.1!
    hard_solution = (
        "import sys\n"
        "lines = [l.strip() for l in sys.stdin.read().splitlines() if l.strip()]\n"
        "target = int(lines[0])\n"
        "nums = [int(x) for x in lines[1].split()] if len(lines) > 1 else []\n"
        "seen = set()\n"
        "found = False\n"
        "for x in nums:\n"
        "    if (target - x) in seen:\n"
        "        found = True\n"
        "        break\n"
        "    seen.add(x)\n"
        "print('YES' if found else 'NO')\n"
    )
    r_hard = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_hard/run",
        json={"code": hard_solution, "mode": "submit"},
    )
    assert r_hard.status_code == 200
    hard_body = r_hard.json()
    assert hard_body["passed_all"] is True
    assert hard_body["challenge_status"] == "completed"
    assert hard_body["unlocked_next_module"]["id"] == "02-estruturas--2-1"

    updated_study = storage.get_study(study.slug)
    assert updated_study.roadmap_items[0].challenge_summary is not None
    assert updated_study.roadmap_items[0].challenge_summary.status == "completed"
    assert updated_study.roadmap_items[1].subitems[0].lock_state in ("available", "in_progress")


def test_node_execution_and_free_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not shutil.which("node"):
        pytest.skip("node not installed in test environment")

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Node JS Mastery", domain_profile="programming")
    storage.set_progression_mode(study.slug, "free")

    client = TestClient(app_main.app)
    r_gen = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/generate",
        json={},
    )
    assert r_gen.status_code == 200
    cset = r_gen.json()
    assert cset["language"] == "javascript"
    # In free mode, all 3 problems are available immediately
    assert [p["status"] for p in cset["problems"]] == ["available", "available", "available"]

    js_easy = (
        "const fs = require('fs');\n"
        "const nums = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).filter(Boolean).map(Number);\n"
        "console.log(nums.reduce((a, b) => a + b, 0));\n"
    )
    r_sub = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/run",
        json={"code": js_easy, "mode": "submit"},
    )
    assert r_sub.status_code == 200
    assert r_sub.json()["passed_all"] is True
    assert r_sub.json()["problem_status"] == "solved"


def test_stream_chat_done_emits_unlocked_challenge_on_last_subitem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Python SSE Test", domain_profile="programming")
    _master_subitem(storage, study.slug, "01-fundamentos", "01-fundamentos--1-1")

    sub2_id = "01-fundamentos--1-2"
    sess_resp = storage.get_or_create_subitem_session(study.slug, sub2_id)
    session_id = sess_resp.session.id

    class _FakeAdapter:
        async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
            yield StreamEvent(type="stage", stage="practicing")
            yield StreamEvent(
                type="token",
                text=(
                    "Excelente!\n\n"
                    ":::eval\n"
                    "task_id: quiz-1-2\n"
                    "outcome: correct\n"
                    "next_action: advance\n"
                    "feedback_summary: Dominou o último subtópico.\n"
                    ":::\n"
                ),
            )
            yield StreamEvent(type="done", text="ok")

    class _FakeRegistry:
        def get(self, provider: str):
            return _FakeAdapter()

    monkeypatch.setattr(app_main, "get_registry", lambda: _FakeRegistry())

    client = TestClient(app_main.app)
    resp = client.post(
        f"/api/studies/{study.slug}/sessions/{session_id}/stream",
        json={
            "message": "Minha resposta",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "01-fundamentos",
            "active_subitem_id": sub2_id,
        },
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    done_events = [data for ev, data in events if ev == "done"]
    assert len(done_events) == 1
    done = done_events[0]
    assert done["completed_subitem"]["id"] == sub2_id
    assert done["unlocked_subitem"] is None
    assert done["unlocked_challenge"] == {
        "item_id": "01-fundamentos",
        "item_title": "01 · Fundamentos",
    }


def test_challenge_path_traversal_and_non_eligible_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    gen = _create_prog_study(storage, "História", kind="free_topic", domain_profile="general")

    client = TestClient(app_main.app)
    r_bad_study = client.post(
        f"/api/studies/{gen.slug}/challenges/01-fundamentos/generate",
        json={},
    )
    assert r_bad_study.status_code == 400

    r_trav = client.get(f"/api/studies/{gen.slug}/challenges/..%2Fsecret")
    assert r_trav.status_code in (400, 404)


def test_review_regressions_skip_guard_hidden_mask_and_pointer_stay_unlocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regressions from R-ARENA review (B1 skip guard, B2 hidden stdout mask, B3 active pointer)."""
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_prog_study(storage, "Python Guards")
    client = TestClient(app_main.app)

    # B1: skip on a locked module (nothing mastered yet) must return 409 and NOT unlock module 02
    r_skip_locked = client.post(f"/api/studies/{study.slug}/challenges/01-fundamentos/skip")
    assert r_skip_locked.status_code == 409
    assert storage.get_study(study.slug).roadmap_items[1].subitems[0].lock_state == "locked"

    # Master module 01 subitems -> module 02 stays locked AND B3 active_subitem_id must NOT land on locked 2.1
    storage.patch_roadmap_subitem(study.slug, "01-fundamentos", "01-fundamentos--1-1", status="mastered")
    storage.patch_roadmap_subitem(study.slug, "01-fundamentos", "01-fundamentos--1-2", status="mastered")
    detail = storage.get_study(study.slug)
    assert detail.roadmap_items[1].subitems[0].lock_state == "locked"
    assert detail.active_subitem_id != "02-estruturas--2-1"

    # B2: echoing stdin on a hidden test case must NOT leak hidden stdin into resp.stdout or attempt.stdout
    gen = client.post(f"/api/studies/{study.slug}/challenges/01-fundamentos/generate", json={})
    assert gen.status_code == 200
    echo_code = (
        "import sys\n"
        "raw = sys.stdin.read().strip()\n"
        "if raw == '1 2 3 4': print(10)\n"
        "elif raw == '10 -3 5': print(12)\n"
        "elif raw == '42': print(42)\n"
        "else: print(raw)\n"
    )
    r_hidden = client.post(
        f"/api/studies/{study.slug}/challenges/01-fundamentos/problems/p_easy/run",
        json={"code": echo_code, "mode": "submit"},
    )
    assert r_hidden.status_code == 200
    body = r_hidden.json()
    assert body["passed_all"] is False
    assert body["hidden_failed"] >= 1
    assert body["stdout"] == ""
    assert body["stderr"] == ""
    saved_attempt = body["challenge_set"]["problems"][0]["attempts"][-1]
    assert saved_attempt["stdout"] == ""
    assert saved_attempt["stderr"] == ""

