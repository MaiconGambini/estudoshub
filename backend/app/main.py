from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from app.schemas import (
    AiStage,
    AttemptCreateRequest,
    AttemptRecord,
    ChatMessage,
    CodeRunRequest,
    CodeRunResponse,
    DomainSuggestRequest,
    DomainSuggestResponse,
    ImageAttachment,
    ImageAttachmentCreateRequest,
    KnowledgeGraph,
    MarkdownUpdateRequest,
    ObsidianSyncResponse,
    PromptPreviewRequest,
    PromptPreviewResponse,
    ProvidersResponse,
    ProviderStatusOut,
    ResearchRequest,
    ResearchResponse,
    ReviewCompleteRequest,
    ReviewItem,
    ReviewQueueResponse,
    ReviewSnoozeRequest,
    RoadmapItemPatchRequest,
    RoadmapSubitemPatchRequest,
    RunnerCapabilitiesResponse,
    SessionRecord,
    SessionSummaryResponse,
    SideChatStreamRequest,
    SideMessage,
    SourceCreateRequest,
    SourceRecord,
    StepNotebook,
    StreamChatRequest,
    StudyCreateRequest,
    StudyDetail,
    SubguideCreateRequest,
    TutorConfig,
)
from app.services.code_runner import detect_runner_capabilities, run_code_sandbox
from app.services.domain_profiles import list_domain_profiles, suggest_domain_profile
from app.services.memory_observer import observe_session_memory
from app.services.obsidian_sync import sync_study_to_obsidian
from app.services.prompt_builder import build_prompts, build_side_chat_prompts
from app.services.repo_scanner import (
    PathTraversalError,
    extract_mentioned_local_context,
    read_source_file,
)
from app.services.review_scheduler import (
    build_session_summary,
    complete_review,
    is_due,
    schedule_after_attempt,
    snooze_review,
)
from app.services.roadmap_generator import generate_step_subguide
from app.services.source_ingestor import (
    ingest_local_source,
    ingest_url_source,
    ingest_youtube_source,
    is_youtube_url,
    select_relevant_source_excerpts,
)
from app.services.storage import StorageService, apply_eval_blocks, apply_progress_blocks, utc_now_iso
from app.services.web_research import search_web_sources

try:
    from app.adapters import AdapterRegistry  # type: ignore[import-not-found]
except ImportError:

    @dataclass(frozen=True)
    class _StubStreamEvent:
        type: str
        text: str = ""
        stage: str | None = None
        meta: dict[str, Any] | None = None

    @dataclass(frozen=True)
    class _StubProviderStatus:
        provider: str
        label: str
        available: bool
        executable: str | None = None
        reason: str | None = "AdapterRegistry not yet installed (T03)"
        models: list[Any] = field(default_factory=list)

    class _StubAdapter:
        def __init__(self, provider_id: str) -> None:
            self.provider_id = provider_id
            self.label = provider_id.capitalize()

        def status(self) -> _StubProviderStatus:
            return _StubProviderStatus(provider=self.provider_id, label=self.label, available=False)

        async def stream_turn(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            model: str,
            effort: str = "medium",
            cwd: str | None = None,
            timeout_seconds: float = 180.0,
        ) -> AsyncIterator[_StubStreamEvent]:
            yield _StubStreamEvent(
                type="error",
                text=f"Provider '{self.provider_id}' adapter is unavailable (T03 stub).",
            )

    class AdapterRegistry:  # type: ignore[no-redef]
        def __init__(self) -> None:
            self._providers = ("claude", "codex", "opencode", "antigravity")

        def list_statuses(self) -> list[_StubProviderStatus]:
            return [_StubAdapter(p).status() for p in self._providers]

        def get(self, provider: str) -> _StubAdapter:
            if provider not in self._providers:
                raise KeyError(f"Unknown provider: {provider}")
            return _StubAdapter(provider)


