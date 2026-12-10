from __future__ import annotations

import os
import re
from pathlib import Path

from app.schemas import RoadmapItem
from app.services.secret_store import is_sensitive_path

IGNORED_DIRS = {
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".next",
}
ALLOWED_EXTENSIONS = {".md", ".py", ".ipynb", ".html"}
MAX_FILE_BYTES = 512 * 1024  # 512 KB


class PathTraversalError(ValueError):
    """Raised when a requested path escapes the configured source_path."""


def _format_item_title(name: str) -> str:
    match = re.match(r"^(\d+)[-_](.+)$", name)
    if match:
        prefix, rest = match.groups()
        words = rest.replace("-", " ").replace("_", " ").strip().title()
        return f"{prefix} · {words}"
    return name.replace("-", " ").replace("_", " ").strip().title() or name


def _collect_allowed_files(base_dir: Path, root: Path) -> list[str]:
    collected: list[str] = []
    for item in base_dir.rglob("*"):
        if any(part in IGNORED_DIRS or part.startswith(".") for part in item.relative_to(root).parts):
            continue
        if item.is_file() and item.suffix.lower() in ALLOWED_EXTENSIONS and not is_sensitive_path(item):
            collected.append(item.relative_to(root).as_posix())

    collected.sort(key=lambda p: (0 if p.lower().endswith("/readme.md") or p.lower() == "readme.md" else 1, p.lower()))
    return collected


def scan_repository(source_path: str) -> list[RoadmapItem]:
    """Scan a local repository or folder in strictly read-only mode."""
    root = Path(source_path).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"source_path is not a directory: {source_path}")

    phases_dir = root / "phases"
    items: list[RoadmapItem] = []

    if phases_dir.is_dir():
        subdirs = sorted(
            (d for d in phases_dir.iterdir() if d.is_dir() and d.name not in IGNORED_DIRS and not d.name.startswith(".")),
            key=lambda d: d.name.lower(),
        )
        for subdir in subdirs:
            files = _collect_allowed_files(subdir, root)
            items.append(
                RoadmapItem(
                    id=subdir.name,
                    title=_format_item_title(subdir.name),
                    status="not_seen",
                    files=files,
                )
            )
        return items

    # Fallback when there is no phases/ directory
    top_subdirs = sorted(
        (d for d in root.iterdir() if d.is_dir() and d.name not in IGNORED_DIRS and not d.name.startswith(".")),
        key=lambda d: d.name.lower(),
    )
    for subdir in top_subdirs:
        files = _collect_allowed_files(subdir, root)
        if files:
            items.append(
                RoadmapItem(
                    id=subdir.name,
                    title=_format_item_title(subdir.name),
                    status="not_seen",
                    files=files,
                )
            )

    top_files = sorted(
        (
            f.relative_to(root).as_posix()
            for f in root.iterdir()
            if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS
        ),
        key=str.lower,
    )
    if top_files:
        items.insert(
            0,
            RoadmapItem(
                id="overview",
                title="Visão Geral",
                status="not_seen",
                files=top_files,
            ),
        )

    return items


def read_source_file(source_path: str, rel_path: str, max_bytes: int = MAX_FILE_BYTES) -> str:
    """Safely read a UTF-8 file inside source_path, blocking any path traversal or symlink escape."""
    if not rel_path or "\x00" in rel_path:
        raise PathTraversalError("Invalid relative path")

    rel_candidate = Path(rel_path)
    if rel_candidate.is_absolute() or ".." in rel_candidate.parts:
        raise PathTraversalError(f"Path traversal blocked: {rel_path}")

    root = Path(source_path).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"source_path is not a directory: {source_path}")

    target = (root / rel_candidate).resolve(strict=True)
    if not target.is_relative_to(root):
        raise PathTraversalError(f"Resolved path escapes source_path: {rel_path}")
    if not target.is_file():
        raise FileNotFoundError(f"Target is not a file: {rel_path}")
    if is_sensitive_path(target):
        raise PathTraversalError(f"Sensitive file blocked (keys/credentials): {rel_path}")

    with target.open("rb") as fh:
        raw = fh.read(max_bytes + 1)

    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    text = raw.decode("utf-8", errors="replace")
    if truncated:
        text += "\n\n[... truncado por limite de tamanho ...]"
    return text


