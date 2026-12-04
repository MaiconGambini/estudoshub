from __future__ import annotations

from pathlib import Path

from app.schemas import ChatMessage, StudyCreateRequest, TutorConfig
from app.services.storage import StorageService, parse_roadmap_md, update_roadmap_md_status


def test_config_defaults_and_persistence(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    cfg = storage.get_config()
    assert cfg.language == "pt-BR"
    assert cfg.primary_provider == "claude"
    assert len(cfg.snippets) == 7
    assert (tmp_path / "tutor.config.json").exists()

    updated = TutorConfig(language="en-US", explanation_style="socratic", pace="predict_teach_check")
    storage.save_config(updated)
    reloaded = storage.get_config()
    assert reloaded.language == "en-US"
    assert reloaded.explanation_style == "socratic"
    assert reloaded.pace == "predict_teach_check"


def test_roadmap_checkboxes_and_manual_edits_preserved(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()

    study = storage.create_study(
        StudyCreateRequest(title="Transformers Study", kind="free_topic", topic_description="Attention")
    )
    assert study.slug == "transformers-study"
    # Free topic starts awaiting plan approval (no fabricated 3-item template)
    assert study.roadmap_items == []
    assert study.roadmap_origin == "awaiting_plan"

    approved_md = (
        "# Roadmap — Transformers Study\n\n"
        "- [~] `01-fundamentos` | 01 · Fundamentos de Attention\n"
        "- [ ] `02-conceitos` | 02 · Conceitos Centrais\n"
        "- [ ] `03-pratica` | 03 · Prática Aplicada\n"
    )
    study = storage.update_roadmap_md(study.slug, approved_md)
    assert len(study.roadmap_items) == 3
    assert study.roadmap_items[0].status == "studying"

    # Simulate user adding manual heading and custom note inside roadmap.md
    custom_md = study.roadmap_md + "\n## Minhas Notas no Roadmap\n- [?] `custom-node` | Revisar Softmax\n"
    study = storage.update_roadmap_md(study.slug, custom_md)
    assert len(study.roadmap_items) == 4
    assert study.roadmap_items[3].status == "practicing"

    # Patch status of one item and confirm manual section is preserved
    patched = storage.patch_roadmap_item(study.slug, "01-fundamentos", status="mastered", active=True)
    assert patched.roadmap_items[0].status == "mastered"
    assert "## Minhas Notas no Roadmap" in patched.roadmap_md
    assert "- [x] `01-fundamentos`" in patched.roadmap_md

    # Verify helper directly for all 4 symbols
    parsed = parse_roadmap_md("- [ ] A\n- [~] B\n- [?] C\n- [x] D\n")
    assert [p.status for p in parsed] == ["not_seen", "studying", "practicing", "mastered"]
    md_out, ok = update_roadmap_md_status("- [ ] `item-1` | Item 1\n", "item-1", "practicing")
    assert ok is True
    assert "- [?] `item-1` | Item 1" in md_out


def test_session_persistence(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Session Test", kind="free_topic"))

    msg = ChatMessage(
        id="m1",
        role="user",
        content="Me explica Self-Attention",
        thinking_draft="Acho que envolve Q, K, V",
        snippets=["analogy"],
        provider="claude",
        model="claude-opus-5-5",
        effort="medium",
        created_at="2026-12-02T16:50:00Z",
    )
    storage.append_chat_message(study.slug, "default", msg)
    loaded = storage.get_session(study.slug, "default")
    assert len(loaded.messages) == 1
    assert loaded.messages[0].content == "Me explica Self-Attention"


def test_delete_study_blocks_dot_and_parent_slugs(tmp_path: Path, monkeypatch) -> None:
    import pytest

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    study = storage.create_study(StudyCreateRequest(title="Keep Me", kind="free_topic"))

    for bad_slug in (".", "..", ".hidden", "study."):
        with pytest.raises(ValueError):
            storage.delete_study(bad_slug)

    # Original study remains intact
    assert (storage.studies_dir / study.slug / "study.json").exists()
