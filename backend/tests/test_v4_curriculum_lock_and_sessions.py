from __future__ import annotations

import json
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
from app.services.curriculum_validator import (
    can_access_subitem,
    compute_curriculum_state,
    find_next_subitem,
    validate_step_subtopics,
)
from app.services.storage import StorageService, utc_now_iso


def _titles(prefix: str = "1", count: int = 4) -> list[str]:
    return [f"{prefix}.{idx + 1} · Objetivo testável {idx + 1}" for idx in range(count)]


def _study_with_subitems(storage: StorageService, title: str, subitems: list[str] | None = None) -> StudyDetail:
    return storage.create_study(
        StudyCreateRequest(title=title, kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-passo",
                title="01 · Passo Central",
                subitems=[
                    RoadmapSubitem(id=f"01-passo--1-{idx + 1}", title=sub_title, status="not_seen")
                    for idx, sub_title in enumerate(subitems or _titles())
                ],
            )
        ],
    )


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


# ── curriculum_validator ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("role", "valid_count"),
    [
        ("setup", 2),
        ("intro", 3),
        ("bridge", 3),
        ("bridge", 5),
        ("core", 4),
        ("core", 12),
        ("capstone", 2),
        ("capstone", 4),
    ],
)
def test_validate_step_subtopics_role_bounds(role: str, valid_count: int) -> None:
    titles = [f"Objetivo testável {idx + 1}" for idx in range(valid_count)]
    report = validate_step_subtopics("Passo", role, titles)
    assert report["valid"] is True
    assert report["warnings"] == []
    assert report["split_suggested"] is False


@pytest.mark.parametrize(
    ("role", "count", "expected_min", "expected_max"),
    [
        ("setup", 4, 2, 3),
        ("intro", 1, 2, 3),
        ("bridge", 2, 3, 5),
        ("core", 3, 4, 12),
        ("capstone", 5, 2, 4),
    ],
)
def test_validate_step_subtopics_out_of_bounds(
    role: str, count: int, expected_min: int, expected_max: int
) -> None:
    titles = [f"Objetivo testável {idx + 1}" for idx in range(count)]
    report = validate_step_subtopics("Passo", role, titles)
    assert report["valid"] is False
    assert report["min_expected"] == expected_min
    assert report["max_expected"] == expected_max
    assert any("esperado" in warning for warning in report["warnings"])


def test_validate_step_subtopics_split_and_generic_titles() -> None:
    too_many = [f"Objetivo testável {idx + 1}" for idx in range(13)]
    report = validate_step_subtopics("Passo", "core", too_many)
    assert report["split_suggested"] is True
    assert report["valid"] is False

    generic = ["Subtópico 1", "Tópico 1", "Parte 1", "Introdução 1", ""]
    generic_report = validate_step_subtopics("Passo", "core", generic)
    assert generic_report["valid"] is False
    assert len(generic_report["warnings"]) >= len(generic)


# ── compute_curriculum_state ─────────────────────────────────────────────────


def _state_study(statuses: list[str], progression_mode: str = "linear_strict") -> StudyDetail:
    return StudyDetail(
        slug="estado",
        title="Estado",
        kind="free_topic",
        active_item_id="01-passo",
        active_subitem_id="01-passo--1-1",
        progression_mode=progression_mode,  # type: ignore[arg-type]
        roadmap_items=[
            RoadmapItem(
                id="01-passo",
                title="01 · Passo",
                subitems=[
                    RoadmapSubitem(
                        id=f"01-passo--1-{idx + 1}",
                        title=f"1.{idx + 1} · Objetivo {idx + 1}",
                        status=status,  # type: ignore[arg-type]
                    )
                    for idx, status in enumerate(statuses)
                ],
            )
        ],
    )


