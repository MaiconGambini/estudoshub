from __future__ import annotations

from pathlib import Path

import yaml

from app.schemas import ObsidianSyncResponse, StudyDetail
from app.services.secret_store import get_secret_store
from app.services.storage import utc_now_iso


def _with_frontmatter(study: StudyDetail, doc_kind: str, body: str, updated_at: str) -> str:
    frontmatter_data = {
        "title": f"{study.title} — {doc_kind}",
        "slug": study.slug,
        "source": study.source_path or study.kind,
        "updated_at": updated_at,
        "tags": ["extudos", doc_kind],
    }
    yaml_text = yaml.safe_dump(frontmatter_data, sort_keys=False, allow_unicode=True).strip()
    clean_body = body.lstrip("\n")
    return f"---\n{yaml_text}\n---\n\n{clean_body}"


def sync_study_to_obsidian(study: StudyDetail, vault_path: str) -> ObsidianSyncResponse:
    cleaned_vault = vault_path.strip()
    if not cleaned_vault:
        return ObsidianSyncResponse(
            synced=False,
            reason="obsidian_vault_path_not_configured",
        )

    target_dir = Path(cleaned_vault) / "Extudos" / study.slug
    target_dir.mkdir(parents=True, exist_ok=True)

    updated_at = utc_now_iso()
    docs = {
        "roadmap.md": ("roadmap", study.roadmap_md),
        "memory.md": ("memory", study.memory_md),
        "notes.md": ("notes", study.notes_md),
    }

    written_files: list[str] = []
    store = get_secret_store()
    for filename, (doc_kind, content) in docs.items():
        rendered = _with_frontmatter(study, doc_kind, content, updated_at)
        (target_dir / filename).write_text(store.redact_text(rendered), encoding="utf-8")
        written_files.append(filename)

    return ObsidianSyncResponse(
        synced=True,
        target_dir=str(target_dir),
        files=written_files,
    )
