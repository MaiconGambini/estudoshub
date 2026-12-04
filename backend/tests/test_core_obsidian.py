from __future__ import annotations

from pathlib import Path

import yaml

from app.schemas import StudyDetail
from app.services.obsidian_sync import sync_study_to_obsidian


def _study() -> StudyDetail:
    return StudyDetail(
        slug="ai-engineering",
        title="AI Engineering",
        kind="local_repo",
        source_path=r"C:\repo\ai-engineering",
        roadmap_md="# Roadmap\n- [x] `00-setup` | Setup\n",
        memory_md="# Memória\n- Entende vetores\n",
        notes_md="# Notas\n- Anotação 1\n",
    )


def test_obsidian_sync_not_configured() -> None:
    res = sync_study_to_obsidian(_study(), "")
    assert res.synced is False
    assert res.reason == "obsidian_vault_path_not_configured"


def test_obsidian_sync_writes_valid_frontmatter(tmp_path: Path) -> None:
    res = sync_study_to_obsidian(_study(), str(tmp_path))
    assert res.synced is True
    assert res.files == ["roadmap.md", "memory.md", "notes.md"]

    target = tmp_path / "Extudos" / "ai-engineering"
    assert target.exists()

    for fname in res.files:
        raw = (target / fname).read_text(encoding="utf-8")
        assert raw.startswith("---\n")
        _, fm_raw, body = raw.split("---\n", 2)
        parsed = yaml.safe_load(fm_raw)
        assert parsed["slug"] == "ai-engineering"
        assert "extudos" in parsed["tags"]
        assert parsed["updated_at"]
        assert body.strip()