def test_compute_curriculum_state_linear_strict() -> None:
    study = _state_study(["not_seen", "not_seen", "not_seen", "not_seen"])
    states = compute_curriculum_state(study)
    assert states["01-passo--1-1"]["lock_state"] == "in_progress"
    assert states["01-passo--1-2"]["lock_state"] == "locked"
    assert states["01-passo--1-3"]["lock_state"] == "locked"
    assert states["01-passo--1-4"]["lock_state"] == "locked"
    assert "Conclua 1.1" in states["01-passo--1-2"]["lock_reason"]
    assert states["01-passo--1-1"]["session_id"] == "sub_01-passo--1-1"

    study.roadmap_items[0].subitems[0].status = "mastered"
    states = compute_curriculum_state(study)
    assert states["01-passo--1-1"]["lock_state"] == "mastered"
    assert states["01-passo--1-2"]["lock_state"] == "available"
    assert states["01-passo--1-3"]["lock_state"] == "locked"
    assert "Conclua 1.2" in states["01-passo--1-3"]["lock_reason"]

    allowed, reason = can_access_subitem(study, "01-passo--1-2")
    assert allowed is True and reason == ""
    allowed, reason = can_access_subitem(study, "01-passo--1-3")
    assert allowed is False and "Conclua 1.2" in reason
    next_item, next_sub = find_next_subitem(study, "01-passo--1-2")
    assert next_item is not None and next_sub is not None
    assert next_sub.id == "01-passo--1-3"


def test_compute_curriculum_state_free_mode_and_legacy_progress() -> None:
    study = _state_study(["not_seen", "not_seen", "not_seen", "not_seen"], progression_mode="free")
    states = compute_curriculum_state(study)
    assert all(state["lock_state"] != "locked" for state in states.values())
    assert states["01-passo--1-2"]["lock_state"] == "available"

    # No implicit grandfather rule: an in-flight "studying" subtopic behind the
    # frontier is locked unless the server-owned ledger lists it.
    legacy = _state_study(["not_seen", "studying", "not_seen", "not_seen"])
    legacy.active_subitem_id = "01-passo--1-2"
    legacy_states = compute_curriculum_state(legacy)
    assert legacy_states["01-passo--1-1"]["lock_state"] == "available"
    assert legacy_states["01-passo--1-2"]["lock_state"] == "locked"
    assert legacy_states["01-passo--1-3"]["lock_state"] == "locked"

    # Legacy studies are migrated by seeding the ledger; then progress is honoured.
    legacy.unlocked_subitem_ids = ["01-passo--1-2"]
    ledger_states = compute_curriculum_state(legacy)
    assert ledger_states["01-passo--1-2"]["lock_state"] == "in_progress"


# ── API: locks, isolated session, placement ──────────────────────────────────


def test_locked_subitem_session_and_stream_return_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Lock API")
    locked_id = study.roadmap_items[0].subitems[1].id

    client = TestClient(app_main.app)
    session_res = client.get(f"/api/studies/{study.slug}/subitems/{locked_id}/session")
    assert session_res.status_code == 409
    assert "Conclua 1.1" in session_res.json()["detail"]

    stream_res = client.post(
        f"/api/studies/{study.slug}/sessions/default/stream",
        json={
            "message": "Quero pular direto para 1.2",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "01-passo",
            "active_subitem_id": locked_id,
        },
    )
    assert stream_res.status_code == 409
    assert "Conclua 1.1" in stream_res.json()["detail"]

    missing_res = client.get(f"/api/studies/{study.slug}/subitems/nao-existe/session")
    assert missing_res.status_code == 404