app = FastAPI(title="EstudosHub API", version="1.0.0")

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "testserver"],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_storage() -> StorageService:
    return StorageService()


def get_registry() -> AdapterRegistry:
    return AdapterRegistry()


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _serialize_status(status: Any) -> ProviderStatusOut:
    if isinstance(status, ProviderStatusOut):
        return status
    if hasattr(status, "__dataclass_fields__"):
        return ProviderStatusOut.model_validate(asdict(status))
    return ProviderStatusOut.model_validate(status)


def _load_sources_context(
    storage: StorageService,
    slug: str,
    query: str,
) -> tuple[list[SourceRecord], str]:
    try:
        sources = storage.list_sources(slug)
    except Exception:
        return [], ""
    if not sources:
        return [], ""
    pairs = []
    for src in sources:
        try:
            text = storage.read_source_text(slug, src.id)
        except (FileNotFoundError, ValueError):
            text = src.excerpt or ""
        pairs.append((src.model_dump(mode="json"), text))
    return sources, select_relevant_source_excerpts(pairs, query=query, max_chars=5000)


async def _ingest_source_payload(
    *,
    kind: str,
    url: str = "",
    local_path: str = "",
    step_id: str | None = None,
    origin: str = "user_added",
) -> tuple[SourceRecord, str]:
    if kind == "youtube":
        raw = await ingest_youtube_source(url)
    elif kind == "url":
        raw = await ingest_url_source(url)
    elif kind == "local_file":
        raw = ingest_local_source(local_path)
    else:
        raise ValueError(f"Tipo de fonte não suportado: '{kind}'.")

    record = SourceRecord(
        id=f"src_{uuid.uuid4().hex[:10]}",
        kind=raw["kind"],
        title=raw["title"],
        url=raw.get("url", ""),
        local_path=raw.get("local_path", ""),
        language=raw.get("language", ""),
        excerpt=raw.get("excerpt", ""),
        char_count=int(raw.get("char_count", 0)),
        fetched_at=raw.get("fetched_at") or utc_now_iso(),
        origin=origin,  # type: ignore[arg-type]
        step_id=step_id,
    )
    return record, str(raw.get("text", ""))


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "version": "1.0.0"}


@app.get("/api/domains")
def list_domains() -> dict[str, Any]:
    return {"domains": list_domain_profiles()}


@app.post("/api/domains/suggest", response_model=DomainSuggestResponse)
def suggest_domain(req: DomainSuggestRequest) -> DomainSuggestResponse:
    suggested, reason = suggest_domain_profile(
        title=req.title,
        topic_description=req.topic_description,
        kind=req.kind,
    )
    return DomainSuggestResponse(suggested=suggested, reason=reason)


@app.get("/api/providers", response_model=ProvidersResponse)
def list_providers() -> ProvidersResponse:
    registry = get_registry()
    statuses = [_serialize_status(s) for s in registry.list_statuses()]
    return ProvidersResponse(providers=statuses)


@app.get("/api/config", response_model=TutorConfig)
def get_config() -> TutorConfig:
    return get_storage().get_config()


@app.put("/api/config", response_model=TutorConfig)
def put_config(config: TutorConfig) -> TutorConfig:
    return get_storage().save_config(config)


@app.get("/api/studies")
def list_studies() -> dict[str, Any]:
    return {"studies": get_storage().list_studies()}


