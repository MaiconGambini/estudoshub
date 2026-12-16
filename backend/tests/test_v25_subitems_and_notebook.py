from __future__ import annotations

from pathlib import Path

from app.schemas import ChatMessage, RoadmapItem, RoadmapSubitem, StudyCreateRequest, default_snippets
from app.services.memory_observer import observe_session_memory, observe_study_memory
from app.services.storage import (
    StorageService,
    apply_progress_blocks,
    parse_roadmap_md,
    update_roadmap_md_status,
)


class _FailIfCalledRegistry:
    def get(self, provider: str):  # pragma: no cover - must never be called when use_llm=False
        raise AssertionError(f"CLI registry should not be called when use_llm=False (got {provider})")


def test_parse_and_update_indented_subitems_and_flat_compat() -> None:
    flat_md = (
        "# Roadmap — Flat\n\n"
        "- [ ] `01-intro` | 01 · Intro\n"
        "- [~] `02-core` | 02 · Core\n"
        "- [?] `03-lab` | 03 · Lab\n"
        "- [x] `04-done` | 04 · Done\n"
    )
    flat_items = parse_roadmap_md(flat_md)
    assert [it.status for it in flat_items] == ["not_seen", "studying", "practicing", "mastered"]
    assert all(it.subitems == [] for it in flat_items)

    nested_md = (
        "# Roadmap — Rust\n"
        "<!-- manual comment preserved -->\n\n"
        "- [~] 01 · Base do Rust e Cargo\n"
        "  - [x] 1.1 · Cargo e Workspaces\n"
        "  - [p] 1.2 · Imutabilidade por padrao (let vs let mut)\n"
        "\t- [ ] 1.3 · Funcoes/expressoes: retorno\n"
        "- [ ] 02 · Ownership\n"
    )
    items = parse_roadmap_md(nested_md)
    assert len(items) == 2
    assert items[0].status == "studying"
    assert len(items[0].subitems) == 3
    assert items[0].subitems[0].status == "mastered"
    assert items[0].subitems[1].status == "practicing"
    assert items[0].subitems[2].status == "not_seen"
    for sub in items[0].subitems:
        for bad in (":", "/", "\\", ".."):
            assert bad not in sub.id

    sub_id_12 = items[0].subitems[1].id
    updated_md, ok = update_roadmap_md_status(nested_md, items[0].id, "mastered", subitem_id=sub_id_12)
    assert ok is True
    assert "<!-- manual comment preserved -->" in updated_md
    reparsed = parse_roadmap_md(updated_md)
    assert reparsed[0].subitems[1].status == "mastered"
    assert reparsed[0].subitems[2].status == "not_seen"
    assert reparsed[1].status == "not_seen"

    # Snippet + Diagrama present in default_snippets
    assert any(s.id == "diagram" and "mermaid" in s.instruction.lower() for s in default_snippets())


def test_patch_roadmap_subitem_rollup_and_active_subitem_id(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Rust V25", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-base",
                title="01 · Base",
                status="not_seen",
                subitems=[
                    RoadmapSubitem(id="01-base--1-1", title="1.1 · Cargo", status="not_seen"),
                    RoadmapSubitem(id="01-base--1-2", title="1.2 · Let", status="not_seen"),
                ],
            ),
            RoadmapItem(id="02-own", title="02 · Ownership", status="not_seen"),
        ],
    )
    assert study.active_item_id == "01-base"
    assert study.active_subitem_id == "01-base--1-1"

    # Summary also exposes active_subitem_id
    summaries = storage.list_studies()
    assert summaries[0].active_subitem_id == "01-base--1-1"

    # Marking first subitem mastered; second still not_seen -> parent stays studying
    storage.patch_roadmap_subitem(study.slug, "01-base", "01-base--1-1", status="mastered")
    after_first = storage.patch_roadmap_subitem(
        study.slug, "01-base", "01-base--1-2", status="studying", active=True
    )
    assert after_first.active_subitem_id == "01-base--1-2"

    # Marking all subitems mastered WITHOUT step evidence -> parent rolls up to practicing (not mastered)
    after_all_no_ev = storage.patch_roadmap_subitem(study.slug, "01-base", "01-base--1-2", status="mastered")
    assert after_all_no_ev.roadmap_items[0].status == "practicing"

    # Now record verified practice attempt on the step & test rollup to mastered
    from app.schemas import AttemptRecord
    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-base-ok",
            study_slug=study.slug,
            item_id="01-base",
            subitem_id="01-base--1-2",
            task_id="q-base",
            task_kind="quiz",
            outcome="correct",
            created_at="2026-12-03T11:00:00Z",
        ),
    )
    after_all_with_ev = storage.patch_roadmap_subitem(study.slug, "01-base", "01-base--1-2", status="mastered")
    assert after_all_with_ev.roadmap_items[0].status == "mastered"

    # update_ai_stage & patch_roadmap_item preserve/update active_subitem_id
    storage.update_ai_stage(study.slug, "practicing", active_item_id="01-base", active_subitem_id="01-base--1-1")
    assert storage.get_study(study.slug).active_subitem_id == "01-base--1-1"

    # Programming studies in linear_strict gate module 02 behind module 01's coding challenge
    storage.unlock_next_module_after_challenge(study.slug, "01-base")
    switched = storage.patch_roadmap_item(study.slug, "02-own", active=True)
    assert switched.active_item_id == "02-own"
    assert switched.active_subitem_id is None