def test_unlocked_subitem_session_creates_isolated_file_with_carryover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Isolated Sessions")
    item_id = study.roadmap_items[0].id
    first = study.roadmap_items[0].subitems[0]
    second = study.roadmap_items[0].subitems[1]

    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-first-correct",
            study_slug=study.slug,
            item_id=item_id,
            subitem_id=first.id,
            task_id="quiz-1-1",
            task_kind="quiz",
            outcome="correct",
            rubric_results=[
                RubricCriterionResult(criterion="Explicou o tempo morto", met=True)
            ],
            created_at=utc_now_iso(),
        ),
    )
    storage.patch_roadmap_subitem(study.slug, item_id, first.id, status="mastered")

    client = TestClient(app_main.app)
    res = client.get(f"/api/studies/{study.slug}/subitems/{second.id}/session")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["item_id"] == item_id
    assert body["subitem_id"] == second.id
    assert body["lock_state"] in ("available", "in_progress")
    assert body["session"]["item_id"] == item_id
    assert body["session"]["subitem_id"] == second.id
    assert body["carryover_summary"]
    assert len(body["carryover_summary"]) <= 2500
    assert "tempo morto" in body["carryover_summary"].lower()

    session_file = tmp_path / "studies" / study.slug / "sessions" / f"sub_{second.id}.json"
    assert session_file.exists()
    on_disk = json.loads(session_file.read_text(encoding="utf-8"))
    assert on_disk["item_id"] == item_id
    assert on_disk["subitem_id"] == second.id
    assert on_disk["carryover_summary"] == body["carryover_summary"]

    again = client.get(f"/api/studies/{study.slug}/subitems/{second.id}/session")
    assert again.status_code == 200
    assert again.json()["carryover_summary"] == body["carryover_summary"]

    # Legacy default session stays readable.
    default_res = client.get(f"/api/studies/{study.slug}/sessions/default")
    assert default_res.status_code == 200


def test_placement_pass_masters_and_unlocks_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Placement Pass")
    first = study.roadmap_items[0].subitems[0]
    second = study.roadmap_items[0].subitems[1]

    client = TestClient(app_main.app)
    res = client.post(
        f"/api/studies/{study.slug}/subitems/{first.id}/placement-pass",
        json={"evidence_summary": "Já aplico isso no trabalho", "score_note": "autoavaliação"},
    )
    assert res.status_code == 200, res.text
    detail = res.json()
    subitems = detail["roadmap_items"][0]["subitems"]
    assert subitems[0]["status"] == "mastered"
    assert subitems[0]["lock_state"] == "mastered"
    assert subitems[1]["lock_state"] != "locked"

    attempts = storage.list_attempts(study.slug, limit=10)
    placement = [attempt for attempt in attempts if attempt.task_id.startswith("placement-")]
    assert len(placement) == 1
    assert placement[0].outcome == "correct"
    assert placement[0].subitem_id == first.id
    assert "Já aplico isso no trabalho" in placement[0].tutor_feedback

    allowed, _ = can_access_subitem(storage.get_study(study.slug), second.id)
    assert allowed is True


