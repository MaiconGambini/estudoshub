"""Deterministic, evidence-grounded course builder on top of crawled/uploaded documents.

Pipeline: chunk (with stable ids) → pure-Python BM25 index → module/subtopic outline
→ deterministic evidence extraction from the chunks themselves → verification →
roadmap + step notebooks + course manifest. No model call is required, so coverage
is provably high: every quote is taken verbatim from a chunk.

Export/import of ``.estudoshub.zip`` is allowlist-only and treats imports as hostile.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from app.schemas import (
    RoadmapItem,
    RoadmapSubitem,
    StudyCreateRequest,
    StudyDetail,
)
from app.services.domain_profiles import DOMAIN_PROFILES
from app.services.storage import (
    StorageService,
    parse_roadmap_md,
    render_roadmap_md,
    render_step_notebook_template,
    utc_now_iso,
)

CHUNK_TARGET_CHARS = 1100
CHUNK_OVERLAP_CHARS = 120
CHUNK_MIN_CHARS = 20
MAX_CHUNKS = 3000
BM25_K1 = 1.5
BM25_B = 0.75
MIN_EVIDENCE_CHARS = 12
MAX_STEPS_PER_MODULE = 6
MAX_CULTURE_STEPS = 8
MAX_MODULES = 14

COURSE_FORMAT = "estudoshub-course"
COURSE_FORMAT_VERSION = 1

EXPORT_MAX_ENTRIES = 200
EXPORT_MAX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
IMPORT_MAX_ARCHIVE_BYTES = 30 * 1024 * 1024
_ALLOWED_IMPORT_TOP_FILES = {
    "study.json",
    "roadmap.md",
    "course_package_meta.json",
    "course/manifest.json",
    "course/chunks.jsonl",
    "manifest.sha256.json",
}
_HASH_MANIFEST = "manifest.sha256.json"
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_EVAL_BLOCK_RE = re.compile(r"^:::(eval|progress)\b", re.IGNORECASE)
_INLINE_DIRECTIVE_RE = re.compile(r":::\s*(?:eval|progress)\b[^\n]*", re.IGNORECASE)
# Imported packages are hostile: no runtime directive may survive import, so a
# quiz/eval/task/checkpoint/roadmap block cannot auto-grade or rewrite the roadmap.
_RUNTIME_BLOCK_RE = re.compile(r"^:::(eval|progress|quiz|task|checkpoint|roadmap)\b", re.IGNORECASE)
_RUNTIME_INLINE_RE = re.compile(
    r":::+\s*(?:eval|progress|quiz|task|checkpoint|roadmap)\b[^\n]*", re.IGNORECASE
)
_HEADING_MAX_WORDS = 10
_DOC_EXTENSION_RE = re.compile(r"\.(txt|md|markdown|docx|pdf|html?|csv|json|ya?ml)$", re.IGNORECASE)

# Portuguese function words only add noise to BM25 ("de/a/o/e" match every chunk).
_PT_STOPWORDS = frozenset(
    "de da do a o e em para com que um uma os as por no na".split()
)


def _sanitize_title_text(text: str, *, limit: int = 120) -> str:
    """Strip directive/markup characters and newlines from a title (may return "")."""
    cleaned = re.sub(r"^#+\s*", "", str(text or ""))
    cleaned = re.sub(r"<[^>]*>", " ", cleaned)
    cleaned = cleaned.replace("<", " ").replace(">", " ").replace("`", " ")
    # A title is single-line: anything after `:::` is directive syntax, not a title.
    cleaned = re.sub(r":::.*", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–—:;,.")
    if len(cleaned) > limit:
        cut = cleaned[:limit]
        space = cut.rfind(" ")
        cleaned = cut[:space] if space >= max(10, limit // 3) else cut
    return cleaned.strip()


def sanitize_title(text: str, *, limit: int = 120) -> str:
    """Title safe for the trusted part of the system prompt (never empty)."""
    return _sanitize_title_text(text, limit=limit) or "Tópico"


def _clean_doc_title(title: str) -> str:
    """Document title without the file extension ("m01 Nota Fiscal.txt")."""
    return _sanitize_title_text(_DOC_EXTENSION_RE.sub("", str(title or "").strip()), limit=90)


def _looks_like_heading(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    if stripped.startswith("#"):
        return True
    if len(stripped) > 80:
        return False
    if stripped.endswith((".", "!", "?", ";", "…")):
        return False
    words = stripped.split()
    return 1 <= len(words) <= _HEADING_MAX_WORDS


# ── Text normalization ──────────────────────────────────────────────────────


def _strip_accents(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def tokenize(text: str) -> list[str]:
    """Lowercase, accent-normalized terms without Portuguese stopwords (BM25 vocabulary)."""
    return [
        term
        for term in re.findall(r"[a-z0-9]+", _strip_accents((text or "").lower()))
        if term not in _PT_STOPWORDS
    ]


def normalize_for_evidence(text: str) -> str:
    """Collapse whitespace and lowercase — the verifier's comparison basis."""
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strip_eval_progress_blocks(text: str) -> str:
    """Drop ``:::eval`` / ``:::progress`` directives (single-line, fenced or inline).

    Other markdown block types (quiz, checkpoint, roadmap) are preserved.
    """
    lines = (text or "").splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not _EVAL_BLOCK_RE.match(stripped):
            output.append(lines[index])
            index += 1
            continue
        # Only a bare ``:::eval``/``:::progress`` opens a fenced block; a single-line
        # directive is dropped alone so a later ``:::` from a quiz is untouched.
        if stripped.lower() not in {":::eval", ":::progress"}:
            index += 1
            continue
        close: int | None = None
        limit = min(len(lines), index + 41)
        probe = index + 1
        while probe < limit:
            if lines[probe].strip() == ":::":
                close = probe
                break
            probe += 1
        index = close + 1 if close is not None else index + 1
    # Inline directives ("texto :::eval outcome: correct ::: fim") survive the
    # line pass; strip them from whatever remains on the line.
    return _INLINE_DIRECTIVE_RE.sub("", "\n".join(output))


