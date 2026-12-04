from __future__ import annotations

from pathlib import Path

import pytest

from app.services.repo_scanner import PathTraversalError, read_source_file, scan_repository


def _make_sample_20_phase_repo(base: Path) -> Path:
    repo = base / "sample-curriculum-repo"
    phases = repo / "phases"
    phases.mkdir(parents=True)
    (repo / "README.md").write_text("# Sample Curriculum\n", encoding="utf-8")
    (repo / ".venv").mkdir()
    (repo / ".venv" / "ignored.py").write_text("x = 1\n", encoding="utf-8")

    names = [
        "00-setup-and-tooling",
        "01-math-foundations",
        "02-ml-fundamentals",
        "03-deep-learning-core",
        "04-computer-vision",
        "05-nlp-foundations",
        "06-speech-and-audio",
        "07-transformers-deep-dive",
        "08-generative-ai",
        "09-reinforcement-learning",
        "10-llms-from-scratch",
        "11-llm-engineering",
        "12-multimodal",
        "13-tool-use",
        "14-agents",
        "15-evals",
        "16-serving",
        "17-infra",
        "18-safety",
        "19-capstone-projects",
    ]
    for name in names:
        d = phases / name
        d.mkdir()
        (d / "README.md").write_text(
            f"# {name}\n\nMaterial detalhado de estudo para a fase {name}, com exemplos e exercícios práticos.\n",
            encoding="utf-8",
        )
    return repo


def test_scan_20_phases_repo(tmp_path: Path) -> None:
    repo = _make_sample_20_phase_repo(tmp_path)
    items = scan_repository(str(repo))
    assert len(items) == 20
    assert items[0].id == "00-setup-and-tooling"
    assert items[7].id == "07-transformers-deep-dive"
    assert items[7].title == "07 · Transformers Deep Dive"
    assert items[19].id == "19-capstone-projects"
    assert "phases/07-transformers-deep-dive/README.md" in items[7].files
    # Ensure ignored dirs are never included
    all_files = [f for item in items for f in item.files]
    assert not any(".venv" in f or "node_modules" in f or ".git/" in f for f in all_files)


def test_read_repo_file_and_block_path_traversal(tmp_path: Path) -> None:
    repo = _make_sample_20_phase_repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")

    content = read_source_file(str(repo), "phases/07-transformers-deep-dive/README.md")
    assert len(content) > 50

    with pytest.raises(PathTraversalError):
        read_source_file(str(repo), "../secret.txt")

    with pytest.raises(PathTraversalError):
        read_source_file(str(repo), "phases/../../etc/passwd")

    with pytest.raises(PathTraversalError):
        read_source_file(str(repo), str(repo / "README.md"))


def test_scan_generic_repo_without_phases_dir(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Root Doc", encoding="utf-8")
    (tmp_path / "module_a").mkdir()
    (tmp_path / "module_a" / "intro.md").write_text("# Intro", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "ignored.py").write_text("x = 1", encoding="utf-8")

    items = scan_repository(str(tmp_path))
    ids = [it.id for it in items]
    assert "overview" in ids
    assert "module_a" in ids
    assert ".venv" not in ids