@app.post("/api/studies", response_model=StudyDetail)
async def create_study(req: StudyCreateRequest) -> StudyDetail:
    storage = get_storage()
    try:
        if not req.generate_roadmap_with_ai:
            created = storage.create_study(req)
        else:
            from app.services.repo_scanner import scan_repository
            from app.services.roadmap_generator import generate_roadmap_with_ai

            base_items = []
            if req.kind == "local_repo":
                if not req.source_path:
                    raise ValueError("source_path is required when kind is 'local_repo'")
                base_items = scan_repository(req.source_path)

            cfg = storage.get_config()
            provider = req.provider or cfg.primary_provider
            model = req.model or cfg.primary_model
            effort = req.effort or cfg.primary_effort

            items, origin = await generate_roadmap_with_ai(
                registry=get_registry(),
                provider=provider,
                model=model,
                effort=effort,
                title=req.title.strip(),
                kind=req.kind,
                topic_description=req.topic_description,
                existing_items=base_items,
                language=cfg.language,
                domain_profile=req.domain_profile,
                research_mode=req.research_mode,
                cwd=req.source_path if req.kind == "local_repo" and req.source_path else None,
            )
            if not items:
                created = storage.create_study(req, roadmap_origin=origin)
            else:
                created = storage.create_study(
                    req,
                    roadmap_items_override=items,
                    roadmap_origin=origin,
                )

        # Ingest initial URLs (YouTube or public URLs) without failing study creation on bad URL
        for raw_url in req.initial_source_urls:
            cleaned_url = (raw_url or "").strip()
            if not cleaned_url:
                continue
            try:
                kind = "youtube" if is_youtube_url(cleaned_url) else "url"
                rec, full_text = await _ingest_source_payload(kind=kind, url=cleaned_url)
                storage.add_source(created.slug, rec, full_text)
            except Exception:
                continue

        # Run initial web research when requested
        if req.research_mode == "web_research":
            query = f"{req.title.strip()} {req.topic_description.strip()}".strip()
            items_found, _ = await search_web_sources(query, max_results=4)
            for item in items_found:
                try:
                    rec = SourceRecord(
                        id=f"src_{uuid.uuid4().hex[:10]}",
                        kind="web_search",
                        title=item["title"],
                        url=item["url"],
                        local_path="",
                        language="",
                        excerpt=item.get("snippet", ""),
                        char_count=len(item.get("snippet", "")),
                        fetched_at=item.get("fetched_at") or utc_now_iso(),
                        origin="web_research",
                        step_id=None,
                    )
                    storage.add_source(created.slug, rec, f"{item['title']}\n{item['url']}\n\n{item.get('snippet', '')}")
                except Exception:
                    continue

        return storage.get_study(created.slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (NotADirectoryError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}", response_model=StudyDetail)
def get_study(slug: str) -> StudyDetail:
    try:
        return get_storage().get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/studies/{slug}")
def delete_study(slug: str) -> dict[str, bool]:
    try:
        get_storage().delete_study(slug)
        return {"ok": True}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}/files/{file_path:path}")
def read_study_file(slug: str, file_path: str) -> dict[str, str]:
    try:
        study = get_storage().get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not study.source_path:
        raise HTTPException(status_code=400, detail="Study has no local source_path")

    try:
        content = read_source_file(study.source_path, file_path)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NotADirectoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"path": file_path, "content": content}