def test_set_step_subitems_and_knowledge_graph(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Subguide Study", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(id="01-step", title="01 · Passo Um"),
            RoadmapItem(id="02-step", title="02 · Passo Dois"),
        ],
    )
    # Add a manual comment to roadmap.md to verify preservation
    rm_path = Path(study.data_dir) / "roadmap.md"
    rm_path.write_text(rm_path.read_text(encoding="utf-8") + "\n<!-- keep-me -->\n", encoding="utf-8")

    updated = storage.set_step_subitems(
        study.slug,
        "01-step",
        ["1.1 · Conceito A", "1.2 · Conceito B", "1.3 · Pratica C"],
    )
    assert len(updated.roadmap_items[0].subitems) == 3
    assert updated.active_subitem_id == updated.roadmap_items[0].subitems[0].id
    assert "<!-- keep-me -->" in updated.roadmap_md
    assert "02-step" in updated.roadmap_md

    # Add a concept in step notebook and check knowledge graph
    nb = storage.get_step_notebook(study.slug, "01-step")
    storage.update_step_notebook(
        study.slug,
        "01-step",
        nb.content_md.replace("## Conceitos Aprendidos\n", "## Conceitos Aprendidos\n\n- Ownership\n"),
    )
    graph = storage.get_knowledge_graph(study.slug)
    kinds = {n.kind for n in graph.nodes}
    assert {"step", "subitem", "concept"} <= kinds
    sub_nodes = [n for n in graph.nodes if n.kind == "subitem"]
    assert len(sub_nodes) == 3
    assert all(n.parent_id == "01-step" and n.step_id == "01-step" for n in sub_nodes)
    assert any(e.from_id == "01-step" and e.to_id == sub_nodes[0].id and e.relation == "contains" for e in graph.edges)
    assert any(
        e.from_id == sub_nodes[0].id and e.to_id == sub_nodes[1].id and e.relation == "next_subitem"
        for e in graph.edges
    )


def test_apply_progress_blocks_with_and_without_practice_evidence(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Progress Blocks", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-step",
                title="01 · Passo",
                subitems=[
                    RoadmapSubitem(id="01-step--1-1", title="1.1 · Intro", status="studying"),
                    RoadmapSubitem(id="01-step--1-2", title="1.2 · Pratica", status="not_seen"),
                ],
            )
        ],
    )

    response_no_ev = (
        "Explicacao concluida.\n\n"
        ":::progress\n"
        "subitem: 1.1\n"
        "status: mastered\n"
        "next_subitem: 1.2\n"
        ":::\n"
    )
    new_active = apply_progress_blocks(
        storage, study.slug, response_no_ev, "01-step", has_practice_evidence=False
    )
    # v4 invariant: LLM :::progress NEVER advances via next_subitem or promotes to mastered
    assert new_active == "01-step--1-1"
    s1 = storage.get_study(study.slug)
    assert s1.roadmap_items[0].subitems[0].status == "studying"
    assert s1.roadmap_items[0].subitems[1].status == "not_seen"
    assert s1.roadmap_items[0].subitems[1].lock_state == "locked"

    response_with_ev = (
        "Mandou bem no quiz!\n\n"
        ":::progress\n"
        "subitem: 01-step--1-2\n"
        "status: mastered\n"
        ":::\n"
    )
    apply_progress_blocks(storage, study.slug, response_with_ev, "01-step", has_practice_evidence=True)
    s2 = storage.get_study(study.slug)
    # Locked 1.2 cannot be promoted by :::progress
    assert s2.roadmap_items[0].subitems[1].status == "not_seen"
    assert s2.roadmap_items[0].subitems[1].lock_state == "locked"