def strip_runtime_directives(text: str) -> str:
    """Drop every runtime directive (`:::eval|progress|quiz|task|checkpoint|roadmap`).

    Used on import only: an imported package is hostile and must not carry a quiz
    or an eval fence that could auto-grade or rewrite the roadmap. Blocks are
    removed whole; single-line and inline directives are removed on their line.
    """
    lines = (text or "").splitlines()
    output: list[str] = []
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        match = _RUNTIME_BLOCK_RE.match(stripped)
        if not match:
            output.append(lines[index])
            index += 1
            continue
        keyword = f":::{match.group(1).lower()}"
        if stripped.lower() != keyword:
            index += 1
            continue
        close: int | None = None
        limit = min(len(lines), index + 81)
        probe = index + 1
        while probe < limit:
            if lines[probe].strip() == ":::":
                close = probe
                break
            probe += 1
        index = close + 1 if close is not None else index + 1
    return _RUNTIME_INLINE_RE.sub("", "\n".join(output))


# ── Chunking ────────────────────────────────────────────────────────────────


def _blocks(text: str) -> list[str]:
    """Split text into line-aware blocks; ``\\n`` between headings and body survives.

    Collapsing every whitespace run into a space destroyed the only signal that
    separates a heading ("Emissão de Nota Fiscal") from its paragraph, so subtopic
    titles became the first 90 characters of a body sentence.
    """
    blocks: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text or ""):
        for raw_line in paragraph.splitlines():
            line = re.sub(r"[ \t]+", " ", raw_line).strip()
            if not line:
                continue
            if len(line) <= CHUNK_TARGET_CHARS:
                blocks.append(line)
                continue
            buffer = ""
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                if len(sentence) > CHUNK_TARGET_CHARS:
                    if buffer:
                        blocks.append(buffer)
                        buffer = ""
                    for start in range(0, len(sentence), CHUNK_TARGET_CHARS):
                        blocks.append(sentence[start : start + CHUNK_TARGET_CHARS])
                    continue
                if buffer and len(buffer) + 1 + len(sentence) > CHUNK_TARGET_CHARS:
                    blocks.append(buffer)
                    buffer = sentence
                else:
                    buffer = f"{buffer} {sentence}".strip()
            if buffer:
                blocks.append(buffer)
    return blocks


def _chunk_document_text(text: str) -> list[str]:
    chunks: list[str] = []
    buffer = ""
    for block in _blocks(text):
        if buffer and len(buffer) + 2 + len(block) > CHUNK_TARGET_CHARS:
            chunks.append(buffer)
            tail = buffer[-CHUNK_OVERLAP_CHARS:]
            space = tail.find(" ")
            overlap = tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail
            buffer = f"{overlap} {block}".strip()
        else:
            buffer = f"{buffer}\n{block}".strip() if buffer else block
    if buffer:
        chunks.append(buffer)
    return [chunk.strip() for chunk in chunks if len(chunk.strip()) >= CHUNK_MIN_CHARS]


def chunk_course_documents(
    documents: list[dict[str, Any]],
    *,
    storage: StorageService | None = None,
    slug: str | None = None,
) -> list[dict[str, Any]]:
    """Split documents into overlapping chunks and optionally persist ``chunks.jsonl``.

    Each document entry: ``{doc_id, title, url, category, text}``.
    """
    chunks: list[dict[str, Any]] = []
    counter = 0
    for document in documents or []:
        text = str(document.get("text") or "").strip()
        if not text:
            continue
        category = str(document.get("category") or "product").lower()
        if category not in {"product", "culture"}:
            category = "product"
        title = str(document.get("title") or document.get("doc_id") or "").strip() or "Documento"
        url = str(document.get("url") or "").strip()
        doc_id = str(document.get("doc_id") or "").strip() or f"doc_{counter + 1:03d}"

        for piece in _chunk_document_text(text):
            counter += 1
            if counter > MAX_CHUNKS:
                break
            chunks.append(
                {
                    "chunk_id": f"chk_{counter:04d}",
                    "doc_id": doc_id,
                    "category": category,
                    "title": title[:180],
                    "url": url[:2048],
                    "text": piece,
                    "char_count": len(piece),
                }
            )
        if counter > MAX_CHUNKS:
            break

    if storage is not None and slug:
        storage.save_course_chunks(slug, chunks)
    return chunks


# ── BM25 (pure Python) ──────────────────────────────────────────────────────


def bm25_search(
    chunks: list[dict[str, Any]],
    query: str,
    *,
    top_k: int = 6,
    category: str | None = None,
) -> list[dict[str, Any]]:
    """Rank chunks with Okapi BM25 (k1=1.5, b=0.75), optionally filtered by category."""
    candidates = [
        chunk
        for chunk in chunks or []
        if category is None or str(chunk.get("category") or "") == category
    ]
    if not candidates:
        return []
    query_terms = tokenize(query)
    if not query_terms:
        return []

    tokenized = [tokenize(str(chunk.get("text") or "")) for chunk in candidates]
    total_docs = len(tokenized)
    average_length = sum(len(tokens) for tokens in tokenized) / max(1, total_docs)
    document_frequency: Counter[str] = Counter()
    for tokens in tokenized:
        document_frequency.update(set(tokens))

    scored: list[tuple[float, dict[str, Any]]] = []
    for chunk, tokens in zip(candidates, tokenized):
        if not tokens:
            continue
        frequencies = Counter(tokens)
        length = len(tokens)
        score = 0.0
        for term in query_terms:
            frequency = frequencies.get(term, 0)
            if not frequency:
                continue
            idf = math.log(1 + (total_docs - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
            denominator = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / max(1.0, average_length))
            score += idf * (frequency * (BM25_K1 + 1)) / denominator
        if score > 0:
            scored.append((score, chunk))

    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("chunk_id") or "")))
    return [{**chunk, "score": round(score, 6)} for score, chunk in scored[: max(1, top_k)]]


# ── Evidence verification ───────────────────────────────────────────────────


