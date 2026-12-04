from __future__ import annotations

import re
from typing import Any

from app.schemas import (
    DomainProfileId,
    EffortLevel,
    ProviderId,
    ResearchMode,
    RoadmapItem,
    RoadmapSubitem,
    StudyDetail,
    TutorConfig,
)
from app.services.domain_profiles import get_domain_profile
from app.services.storage import slugify

_CHECKBOX_OR_BULLET_RE = re.compile(
    r"^\s*(?:[-*+]\s+(?:\[[ xX~pP?]\]\s+)?|\d+[.)]\s+)(.+?)\s*$"
)
_INDENTED_LINE_RE = re.compile(r"^(?:\s{2,}|\t)")
_TRAILING_ID_COMMENT_RE = re.compile(r"\s*<!--\s*id:\s*([a-zA-Z0-9._-]+)\s*-->\s*$")
_STEP_PREFIX_RE = re.compile(r"^(?:0*(\d+))\s*[·:.\-]")


def parse_ai_roadmap_lines(
    raw_text: str,
    existing_items: list[RoadmapItem] | None = None,
) -> list[RoadmapItem]:
    """Extract clean RoadmapItems from an LLM markdown list response."""
    existing_by_id = {it.id: it for it in (existing_items or [])}
    existing_by_lower = {it.title.lower(): it for it in (existing_items or [])}

    items: list[RoadmapItem] = []
    seen_ids: set[str] = set()
    seen_sub_ids_by_item: dict[str, set[str]] = {}

    for line in raw_text.splitlines():
        is_indented = bool(_INDENTED_LINE_RE.match(line))
        m = _CHECKBOX_OR_BULLET_RE.match(line)
        if not m:
            continue
        raw_title = m.group(1).strip()
        if not raw_title or raw_title.startswith("```"):
            continue

        explicit_id: str | None = None
        id_match = _TRAILING_ID_COMMENT_RE.search(raw_title)
        if id_match:
            explicit_id = id_match.group(1)
            raw_title = raw_title[: id_match.start()].strip()

        # Limpa marcacoes markdown leves (**titulo**)
        title = re.sub(r"^\*\*(.+?)\*\*$", r"\1", raw_title).strip()
        if len(title) < 3:
            continue

        if is_indented and items:
            parent = items[-1]
            seen_subs = seen_sub_ids_by_item.setdefault(parent.id, set())
            sub_base = f"{parent.id}--{slugify(title)}"[:80].strip("-") or f"{parent.id}--sub"
            sub_id = sub_base
            sub_suffix = 2
            while sub_id in seen_subs:
                sub_id = f"{sub_base[:74]}-{sub_suffix}"
                sub_suffix += 1
            seen_subs.add(sub_id)
            parent.subitems.append(RoadmapSubitem(id=sub_id, title=title, status="not_seen"))
            continue

        matched_existing = None
        if explicit_id and explicit_id in existing_by_id:
            matched_existing = existing_by_id[explicit_id]
        elif title.lower() in existing_by_lower:
            matched_existing = existing_by_lower[title.lower()]
        else:
            # Tenta casar pelo prefixo numerico/slug das pastas originais
            t_slug = slugify(title)
            for orig in existing_items or []:
                if orig.id in t_slug or t_slug in orig.id:
                    matched_existing = orig
                    break

        item_id = explicit_id or (matched_existing.id if matched_existing else slugify(title))
        base_id = item_id
        suffix = 2
        while item_id in seen_ids:
            item_id = f"{base_id}-{suffix}"
            suffix += 1
        seen_ids.add(item_id)

        items.append(
            RoadmapItem(
                id=item_id,
                title=title,
                status="not_seen",
                files=list(matched_existing.files) if matched_existing else [],
            )
        )

    return items[:25]