def test_progression_mode_patch_unlocks_all_in_free_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Modo Livre")
    locked_id = study.roadmap_items[0].subitems[1].id

    client = TestClient(app_main.app)
    before = client.get(f"/api/studies/{study.slug}/subitems/{locked_id}/session")
    assert before.status_code == 409

    res = client.patch(
        f"/api/studies/{study.slug}/progression-mode",
        json={"progression_mode": "free"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["progression_mode"] == "free"
    assert all(
        sub["lock_state"] != "locked"
        for sub in res.json()["roadmap_items"][0]["subitems"]
    )

    after = client.get(f"/api/studies/{study.slug}/subitems/{locked_id}/session")
    assert after.status_code == 200


# ── SSE done payload ─────────────────────────────────────────────────────────


class _MasteringAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="stage", stage="practicing")
        yield StreamEvent(
            type="token",
            text=(
                "Boa, você demonstrou domínio.\n\n"
                ":::eval\n"
                "task_id: quiz-1-1\n"
                "outcome: correct\n"
                "next_action: advance\n"
                "feedback_summary: Dominou o objetivo 1.\n"
                ":::\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


class _MasteringRegistry:
    def get(self, provider: str):
        return _MasteringAdapter()


def test_stream_done_emits_completed_and_unlocked_subitem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(app_main, "get_registry", lambda: _MasteringRegistry())
    storage = StorageService()
    study = _study_with_subitems(storage, "SSE Unlock")
    first = study.roadmap_items[0].subitems[0]
    second = study.roadmap_items[0].subitems[1]

    client = TestClient(app_main.app)
    res = client.post(
        f"/api/studies/{study.slug}/sessions/default/stream",
        json={
            "message": "Acertei tudo: explicação completa.",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "01-passo",
            "active_subitem_id": first.id,
        },
    )
    assert res.status_code == 200, res.text
    done = [data for name, data in _parse_sse_events(res.text) if name == "done"][-1]
    assert done["completed_subitem"] == {
        "id": first.id,
        "title": first.title,
        "item_id": "01-passo",
    }
    assert done["unlocked_subitem"]["id"] == second.id
    assert done["unlocked_subitem"]["item_id"] == "01-passo"
    assert done["unlocked_subitem"]["session_id"] == f"sub_{second.id}"

    updated = storage.get_study(study.slug)
    assert updated.roadmap_items[0].subitems[0].status == "mastered"


# ── Post-audit 1 regressions: lock is an invariant, not a prompt effect ──────


def test_progress_block_cannot_bypass_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.storage import apply_progress_blocks

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Progress Lock")
    item_id = "01-passo"
    later = study.roadmap_items[0].subitems[3]

    bypass = ":::progress\nsubitem: 1.4\nstatus: studying\n:::\n"
    assert apply_progress_blocks(storage, study.slug, bypass, item_id) == "01-passo--1-1"
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[3].status == "not_seen"
    assert after.roadmap_items[0].subitems[3].lock_state == "locked"
    assert after.active_subitem_id == "01-passo--1-1"

    hijack = (
        ":::progress\n"
        "subitem: 1.1\n"
        "status: practicing\n"
        "next_subitem: 1.2\n"
        ":::\n"
    )
    apply_progress_blocks(storage, study.slug, hijack, item_id)
    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[0].status == "practicing"
    assert after.roadmap_items[0].subitems[1].status == "not_seen"
    assert after.active_subitem_id == "01-passo--1-1"
    assert later.id == "01-passo--1-4"


def test_patch_locked_subitem_raises_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Patch Lock")
    item = study.roadmap_items[0]
    locked = item.subitems[2]

    with pytest.raises(PermissionError):
        storage.patch_roadmap_subitem(study.slug, item.id, locked.id, status="studying")
    with pytest.raises(PermissionError):
        storage.patch_roadmap_subitem(study.slug, item.id, locked.id, active=True)

    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[2].status == "not_seen"
    assert after.active_subitem_id == item.subitems[0].id

    storage.set_progression_mode(study.slug, "free")
    updated = storage.patch_roadmap_subitem(study.slug, item.id, locked.id, status="studying")
    assert updated.roadmap_items[0].subitems[2].status == "studying"


def test_placement_respects_lock_and_advances_frontier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = _study_with_subitems(storage, "Placement Lock")
    item = study.roadmap_items[0]

    with pytest.raises(PermissionError):
        storage.mark_subitem_placed_out(study.slug, item.subitems[2].id)

    detail, completed, unlocked = storage.mark_subitem_placed_out_with_transition(
        study.slug, item.subitems[0].id, "Já aplico isso no dia a dia"
    )
    assert completed is not None and completed["id"] == item.subitems[0].id
    assert unlocked is not None and unlocked["id"] == item.subitems[1].id
    assert detail.active_subitem_id == item.subitems[1].id
    assert detail.roadmap_items[0].subitems[1].lock_state != "locked"
    assert item.subitems[0].id in detail.unlocked_subitem_ids
    assert item.subitems[1].id in detail.unlocked_subitem_ids


def test_flat_step_between_steps_blocks_the_next_subitem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Passo Plano", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="s1",
                title="01 · Base",
                subitems=[
                    RoadmapSubitem(id="s1--a", title="1.1 · Alpha"),
                    RoadmapSubitem(id="s1--b", title="1.2 · Beta"),
                ],
            ),
            RoadmapItem(id="s2", title="02 · Ponte Plana"),
            RoadmapItem(
                id="s3",
                title="03 · Avançado",
                subitems=[RoadmapSubitem(id="s3--a", title="3.1 · Gamma")],
            ),
        ],
    )

    storage.patch_roadmap_subitem(study.slug, "s1", "s1--a", status="mastered")
    storage.patch_roadmap_subitem(study.slug, "s1", "s1--b", status="mastered")
    detail = storage.get_study(study.slug)
    states = compute_curriculum_state(detail)
    assert states["s2"]["lock_state"] in ("available", "in_progress")
    assert states["s3--a"]["lock_state"] == "locked"
    assert "Conclua 2" in states["s3--a"]["lock_reason"]

    allowed, _ = can_access_subitem(detail, "s3--a")
    assert allowed is False
    next_item, next_sub = find_next_subitem(detail, "s1--b")
    assert next_item is not None and next_item.id == "s2"
    assert next_sub is None

    storage.patch_roadmap_item(study.slug, "s2", status="mastered")
    storage.advance_frontier(study.slug, completed_unit_id="s2")
    detail = storage.get_study(study.slug)
    allowed, _ = can_access_subitem(detail, "s3--a")
    assert allowed is True
    assert detail.active_subitem_id == "s3--a"


