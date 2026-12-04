from __future__ import annotations

from app.schemas import RoadmapItem, StudyDetail, TutorConfig
from app.services.prompt_builder import MAX_FILE_CONTEXT_CHARS, build_prompts


def _sample_study() -> StudyDetail:
    return StudyDetail(
        slug="ai-eng",
        title="AI Engineering",
        kind="local_repo",
        source_path="C:/repo",
        ai_stage="explaining",
        active_item_id="07-transformers",
        roadmap_items=[
            RoadmapItem(
                id="07-transformers",
                title="07 · Transformers",
                status="studying",
                files=["phases/07-transformers/README.md"],
            )
        ],
        memory_md="- [2026-12-02] Já domina produto escalar, dúvida em escala sqrt(d_k).",
        notes_md="",
        sessions=[],
    )


def test_prompt_builder_includes_levers_snippets_memory_and_draft() -> None:
    cfg = TutorConfig(
        language="pt-BR",
        explanation_style="first_principles",
        voice_tone="demanding",
        pace="predict_teach_check",
        qa_format="feynman",
    )
    res = build_prompts(
        config=cfg,
        study=_sample_study(),
        user_message="Por que dividimos por sqrt(d_k)?",
        thinking_draft="Talvez para normalizar a variância?",
        snippet_ids=["analogy", "nudge"],
        active_item_id="07-transformers",
        active_file="phases/07-transformers/README.md",
        file_content="# Transformers\nAttention(Q,K,V) = softmax(QK^T / sqrt(d_k))V",
        action="nudge",
    )

    assert "Primeiros Princípios" in res.system_prompt
    assert "Exigente" in res.system_prompt
    assert "Predict → Teach → Check" in res.system_prompt
    assert ":::quiz" in res.system_prompt
    assert ":::checkpoint" in res.system_prompt
    assert ":::nudge" in res.system_prompt
    assert "Sondagem (probing) → Explicação (explaining) → Prática (practicing)" in res.system_prompt
    assert "dúvida em escala sqrt(d_k)" in res.system_prompt
    assert "softmax(QK^T / sqrt(d_k))V" in res.system_prompt

    # Snippets and thinking draft attached to user_prompt
    assert "[+ Analogia]" in res.user_prompt
    assert "[Só uma dica]" in res.user_prompt
    assert "Talvez para normalizar a variância?" in res.user_prompt
    assert "Por que dividimos por sqrt(d_k)?" in res.user_prompt
    assert "AÇÃO SOLICITADA" in res.user_prompt
    assert res.estimated_chars == len(res.system_prompt) + len(res.user_prompt)


def test_prompt_builder_truncates_large_file_context() -> None:
    cfg = TutorConfig()
    huge = "x" * (MAX_FILE_CONTEXT_CHARS + 500)
    res = build_prompts(
        config=cfg,
        study=_sample_study(),
        user_message="Oi",
        active_file="big.md",
        file_content=huge,
    )
    assert "truncado em" in res.system_prompt