async def test_observe_study_memory_use_llm_false_populates_step_notebook_and_preserves_manual(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Notebook Auto", kind="free_topic"),
        roadmap_items_override=[RoadmapItem(id="01-let", title="01 · Mutabilidade")],
    )
    nb = storage.get_step_notebook(study.slug, "01-let")
    seeded = nb.content_md.replace(
        "## Exemplos Salvos\n",
        "## Exemplos Salvos\n\n- Manual: `const x = 1;`\n",
    )
    storage.update_step_notebook(study.slug, "01-let", seeded)

    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="u1",
            role="user",
            content="Qual a diferenca entre let e let mut?",
            thinking_draft="Acho que mut libera reatribuicao?",
            created_at="2026-12-03T11:00:00Z",
        ),
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="a1",
            role="assistant",
            content=(
                "### Imutabilidade por Padrao\n"
                "Correto! Em Rust variaveis sao imutaveis por padrao.\n"
                "```rust\nlet mut x = 5;\nx = 6;\n```\n"
            ),
            created_at="2026-12-03T11:00:05Z",
        ),
    )
    storage.append_chat_message(
        study.slug,
        "default",
        ChatMessage(
            id="u2",
            role="user",
            content="Acertei o quiz! Mas errei o quiz anterior sobre shadowing.",
            created_at="2026-12-03T11:00:10Z",
        ),
    )

    res = await observe_session_memory(
        storage, _FailIfCalledRegistry(), study.slug, session_id="default", use_llm=False
    )
    assert res["observations_added"] >= 1

    nb_after = storage.get_step_notebook(study.slug, "01-let")
    assert "Manual: `const x = 1;`" in nb_after.content_md
    assert "Imutabilidade por Padrao" in nb_after.content_md
    assert "let mut x = 5;" in nb_after.content_md
    assert "Acertou quiz" in nb_after.content_md or "Checkpoint confirmado" in nb_after.content_md
    assert "Errou quiz" in nb_after.content_md
    assert "Raciocínio/dúvida" in nb_after.content_md

    # Re-running must not duplicate bullets or examples
    res2 = await observe_study_memory(
        slug=study.slug, storage=storage, registry=_FailIfCalledRegistry(), session_id="default", use_llm=False
    )
    assert res2["observations_added"] == 0
    nb_second = storage.get_step_notebook(study.slug, "01-let")
    assert nb_second.content_md.count("let mut x = 5;") == 1


def test_h1_merge_memory_md_preserves_manual_h1_and_nested_bullets(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Memoria Manual", kind="free_topic"),
        roadmap_items_override=[RoadmapItem(id="01-base", title="01 · Base")],
    )
    manual_memory = (
        "# Minha nota extra\n"
        "Anotacao pessoal no topo.\n\n"
        "## Resumo da Jornada\n"
        "Resumo inicial.\n\n"
        "## Observações Atômicas\n"
        "- [2026-12-03] Item principal\n"
        "  - sub-detalhe indentado\n"
    )
    storage.update_memory_md(study.slug, manual_memory)

    from app.services.memory_observer import _merge_memory_md

    merged, _ = _merge_memory_md(
        manual_memory,
        study.title,
        "Novo resumo.",
        ["Nova observacao"],
        "2026-12-03",
    )
    assert "# Minha nota extra" in merged
    assert "Anotacao pessoal no topo." in merged
    assert "  - sub-detalhe indentado" in merged


def test_h2_rollup_does_not_promote_parent_to_mastered_with_only_concepts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Rollup Guardrail", kind="free_topic"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-step",
                title="01 · Passo",
                subitems=[
                    RoadmapSubitem(id="01-step--1-1", title="1.1 · Conceito A", status="not_seen"),
                    RoadmapSubitem(id="01-step--1-2", title="1.2 · Conceito B", status="not_seen"),
                ],
            )
        ],
    )
    # Seed notebook with concepts + boilerplate only (zero genuine practice)
    nb = storage.get_step_notebook(study.slug, "01-step")
    seeded = nb.content_md.replace(
        "## Conceitos Aprendidos\n",
        "## Conceitos Aprendidos\n\n- Conceito teorico sem pratica\n",
    ).replace(
        "## Evidências e Próxima Revisão\n",
        "## Evidências e Próxima Revisão\n\n- [2026-12-03] Observação registrada na sessão\n",
    )
    storage.update_step_notebook(study.slug, "01-step", seeded)

    storage.patch_roadmap_subitem(study.slug, "01-step", "01-step--1-1", status="mastered")
    updated = storage.patch_roadmap_subitem(study.slug, "01-step", "01-step--1-2", status="mastered")
    # Must cap at practicing because there is no genuine practice evidence in the step notebook
    assert updated.roadmap_items[0].status == "practicing"


def test_resolve_subitem_prefix_boundary_does_not_match_1_10(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    from app.services.storage import _resolve_subitem

    subs = [
        RoadmapSubitem(id="01--1-10-extra", title="1.10 · Tópico Dez"),
        RoadmapSubitem(id="01--1-1-intro", title="1.1 · Tópico Um"),
    ]
    resolved = _resolve_subitem(subs, "1.1")
    assert resolved is not None
    assert resolved.id == "01--1-1-intro"

