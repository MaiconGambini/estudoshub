from __future__ import annotations

import json
from pathlib import Path

from app.schemas import (
    AttemptRecord,
    ChatMessage,
    RoadmapItem,
    RoadmapSubitem,
    RubricCriterionResult,
    SessionRecord,
    StudyCreateRequest,
)
from app.services.memory_observer import (
    _clean_heading_text,
    _extract_focus_concept,
    _heuristic_observe,
    _is_conceptual_heading,
    _safe_truncate_heading,
)
from app.services.storage import StorageService, parse_takeaway_blocks


def test_parse_takeaway_blocks_supports_multiline_and_aliases() -> None:
    text = """
Mandou bem! Subtópico dominado.

:::takeaway
concept: ✅ Shadowing vs Mutabilidade (`let mut`)
one_liner: Shadowing cria uma nova variável com `let`, enquanto `mut` altera o valor da mesma variável.
mental_model: `mut` é apagar e reescrever no mesmo quadro; `let` é pendurar um quadro novo com o mesmo nome.
code_snippet: |
  let x = 5;
  let x = x + 1; // shadowing
  let mut y = 5;
  y += 1; // mutação
example_language: rust
gotcha: Esquecer `let` ao tentar sombrear uma variável imutável causa erro de compilação.
tags: [rust, bindings, mutability]
:::

:::takeaway
concept: Regra dos 3 Segundos no Atendimento
one_liner: Confirme o recebimento e o próximo passo claro antes de investigar detalhes.
mental_model: Semáforo verde: o cliente sabe que está sendo atendido.
example: "Recebi seu pedido #123 e já estou verificando o status; retorno em até 2 minutos."
example_language:
gotcha: Deixar o cliente sem resposta enquanto busca dados no sistema.
tags: [atendimento, clareza]
:::
"""
    blocks = parse_takeaway_blocks(text)
    assert len(blocks) == 2

    b0 = blocks[0]
    assert b0["concept"] == "Shadowing vs Mutabilidade (`let mut`)"
    assert "Shadowing cria" in b0["one_liner"]
    assert "let mut y = 5;" in b0["example"]
    assert b0["example_language"] == "rust"
    assert b0["tags"] == ["rust", "bindings", "mutability"]

    b1 = blocks[1]
    assert b1["concept"] == "Regra dos 3 Segundos no Atendimento"
    assert b1["example_language"] == ""
    assert b1["tags"] == ["atendimento", "clareza"]


def test_apply_takeaway_blocks_persists_dedupes_and_enriches_graph(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Rust Basics", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-vars",
                title="01 · Variáveis",
                status="studying",
                subitems=[
                    RoadmapSubitem(id="01-vars--1-1", title="1.1 · Imutabilidade", status="practicing"),
                    RoadmapSubitem(id="01-vars--1-2", title="1.2 · Shadowing", status="not_seen"),
                ],
            )
        ],
    )

    reply = """
Perfeito!

:::takeaway
concept: Imutabilidade por Padrão
one_liner: Em Rust, variáveis criadas com `let` são imutáveis por padrão; use `let mut` para permitir alteração.
mental_model: Caixa lacrada (`let`) vs caixa com tampa (`let mut`).
example: |
  let mut contador = 0;
  contador += 1;
example_language: rust
gotcha: Tentar reatribuir uma variável `let` sem `mut` gera E0384.
tags: [rust, let, mut]
:::
"""
    cards = storage.apply_takeaway_blocks(
        study.slug,
        reply,
        item_id="01-vars",
        subitem_id="01-vars--1-1",
        evidence_attempt_ids=["att-1"],
    )
    assert len(cards) == 1
    assert cards[0].concept == "Imutabilidade por Padrão"
    assert cards[0].source == "takeaway_block"

    # Deduplicate on re-application for same (subitem_id, slugify(concept))
    storage.apply_takeaway_blocks(
        study.slug,
        reply,
        item_id="01-vars",
        subitem_id="01-vars--1-1",
        evidence_attempt_ids=["att-2"],
    )
    all_cards = storage.list_learned_cards(study.slug)
    assert len(all_cards) == 1
    assert all_cards[0].evidence_attempt_ids == ["att-1", "att-2"]

    # Knowledge graph has enriched concept node
    graph = storage.get_knowledge_graph(study.slug)
    concept_nodes = [n for n in graph.nodes if n.kind == "concept"]
    assert len(concept_nodes) == 1
    cn = concept_nodes[0]
    assert cn.label == "Imutabilidade por Padrão"
    assert cn.parent_id == "01-vars--1-1"
    assert cn.one_liner.startswith("Em Rust")
    assert cn.example_language == "rust"
    assert cn.tags == ["rust", "let", "mut"]