_WIN_PATH_RE = re.compile(r"(?P<path>[A-Za-z]:[\\/][^\s\"'<>|?*,;()]+)")
_CODE_SNIPPET_EXTS = {
    ".md", ".py", ".go", ".rs", ".ts", ".tsx", ".js", ".jsx", ".json", ".toml", ".yaml", ".yml",
}
_PRIORITY_FILENAMES = {
    "readme.md", "package.json", "pyproject.toml", "go.mod", "cargo.toml", "main.py", "main.go", "main.rs",
}


def extract_mentioned_local_context(text: str, max_chars: int = 8000) -> str:
    """Detect existing local file/directory paths mentioned in a chat message and read a safe read-only summary."""
    if not text:
        return ""

    seen: set[str] = set()
    sections: list[str] = []
    used_chars = 0

    for match in _WIN_PATH_RE.finditer(text):
        raw_path = match.group("path").rstrip(".,;:!?)]}")
        try:
            p = Path(raw_path).expanduser().resolve(strict=True)
        except Exception:
            continue

        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        if is_sensitive_path(p):
            continue

        if p.is_file():
            try:
                content = p.read_bytes()[: min(4000, max_chars - used_chars)].decode("utf-8", errors="replace")
            except Exception:
                continue
            block = f"### Arquivo citado: `{p}`\n```\n{content}\n```"
            sections.append(block)
            used_chars += len(block)
        elif p.is_dir():
            tree_lines: list[str] = []
            candidate_files: list[Path] = []
            for current_root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
                rel_dir = Path(current_root).relative_to(p)
                depth = len(rel_dir.parts)
                if depth > 2:
                    dirs[:] = []
                    continue
                if depth > 0:
                    tree_lines.append(f"{'  ' * (depth - 1)}- {rel_dir.as_posix()}/")
                for fname in sorted(files):
                    fpath = Path(current_root) / fname
                    if is_sensitive_path(fpath):
                        continue
                    rel_f = fpath.relative_to(p).as_posix()
                    if len(tree_lines) < 60:
                        tree_lines.append(f"{'  ' * depth}- {rel_f}")
                    if fpath.suffix.lower() in _CODE_SNIPPET_EXTS and len(candidate_files) < 80:
                        candidate_files.append(fpath)

            # Ordena arquivos prioritarios (README, manifests, entrypoints) + amostra de codigo
            candidate_files.sort(
                key=lambda f: (
                    0 if f.name.lower() in _PRIORITY_FILENAMES else 1,
                    len(f.relative_to(p).parts),
                    f.name.lower(),
                )
            )
            parts = [
                f"### Repositório/Pasta local citada (read-only): `{p}`",
                "Estrutura principal:",
                "\n".join(tree_lines[:50]) or "(pasta vazia)",
            ]
            budget = max(1200, max_chars - used_chars - len("\n".join(parts)))
            sample_count = 0
            for fpath in candidate_files:
                if sample_count >= 5 or budget < 300:
                    break
                try:
                    raw = fpath.read_bytes()[: min(1600, budget)]
                    if b"\x00" in raw:
                        continue
                    snippet = raw.decode("utf-8", errors="replace").strip()
                    if not snippet:
                        continue
                    rel_f = fpath.relative_to(p).as_posix()
                    entry = f"\n#### `{rel_f}`\n```\n{snippet}\n```"
                    parts.append(entry)
                    budget -= len(entry)
                    sample_count += 1
                except Exception:
                    continue

            block = "\n".join(parts)
            sections.append(block)
            used_chars += len(block)

        if used_chars >= max_chars:
            break

    return "\n\n".join(sections)
