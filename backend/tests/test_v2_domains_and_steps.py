from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator

import pytest

from app.schemas import ChatMessage, RoadmapItem, SourceRecord, StudyCreateRequest
from app.services.domain_profiles import get_domain_profile, list_domain_profiles, suggest_domain_profile
from app.services.memory_observer import observe_study_memory
from app.services.storage import StorageService


@dataclass(frozen=True)
class _Event:
    type: str
    text: str = ""
    stage: str | None = None
    meta: dict | None = None


@dataclass(frozen=True)
class _Status:
    provider: str
    label: str
    available: bool = True
    executable: str | None = "mock.exe"
    reason: str | None = None
    models: list = field(default_factory=list)


class _MockAdapter:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def status(self) -> _Status:
        return _Status(provider="claude", label="Claude", available=True)

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: str = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 60.0,
    ) -> AsyncIterator[_Event]:
        yield _Event(type="token", text=f"```json\n{json.dumps(self._payload)}\n```")
        yield _Event(type="done")


class _MockRegistry:
    def __init__(self, payload: dict) -> None:
        self._adapter = _MockAdapter(payload)

    def list_statuses(self) -> list[_Status]:
        return [self._adapter.status()]

    def get(self, provider: str) -> _MockAdapter:
        return self._adapter


def test_domain_profiles_catalog_and_suggestion() -> None:
    profiles = list_domain_profiles()
    assert [p.id for p in profiles] == [
        "programming",
        "languages",
        "math_science",
        "business_law_finance",
        "skill_performance",
        "general",
        "platform_course",
        "corporate_onboarding",
    ]

    lang = get_domain_profile("languages")
    assert "repositório" not in lang.probing_guidance.lower()
    assert "código" not in lang.probing_guidance.lower()
    assert "Simular diálogo" in [s.label for s in lang.snippets]

    assert suggest_domain_profile("Inglês para reuniões técnicas")[0] == "languages"
    assert suggest_domain_profile("Rust Ownership", kind="free_topic")[0] == "programming"
    assert suggest_domain_profile("Qualquer coisa", kind="local_repo")[0] == "programming"
    assert suggest_domain_profile("Cálculo Diferencial e Integral")[0] == "math_science"
    assert suggest_domain_profile("Direito Tributário e Finanças")[0] == "business_law_finance"
    assert suggest_domain_profile("História da Arte Moderna")[0] == "general"


