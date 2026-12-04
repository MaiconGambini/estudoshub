from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator

from fastapi.testclient import TestClient

from app import main
from app.main import app
from app.schemas import ChatMessage, StudyCreateRequest, TutorConfig
from app.services.memory_observer import MAX_JOURNEY_SUMMARY_CHARS, observe_study_memory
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


class _MockObserverAdapter:
    def __init__(self, payload: dict | None = None, *, available: bool = True, fail: bool = False) -> None:
        self._payload = payload or {}
        self._available = available
        self._fail = fail

    def status(self) -> _Status:
        return _Status(provider="claude", label="Claude", available=self._available)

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
        if self._fail:
            raise RuntimeError("Simulated CLI failure")
        yield _Event(type="token", text=f"```json\n{json.dumps(self._payload)}\n```")
        yield _Event(type="done")


class _MockRegistry:
    def __init__(self, adapter: _MockObserverAdapter) -> None:
        self._adapter = adapter

    def list_statuses(self) -> list[_Status]:
        return [self._adapter.status()]

    def get(self, provider: str) -> _MockObserverAdapter:
        return self._adapter


def _seed_study_with_messages(storage: StorageService) -> str:
    from app.schemas import RoadmapItem

    study = storage.create_study(
        StudyCreateRequest(title="Observational Memory", kind="free_topic", topic_description="Attention"),
        roadmap_items_override=[
            RoadmapItem(id="01-fundamentos", title="01 · Fundamentos de Attention", status="studying"),
            RoadmapItem(id="02-pratica", title="02 · Prática", status="not_seen"),
        ],
    )
    storage.update_notes_md(study.slug, "# Notas\n\n- Minha anotação manual importante.\n")
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="m1",
            role="user",
            content="Me explica Scaled Dot-Product Attention",
            thinking_draft="Acho que divide por sqrt(d_k) pela variância.",
            created_at="2026-12-02T16:50:00Z",
        ),
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="m2",
            role="assistant",
            content="Exato!\n:::quiz\nquestion: Por que sqrt(d_k)?\nanswer: B\n:::",
            created_at="2026-12-02T16:50:10Z",
        ),
    )
    return study.slug