async def generate_roadmap_with_ai(
    *,
    registry: Any,
    provider: ProviderId,
    model: str,
    effort: EffortLevel,
    title: str,
    kind: str,
    topic_description: str,
    existing_items: list[RoadmapItem],
    language: str = "pt-BR",
    domain_profile: DomainProfileId = "general",
    research_mode: ResearchMode = "model_only",
    sources_context: str = "",
    cwd: str | None = None,
    timeout_seconds: float = 90.0,
) -> tuple[list[RoadmapItem], str]:
    """Generate or adapt a roadmap using the selected CLI provider.

    Returns (items, roadmap_origin). Falls back cleanly to existing_items on error.
    """
    fallback_origin = "disk_scan" if kind == "local_repo" else "template"
    profile = get_domain_profile(domain_profile)

    try:
        adapter = registry.get(provider)
    except Exception:
        return existing_items, f"{fallback_origin} (fallback)"

    system_prompt = (
        f"Você é o arquiteto de currículo do EstudosHub. Responda exclusivamente em {language}.\n"
        f"Domínio pedagógico ativo: {profile.label} ({profile.id}).\n"
        f"Diretriz do domínio: {profile.teaching_guidance}\n"
        f"Critério de domínio: {profile.mastery_criteria}\n"
        "Sua tarefa é produzir APENAS um checklist Markdown de roadmap de estudos.\n"
        "Regras estritas:\n"
        "- Retorne entre 5 e 15 itens objetivos, ordenados progressivamente conforme o domínio.\n"
        "- Cada passo principal deve estar no formato: - [ ] 01 · Título curto e claro\n"
        "- Abaixo de cada passo principal, gere 3 a 4 subtópicos indentados (2 espaços) no formato:   - [ ] 1.1 · Subtópico prático\n"
        "- Quando houver um id existente de pasta do repositório, preserve no final da linha do passo principal: <!-- id: SLUG -->\n"
        "- Se houver fontes verificadas, alinhe os tópicos às fontes reais sem inventar referências.\n"
        "- Não inclua introduções, despedidas, blocos de código ou explicações fora do checklist."
    )

    sources_section = (
        f"\n\nFontes verificadas coletadas ({research_mode}):\n{sources_context.strip()}"
        if sources_context.strip()
        else f"\n\nModo de pesquisa: {research_mode} (sem fontes externas coletadas)."
    )

    if kind == "local_repo" and existing_items:
        listed = "\n".join(
            f"- {it.title} (id: {it.id}, arquivos: {len(it.files)})"
            for it in existing_items[:30]
        )
        focus = topic_description.strip() or "Trilha completa e progressiva cobrindo os módulos principais."
        user_prompt = (
            f"Estudo: {title}\n"
            f"Foco do aluno: {focus}\n\n"
            f"Módulos escaneados do repositório:\n{listed}{sources_section}\n\n"
            "Monte o roadmap adaptado em checklist Markdown preservando os `<!-- id: ... -->` correspondentes."
        )
    else:
        desc = topic_description.strip() or title
        user_prompt = (
            f"Estudo: {title}\n"
            f"Objetivo do aluno: {desc}{sources_section}\n\n"
            "Monte um roadmap prático e progressivo em checklist Markdown (- [ ] 01 · ...)."
        )

    chunks: list[str] = []
    had_error = False
    try:
        async for ev in adapter.stream_turn(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            cwd=cwd,
            timeout_seconds=timeout_seconds,
        ):
            if ev.type == "token" and ev.text:
                chunks.append(ev.text)
            elif ev.type == "error":
                had_error = True
                break
    except Exception:
        had_error = True

    if had_error:
        return existing_items, f"{fallback_origin} (fallback)"

    parsed = parse_ai_roadmap_lines("".join(chunks), existing_items=existing_items)
    if not parsed:
        return existing_items, f"{fallback_origin} (fallback)"

    origin = f"ai:{provider}/{model}"
    if sources_context.strip():
        origin = f"{origin}+sources"
    return parsed, origin