@app.patch("/api/studies/{slug}/roadmap/{item_id}", response_model=StudyDetail)
def patch_roadmap_item(slug: str, item_id: str, req: RoadmapItemPatchRequest) -> StudyDetail:
    try:
        return get_storage().patch_roadmap_item(
            slug,
            item_id,
            status=req.status,
            active=req.active,
            active_subitem_id=req.active_subitem_id,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch(
    "/api/studies/{slug}/roadmap/{item_id}/subitems/{subitem_id}",
    response_model=StudyDetail,
)
def patch_roadmap_subitem(
    slug: str,
    item_id: str,
    subitem_id: str,
    req: RoadmapSubitemPatchRequest,
) -> StudyDetail:
    try:
        return get_storage().patch_roadmap_subitem(
            slug,
            item_id,
            subitem_id,
            status=req.status,
            active=req.active,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/studies/{slug}/roadmap/{item_id}/subguide",
    response_model=StudyDetail,
)
async def create_step_subguide(
    slug: str,
    item_id: str,
    req: SubguideCreateRequest,
) -> StudyDetail:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Roadmap item not found: {item_id}")

    titles = [t.strip() for t in req.subitems if t and t.strip()]
    if not titles:
        if not req.generate_with_ai:
            raise HTTPException(
                status_code=400,
                detail="Provide subitems or set generate_with_ai=True",
            )
        titles = await generate_step_subguide(
            study=study,
            item=item,
            config=storage.get_config(),
            registry=get_registry(),
            provider=req.provider,
            model=req.model,
            effort=req.effort,
        )

    try:
        return storage.set_step_subitems(slug, item_id, titles)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/studies/{slug}/roadmap", response_model=StudyDetail)
def put_roadmap(slug: str, req: MarkdownUpdateRequest) -> StudyDetail:
    try:
        return get_storage().update_roadmap_md(slug, req.content)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/studies/{slug}/memory")
def put_memory(slug: str, req: MarkdownUpdateRequest) -> dict[str, str]:
    try:
        updated = get_storage().update_memory_md(slug, req.content)
        return {"memory_md": updated}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/studies/{slug}/notes")
def put_notes(slug: str, req: MarkdownUpdateRequest) -> dict[str, str]:
    try:
        updated = get_storage().update_notes_md(slug, req.content)
        return {"notes_md": updated}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/obsidian-sync", response_model=ObsidianSyncResponse)
def obsidian_sync(slug: str) -> ObsidianSyncResponse:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    config = storage.get_config()
    return sync_study_to_obsidian(study, config.obsidian_vault_path)


@app.post("/api/studies/{slug}/memory/observe")
async def observe_memory(slug: str) -> dict[str, Any]:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        from app.services.memory_observer import observe_study_memory  # type: ignore[import-not-found]
    except ImportError:
        return {
            "memory_md": study.memory_md,
            "notes_md": study.notes_md,
            "observations_added": 0,
        }

    return await observe_study_memory(slug=slug, storage=storage, registry=get_registry())


@app.get("/api/studies/{slug}/steps/{item_id}", response_model=StepNotebook)
def get_step_notebook(slug: str, item_id: str) -> StepNotebook:
    try:
        return get_storage().get_step_notebook(slug, item_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/studies/{slug}/steps/{item_id}", response_model=StepNotebook)
def put_step_notebook(slug: str, item_id: str, req: MarkdownUpdateRequest) -> StepNotebook:
    try:
        return get_storage().update_step_notebook(slug, item_id, req.content)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}/graph", response_model=KnowledgeGraph)
def get_knowledge_graph(slug: str) -> KnowledgeGraph:
    try:
        return get_storage().get_knowledge_graph(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}/sources")
def list_study_sources(slug: str) -> dict[str, Any]:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
        return {"sources": storage.list_sources(slug), "research_mode": study.research_mode}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/sources")
async def add_study_source(slug: str, req: SourceCreateRequest) -> dict[str, Any]:
    storage = get_storage()
    try:
        storage.get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        rec, full_text = await _ingest_source_payload(
            kind=req.kind,
            url=req.url,
            local_path=req.local_path,
            step_id=req.step_id,
            origin="user_added",
        )
        saved = storage.add_source(slug, rec, full_text)
        return {"source": saved}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/api/studies/{slug}/sources/{source_id}")
def delete_study_source(slug: str, source_id: str) -> dict[str, bool]:
    try:
        get_storage().delete_source(slug, source_id)
        return {"ok": True}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/research", response_model=ResearchResponse)
async def research_study_web(slug: str, req: ResearchRequest) -> ResearchResponse:
    storage = get_storage()
    try:
        storage.get_study(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    items, err = await search_web_sources(req.query, max_results=req.max_results)
    if err or not items:
        return ResearchResponse(ok=False, sources=[], error=err or "Nenhum resultado encontrado.")

    saved: list[SourceRecord] = []
    for item in items:
        rec = SourceRecord(
            id=f"src_{uuid.uuid4().hex[:10]}",
            kind="web_search",
            title=item["title"],
            url=item["url"],
            local_path="",
            language="",
            excerpt=item.get("snippet", ""),
            char_count=len(item.get("snippet", "")),
            fetched_at=item.get("fetched_at") or utc_now_iso(),
            origin="web_research",
            step_id=req.step_id,
        )
        storage.add_source(slug, rec, f"{item['title']}\n{item['url']}\n\n{item.get('snippet', '')}")
        saved.append(rec)

    return ResearchResponse(ok=True, sources=saved, error=None)


def _load_v3_prompt_context(
    storage: StorageService,
    slug: str,
    study: StudyDetail,
    active_item_id: str | None,
) -> tuple[str, list[AttemptRecord], list[ReviewItem]]:
    target_item_id = active_item_id or study.active_item_id
    step_notebook_md = ""
    if target_item_id:
        try:
            step_notebook_md = storage.get_step_notebook(slug, target_item_id).content_md
        except Exception:
            step_notebook_md = ""
    try:
        recent_attempts = (
            storage.list_attempts(slug, item_id=target_item_id, limit=5)
            if target_item_id
            else storage.list_attempts(slug, limit=5)
        )
    except Exception:
        recent_attempts = []
    try:
        queue = storage.get_review_queue(slug)
        due_reviews = [rev for rev in queue.items if is_due(rev)][:3]
    except Exception:
        due_reviews = []
    return step_notebook_md, recent_attempts, due_reviews


def _append_attempt_to_step_notebook(
    storage: StorageService,
    slug: str,
    attempt: AttemptRecord,
) -> None:
    if not attempt.item_id or attempt.outcome == "pending":
        return
    try:
        nb = storage.get_step_notebook(slug, attempt.item_id)
    except Exception:
        return
    task_label = attempt.task_id or attempt.id
    entry = f"- [{attempt.outcome}] {attempt.task_kind} (`{task_label}`, v{attempt.revision_number}, hints={attempt.hints_used})"
    if entry in nb.content_md:
        return
    content = nb.content_md.rstrip()
    heading = "## Evidências e Próxima Revisão"
    if heading in content:
        content = content.replace(heading, f"{heading}\n{entry}", 1)
    else:
        content = f"{content}\n\n{heading}\n{entry}"
    try:
        storage.update_step_notebook(slug, attempt.item_id, content + "\n")
    except Exception:
        pass


@app.post("/api/prompt/preview", response_model=PromptPreviewResponse)
def prompt_preview(req: PromptPreviewRequest) -> PromptPreviewResponse:
    storage = get_storage()
    try:
        study = storage.get_study(req.study_slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    config = req.config_override or storage.get_config()
    file_content: str | None = None
    if req.active_file and study.source_path:
        try:
            file_content = read_source_file(study.source_path, req.active_file)
        except PathTraversalError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError:
            file_content = None

    session_history = []
    try:
        session_history = storage.get_session(req.study_slug, "default").messages
    except Exception:
        session_history = []

    sources_list, sources_context = _load_sources_context(storage, req.study_slug, req.user_message)
    step_notebook_md, recent_attempts, due_reviews = _load_v3_prompt_context(
        storage, req.study_slug, study, req.active_item_id
    )

    return build_prompts(
        config=config,
        study=study,
        user_message=req.user_message,
        thinking_draft=req.thinking_draft,
        snippet_ids=req.snippet_ids,
        active_item_id=req.active_item_id,
        active_subitem_id=req.active_subitem_id,
        active_file=req.active_file,
        file_content=file_content,
        referenced_paths_context=extract_mentioned_local_context(req.user_message),
        sources_context=sources_context,
        sources_list=sources_list,
        history=session_history,
        action=req.action,
        step_notebook_md=step_notebook_md,
        recent_attempts=recent_attempts,
        due_reviews=due_reviews,
    )


@app.get("/api/studies/{slug}/sessions/{session_id}", response_model=SessionRecord)
def get_session(slug: str, session_id: str) -> SessionRecord:
    try:
        return get_storage().get_session(slug, session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/sessions/{session_id}/stream")
async def stream_chat(slug: str, session_id: str, req: StreamChatRequest) -> StreamingResponse:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
        session = storage.get_session(slug, session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    config = storage.get_config()
    file_content: str | None = None
    if req.active_file and study.source_path:
        try:
            file_content = read_source_file(study.source_path, req.active_file)
        except (PathTraversalError, FileNotFoundError):
            file_content = None

    # Coleta caminhos locais mencionados na mensagem atual OU no histórico recente
    mentioned_sources_text = "\n".join(
        [m.content for m in session.messages[-6:] if m.role == "user"] + [req.message]
    )
    referenced_context = extract_mentioned_local_context(mentioned_sources_text)

    sources_list, sources_context = _load_sources_context(storage, slug, req.message)
    step_notebook_md, recent_attempts, due_reviews = _load_v3_prompt_context(
        storage, slug, study, req.active_item_id
    )

    resolved_attachments = (
        storage.resolve_attachments(slug, req.attachment_ids)
        if req.attachment_ids
        else []
    )
    prompts = build_prompts(
        config=config,
        study=study,
        user_message=req.message,
        thinking_draft=req.thinking_draft,
        snippet_ids=req.snippet_ids,
        active_item_id=req.active_item_id,
        active_subitem_id=req.active_subitem_id,
        active_file=req.active_file,
        file_content=file_content,
        referenced_paths_context=referenced_context,
        sources_context=sources_context,
        sources_list=sources_list,
        history=session.messages,
        action=req.action,
        step_notebook_md=step_notebook_md,
        recent_attempts=recent_attempts,
        due_reviews=due_reviews,
        attachments=resolved_attachments,
    )

    # Save user message before streaming (skip synthetic empty message on start_session)
    if req.action != "start_session" or req.message.strip() or resolved_attachments:
        user_msg = ChatMessage(
            id=f"m_{uuid.uuid4().hex[:10]}",
            role="user",
            content=req.message,
            thinking_draft=req.thinking_draft,
            snippets=req.snippet_ids,
            attachments=resolved_attachments,
            provider=req.provider,
            model=req.model,
            effort=req.effort,
            created_at=utc_now_iso(),
        )
        storage.append_chat_message(slug, session.id, user_msg)

    registry = get_registry()

    async def event_generator() -> AsyncIterator[str]:
        full_chunks: list[str] = []
        current_stage: AiStage = study.ai_stage
        had_error = False

        try:
            adapter = registry.get(req.provider)
            stream_kwargs: dict[str, Any] = {
                "system_prompt": prompts.system_prompt,
                "user_prompt": prompts.user_prompt,
                "model": req.model,
                "effort": req.effort,
                "cwd": study.source_path or None,
            }
            if resolved_attachments and req.provider == "antigravity":
                att_dir = str(storage.attachments_dir(slug).resolve())
                stream_kwargs["extra_dirs"] = [att_dir]
            async for ev in adapter.stream_turn(**stream_kwargs):
                if ev.type == "token":
                    full_chunks.append(ev.text)
                    yield _format_sse("token", {"text": ev.text})
                elif ev.type == "stage" and ev.stage in ("probing", "explaining", "practicing"):
                    current_stage = ev.stage  # type: ignore[assignment]
                    yield _format_sse("stage", {"stage": current_stage})
                elif ev.type == "error":
                    had_error = True
                    yield _format_sse("error", {"message": ev.text or "Provider stream error"})
                elif ev.type == "done":
                    if ev.text and not full_chunks:
                        full_chunks.append(ev.text)
        except Exception as exc:
            had_error = True
            yield _format_sse("error", {"message": str(exc)})

        full_text = "".join(full_chunks)
        assistant_msg_id = f"m_{uuid.uuid4().hex[:10]}"
        resolved_item_id = req.active_item_id or study.active_item_id
        resolved_subitem_id = req.active_subitem_id or study.active_subitem_id
        notebook_updated = False
        eval_applied = False
        eval_attempt: AttemptRecord | None = None

        if full_text:
            assistant_msg = ChatMessage(
                id=assistant_msg_id,
                role="assistant",
                content=full_text,
                thinking_draft="",
                snippets=[],
                provider=req.provider,
                model=req.model,
                effort=req.effort,
                created_at=utc_now_iso(),
            )
            updated_session = storage.append_chat_message(slug, session.id, assistant_msg)
            updated_session.ai_stage = current_stage
            storage.save_session(updated_session)
            storage.update_ai_stage(
                slug,
                current_stage,
                active_item_id=req.active_item_id,
                active_subitem_id=req.active_subitem_id,
            )

        if not had_error and full_text:
            try:
                eval_applied, eval_attempt = apply_eval_blocks(
                    storage,
                    slug,
                    full_text,
                    resolved_item_id,
                    resolved_subitem_id,
                )
            except Exception:
                eval_applied, eval_attempt = False, None

            eval_blocked = eval_attempt is not None and eval_attempt.outcome in ("incorrect", "partial")
            has_practice_evidence = (not eval_blocked) and (
                (eval_attempt is not None and eval_attempt.outcome == "correct")
                or storage.has_verified_correct_attempt(slug, resolved_item_id, resolved_subitem_id)
            )
            try:
                resolved_subitem_id = apply_progress_blocks(
                    storage,
                    slug,
                    full_text,
                    resolved_item_id,
                    has_practice_evidence=has_practice_evidence,
                )
            except Exception:
                pass

            try:
                await observe_session_memory(
                    storage,
                    registry,
                    slug,
                    session_id=session.id,
                    use_llm=False,
                )
                notebook_updated = True
            except Exception:
                notebook_updated = False

        if not had_error:
            due_reviews_count = 0
            try:
                due_reviews_count = storage.get_review_queue(slug).due_count
            except Exception:
                due_reviews_count = 0
            yield _format_sse(
                "done",
                {
                    "message_id": assistant_msg_id,
                    "full_text": full_text,
                    "ai_stage": current_stage,
                    "active_subitem_id": resolved_subitem_id,
                    "notebook_updated": notebook_updated,
                    "eval_applied": eval_applied,
                    "due_reviews_count": due_reviews_count,
                },
            )

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/studies/{slug}/sessions/{session_id}/side-chat/stream")
async def stream_side_chat(slug: str, session_id: str, req: SideChatStreamRequest) -> StreamingResponse:
    storage = get_storage()
    try:
        study = storage.get_study(slug)
        session = storage.get_session(slug, session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    config = storage.get_config()
    system_prompt, user_prompt = build_side_chat_prompts(
        config=config,
        study=study,
        user_message=req.message,
        quoted_context=req.quoted_context,
    )

    user_msg = SideMessage(
        id=f"s_{uuid.uuid4().hex[:10]}",
        role="user",
        content=req.message,
        created_at=utc_now_iso(),
    )
    storage.append_side_message(slug, session.id, user_msg)

    registry = get_registry()

    async def event_generator() -> AsyncIterator[str]:
        full_chunks: list[str] = []
        had_error = False

        try:
            adapter = registry.get(req.provider)
            async for ev in adapter.stream_turn(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model=req.model,
                effort=req.effort,
                cwd=study.source_path or None,
            ):
                if ev.type == "token":
                    full_chunks.append(ev.text)
                    yield _format_sse("token", {"text": ev.text})
                elif ev.type == "error":
                    had_error = True
                    yield _format_sse("error", {"message": ev.text or "Provider stream error"})
                elif ev.type == "done":
                    if ev.text and not full_chunks:
                        full_chunks.append(ev.text)
        except Exception as exc:
            had_error = True
            yield _format_sse("error", {"message": str(exc)})

        full_text = "".join(full_chunks)
        assistant_msg_id = f"s_{uuid.uuid4().hex[:10]}"
        if full_text:
            assistant_msg = SideMessage(
                id=assistant_msg_id,
                role="assistant",
                content=full_text,
                provider=req.provider,
                model=req.model,
                created_at=utc_now_iso(),
            )
            storage.append_side_message(slug, session.id, assistant_msg)

        if not had_error:
            yield _format_sse(
                "done",
                {
                    "message_id": assistant_msg_id,
                    "full_text": full_text,
                },
            )

    return StreamingResponse(event_generator(), media_type="text/event-stream")



# ── V3: Attempts, Spaced Repetition, Session Summary & Code Runner ───────────


@app.get("/api/studies/{slug}/attempts", response_model=list[AttemptRecord])
def list_study_attempts(
    slug: str,
    item_id: str | None = None,
    limit: int = 50,
) -> list[AttemptRecord]:
    try:
        return get_storage().list_attempts(slug, item_id=item_id, limit=limit)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/attempts", response_model=AttemptRecord)
def create_study_attempt(slug: str, req: AttemptCreateRequest) -> AttemptRecord:
    storage = get_storage()
    attempt = AttemptRecord(
        id=f"att-{uuid.uuid4().hex[:8]}",
        study_slug=slug,
        created_at=utc_now_iso(),
        **req.model_dump(),
    )
    try:
        saved = storage.append_attempt(slug, attempt)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if saved.outcome != "pending":
        try:
            schedule_after_attempt(storage, slug, saved)
        except Exception:
            pass
        _append_attempt_to_step_notebook(storage, slug, saved)

    return saved


@app.get("/api/studies/{slug}/reviews", response_model=ReviewQueueResponse)
def get_study_reviews(slug: str) -> ReviewQueueResponse:
    try:
        return get_storage().get_review_queue(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/reviews/{review_id}/complete", response_model=ReviewQueueResponse)
def complete_study_review(
    slug: str,
    review_id: str,
    req: ReviewCompleteRequest,
) -> ReviewQueueResponse:
    try:
        return complete_review(
            get_storage(),
            slug,
            review_id,
            outcome=req.outcome,
            hints_used=req.hints_used,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/reviews/{review_id}/snooze", response_model=ReviewQueueResponse)
def snooze_study_review(
    slug: str,
    review_id: str,
    req: ReviewSnoozeRequest,
) -> ReviewQueueResponse:
    try:
        return snooze_review(get_storage(), slug, review_id, days=req.days)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}/session-summary", response_model=SessionSummaryResponse)
def get_study_session_summary(slug: str) -> SessionSummaryResponse:
    try:
        return build_session_summary(get_storage(), slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/runner/capabilities", response_model=RunnerCapabilitiesResponse)
def get_runner_capabilities() -> RunnerCapabilitiesResponse:
    return detect_runner_capabilities()


@app.post("/api/runner/execute", response_model=CodeRunResponse)
async def execute_runner_code(req: CodeRunRequest) -> CodeRunResponse:
    return await asyncio.to_thread(run_code_sandbox, req)



@app.post("/api/studies/{slug}/attachments", response_model=ImageAttachment)
def upload_study_attachment(slug: str, req: ImageAttachmentCreateRequest) -> ImageAttachment:
    raw_b64 = req.data_base64.strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        raw_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Imagem base64 inválida.") from exc
    try:
        return get_storage().save_attachment(
            slug,
            filename=req.filename,
            raw_bytes=raw_bytes,
            mime_type=req.mime_type,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/studies/{slug}/attachments/{filename}")
def get_study_attachment(slug: str, filename: str) -> FileResponse:
    try:
        path, media_type = get_storage().get_attachment_path(slug, filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return FileResponse(path=str(path), media_type=media_type)