async def test_memory_observer_with_mock_adapter_and_no_downgrade(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    storage.save_config(TutorConfig(fast_provider="opencode", fast_model="opencode-go/deepseek-v4.1-flash"))
    slug = _seed_study_with_messages(storage)
    from app.schemas import AttemptRecord
    storage.append_attempt(
        slug,
        AttemptRecord(
            id="att-seed-1",
            study_slug=slug,
            item_id="01-fundamentos",
            task_id="q-seed",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-02T16:50:15Z",
        ),
    )

    long_summary = "Resumo detalhado da jornada. " * 40  # > 600 chars to test cap
    adapter = _MockObserverAdapter(
        {
            "journey_summary": long_summary,
            "observations": [
                "Compreende que a divisão por sqrt(d_k) estabiliza a variância do softmax.",
                "Respondeu bem à analogia de temperatura.",
            ],
            "notes": ["Scaled Dot-Product Attention: softmax(QK^T / sqrt(d_k))V."],
            "recommended_status": "mastered",
        }
    )

    res = await observe_study_memory(slug=slug, storage=storage, registry=_MockRegistry(adapter))
    assert res["observations_added"] == 2
    assert res["roadmap_updated"] is True
    assert "estabiliza a variância" in res["memory_md"]
    assert "Minha anotação manual importante." in res["notes_md"]
    assert "Scaled Dot-Product Attention" in res["notes_md"]

    # Journey summary must respect ~600 char cap
    summary_section = res["memory_md"].split("## Resumo da Jornada\n")[1].split("\n\n")[0]
    assert len(summary_section) <= MAX_JOURNEY_SUMMARY_CHARS

    # Roadmap item upgraded to mastered
    study_after = storage.get_study(slug)
    assert study_after.roadmap_items[0].status == "mastered"

    # Re-running with duplicate observations and lower recommended_status must NOT duplicate or downgrade
    adapter_downgrade = _MockObserverAdapter(
        {
            "journey_summary": "Resumo atualizado",
            "observations": ["Compreende que a divisão por sqrt(d_k) estabiliza a variância do softmax."],
            "notes": [],
            "recommended_status": "studying",
        }
    )
    res2 = await observe_study_memory(slug=slug, storage=storage, registry=_MockRegistry(adapter_downgrade))
    assert res2["observations_added"] == 0
    assert res2["roadmap_updated"] is False
    assert storage.get_study(slug).roadmap_items[0].status == "mastered"


async def test_memory_observer_heuristic_fallback_when_adapter_unavailable(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    slug = _seed_study_with_messages(storage)
    from app.schemas import AttemptRecord
    storage.append_attempt(
        slug,
        AttemptRecord(
            id="att-seed-1",
            study_slug=slug,
            item_id="01-fundamentos",
            task_id="q-seed",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-02T16:50:15Z",
        ),
    )

    adapter_down = _MockObserverAdapter(available=False, fail=True)
    res = await observe_study_memory(slug=slug, storage=storage, registry=_MockRegistry(adapter_down))
    assert res["observations_added"] >= 1
    assert "Scaled Dot-Product Attention" in res["memory_md"]
    assert "Minha anotação manual importante." in res["notes_md"]


def test_memory_observe_api_endpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    slug = _seed_study_with_messages(storage)
    from app.schemas import AttemptRecord
    storage.append_attempt(
        slug,
        AttemptRecord(
            id="att-seed-1",
            study_slug=slug,
            item_id="01-fundamentos",
            task_id="q-seed",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-02T16:50:15Z",
        ),
    )

    adapter = _MockObserverAdapter(
        {
            "journey_summary": "Avançou bem em atenção.",
            "observations": ["Dominou conceito de Query e Key."],
            "notes": ["Query busca, Key anuncia."],
            "recommended_status": "practicing",
        }
    )
    monkeypatch.setattr(main, "get_registry", lambda: _MockRegistry(adapter))

    client = TestClient(app)
    resp = client.post(f"/api/studies/{slug}/memory/observe")
    assert resp.status_code == 200
    data = resp.json()
    assert data["observations_added"] == 1
    assert "Dominou conceito de Query e Key." in data["memory_md"]
    assert "Query busca, Key anuncia." in data["notes_md"]


async def test_step_notebook_filters_chat_chatter_directive_leaks_and_log_spam(
    tmp_path: Path, monkeypatch
) -> None:
    """Regressão: caderno não deve misturar falas da IA/chat, :::checkpoint ou spam de observação registrada."""
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    from app.schemas import AttemptRecord, RubricCriterionResult

    storage = StorageService()
    slug = _seed_study_with_messages(storage)

    storage.append_chat_message(
        slug,
        "default",
        ChatMessage(
            id="m3",
            role="user",
            content="ue nao entendi, escrevi pouco?",
            created_at="2026-12-03T18:00:00Z",
        ),
    )
    storage.append_chat_message(
        slug,
        "default",
        ChatMessage(
            id="m4",
            role="assistant",
            content=(
                "Opa! Bora desbravar Rust juntos.\n\n"
                "### Imutabilidade por padrão (let vs let mut)\n"
                "Por padrão toda variável é imutável.\n"
                "```rust\nlet mut x = 1;\nx += 1;\n```\n\n"
                "### Sua vez (v2)\n"
                "### Feedback rápido\n"
                ":::checkpoint\n"
                "prompt: Qual linha dá erro?\n"
                "```rust\nlet y = 2;\ny = 3;\n```\n"
                ":::"
            ),
            created_at="2026-12-03T18:00:10Z",
        ),
    )
    storage.append_attempt(
        slug,
        AttemptRecord(
            id="att-partial-1",
            study_slug=slug,
            item_id="01-fundamentos",
            task_id="passo-01-funcao",
            task_kind="code_full",
            prompt_summary="Implemente aplicar_piso",
            response_text="fn aplicar_piso() { let x = 1 }",
            outcome="partial",
            rubric_results=[
                RubricCriterionResult(criterion="Usou if/else como expressão", met=True),
                RubricCriterionResult(
                    criterion="Fechar declaração let com ';'",
                    met=False,
                    note="Faltou ';' na linha do let soma",
                ),
                RubricCriterionResult(
                    criterion="Retornar resultado sem ';'",
                    met=False,
                    note="Faltou ';' na linha do let soma",
                ),
            ],
            created_at="2026-12-03T18:00:20Z",
        ),
    )
    storage.append_attempt(
        slug,
        AttemptRecord(
            id="att-quiz-fence",
            study_slug=slug,
            item_id="01-fundamentos",
            task_id="quiz",
            task_kind="quiz",
            prompt_summary="O que acontece ao rodar cargo check? ```rust fn dobrar(n: i32) -> i32 {",
            outcome="correct",
            created_at="2026-12-03T18:00:25Z",
        ),
    )

    adapter_down = _MockObserverAdapter(available=False, fail=True)
    await observe_study_memory(slug=slug, storage=storage, registry=_MockRegistry(adapter_down))
    # Segundo turno simulado: não pode duplicar linha de status na seção Evidências e Próxima Revisão
    storage.append_chat_message(
        slug,
        "default",
        ChatMessage(id="m5", role="user", content="valeu!", created_at="2026-12-03T18:01:00Z"),
    )
    await observe_study_memory(slug=slug, storage=storage, registry=_MockRegistry(adapter_down))

    nb_md = storage.get_step_notebook(slug, "01-fundamentos").content_md

    # 1) Conceito real entra, mas cabeçalhos conversacionais e cumprimentos NÃO entram
    assert "Imutabilidade por padrão (let vs let mut)" in nb_md
    assert "Sua vez (v2)" not in nb_md
    assert "Feedback rápido" not in nb_md
    assert "Opa! Bora desbravar" not in nb_md

    # 2) Exemplo salvo limpo, sem vazar :::checkpoint
    assert "let mut x = 1;" in nb_md
    assert ":::checkpoint" not in nb_md

    # 3) Falas casuais do usuário NÃO vão para Erros e Dúvidas; rubrica estruturada SIM (sem duplicar nota)
    assert "ue nao entendi, escrevi pouco?" not in nb_md
    assert "Fechar declaração let com ';'" in nb_md
    assert nb_md.count("Faltou ';' na linha do let soma") == 1
    assert "```rust fn dobrar" not in nb_md

    # 4) Sem spam de 'observação registrada' na seção Evidências e Próxima Revisão
    assert "observação registrada" not in nb_md.lower()
    assert nb_md.count("Última atualização:") == 1