def _fallback_step_subguide(item: RoadmapItem) -> list[str]:
    m = _STEP_PREFIX_RE.match(item.title.strip())
    step_num = m.group(1) if m else "1"
    clean_title = re.sub(r"^\d+\s*[·:.\-]\s*", "", item.title.strip()).strip() or item.title.strip()
    if len(clean_title) > 64:
        clean_title = clean_title[:61].rstrip() + "..."

    if item.files:
        sample_files = ", ".join(item.files[:2])
        return [
            f"{step_num}.1 · Visão geral e objetivo de {clean_title}",
            f"{step_num}.2 · Leitura guiada dos arquivos ({sample_files})",
            f"{step_num}.3 · Mecânica interna, invariantes e casos de borda",
            f"{step_num}.4 · Verificação prática e checkpoint",
        ]
    return [
        f"{step_num}.1 · Fundamentos e intuição de {clean_title}",
        f"{step_num}.2 · Exemplos guiados e aplicação prática",
        f"{step_num}.3 · Armadilhas comuns e casos de borda",
        f"{step_num}.4 · Verificação prática e checkpoint",
    ]


async def generate_step_subguide(
    study: StudyDetail,
    item: RoadmapItem,
    config: TutorConfig,
    registry: Any,
    provider: ProviderId | None = None,
    model: str | None = None,
    effort: EffortLevel = "medium",
    timeout_seconds: float = 45.0,
) -> list[str]:
    """Break a roadmap step into 3-5 practical ordered subtopics using AI, with deterministic fallback."""
    chosen_provider = provider or study.preferred_provider or config.primary_provider
    chosen_model = model or study.preferred_model or config.primary_model
    chosen_effort = effort or study.preferred_effort or config.primary_effort

    try:
        adapter = registry.get(chosen_provider)
    except Exception:
        return _fallback_step_subguide(item)

    profile = get_domain_profile(study.domain_profile)
    m = _STEP_PREFIX_RE.match(item.title.strip())
    step_num = m.group(1) if m else "1"
    files_hint = f"\nArquivos ligados ao passo: {', '.join(item.files[:8])}" if item.files else ""

    system_prompt = (
        f"Você é o arquiteto de currículo do EstudosHub. Responda exclusivamente em {config.language}.\n"
        f"Domínio: {profile.label} ({profile.id}).\n"
        "Quebre o passo de estudo informado em 3 a 5 subtópicos práticos e ordenados.\n"
        "Regras estritas:\n"
        f"- Retorne APENAS linhas no formato: - [ ] {step_num}.1 · Título curto do subtópico\n"
        "- Sem introduções, explicações ou blocos de código."
    )
    user_prompt = (
        f"Estudo: {study.title}\n"
        f"Passo: {item.title}{files_hint}\n"
        f"Objetivo geral: {study.topic_description or study.title}\n\n"
        "Liste de 3 a 5 subtópicos práticos em ordem progressiva."
    )

    chunks: list[str] = []
    had_error = False
    try:
        async for ev in adapter.stream_turn(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=chosen_model,
            effort=chosen_effort,
            cwd=study.source_path or None,
            timeout_seconds=timeout_seconds,
        ):
            if ev.type == "token" and ev.text:
                chunks.append(ev.text)
            elif ev.type == "error":
                had_error = True
                break
    except Exception:
        had_error = True

    if had_error:
        return _fallback_step_subguide(item)

    subtopics: list[str] = []
    seen: set[str] = set()
    for line in "".join(chunks).splitlines():
        match = _CHECKBOX_OR_BULLET_RE.match(line)
        if not match:
            continue
        raw = _TRAILING_ID_COMMENT_RE.sub("", match.group(1).strip()).strip()
        cleaned = re.sub(r"^\*\*(.+?)\*\*$", r"\1", raw).strip()
        if len(cleaned) < 3 or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        subtopics.append(cleaned)

    if len(subtopics) < 2:
        return _fallback_step_subguide(item)
    return subtopics[:5]