def test_fallback_learned_card_and_legacy_cheatsheet_synthesis(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Legacy Rust", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-intro",
                title="01 · Intro",
                status="mastered",
                subitems=[
                    RoadmapSubitem(id="01-intro--1-1", title="1.1 · Hello Cargo", status="mastered"),
                    RoadmapSubitem(id="01-intro--1-2", title="1.2 · Ownership", status="mastered"),
                ],
            )
        ],
    )

    # Simulate legacy noisy step notebook + a verified attempt for 1.1
    storage.update_step_notebook(
        study.slug,
        "01-intro",
        (
            "# Passo 01\n\n"
            "## Conceitos Aprendidos\n"
            "- ✅ O que você acertou\n"
            "- Sua v2\n"
            "- Ownership e Borrowing\n"
        ),
    )
    storage.append_attempt(
        study.slug,
        AttemptRecord(
            id="att-legacy-1",
            study_slug=study.slug,
            item_id="01-intro",
            subitem_id="01-intro--1-1",
            task_id="drill-1",
            task_kind="code_drill",
            response_text="```rust\nfn main() { println!(\"ok\"); }\n```",
            outcome="correct",
            rubric_results=[RubricCriterionResult(criterion="Usa println! corretamente", met=True)],
            created_at="2026-12-10T10:00:00Z",
        ),
    )

    # Cheatsheet synthesizes on-the-fly fallback cards for legacy mastered subtopics without noise
    sheet = storage.get_study_cheatsheet(study.slug)
    assert sheet.mastered_subtopics == 2
    assert sheet.total_subtopics == 2
    assert sheet.total_cards == 2
    c1 = sheet.modules[0].subtopics[0].cards[0]
    assert c1.concept == "Hello Cargo"
    assert c1.source == "fallback"
    assert "Usa println! corretamente" in c1.one_liner
    assert "println!" in c1.example

    c2 = sheet.modules[0].subtopics[1].cards[0]
    assert c2.concept == "Ownership"
    assert "Sua v2" not in c2.one_liner
    assert "O que você acertou" not in c2.one_liner

    # rebuild_knowledge_graph filters out noisy headings from legacy step notebooks
    graph = storage.rebuild_knowledge_graph(study.slug)
    concept_labels = [n.label for n in graph.nodes if n.kind == "concept"]
    assert "Ownership e Borrowing" in concept_labels
    assert all("O que você acertou" not in lbl for lbl in concept_labels)
    assert all("Sua v2" not in lbl for lbl in concept_labels)

    # ensure_fallback_learned_card persists when missing and returns None when present
    persisted_card = storage.ensure_fallback_learned_card(
        study.slug, "01-intro", "01-intro--1-1", attempt_id="att-legacy-1"
    )
    assert persisted_card is not None
    assert persisted_card.source == "fallback"
    assert (
        storage.ensure_fallback_learned_card(
            study.slug, "01-intro", "01-intro--1-1", attempt_id="att-legacy-1"
        )
        is None
    )


