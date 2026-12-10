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
from app.adapters.base import StreamEvent  # noqa: E402
from app.schemas import (  # noqa: E402
    ChatMessage,
    RoadmapItem,
    RoadmapSubitem,
    StudyCreateRequest,
    StudyDetail,
    TutorConfig,
)
from app.services.domain_profiles import list_domain_profiles  # noqa: E402
from app.services.prompt_builder import build_prompts  # noqa: E402
from app.services.storage import StorageService  # noqa: E402


class _FakeSubitemStreamAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(type="stage", stage="practicing")
        yield StreamEvent(
            type="token",
            text=(
                "### Cargo e Workspaces\n"
                "Correto! Voce entendeu como `Cargo.toml` organiza pacotes e workspaces.\n\n"
                "```rust\nfn main() { println!(\"ok\"); }\n```\n\n"
                ":::eval\n"
                "task_id: q-cargo\n"
                "outcome: correct\n"
                "criteria_met:\n"
                "- Explicou Cargo.toml e workspaces\n"
                "feedback_summary: Muito bem! Dominou Cargo e workspaces.\n"
                "next_action: advance\n"
                ":::\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


class _FakeStreamRegistry:
    def get(self, provider: str):
        return _FakeSubitemStreamAdapter()


class _FailingRegistry:
    def get(self, provider: str):
        raise RuntimeError("CLI unavailable")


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


def test_domain_profiles_include_diagram_snippet() -> None:
    profiles = list_domain_profiles()
    assert len(profiles) == 8
    for profile in profiles:
        ids = {s.id for s in profile.snippets}
        assert "diagram" in ids, f"Missing diagram snippet in {profile.id}"
        diag = next(s for s in profile.snippets if s.id == "diagram")
        assert diag.label == "+ Diagrama"
        assert "mermaid" in diag.instruction.lower()


def test_prompt_builder_subguide_mermaid_and_roadmap_subitems() -> None:
    cfg = TutorConfig()

    # 1) Before roadmap approval ("Propor Guia Calibrado"): asks for 5-8 steps with 3-5 indented subitems
    study_empty = StudyDetail(
        slug="rust-base",
        title="Base de Rust",
        kind="free_topic",
        domain_profile="programming",
        roadmap_items=[],
    )
    history_probing = [
        ChatMessage(
            id="m1",
            role="user",
            content="Ja programo em Python e quero aprender Rust.",
            created_at="2026-12-03T10:00:00Z",
        )
    ]
    preview_empty = build_prompts(
        config=cfg,
        study=study_empty,
        user_message="Pode montar meu plano?",
        history=history_probing,
    )
    assert "setup" in preview_empty.system_prompt.lower()
    assert "core" in preview_empty.system_prompt.lower()
    assert "1.1 ·" in preview_empty.system_prompt
    assert "```mermaid" in preview_empty.system_prompt

    # 2) Active step with subitems: injects Guia Interno with <- FOCO ATUAL and permanence rule
    study_active = StudyDetail(
        slug="rust-base",
        title="Base de Rust",
        kind="free_topic",
        domain_profile="programming",
        active_item_id="01-base-rust",
        active_subitem_id="sub-1-2",
        roadmap_items=[
            RoadmapItem(
                id="01-base-rust",
                title="01 · Base do Rust e Cargo",
                status="studying",
                subitems=[
                    RoadmapSubitem(id="sub-1-1", title="1.1 · Cargo e Workspaces", status="mastered"),
                    RoadmapSubitem(id="sub-1-2", title="1.2 · Imutabilidade por padrao", status="practicing"),
                    RoadmapSubitem(id="sub-1-3", title="1.3 · Funcoes e retorno implicito", status="not_seen"),
                ],
            )
        ],
    )
    preview_active = build_prompts(
        config=cfg,
        study=study_active,
        user_message="Nao entendi let mut",
        active_item_id="01-base-rust",
        active_subitem_id="sub-1-2",
    )
    assert "## Guia Interno do Passo Ativo (Subtopicos)" in preview_active.system_prompt
    assert "[practicing] 1.2 · Imutabilidade por padrao (id: `sub-1-2`) <- FOCO ATUAL" in preview_active.system_prompt
    assert "MESMO subtópico" in preview_active.system_prompt
    assert ":::progress" in preview_active.system_prompt
    assert "```mermaid" in preview_active.system_prompt


def test_patch_subitem_and_subguide_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(app_main, "get_registry", lambda: _FailingRegistry())

    storage = StorageService()
    created = storage.create_study(
        StudyCreateRequest(
            title="Rust na Pratica",
            kind="free_topic",
            topic_description="Aprender ownership e cargo",
            domain_profile="programming",
        ),
        roadmap_items_override=[
            RoadmapItem(id="01-cargo", title="01 · Cargo e Fundamentos"),
            RoadmapItem(id="02-ownership", title="02 · Ownership e Borrowing"),
        ],
    )

    client = TestClient(app_main.app)

    # 1) POST /subguide with explicit subitems
    res_explicit = client.post(
        f"/api/studies/{created.slug}/roadmap/01-cargo/subguide",
        json={
            "subitems": [
                "1.1 · Cargo e Workspaces",
                "1.2 · Imutabilidade por padrao",
                "1.3 · Funcoes e expressoes",
            ]
        },
    )
    assert res_explicit.status_code == 200, res_explicit.text
    detail = res_explicit.json()
    step1 = detail["roadmap_items"][0]
    assert len(step1["subitems"]) == 3
    sub1_id = step1["subitems"][0]["id"]
    sub2_id = step1["subitems"][1]["id"]
    assert detail["active_subitem_id"] == sub1_id

    # 2) PATCH locked sub2 under linear_strict -> 409; unlocked sub1 -> 200; in free mode sub2 -> 200
    res_locked = client.patch(
        f"/api/studies/{created.slug}/roadmap/01-cargo/subitems/{sub2_id}",
        json={"status": "practicing", "active": True},
    )
    assert res_locked.status_code == 409, res_locked.text

    res_free = client.patch(
        f"/api/studies/{created.slug}/progression-mode",
        json={"progression_mode": "free"},
    )
    assert res_free.status_code == 200, res_free.text

    res_patch = client.patch(
        f"/api/studies/{created.slug}/roadmap/01-cargo/subitems/{sub2_id}",
        json={"status": "practicing", "active": True},
    )
    assert res_patch.status_code == 200, res_patch.text
    patched = res_patch.json()
    assert patched["active_subitem_id"] == sub2_id
    assert patched["roadmap_items"][0]["status"] == "studying"
    assert patched["roadmap_items"][0]["subitems"][1]["status"] == "practicing"

    # 3) POST /subguide with generate_with_ai=True (deterministic fallback when CLI unavailable)
    res_ai_fallback = client.post(
        f"/api/studies/{created.slug}/roadmap/02-ownership/subguide",
        json={"generate_with_ai": True},
    )
    assert res_ai_fallback.status_code == 200, res_ai_fallback.text
    step2 = res_ai_fallback.json()["roadmap_items"][1]
    assert 2 <= len(step2["subitems"]) <= 12
    assert step2["subitems"][0]["title"].startswith("2.1 ·")

    # Patching a subitem on a not_seen step promotes the parent step
    res_patch_step2 = client.patch(
        f"/api/studies/{created.slug}/roadmap/02-ownership/subitems/{step2['subitems'][0]['id']}",
        json={"status": "practicing", "active": True},
    )
    assert res_patch_step2.status_code == 200, res_patch_step2.text
    assert res_patch_step2.json()["roadmap_items"][1]["status"] == "practicing"


def test_stream_chat_applies_progress_and_auto_syncs_notebook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(app_main, "get_registry", lambda: _FakeStreamRegistry())

    storage = StorageService()
    created = storage.create_study(
        StudyCreateRequest(
            title="Rust Stream Auto-Sync",
            kind="free_topic",
            topic_description="Testar progresso e caderno automatico",
            domain_profile="programming",
        ),
        roadmap_items_override=[
            RoadmapItem(id="01-cargo", title="01 · Cargo e Fundamentos"),
        ],
    )
    detail = storage.set_step_subitems(
        created.slug,
        "01-cargo",
        [
            "1.1 · Cargo e Workspaces",
            "1.2 · Imutabilidade por padrao",
        ],
    )
    sub1_id = detail.roadmap_items[0].subitems[0].id
    sub2_id = detail.roadmap_items[0].subitems[1].id

    from app.schemas import AttemptRecord
    storage.append_attempt(
        created.slug,
        AttemptRecord(
            id="att-sub1-ok",
            study_slug=created.slug,
            item_id="01-cargo",
            subitem_id=sub1_id,
            task_id="q-cargo",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-03T11:00:00Z",
        ),
    )

    client = TestClient(app_main.app)
    res = client.post(
        f"/api/studies/{created.slug}/sessions/default/stream",
        json={
            "message": "Acertei o quiz! Cargo.toml gerencia dependencias e workspaces.",
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "01-cargo",
            "active_subitem_id": sub1_id,
        },
    )
    assert res.status_code == 200, res.text
    events = _parse_sse_events(res.text)
    done_events = [data for name, data in events if name == "done"]
    assert len(done_events) == 1
    done = done_events[0]
    assert done["notebook_updated"] is True
    assert done["active_subitem_id"] == sub2_id

    # Verify subitem 1.1 became mastered and 1.2 became active/unlocked
    updated_study = storage.get_study(created.slug)
    assert updated_study.active_subitem_id == sub2_id
    assert updated_study.roadmap_items[0].subitems[0].status == "mastered"
    assert updated_study.roadmap_items[0].subitems[1].lock_state != "locked"

    # Verify steps/01-cargo.md notebook was created and populated automatically
    nb = storage.get_step_notebook(created.slug, "01-cargo")
    assert "Cargo e Workspaces" in nb.content_md