def test_roadmap_reapproval_preserves_mastered_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Reaprovação", kind="free_topic"))
    md = (
        "# Roadmap — Reaprovação\n\n"
        "- [ ] `s1` | 01 · Passo A\n"
        "  - [ ] `s1--a` | 1.1 · Alpha\n"
        "  - [ ] `s1--b` | 1.2 · Beta\n"
        "- [ ] `s2` | 02 · Passo B\n"
        "  - [ ] `s2--a` | 2.1 · Gamma\n"
    )
    storage.update_roadmap_md(study.slug, md)
    storage.patch_roadmap_subitem(study.slug, "s1", "s1--a", status="mastered")

    again = storage.update_roadmap_md(study.slug, md)
    assert again.roadmap_items[0].subitems[0].status == "mastered"
    assert "- [x] `s1--a`" in again.roadmap_md
    assert again.active_subitem_id == "s1--b"


def test_set_step_subitems_preserves_mastered_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Subguia", kind="free_topic"))
    md = (
        "# Roadmap — Subguia\n\n"
        "- [ ] `s1` | 01 · Passo A\n"
        "  - [ ] `s1--a` | 1.1 · Alpha\n"
        "  - [ ] `s1--b` | 1.2 · Beta\n"
    )
    storage.update_roadmap_md(study.slug, md)
    storage.patch_roadmap_subitem(study.slug, "s1", "s1--a", status="mastered")

    regenerated = storage.set_step_subitems(
        study.slug, "s1", ["1.1 · Alpha", "1.2 · Beta", "1.3 · Gama"]
    )
    subs = {sub.id: sub for sub in regenerated.roadmap_items[0].subitems}
    assert subs["s1--a"].status == "mastered"
    assert subs["s1--a"].title == "1.1 · Alpha"
    assert len(regenerated.roadmap_items[0].subitems) == 3

    dropped = storage.set_step_subitems(study.slug, "s1", ["1.2 · Beta"])
    subs = {sub.id: sub for sub in dropped.roadmap_items[0].subitems}
    assert "s1--a" in subs
    assert subs["s1--a"].status == "mastered"

    forced = storage.set_step_subitems(
        study.slug, "s1", ["1.1 · Alpha", "1.2 · Beta"], force=True
    )
    assert forced.roadmap_items[0].subitems[0].status == "not_seen"