def test_memory_observer_strips_emojis_shell_noise_greetings_and_unbalanced_backticks(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(
        StudyCreateRequest(title="Rust Clean", kind="free_topic", domain_profile="programming"),
        roadmap_items_override=[
            RoadmapItem(
                id="01-basics",
                title="01 · Básicos",
                status="studying",
                subitems=[RoadmapSubitem(id="01-basics--1-1", title="1.1 · Tipos")],
            )
        ],
    )

    # 1. Emoji-prefixed conversational headings must be rejected
    for noisy in (
        "✅ O que você acertou",
        "🔍 Onde diverge",
        "💡 Pista",
        "🦀 Sua v2",
        "🎯 Previsão leve",
        "✏️ Sua vez",
        "Por que acontece",
        "Próximo passo",
    ):
        cleaned = _clean_heading_text(noisy)
        assert not _is_conceptual_heading(cleaned), f"Should have rejected: {noisy!r} -> {cleaned!r}"

    # Valid technical heading with emoji should be cleaned and accepted
    valid_cleaned = _clean_heading_text("🦀 Borrowing Imutável (`&T`)")
    assert valid_cleaned == "Borrowing Imutável (`&T`)"
    assert _is_conceptual_heading(valid_cleaned)

    # Never truncate mid-backtick
    truncated = _safe_truncate_heading("Tipos inteiros com sinal como `i32` e `isize` para indexação", 35)
    assert truncated.count("`") % 2 == 0

    # 2. Shell output must not be extracted as focus concept
    shell_msg = (
        "PS C:\\Users\\dev\\rust-basics> ls\n"
        "Mode LastWriteTime Length Name\n"
        "---- ------------- ------ ----\n"
        "-a---- 12/10/2026 10:00 120 Cargo.toml\n"
    )
    assert _extract_focus_concept(shell_msg) == ""

    # 3. Heuristic observe ignores greetings in notes and noisy headings in step_concepts
    session = SessionRecord(
        id="default",
        study_slug=study.slug,
        title="Sessão principal",
        item_id="01-basics",
        subitem_id="01-basics--1-1",
        messages=[
            ChatMessage(id="m1", role="user", content=shell_msg, created_at="2026-12-10T10:00:00Z"),
            ChatMessage(
                id="m2",
                role="assistant",
                content=(
                    "Oi, Ana! Bom te ver por aqui.\n\n"
                    "### ✅ O que você acertou\n"
                    "Você entendeu o básico.\n\n"
                    "### 🔍 Onde diverge\n"
                    "Faltou o ponto e vírgula.\n\n"
                    "### 💡 Pista\n"
                    "Olhe a linha 2.\n\n"
                    "### Borrowing e Referências (`&T`)\n"
                    "Referências permitem emprestar um valor sem transferir ownership.\n"
                ),
                created_at="2026-12-10T10:00:05Z",
            ),
        ],
    )
    obs = _heuristic_observe(study, session)
    assert obs["step_concepts"] == ["Borrowing e Referências (`&T`)"]
    assert all("Oi, Ana" not in n for n in obs["notes"])
    assert len(obs["notes"]) == 1
    assert "Você entendeu o básico" in obs["notes"][0]
    assert json.dumps(obs)  # serializable


def test_parse_takeaway_supports_block_scalars_and_aliases() -> None:
    md = (
        ":::takeaway\n"
        "topic: Slices emprestados (&[T])\n"
        "one_liner: |\n"
        "  Um slice aponta para um trecho da coleção\n"
        "  sem tomar posse do Vec original.\n"
        "armadilha: >\n"
        "  Passar Vec<T> move o dono e impede\n"
        "  usar a variável depois.\n"
        "snippet: |\n"
        "  fn soma(xs: &[i32]) -> i32 { xs.iter().sum() }\n"
        "language: rust\n"
        "tags: [slices, borrowing]\n"
        ":::\n"
    )
    cards = parse_takeaway_blocks(md)
    assert len(cards) == 1
    c = cards[0]
    assert c["concept"] == "Slices emprestados (&[T])"
    assert "Um slice aponta para um trecho da coleção" in c["one_liner"]
    assert "sem tomar posse do Vec original." in c["one_liner"]
    assert c["one_liner"] != "|"
    assert "Passar Vec<T> move o dono" in c["gotcha"]
    assert "fn soma(xs: &[i32])" in c["example"]
    assert c["example_language"] == "rust"
    assert c["tags"] == ["slices", "borrowing"]