def verify_course_evidence(
    modules: list[dict[str, Any]],
    chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    """Check that every ``evidence`` quote is a literal substring of its chunk.

    Returns ``verified_count``, ``rejected_count``, ``coverage_ratio`` (1.0 when
    there is nothing to verify) plus per-module and per-rejection detail.
    """
    chunk_map = {
        str(chunk.get("chunk_id") or ""): chunk
        for chunk in chunks or []
        if chunk.get("chunk_id")
    }
    verified_count = 0
    verified_modules: list[dict[str, Any]] = []
    rejected_items: list[dict[str, Any]] = []

    for module in modules or []:
        module_verified = 0
        module_rejected = 0
        for subtopic in module.get("subtopics") or []:
            for evidence in subtopic.get("evidence") or []:
                chunk_id = str(evidence.get("chunk_id") or "").strip()
                quote = str(evidence.get("quote") or "")
                normalized_quote = normalize_for_evidence(quote)
                reason = ""
                if chunk_id not in chunk_map:
                    reason = "chunk_not_found"
                elif len(normalized_quote) < MIN_EVIDENCE_CHARS:
                    reason = "quote_too_short"
                elif normalized_quote not in normalize_for_evidence(str(chunk_map[chunk_id].get("text") or "")):
                    reason = "quote_not_in_chunk"

                if reason:
                    module_rejected += 1
                    rejected_items.append(
                        {
                            "module_id": module.get("id"),
                            "subtopic_id": subtopic.get("id"),
                            "chunk_id": chunk_id,
                            "quote": quote[:300],
                            "reason": reason,
                        }
                    )
                else:
                    module_verified += 1

        verified_count += module_verified
        verified_modules.append(
            {
                "module_id": module.get("id"),
                "title": module.get("title"),
                "verified_count": module_verified,
                "rejected_count": module_rejected,
                "coverage_ratio": (
                    1.0 if module_verified + module_rejected == 0 else round(module_verified / (module_verified + module_rejected), 4)
                ),
            }
        )

    rejected_count = len(rejected_items)
    total = verified_count + rejected_count
    return {
        "verified_count": verified_count,
        "rejected_count": rejected_count,
        "coverage_ratio": 1.0 if total == 0 else round(verified_count / total, 4),
        "verified_modules": verified_modules,
        "rejected_items": rejected_items,
    }


# ── Grounded outline ────────────────────────────────────────────────────────


def _evidence_quote(text: str, limit: int = 240) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    buffer = ""
    for sentence in re.split(r"(?<=[.!?])\s+", cleaned):
        if len(buffer) + 1 + len(sentence) > limit:
            break
        buffer = f"{buffer} {sentence}".strip()
    if len(buffer) >= MIN_EVIDENCE_CHARS:
        return buffer
    cut = cleaned[:limit]
    space = cut.rfind(" ")
    candidate = cut[:space] if space >= MIN_EVIDENCE_CHARS else cut
    return candidate.strip()


def _chunk_title(text: str, doc_title: str = "") -> str:
    """First real heading of the chunk, else the cleaned document title.

    Never returns the first 90 characters of a body paragraph when a heading or
    a document title exists.
    """
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if _looks_like_heading(line):
            candidate = _sanitize_title_text(line, limit=90)
            if candidate:
                return candidate
    fallback = _clean_doc_title(doc_title)
    if fallback:
        return fallback
    first_line = next((line for line in (text or "").splitlines() if line.strip()), text or "")
    cleaned = _sanitize_title_text(first_line, limit=90)
    if cleaned:
        return cleaned
    return _sanitize_title_text(re.sub(r"\s+", " ", text or ""), limit=90) or "Tópico"


def _pick_spread(chunks: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """One chunk per document first, then fill with the remaining chunks."""
    picked: list[dict[str, Any]] = []
    seen_docs: set[str] = set()
    for chunk in chunks:
        doc_key = str(chunk.get("doc_id") or chunk.get("chunk_id"))
        if doc_key not in seen_docs:
            seen_docs.add(doc_key)
            picked.append(chunk)
        if len(picked) >= limit:
            return picked
    for chunk in chunks:
        if len(picked) >= limit:
            break
        if chunk not in picked:
            picked.append(chunk)
    return picked


def _subtopic_from_chunk(chunk: dict[str, Any], used_titles: set[str]) -> dict[str, Any]:
    text = str(chunk.get("text") or "")
    title = sanitize_title(_chunk_title(text, str(chunk.get("title") or "")), limit=90)
    if title.lower() in used_titles:
        title = sanitize_title(_evidence_quote(text, 70), limit=90)
    used_titles.add(title.lower())
    return {
        "title": title,
        "chunk_id": str(chunk.get("chunk_id") or ""),
        "evidence": [{"chunk_id": str(chunk.get("chunk_id") or ""), "quote": _evidence_quote(text)}],
        "source_title": str(chunk.get("title") or ""),
        "source_url": str(chunk.get("url") or ""),
    }


def _build_outline(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic grounded outline: Culture first, then one module per product doc."""
    product_chunks = [c for c in chunks if str(c.get("category")) == "product"]
    culture_chunks = [c for c in chunks if str(c.get("category")) == "culture"]
    modules: list[dict[str, Any]] = []

    # Onboarding reads "who we are" before "how the platform works".
    if culture_chunks:
        selected = _pick_spread(culture_chunks, MAX_CULTURE_STEPS)
        used_titles: set[str] = set()
        modules.append(
            {
                "title": "Cultura, Missão e Valores",
                "objective": "Reconhecer a missão, os valores e o comportamento esperado na empresa.",
                "profile": "corporate_onboarding",
                "category": "culture",
                "subtopics": [_subtopic_from_chunk(chunk, used_titles) for chunk in selected],
            }
        )

    product_by_doc: dict[str, list[dict[str, Any]]] = {}
    for chunk in product_chunks:
        product_by_doc.setdefault(str(chunk.get("doc_id") or chunk.get("chunk_id")), []).append(chunk)

    for doc_chunks in product_by_doc.values():
        if len(modules) >= MAX_MODULES:
            break
        doc_title = _clean_doc_title(str(doc_chunks[0].get("title") or "")) or "Manual do produto"
        selected = _pick_spread(doc_chunks, MAX_STEPS_PER_MODULE)
        used_titles = set()
        modules.append(
            {
                "title": sanitize_title(doc_title, limit=120),
                "objective": f"Executar as tarefas de produto descritas em “{sanitize_title(doc_title, limit=80)}”.",
                "profile": "platform_course",
                "category": "product",
                "subtopics": [_subtopic_from_chunk(chunk, used_titles) for chunk in selected],
            }
        )

    for module_index, module in enumerate(modules[:MAX_MODULES], start=1):
        module["id"] = f"m{module_index:02d}"
        module["title"] = sanitize_title(module.get("title"), limit=120)
        for subtopic_index, subtopic in enumerate(module["subtopics"], start=1):
            subtopic["id"] = f"{module['id']}--l{subtopic_index:02d}"
            subtopic["title"] = sanitize_title(subtopic.get("title"), limit=90)
    return modules[:MAX_MODULES]


_OUTLINE_SYSTEM_PROMPT = (
    "Você organiza cursos de onboarding a partir de trechos de documentos. "
    "Responda SOMENTE com um JSON válido, sem markdown e sem comentários, no formato "
    '{"modules":[{"title":"...","objective":"...","category":"culture|product",'
    '"subtopics":[{"title":"...","chunk_id":"chk_0001"}]}]}. '
    "Use exclusivamente os chunk_id fornecidos, comece pela cultura da empresa quando existir "
    "e escreva títulos curtos, sem copiar frases do corpo do texto."
)


def _outline_from_modules(modules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Public outline shape (schemas.CourseOutlineModule) from internal modules."""
    outline: list[dict[str, Any]] = []
    for module in modules:
        profile = str(module.get("profile") or "platform_course")
        category = "culture" if profile == "corporate_onboarding" else "product"
        outline.append(
            {
                "id": str(module.get("id") or ""),
                "title": sanitize_title(module.get("title"), limit=120),
                "objective": str(module.get("objective") or ""),
                "category": category,
                "profile": profile,
                "subtopics": [
                    {
                        "title": sanitize_title(subtopic.get("title"), limit=90),
                        "chunk_id": str(subtopic.get("chunk_id") or ""),
                        "quote": str((subtopic.get("evidence") or [{}])[0].get("quote") or ""),
                    }
                    for subtopic in module.get("subtopics") or []
                ],
            }
        )
    return outline


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """First JSON object in a model answer (tolerates fences and prose around it)."""
    start = (text or "").find("{")
    if start == -1:
        return None
    try:
        value, _end = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _outline_from_ai(payload: dict[str, Any], chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate an AI outline against real chunks; unknown ids are dropped."""
    chunk_map = {
        str(chunk.get("chunk_id") or ""): chunk for chunk in chunks or [] if chunk.get("chunk_id")
    }
    modules: list[dict[str, Any]] = []
    for raw_module in payload.get("modules") or []:
        if not isinstance(raw_module, dict) or len(modules) >= MAX_MODULES:
            continue
        category = "culture" if str(raw_module.get("category") or "").lower() == "culture" else "product"
        profile = "corporate_onboarding" if category == "culture" else "platform_course"
        limit = MAX_CULTURE_STEPS if category == "culture" else MAX_STEPS_PER_MODULE
        subtopics: list[dict[str, Any]] = []
        used_chunks: set[str] = set()
        for raw_subtopic in raw_module.get("subtopics") or []:
            if not isinstance(raw_subtopic, dict) or len(subtopics) >= limit:
                continue
            chunk_id = str(raw_subtopic.get("chunk_id") or "").strip()
            chunk = chunk_map.get(chunk_id)
            if chunk is None or chunk_id in used_chunks:
                continue
            used_chunks.add(chunk_id)
            text = str(chunk.get("text") or "")
            quote = str(raw_subtopic.get("quote") or "")
            if (
                len(normalize_for_evidence(quote)) < MIN_EVIDENCE_CHARS
                or normalize_for_evidence(quote) not in normalize_for_evidence(text)
            ):
                quote = _evidence_quote(text)
            subtopics.append(
                {
                    "title": sanitize_title(
                        raw_subtopic.get("title") or _chunk_title(text, str(chunk.get("title") or "")),
                        limit=90,
                    ),
                    "chunk_id": chunk_id,
                    "evidence": [{"chunk_id": chunk_id, "quote": quote}],
                    "source_title": str(chunk.get("title") or ""),
                    "source_url": str(chunk.get("url") or ""),
                }
            )
        if not subtopics:
            continue
        modules.append(
            {
                "title": sanitize_title(raw_module.get("title"), limit=120),
                "objective": str(raw_module.get("objective") or "").strip(),
                "profile": profile,
                "category": category,
                "subtopics": subtopics,
            }
        )

    for module_index, module in enumerate(modules[:MAX_MODULES], start=1):
        module["id"] = f"m{module_index:02d}"
        for subtopic_index, subtopic in enumerate(module["subtopics"], start=1):
            subtopic["id"] = f"{module['id']}--l{subtopic_index:02d}"
    return modules[:MAX_MODULES]


async def generate_course_outline(
    chunks: list[dict[str, Any]],
    *,
    title: str,
    audience: str = "",
    adapter: Any | None = None,
    model: str | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Editable course outline (Culture first) plus the generation mode.

    With an adapter and a model, the outline comes from the AI and every returned
    ``chunk_id`` is validated against the real chunks; invalid JSON, a provider
    error or zero valid modules fall back cleanly to the deterministic outline.
    """
    deterministic = _outline_from_modules(_build_outline(chunks))
    if adapter is None or not model or not chunks:
        return deterministic, "deterministic_grounded"

    catalog = [
        {
            "chunk_id": str(chunk.get("chunk_id") or ""),
            "category": str(chunk.get("category") or "product"),
            "title": str(chunk.get("title") or ""),
            "excerpt": re.sub(r"\s+", " ", str(chunk.get("text") or ""))[:280],
        }
        for chunk in chunks
        if chunk.get("chunk_id")
    ]
    user_prompt = (
        f"Curso: {title}\n"
        f"Público: {audience or 'novos colaboradores'}\n"
        f"Trechos disponíveis (JSON):\n{json.dumps(catalog, ensure_ascii=False)}\n\n"
        "Proponha de 2 a 8 módulos com títulos curtos e objetivos acionáveis. "
        "Cultura, missão e valores vêm antes do uso da plataforma."
    )
    collected: list[str] = []
    try:
        async for event in adapter.stream_turn(
            system_prompt=_OUTLINE_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            model=model,
        ):
            if event.type == "token":
                collected.append(event.text)
            elif event.type == "error":
                return deterministic, "deterministic_grounded"
    except Exception:  # provider/network/protocol failure: deterministic is the floor
        return deterministic, "deterministic_grounded"

    payload = _extract_json_object("".join(collected))
    if payload is None:
        return deterministic, "deterministic_grounded"
    modules = _outline_from_ai(payload, chunks)
    if not modules:
        return deterministic, "deterministic_grounded"
    return _outline_from_modules(modules), "ai_assisted"


def _modules_from_outline(
    outline: list[dict[str, Any]] | None, chunks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Turn a user-edited outline into internal modules, grounded on real chunks."""
    if not outline:
        return []
    chunk_map = {
        str(chunk.get("chunk_id") or ""): chunk for chunk in chunks or [] if chunk.get("chunk_id")
    }
    modules: list[dict[str, Any]] = []
    for raw_module in outline:
        if not isinstance(raw_module, dict) or len(modules) >= MAX_MODULES:
            continue
        category = "culture" if str(raw_module.get("category") or "").lower() == "culture" else "product"
        profile = str(raw_module.get("profile") or "").strip()
        if profile not in DOMAIN_PROFILES:
            profile = "corporate_onboarding" if category == "culture" else "platform_course"
        if category == "culture" and profile != "corporate_onboarding":
            profile = "corporate_onboarding"
        subtopics: list[dict[str, Any]] = []
        used_titles: set[str] = set()
        for raw_subtopic in raw_module.get("subtopics") or []:
            if not isinstance(raw_subtopic, dict):
                continue
            chunk_id = str(raw_subtopic.get("chunk_id") or "").strip()
            chunk = chunk_map.get(chunk_id)
            if chunk is None:
                continue
            text = str(chunk.get("text") or "")
            quote = str(raw_subtopic.get("quote") or "")
            if (
                len(normalize_for_evidence(quote)) < MIN_EVIDENCE_CHARS
                or normalize_for_evidence(quote) not in normalize_for_evidence(text)
            ):
                quote = _evidence_quote(text)
            title = sanitize_title(
                raw_subtopic.get("title") or _chunk_title(text, str(chunk.get("title") or "")),
                limit=90,
            )
            if title.lower() in used_titles:
                title = sanitize_title(_evidence_quote(text, 70), limit=90)
            used_titles.add(title.lower())
            subtopics.append(
                {
                    "title": title,
                    "chunk_id": chunk_id,
                    "evidence": [{"chunk_id": chunk_id, "quote": quote}],
                    "source_title": str(chunk.get("title") or ""),
                    "source_url": str(chunk.get("url") or ""),
                }
            )
        if not subtopics:
            continue
        modules.append(
            {
                "title": sanitize_title(raw_module.get("title"), limit=120),
                "objective": str(raw_module.get("objective") or "").strip(),
                "profile": profile,
                "category": category,
                "subtopics": subtopics,
            }
        )

    for module_index, module in enumerate(modules[:MAX_MODULES], start=1):
        module["id"] = f"m{module_index:02d}"
        for subtopic_index, subtopic in enumerate(module["subtopics"], start=1):
            subtopic["id"] = f"{module['id']}--l{subtopic_index:02d}"
    return modules[:MAX_MODULES]


def _load_chunks_from_dir(slug_dir: str | Path) -> list[dict[str, Any]]:
    base = Path(slug_dir)
    for candidate in (base / "course" / "chunks.jsonl", base / "chunks.jsonl"):
        if not candidate.exists():
            continue
        chunks: list[dict[str, Any]] = []
        for line in candidate.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and payload.get("chunk_id"):
                chunks.append(payload)
        return chunks
    return []


def retrieve_course_chunks_for_turn(
    slug_dir: str | Path,
    query: str,
    *,
    category: str | None = None,
    anchor_chunk_id: str | None = None,
    top_k: int = 6,
) -> list[dict[str, Any]]:
    """Turn retrieval for the tutor: the active lesson chunk is always pinned first.

    ``slug_dir`` is the study directory (``.../studies/<slug>``). The anchor is
    pinned first regardless of the query so a short "oi" never loses the lesson
    chunk; results are filtered by the module ``category`` when that category has
    at least two chunks, otherwise the whole course is searched as a fallback.
    """
    chunks = _load_chunks_from_dir(slug_dir)
    if not chunks:
        return []
    limit = max(1, int(top_k or 1))
    chunk_map = {str(chunk.get("chunk_id") or ""): chunk for chunk in chunks}
    anchor = chunk_map.get(str(anchor_chunk_id or "").strip()) if anchor_chunk_id else None

    scoped = [chunk for chunk in chunks if category is None or str(chunk.get("category")) == category]
    if category is not None and len(scoped) < 2:
        scoped = chunks
    if anchor is not None and anchor not in scoped:
        scoped = [anchor, *scoped]

    query_text = (query or "").strip()
    ranked = bm25_search(scoped, query_text, top_k=limit + 1) if query_text else []
    if not ranked:
        ranked = list(scoped[: limit + 1])

    ordered: list[dict[str, Any]] = []
    if anchor is not None:
        ordered.append(anchor)
    anchor_id = str(anchor.get("chunk_id")) if anchor is not None else ""
    for chunk in ranked:
        if len(ordered) >= limit:
            break
        if str(chunk.get("chunk_id")) == anchor_id:
            continue
        ordered.append(chunk)
    return ordered[:limit]


def _render_module_steps(module: dict[str, Any]) -> str:
    lines = [render_step_notebook_template(str(module.get("title") or "Módulo")).rstrip(), ""]
    lines.append("## Objetivo")
    lines.append("")
    lines.append(str(module.get("objective") or "").strip())
    lines.append("")
    lines.append("## Fontes e Evidências")
    lines.append("")
    for subtopic in module.get("subtopics") or []:
        quote = str((subtopic.get("evidence") or [{}])[0].get("quote") or "")
        source = str(subtopic.get("source_title") or "").strip()
        url = str(subtopic.get("source_url") or "").strip()
        suffix = f" — {source}" if source else ""
        if url:
            suffix += f" ({url})"
        lines.append(f"- `{subtopic.get('chunk_id')}` — “{quote}”{suffix}")
    lines.append("")
    return "\n".join(lines)


def build_course_artifacts(
    *,
    study: StudyDetail,
    storage: StorageService,
    chunks: list[dict[str, Any]],
    audience: str = "",
    outline_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build modules, evidence report, manifest, roadmap and step notebooks for a course.

    ``outline_override`` is the user-edited outline from the preview step; when it
    yields no grounded module (empty or every chunk_id stale) the deterministic
    outline is used instead.
    """
    modules = _modules_from_outline(outline_override, chunks)
    used_override = bool(modules)
    if not modules:
        modules = _build_outline(chunks)
    evidence_report = verify_course_evidence(modules, chunks)

    roadmap_items: list[RoadmapItem] = []
    steps: dict[str, str] = {}
    for module in modules:
        module_id = str(module["id"])
        roadmap_items.append(
            RoadmapItem(
                id=module_id,
                title=str(module.get("title") or module_id),
                subitems=[
                    RoadmapSubitem(id=str(subtopic["id"]), title=str(subtopic.get("title") or subtopic["id"]))
                    for subtopic in module.get("subtopics") or []
                ],
            )
        )
        steps[module_id] = _render_module_steps(module)

    roadmap_md = render_roadmap_md(study.title, roadmap_items)

    sources_summary: list[dict[str, Any]] = []
    by_doc: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        doc_key = str(chunk.get("doc_id") or chunk.get("chunk_id"))
        entry = by_doc.setdefault(
            doc_key,
            {
                "doc_id": doc_key,
                "title": str(chunk.get("title") or ""),
                "url": str(chunk.get("url") or ""),
                "category": str(chunk.get("category") or "product"),
                "chunks": 0,
            },
        )
        entry["chunks"] += 1
    sources_summary = list(by_doc.values())

    manifest: dict[str, Any] = {
        "format": COURSE_FORMAT,
        "format_version": COURSE_FORMAT_VERSION,
        "course_id": f"c_{sha256_bytes(f'{study.slug}:{study.title}'.encode('utf-8'))[:12]}",
        "title": study.title,
        "audience": audience,
        "language": "pt-BR",
        "generated_at": utc_now_iso(),
        "generator": {
            "name": "EstudosHub",
            "mode": "reviewed_outline" if used_override else "deterministic_grounded",
        },
        "chunks_count": len(chunks),
        "module_profiles": {str(module["id"]): str(module.get("profile") or "platform_course") for module in modules},
        "modules": [
            {
                "id": module["id"],
                "title": module["title"],
                "objective": module.get("objective", ""),
                "profile": module.get("profile", "platform_course"),
                "subtopics": [
                    {
                        "id": subtopic["id"],
                        "title": subtopic["title"],
                        "chunk_id": subtopic["chunk_id"],
                        "quote": (subtopic.get("evidence") or [{}])[0].get("quote", ""),
                        "source_url": subtopic.get("source_url", ""),
                    }
                    for subtopic in module.get("subtopics") or []
                ],
            }
            for module in modules
        ],
        "sources": sources_summary,
        "evidence_report": evidence_report,
    }

    course_meta = {
        "format": COURSE_FORMAT,
        "format_version": COURSE_FORMAT_VERSION,
        "origin": "authored",
        "generated_at": manifest["generated_at"],
        "chunks_count": len(chunks),
        "modules_count": len(modules),
        "module_profiles": manifest["module_profiles"],
        "evidence_report": evidence_report,
    }
    storage.write_course_artifacts(
        study.slug,
        roadmap_md=roadmap_md,
        steps=steps,
        chunks=chunks,
        manifest=manifest,
        extra_meta={"course": course_meta, "origin": "authored"},
    )

    return {
        "evidence_report": evidence_report,
        "chunks_count": len(chunks),
        "modules": modules,
        "manifest": manifest,
        "roadmap_md": roadmap_md,
    }


# ── Export (.estudoshub.zip) ────────────────────────────────────────────────


def _sanitize_study_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """Allowlist of persisted study fields that are safe to share."""
    allowed = (
        "title",
        "kind",
        "topic_description",
        "domain_profile",
        "research_mode",
        "created_at",
        "updated_at",
        "ai_stage",
        "roadmap_origin",
        "progression_mode",
        "active_item_id",
        "active_subitem_id",
    )
    sanitized: dict[str, Any] = {key: meta[key] for key in allowed if key in meta}
    sanitized["kind"] = "course"
    sanitized.pop("active_item_id", None)
    sanitized.pop("active_subitem_id", None)
    return sanitized


def _reset_roadmap_statuses(text: str) -> str:
    return re.sub(r"^(\s*- )\[[ ~?pPxX]\]", r"\1[ ]", text or "", flags=re.MULTILINE)


def _modules_from_manifest(
    manifest: dict[str, Any], chunks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Internal modules rebuilt from the course manifest (export step notebooks)."""
    chunk_map = {
        str(chunk.get("chunk_id") or ""): chunk for chunk in chunks or [] if chunk.get("chunk_id")
    }
    modules: list[dict[str, Any]] = []
    for module in manifest.get("modules") or []:
        if not isinstance(module, dict):
            continue
        subtopics: list[dict[str, Any]] = []
        for subtopic in module.get("subtopics") or []:
            if not isinstance(subtopic, dict):
                continue
            chunk_id = str(subtopic.get("chunk_id") or "").strip()
            chunk = chunk_map.get(chunk_id, {})
            subtopics.append(
                {
                    "chunk_id": chunk_id,
                    "title": sanitize_title(subtopic.get("title"), limit=90),
                    "evidence": [{"chunk_id": chunk_id, "quote": str(subtopic.get("quote") or "")}],
                    "source_title": str(chunk.get("title") or ""),
                    "source_url": str(subtopic.get("source_url") or chunk.get("url") or ""),
                }
            )
        modules.append(
            {
                "id": str(module.get("id") or ""),
                "title": sanitize_title(module.get("title"), limit=120),
                "objective": str(module.get("objective") or ""),
                "subtopics": subtopics,
            }
        )
    return modules


def export_course_zip(storage: StorageService, slug: str, *, include_chunks: bool = True) -> bytes:
    """Build the shareable package: allowlist only, with per-file SHA-256.

    Step notebooks are *regenerated* from ``course/manifest.json`` — the live
    ``steps/*.md`` files hold the student's personal notes and observational
    memory, which must never leave the machine. ``include_chunks=False`` produces a
    structure-only package (no source text at all).
    """
    study = storage.get_study(slug)
    if study.kind != "course":
        raise ValueError("Apenas estudos do tipo 'course' podem ser exportados como pacote de curso.")

    sdir = storage.study_dir_path(slug)
    meta = storage.read_study_meta(slug)
    all_chunks = storage.load_course_chunks(slug)
    course_manifest = storage.read_course_manifest(slug) or {}

    files: dict[str, bytes] = {}

    files["study.json"] = (
        json.dumps(_sanitize_study_meta(meta), indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    roadmap_path = sdir / "roadmap.md"
    if roadmap_path.exists():
        roadmap_text = _reset_roadmap_statuses(roadmap_path.read_text(encoding="utf-8"))
        files["roadmap.md"] = strip_eval_progress_blocks(roadmap_text).encode("utf-8")

    course_dir = sdir / "course"
    manifest_path = course_dir / "manifest.json"
    if manifest_path.exists():
        files["course/manifest.json"] = manifest_path.read_bytes()
    if include_chunks and all_chunks:
        files["course/chunks.jsonl"] = "".join(
            json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in all_chunks
        ).encode("utf-8")

    # Never copy `steps/*.md`: those are live student notebooks (personal notes +
    # memory_observer writes). Rebuild the template from the course structure.
    for module in _modules_from_manifest(course_manifest, all_chunks):
        module_id = str(module.get("id") or "")
        if not _SAFE_ID_RE.match(module_id):
            continue
        files[f"steps/{module_id}.md"] = _render_module_steps(module).encode("utf-8")

    package_meta = {
        "format": COURSE_FORMAT,
        "format_version": COURSE_FORMAT_VERSION,
        "course_id": course_manifest.get("course_id", ""),
        "title": study.title,
        "exported_at": utc_now_iso(),
        "app_version": "1.0.0",
        "includes_source_text": bool(include_chunks),
        "files_count": len(files) + 2,
        "counts": {
            "modules": len(course_manifest.get("modules") or []),
            "chunks": len(all_chunks) if include_chunks else 0,
            "steps": len([name for name in files if name.startswith("steps/")]),
        },
    }
    files["course_package_meta.json"] = (
        json.dumps(package_meta, indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    hashes = {name: sha256_bytes(data) for name, data in files.items()}
    files[_HASH_MANIFEST] = (
        json.dumps({"algorithm": "sha256", "files": hashes}, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")

    if len(files) > EXPORT_MAX_ENTRIES:
        raise ValueError("Pacote excede o número máximo de arquivos.")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return buffer.getvalue()


# ── Import (.estudoshub.zip) ────────────────────────────────────────────────


def _safe_member_name(name: str) -> bool:
    raw = (name or "").strip()
    if not raw or "\\" in raw or raw.startswith("/") or raw.startswith("~"):
        return False
    if re.match(r"^[A-Za-z]:", raw):
        return False
    parts = PurePosixPath(raw).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        return False
    return True


def _allowed_import_name(name: str) -> bool:
    if name in _ALLOWED_IMPORT_TOP_FILES:
        return True
    parts = PurePosixPath(name).parts
    return (
        len(parts) == 2
        and parts[0] == "steps"
        and parts[1].endswith(".md")
        and _SAFE_ID_RE.match(parts[1][: -len(".md")]) is not None
    )


def _parse_chunks_jsonl(payload: bytes) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for line in payload.decode("utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError("chunks.jsonl corrompido.") from exc
        if not isinstance(record, dict):
            raise ValueError("chunks.jsonl com linha inválida.")
        chunk_id = str(record.get("chunk_id") or "").strip()
        if not _SAFE_ID_RE.match(chunk_id):
            raise ValueError(f"chunk_id inválido no pacote: '{chunk_id}'.")
        cleaned: dict[str, Any] = {
            "chunk_id": chunk_id,
            "doc_id": str(record.get("doc_id") or "")[:180],
            "category": "culture" if str(record.get("category")) == "culture" else "product",
            "title": str(record.get("title") or "")[:180],
            "url": str(record.get("url") or "")[:2048],
            "text": strip_runtime_directives(str(record.get("text") or ""))[:20000],
        }
        cleaned["char_count"] = len(cleaned["text"])
        if cleaned["text"].strip():
            chunks.append(cleaned)
    return chunks


def _sanitize_imported_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Validate every module profile and scrub titles/quotes of an imported manifest."""
    modules: list[dict[str, Any]] = []
    profiles: dict[str, str] = {}
    for module in manifest.get("modules") or []:
        if not isinstance(module, dict):
            continue
        module_id = str(module.get("id") or "").strip()
        if not _SAFE_ID_RE.match(module_id):
            continue
        profile = str(module.get("profile") or "").strip()
        if profile not in DOMAIN_PROFILES:
            profile = "platform_course"
        subtopics = [
            {
                "id": str(subtopic.get("id") or "").strip()[:128],
                "title": sanitize_title(subtopic.get("title"), limit=90),
                "chunk_id": str(subtopic.get("chunk_id") or "").strip()[:128],
                "quote": strip_runtime_directives(str(subtopic.get("quote") or ""))[:600],
                "source_url": str(subtopic.get("source_url") or "")[:2048],
            }
            for subtopic in module.get("subtopics") or []
            if isinstance(subtopic, dict)
        ]
        cleaner = {
            key: value
            for key, value in module.items()
            if key not in {"id", "title", "objective", "profile", "subtopics"}
        }
        cleaner.update(
            {
                "id": module_id,
                "title": sanitize_title(module.get("title"), limit=120),
                "objective": strip_runtime_directives(str(module.get("objective") or ""))[:400],
                "profile": profile,
                "subtopics": subtopics,
            }
        )
        modules.append(cleaner)
        profiles[module_id] = profile
    sanitized = dict(manifest)
    sanitized["modules"] = modules
    sanitized["module_profiles"] = profiles
    return sanitized


def import_course_zip(storage: StorageService, archive_bytes: bytes) -> tuple[StudyDetail, int]:
    """Validate and import a hostile ``.estudoshub.zip`` into a fresh study."""
    if len(archive_bytes) > IMPORT_MAX_ARCHIVE_BYTES:
        raise ValueError("Pacote excede o tamanho máximo permitido (30 MB).")

    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Arquivo não é um zip válido.") from exc

    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > EXPORT_MAX_ENTRIES:
            raise ValueError("Pacote com entradas demais (zip-bomb).")
        total_uncompressed = 0
        seen_names: set[str] = set()
        for info in infos:
            if not _safe_member_name(info.filename):
                raise ValueError(f"Caminho inseguro no pacote (zip-slip): '{info.filename}'.")
            if not _allowed_import_name(info.filename):
                raise ValueError(f"Arquivo não permitido no pacote: '{info.filename}'.")
            if info.filename in seen_names:
                raise ValueError(f"Entrada duplicada no pacote: '{info.filename}'.")
            seen_names.add(info.filename)
            total_uncompressed += int(info.file_size)
            if total_uncompressed > EXPORT_MAX_UNCOMPRESSED_BYTES:
                raise ValueError("Pacote excede o tamanho descompactado permitido (zip-bomb).")

        try:
            payload = {info.filename: archive.read(info.filename) for info in infos}
        except (RuntimeError, zipfile.BadZipFile) as exc:
            raise ValueError("Pacote zip ilegível ou criptografado.") from exc

    hash_bytes = payload.get(_HASH_MANIFEST)
    if hash_bytes is None:
        raise ValueError("Pacote sem manifest.sha256.json.")
    try:
        hash_document = json.loads(hash_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("manifest.sha256.json inválido.") from exc
    expected = hash_document.get("files") if isinstance(hash_document, dict) else None
    if not isinstance(expected, dict):
        raise ValueError("manifest.sha256.json sem mapa 'files'.")

    content_names = {name for name in payload if name != _HASH_MANIFEST}
    if set(expected) != content_names:
        raise ValueError("manifest.sha256.json não corresponde aos arquivos do pacote.")
    for name in sorted(content_names):
        if sha256_bytes(payload[name]) != str(expected.get(name) or ""):
            raise ValueError(f"SHA-256 não confere para '{name}'.")

    if "study.json" not in payload:
        raise ValueError("Pacote sem study.json.")
    try:
        study_meta = json.loads(payload["study.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("study.json inválido.") from exc
    if not isinstance(study_meta, dict):
        raise ValueError("study.json inválido.")

    title = str(study_meta.get("title") or "").strip()[:200]
    if not title:
        raise ValueError("Pacote sem título de curso.")
    profile = str(study_meta.get("domain_profile") or "platform_course").strip()
    if profile not in DOMAIN_PROFILES:
        profile = "platform_course"

    # An imported roadmap is untrusted history: every status goes back to
    # `not_seen`, so no `[x]` becomes "mastered" without attempts.
    roadmap_md = strip_runtime_directives(
        _reset_roadmap_statuses(payload.get("roadmap.md", b"").decode("utf-8", errors="replace"))
    )
    parsed_items = parse_roadmap_md(roadmap_md)
    for item in parsed_items:
        if not _SAFE_ID_RE.match(item.id):
            raise ValueError(f"ID de módulo inválido no roadmap: '{item.id}'.")

    chunks = _parse_chunks_jsonl(payload.get("course/chunks.jsonl", b"")) if "course/chunks.jsonl" in payload else []
    manifest: dict[str, Any] = {}
    if "course/manifest.json" in payload:
        try:
            loaded = json.loads(payload["course/manifest.json"].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("course/manifest.json inválido.") from exc
        if isinstance(loaded, dict):
            manifest = loaded
    manifest = _sanitize_imported_manifest(manifest)
    manifest["format"] = COURSE_FORMAT
    manifest["format_version"] = COURSE_FORMAT_VERSION
    manifest["title"] = title
    manifest["imported_at"] = utc_now_iso()
    manifest["chunks_count"] = len(chunks)

    steps: dict[str, str] = {}
    for name, data in payload.items():
        if not name.startswith("steps/"):
            continue
        item_id = PurePosixPath(name).name[: -len(".md")]
        steps[item_id] = strip_runtime_directives(data.decode("utf-8", errors="replace"))

    if not steps:
        # A structure-only package (or one without notebooks) still needs editable
        # notebooks for every module.
        for module in _modules_from_manifest(manifest, chunks):
            module_id = str(module.get("id") or "")
            if _SAFE_ID_RE.match(module_id):
                steps[module_id] = _render_module_steps(module)

    request = StudyCreateRequest(
        title=title,
        kind="course",
        domain_profile=profile,  # type: ignore[arg-type]
        research_mode="model_only",
    )
    created = storage.create_study(request)

    evidence_report = verify_course_evidence(
        [
            {
                "id": module.get("id"),
                "title": module.get("title"),
                "subtopics": [
                    {"id": subtopic.get("id"), "evidence": [{"chunk_id": subtopic.get("chunk_id"), "quote": subtopic.get("quote")}]}
                    for subtopic in module.get("subtopics") or []
                    if isinstance(subtopic, dict)
                ],
            }
            for module in manifest.get("modules") or []
            if isinstance(module, dict)
        ],
        chunks,
    )

    course_meta = {
        "format": COURSE_FORMAT,
        "format_version": COURSE_FORMAT_VERSION,
        "origin": "imported",
        "imported_at": manifest["imported_at"],
        "chunks_count": len(chunks),
        "modules_count": len(parsed_items),
        "evidence_report": evidence_report,
    }

    storage.write_course_artifacts(
        created.slug,
        roadmap_md=roadmap_md,
        steps=steps,
        chunks=chunks,
        manifest=manifest,
        extra_meta={"origin": "imported", "course": course_meta},
    )
    updated = storage.get_study(created.slug)
    return updated, len(content_names)