def test_storage_v2_manifest_steps_sources_and_graph(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(
            title="Rust Ownership",
            kind="free_topic",
            domain_profile="programming",
            research_mode="web_research",
        ),
        roadmap_items_override=[
            RoadmapItem(id="01-base-rust", title="01 · Base do Rust"),
            RoadmapItem(id="02-ownership", title="02 · Ownership e Borrowing"),
        ],
        roadmap_origin="ai_generated",
    )

    assert study.domain_profile == "programming"
    assert study.research_mode == "web_research"
    assert Path(study.data_dir).name == "rust-ownership"
    manifest_rels = {f.rel_path for f in study.files_manifest}
    assert {"roadmap.md", "memory.md", "notes.md", "sources.json", "knowledge.jsonl", "sessions/default.json"} <= manifest_rels

    # Manual patch sets status_origin = "manual"
    patched = storage.patch_roadmap_item(study.slug, "01-base-rust", status="practicing")
    assert patched.roadmap_items[0].status == "practicing"

    # Step notebook auto-initialization and manual update
    nb = storage.get_step_notebook(study.slug, "02-ownership")
    assert "## Conceitos Aprendidos" in nb.content_md
    assert "## Evidências e Próxima Revisão" in nb.content_md

    updated_nb = storage.update_step_notebook(
        study.slug,
        "02-ownership",
        nb.content_md + "\n- Borrowing imutável vs mutável\n",
    )
    # Wait: putting under ## Conceitos Aprendidos specifically builds concept nodes in graph
    nb_with_concept = nb.content_md.replace(
        "## Conceitos Aprendidos\n",
        "## Conceitos Aprendidos\n\n- Ownership e Borrowing\n",
    )
    updated_nb = storage.update_step_notebook(study.slug, "02-ownership", nb_with_concept)
    assert updated_nb.evidence_count == 1

    # Path traversal blocked on step item_id
    with pytest.raises(ValueError):
        storage.get_step_notebook(study.slug, "../evil")

    # Knowledge graph derived cleanly
    graph = storage.get_knowledge_graph(study.slug)
    node_ids = {n.id for n in graph.nodes}
    assert "01-base-rust" in node_ids
    assert "02-ownership" in node_ids
    assert "concept-ownership-e-borrowing" in node_ids
    assert any(e.from_id == "01-base-rust" and e.to_id == "02-ownership" and e.relation == "sequência" for e in graph.edges)
    assert any(e.from_id == "02-ownership" and e.to_id == "concept-ownership-e-borrowing" and e.relation == "parte de" for e in graph.edges)
    step_node_1 = next(n for n in graph.nodes if n.id == "01-base-rust")
    assert step_node_1.status_origin == "manual"

    # Sources persistence
    src = SourceRecord(
        id="src_1",
        kind="url",
        title="The Rust Book",
        url="https://doc.rust-lang.org/book/",
        excerpt="Ownership is Rust's most unique feature...",
        char_count=42,
        fetched_at="2026-12-03T10:20:00Z",
        origin="user_added",
    )
    storage.add_source(study.slug, src, "Ownership is Rust's most unique feature.")
    assert len(storage.list_sources(study.slug)) == 1
    assert "unique feature" in storage.read_source_text(study.slug, "src_1")
    assert storage.get_study(study.slug).sources_count == 1
    storage.delete_source(study.slug, "src_1")
    assert len(storage.list_sources(study.slug)) == 0


async def test_memory_observer_enriches_step_notebook_and_guards_mastered(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Inglês B1", kind="free_topic", domain_profile="languages"),
        roadmap_items_override=[RoadmapItem(id="01-small-talk", title="01 · Small Talk")],
    )

    # Pre-seed manual note in step notebook
    nb = storage.get_step_notebook(study.slug, "01-small-talk")
    manual_content = nb.content_md.replace(
        "## Exemplos Salvos\n",
        "## Exemplos Salvos\n\n- Minha anotação manual: How have you been?\n",
    )
    storage.update_step_notebook(study.slug, "01-small-talk", manual_content)

    # Single expositive message (no quiz/checkpoint) should NOT promote to mastered
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="m1",
            role="user",
            content="Como puxar assunto em reuniões em inglês?",
            created_at="2026-12-03T10:20:00Z",
        ),
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="m2",
            role="assistant",
            content="Você pode usar expressões como 'How was your weekend?' antes da pauta.",
            created_at="2026-12-03T10:20:05Z",
        ),
    )

    registry = _MockRegistry(
        {
            "journey_summary": "Praticando small talk em inglês.",
            "observations": ["Aprendeu abertura informal educada para reuniões."],
            "notes": ["Small talk: 'How was your weekend?'"],
            "step_concepts": ["Openers para reuniões"],
            "step_hits": ["Identificou contexto apropriado"],
            "step_doubts": [],
            "recommended_status": "mastered",
        }
    )

    res = await observe_study_memory(slug=study.slug, storage=storage, registry=registry)
    assert res["observations_added"] == 1

    # Guardrail capped status at practicing (not mastered) because only 1 expositive turn
    study_after = storage.get_study(study.slug)
    assert study_after.roadmap_items[0].status == "practicing"

    nb_after = storage.get_step_notebook(study.slug, "01-small-talk")
    assert nb_after.status_origin == "observed"
    assert "Minha anotação manual: How have you been?" in nb_after.content_md
    assert "Openers para reuniões" in nb_after.content_md
    assert "Identificou contexto apropriado" in nb_after.content_md

    graph = storage.get_knowledge_graph(study.slug)
    assert any(n.id == "concept-openers-para-reunioes" for n in graph.nodes)
