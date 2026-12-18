from __future__ import annotations

import asyncio
import base64
import json
import uuid
from dataclasses import asdict
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.schemas import (
    AiStage,
    ApiKeyPutRequest,
    ApiKeyStatusResponse,
    AttemptCreateRequest,
    AttemptRecord,
    ChallengeGenerateRequest,
    ChallengeHintResponse,
    ChallengeRunRequest,
    ChallengeRunResponse,
    ChallengeSaveDraftRequest,
    ChatMessage,
    CodeRunRequest,
    CodeRunResponse,
    CourseBuildRequest,
    CourseBuildResponse,
    CourseDiscoverRequest,
    CourseDiscoverResponse,
    CourseDocumentPayload,
    CourseImportRequest,
    CourseImportResponse,
    CourseOutlineModule,
    CourseOutlinePreviewResponse,
    CoursePageHint,
    CourseSkippedSource,
    DomainSuggestRequest,
    DomainSuggestResponse,
    ImageAttachment,
    ImageAttachmentCreateRequest,
    KnowledgeGraph,
    MarkdownUpdateRequest,
    ModelOptionOut,
    ModuleChallengeSet,
    ObsidianSyncResponse,
    ProgressionModePatchRequest,
    PromptPreviewRequest,
    PromptPreviewResponse,
    ProvidersResponse,
    ProviderStatusOut,
    ProviderTestRequest,
    ProviderTestResponse,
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
    StudyCheatsheetResponse,
    StudyCreateRequest,
    StudyDetail,
    SubguideCreateRequest,
    SubitemDrillRunRequest,
    SubitemDrillRunResponse,
    SubitemPlacementRequest,
    SubitemSessionResponse,
    TutorConfig,
)
from app.services.challenge_service import (
    generate_module_challenges,
    load_challenge_set,
    reveal_next_hint,
    run_or_submit_challenge_problem,
    run_subitem_micro_drill,
    sanitize_challenge_set_for_client,
    save_problem_draft,
    skip_module_challenge,
)
from app.services.code_runner import detect_runner_capabilities, run_code_sandbox
from app.services.course_builder import (
    bm25_search,
    build_course_artifacts,
    chunk_course_documents,
    export_course_zip,
    generate_course_outline,
    import_course_zip,
    retrieve_course_chunks_for_turn,
)
from app.services.curriculum_validator import find_next_subitem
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
from app.services.site_crawler import (
    discover_site_pages_with_diagnostics,
    extract_document_text,
    fetch_selected_pages,
)
from app.services.source_ingestor import (
    ingest_local_source,
    ingest_url_source,
    ingest_youtube_source,
    is_youtube_url,
    select_relevant_source_excerpts,
)
from app.services.storage import (
    StorageService,
    apply_eval_blocks,
    apply_preference_blocks,
    apply_progress_blocks,
    utc_now_iso,
)
from app.services.web_research import search_web_sources

from app.adapters import AdapterRegistry
from app.services.secret_store import SecretStoreError, get_secret_store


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


@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return 422 details without echoing the submitted value.

    FastAPI's default body includes `input`/`ctx`, which would reflect an
    invalid API key straight back to the caller (and into any client log).
    """
    details: list[dict[str, Any]] = []
    for error in exc.errors():
        details.append(
            {key: value for key, value in error.items() if key not in ("input", "ctx", "url")}
        )
    return JSONResponse(status_code=422, content={"detail": details})


def get_storage() -> StorageService:
    return StorageService()


def get_registry() -> AdapterRegistry:
    return AdapterRegistry(secret_store=get_secret_store())


def _redact(text: str) -> str:
    """Scrub stored keys before any text leaves the backend."""
    try:
        return get_secret_store().redact_text(text)
    except SecretStoreError:
        return text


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


def _load_course_sources_context(
    storage: StorageService,
    study: StudyDetail,
    item_id: str | None,
    query: str,
    *,
    subitem_id: str | None = None,
    top_k: int = 6,
) -> str:
    """BM25 retrieval over ``course/chunks.jsonl`` anchored to the active lesson."""
    chunks = storage.load_course_chunks(study.slug)
    if not chunks:
        return ""

    active_item = next((it for it in study.roadmap_items if it.id == item_id), None)
    active_sub = None
    if active_item is not None:
        target_sub_id = subitem_id or study.active_subitem_id
        active_sub = next(
            (sub for sub in active_item.subitems if sub.id == target_sub_id),
            active_item.subitems[0] if active_item.subitems else None,
        )

    # Resolve module category & active subtopic's anchor chunk from course/manifest.json
    module_category: str | None = None
    anchor_chunk_id: str | None = None
    manifest_path = storage.course_dir(study.slug) / "manifest.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for mod in manifest.get("modules") or []:
                if not isinstance(mod, dict):
                    continue
                if active_item and mod.get("id") == active_item.id:
                    cat = str(mod.get("category") or "").strip().lower()
                    if cat in ("product", "culture"):
                        module_category = cat
                    if active_sub is not None:
                        sub_title_norm = active_sub.title.strip().lower()
                        for msub in mod.get("subtopics") or []:
                            if not isinstance(msub, dict):
                                continue
                            if (
                                msub.get("id") == active_sub.id
                                or str(msub.get("title") or "").strip().lower() in sub_title_norm
                            ):
                                cid = str(msub.get("chunk_id") or "").strip()
                                if cid:
                                    anchor_chunk_id = cid
                                    break
                    break
        except Exception:
            pass

    search_query = " ".join(
        part
        for part in (
            (query or "").strip(),
            active_item.title if active_item else "",
            active_sub.title if active_sub else "",
        )
        if part
    ).strip() or study.title

    results = retrieve_course_chunks_for_turn(
        storage.course_dir(study.slug).parent,
        search_query,
        category=module_category,
        anchor_chunk_id=anchor_chunk_id,
        top_k=top_k,
    )
    if not results:
        results = bm25_search(chunks, study.title, top_k=top_k)
    if not results:
        return ""

    blocks: list[str] = []
    for chunk in results:
        title = str(chunk.get("title") or "Material do curso").strip()
        url = str(chunk.get("url") or "").strip()
        header = f"Fonte: {title}"
        if url:
            header += f" ({url})"
        blocks.append(f"{header}\n{str(chunk.get('text') or '').strip()}")
    return "\n\n".join(blocks)


def _course_document_text(document: CourseDocumentPayload) -> str:
    if document.content_base64:
        try:
            raw = base64.b64decode(document.content_base64, validate=False)
        except Exception as exc:  # noqa: BLE001 - surfaced as a 400 to the caller
            raise ValueError(f"Conteúdo base64 inválido para '{document.filename}'.") from exc
        return extract_document_text(document.filename, raw)
    return document.content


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
    api_lister = getattr(registry, "list_api_statuses", None)
    api_statuses = [_serialize_status(s) for s in api_lister()] if callable(api_lister) else []
    return ProvidersResponse(providers=statuses, api_providers=api_statuses)


def _provider_or_404(provider_id: str):
    registry = get_registry()
    if not registry.is_known(provider_id):
        raise HTTPException(status_code=404, detail=f"Provedor desconhecido: '{provider_id}'.")
    return registry, registry.get(provider_id)  # type: ignore[arg-type]


@app.put("/api/providers/{provider_id}/key", response_model=ApiKeyStatusResponse)
def put_provider_key(provider_id: str, req: ApiKeyPutRequest) -> ApiKeyStatusResponse:
    registry, _adapter = _provider_or_404(provider_id)
    if not registry.is_api_provider(provider_id):
        raise HTTPException(
            status_code=400,
            detail=(
                f"O provedor '{provider_id}' usa CLI/assinatura e não aceita API key. "
                "Escolha um provedor com transporte API."
            ),
        )
    store = get_secret_store()
    try:
        store.set_key(provider_id, req.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=_redact(str(exc))) from exc
    except SecretStoreError as exc:
        raise HTTPException(status_code=500, detail=_redact(str(exc))) from exc
    return ApiKeyStatusResponse(
        provider=provider_id, configured=True, key_hint=store.key_hint(provider_id)
    )


@app.delete("/api/providers/{provider_id}/key", response_model=ApiKeyStatusResponse)
def delete_provider_key(provider_id: str) -> ApiKeyStatusResponse:
    registry, _adapter = _provider_or_404(provider_id)
    if not registry.is_api_provider(provider_id):
        raise HTTPException(
            status_code=400,
            detail=f"O provedor '{provider_id}' usa CLI/assinatura e não possui API key armazenada.",
        )
    store = get_secret_store()
    try:
        store.delete_key(provider_id)
    except (ValueError, SecretStoreError) as exc:
        raise HTTPException(status_code=500, detail=_redact(str(exc))) from exc
    return ApiKeyStatusResponse(provider=provider_id, configured=False, key_hint=None)


@app.post("/api/providers/{provider_id}/test", response_model=ProviderTestResponse)
async def test_provider(
    provider_id: str, req: ProviderTestRequest | None = None
) -> ProviderTestResponse:
    registry, adapter = _provider_or_404(provider_id)
    override = (req.api_key or "").strip() if req is not None else ""

    if registry.is_api_provider(provider_id):
        ok, latency_ms, message = await adapter.test_connection(  # type: ignore[attr-defined]
            api_key_override=override or None
        )
    else:
        status = adapter.status()
        ok = bool(status.available)
        latency_ms = 0
        message = (
            f"{status.label} disponível em {status.executable}."
            if ok
            else (status.reason or f"{status.label} não encontrado no PATH.")
        )
    return ProviderTestResponse(
        ok=ok,
        provider=provider_id,
        latency_ms=int(latency_ms),
        message=_redact(message),
    )


@app.get("/api/providers/{provider_id}/models")
async def provider_models(provider_id: str) -> dict[str, Any]:
    _registry, adapter = _provider_or_404(provider_id)
    if hasattr(adapter, "fetch_live_models"):
        raw_models = await adapter.fetch_live_models()  # type: ignore[attr-defined]
    else:
        raw_models = adapter.status().models
    models = [ModelOptionOut.model_validate(asdict(model)) for model in raw_models]
    return {"provider": provider_id, "models": [model.model_dump() for model in models]}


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


@app.post("/api/courses/discover", response_model=CourseDiscoverResponse)
async def discover_course_pages(req: CourseDiscoverRequest) -> CourseDiscoverResponse:
    try:
        pages, diagnostics = await discover_site_pages_with_diagnostics(
            req.root_url, max_urls=req.max_urls
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CourseDiscoverResponse(
        root_url=req.root_url.strip(),
        pages=[CoursePageHint.model_validate(page) for page in pages],
        diagnostics=diagnostics,
    )


async def _collect_course_documents(
    req: CourseBuildRequest,
) -> tuple[list[dict[str, Any]], list[CourseSkippedSource]]:
    documents: list[dict[str, Any]] = []
    skipped: list[CourseSkippedSource] = []

    for category, urls in (("product", req.product_urls), ("culture", req.culture_urls)):
        if not urls:
            continue
        cap = 30
        if len(urls) > cap:
            for extra_url in urls[cap:]:
                skipped.append(
                    CourseSkippedSource(
                        url=extra_url,
                        reason=f"Excedeu o limite de {cap} páginas por categoria.",
                    )
                )
        try:
            pages = await fetch_selected_pages(urls[:cap], max_pages=cap)
        except Exception as exc:  # noqa: BLE001 - collection failure is user-facing
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        for page in pages:
            if not page.get("ok") or not str(page.get("text") or "").strip():
                skipped.append(
                    CourseSkippedSource(
                        url=str(page.get("url") or ""),
                        reason=str(page.get("error") or "Página vazia ou bloqueada"),
                    )
                )
                continue
            documents.append(
                {
                    "title": str(page.get("title") or page.get("url") or "Página"),
                    "url": str(page.get("url") or ""),
                    "category": category,
                    "text": str(page.get("text") or ""),
                    "_kind": "url",
                }
            )

    for category, docs in (("product", req.product_docs), ("culture", req.culture_docs)):
        for document in docs:
            try:
                text = _course_document_text(document).strip()
            except (ValueError, RuntimeError) as exc:
                skipped.append(
                    CourseSkippedSource(filename=document.filename, reason=str(exc))
                )
                continue
            if not text:
                skipped.append(
                    CourseSkippedSource(
                        filename=document.filename, reason="Documento vazio."
                    )
                )
                continue
            documents.append(
                {
                    "title": document.filename,
                    "url": "",
                    "category": category,
                    "text": text,
                    "_kind": "local_file",
                }
            )
    return documents, skipped


@app.post("/api/courses/outline", response_model=CourseOutlinePreviewResponse)
async def preview_course_outline_endpoint(
    req: CourseBuildRequest,
) -> CourseOutlinePreviewResponse:
    title = req.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Título do curso é obrigatório.")
    documents, skipped = await _collect_course_documents(req)
    if not documents:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma fonte legível encontrada (URLs falharam ou documentos vieram vazios).",
        )
    for idx, doc in enumerate(documents, start=1):
        doc["doc_id"] = f"src_{idx:04d}"
    chunks = chunk_course_documents(documents)
    if not chunks:
        raise HTTPException(
            status_code=400,
            detail="Não foi possível gerar trechos a partir das fontes.",
        )

    adapter = None
    model_id = req.model
    if req.use_ai_outline and req.provider:
        try:
            adapter = get_registry().get(req.provider)
        except KeyError:
            adapter = None
    modules, mode = await generate_course_outline(
        chunks,
        title=title,
        audience=req.audience.strip(),
        adapter=adapter,
        model=model_id,
    )
    return CourseOutlinePreviewResponse(
        title=title,
        modules=[CourseOutlineModule.model_validate(m) for m in modules],
        skipped=skipped,
        chunks_count=len(chunks),
        mode=mode,
    )


@app.post("/api/courses/build", response_model=CourseBuildResponse)
async def build_course(req: CourseBuildRequest) -> CourseBuildResponse:
    storage = get_storage()
    title = req.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Título do curso é obrigatório.")

    raw_documents, skipped = await _collect_course_documents(req)
    if not raw_documents:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma fonte legível encontrada (URLs falharam ou documentos vieram vazios).",
        )

    try:
        created = storage.create_study(
            StudyCreateRequest(
                title=title,
                kind="course",
                topic_description=req.audience.strip(),
                domain_profile="platform_course",
                research_mode="model_only",
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    documents: list[dict[str, Any]] = []
    for source_index, doc in enumerate(raw_documents, start=1):
        source_id = f"src_{source_index:04d}"
        doc_copy = {k: v for k, v in doc.items() if k != "_kind"}
        doc_copy["doc_id"] = source_id
        record = SourceRecord(
            id=source_id,
            kind=str(doc.get("_kind") or "local_file"),
            title=doc_copy["title"],
            url=doc_copy.get("url", ""),
            local_path="",
            language="",
            excerpt=str(doc_copy["text"])[:360],
            char_count=len(doc_copy["text"]),
            fetched_at=utc_now_iso(),
            origin="user_added",
        )
        storage.add_source(created.slug, record, doc_copy["text"])
        documents.append(doc_copy)

    chunks = chunk_course_documents(documents, storage=storage, slug=created.slug)
    if not chunks:
        try:
            storage.delete_study(created.slug)
        except Exception:
            pass
        raise HTTPException(status_code=400, detail="Não foi possível gerar trechos a partir das fontes.")

    outline_override: list[dict[str, Any]] | None = None
    if req.outline_override:
        outline_override = [m.model_dump(mode="json") for m in req.outline_override]
    elif req.use_ai_outline and req.provider:
        try:
            adapter = get_registry().get(req.provider)
            generated_modules, _mode = await generate_course_outline(
                chunks,
                title=title,
                audience=req.audience.strip(),
                adapter=adapter,
                model=req.model,
            )
            outline_override = generated_modules
        except Exception:
            outline_override = None

    study = storage.get_study(created.slug)
    artifacts = build_course_artifacts(
        study=study,
        storage=storage,
        chunks=chunks,
        audience=req.audience.strip(),
        outline_override=outline_override,
    )
    updated = storage.get_study(created.slug)
    return CourseBuildResponse(
        study=updated,
        evidence_report=artifacts["evidence_report"],
        chunks_count=int(artifacts["chunks_count"]),
        skipped=skipped,
    )


@app.get("/api/studies/{slug}/export-course")
def export_course(slug: str, include_chunks: bool = True) -> Response:
    try:
        archive = export_course_zip(get_storage(), slug, include_chunks=include_chunks)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=archive,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{slug}.estudoshub.zip"'},
    )


@app.post("/api/courses/import", response_model=CourseImportResponse)
def import_course(req: CourseImportRequest) -> CourseImportResponse:
    try:
        archive = base64.b64decode(req.data_base64, validate=False)
    except Exception as exc:  # noqa: BLE001 - malformed payload
        raise HTTPException(status_code=400, detail="Pacote base64 inválido.") from exc
    try:
        study, imported_files = import_course_zip(get_storage(), archive)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CourseImportResponse(study=study, imported_files=imported_files)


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
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/studies/{slug}/progression-mode", response_model=StudyDetail)
def patch_progression_mode(
    slug: str, req: ProgressionModePatchRequest
) -> StudyDetail:
    try:
        return get_storage().set_progression_mode(slug, req.progression_mode)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get(
    "/api/studies/{slug}/subitems/{subitem_id}/session",
    response_model=SubitemSessionResponse,
)
def get_subitem_session(slug: str, subitem_id: str) -> SubitemSessionResponse:
    try:
        return get_storage().get_or_create_subitem_session(slug, subitem_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/subitems/{subitem_id}/placement-pass")
def subitem_placement_pass(
    slug: str, subitem_id: str, req: SubitemPlacementRequest
) -> dict[str, Any]:
    evidence = req.evidence_summary.strip()
    if req.score_note.strip():
        evidence = f"{evidence} | {req.score_note.strip()}".strip(" |")
    try:
        detail, completed, unlocked = get_storage().mark_subitem_placed_out_with_transition(
            slug, subitem_id, evidence_summary=evidence
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    dumped = detail.model_dump(mode="json")
    return {
        **dumped,
        "study": dumped,
        "completed_subitem": completed,
        "unlocked_subitem": unlocked,
    }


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
    module_profile_override: str | None = None
    if study.kind == "course":
        course_context = _load_course_sources_context(
            storage,
            study,
            req.active_item_id or study.active_item_id,
            req.user_message,
            subitem_id=req.active_subitem_id,
        )
        if course_context:
            sources_list = []
            sources_context = course_context
        module_profile_override = storage.course_module_profiles(req.study_slug).get(
            req.active_item_id or study.active_item_id or ""
        )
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
        module_profile_override=module_profile_override,
        session_ai_stage=None,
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

    # Isolated sub_<id> sessions pin item/subitem on the server; legacy sessions
    # fall back to the request, then to the study's global pointer.
    session_item_id = session.item_id
    session_subitem_id = session.subitem_id
    effective_item_id = session_item_id or req.active_item_id or study.active_item_id
    effective_subitem_id = session_subitem_id or req.active_subitem_id or study.active_subitem_id
    target_sub = None
    if effective_subitem_id:
        target_sub = next(
            (
                sub
                for item in study.roadmap_items
                for sub in item.subitems
                if sub.id == effective_subitem_id
            ),
            None,
        )
        if target_sub is not None and target_sub.lock_state == "locked":
            raise HTTPException(
                status_code=409,
                detail=target_sub.lock_reason or "Subtópico bloqueado",
            )

    # A review chat pinned to an already-mastered subitem must never drag the
    # study pointer backwards: the frontier stays on the current unmastered one.
    persist_item_id = effective_item_id
    persist_subitem_id = effective_subitem_id
    if (
        session_subitem_id
        and target_sub is not None
        and target_sub.status == "mastered"
        and study.active_subitem_id != session_subitem_id
    ):
        persist_item_id = study.active_item_id
        persist_subitem_id = study.active_subitem_id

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
    module_profile_override: str | None = None
    if study.kind == "course":
        course_context = _load_course_sources_context(
            storage,
            study,
            effective_item_id,
            req.message,
            subitem_id=effective_subitem_id,
        )
        if course_context:
            sources_list = []
            sources_context = course_context
        module_profile_override = storage.course_module_profiles(slug).get(effective_item_id or "")
    step_notebook_md, recent_attempts, due_reviews = _load_v3_prompt_context(
        storage, slug, study, effective_item_id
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
        active_item_id=effective_item_id,
        active_subitem_id=effective_subitem_id,
        active_file=req.active_file,
        file_content=file_content,
        referenced_paths_context=referenced_context,
        sources_context=sources_context,
        sources_list=sources_list,
        history=session.messages,
        action=req.action,
        step_notebook_md=step_notebook_md,
        recent_attempts=(
            [a for a in recent_attempts if not session_subitem_id or a.subitem_id in (None, session_subitem_id)]
        ),
        due_reviews=due_reviews,
        attachments=resolved_attachments,
        module_profile_override=module_profile_override,
        carryover_summary=session.carryover_summary or "",
        session_ai_stage=session.ai_stage,
    )

    # Save user message before streaming (skip synthetic empty message on start_session).
    # Persisted copies are scrubbed: secrets must never reach sessions/*.json.
    if req.action != "start_session" or req.message.strip() or resolved_attachments:
        user_msg = ChatMessage(
            id=f"m_{uuid.uuid4().hex[:10]}",
            role="user",
            content=_redact(req.message),
            thinking_draft=_redact(req.thinking_draft),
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
                    yield _format_sse("error", {"message": _redact(ev.text or "Provider stream error")})
                elif ev.type == "done":
                    if ev.text and not full_chunks:
                        full_chunks.append(ev.text)
        except Exception as exc:
            had_error = True
            yield _format_sse("error", {"message": _redact(str(exc))})

        full_text = "".join(full_chunks)
        assistant_msg_id = f"m_{uuid.uuid4().hex[:10]}"
        resolved_item_id = effective_item_id
        resolved_subitem_id = effective_subitem_id
        scoped_subitem_id = effective_subitem_id
        progress_active_subitem_id = effective_subitem_id
        previous_subitem_status = next(
            (
                sub.status
                for item in study.roadmap_items
                for sub in item.subitems
                if sub.id == scoped_subitem_id
            ),
            None,
        )
        notebook_updated = False
        eval_applied = False
        eval_attempt: AttemptRecord | None = None

        if full_text:
            assistant_msg = ChatMessage(
                id=assistant_msg_id,
                role="assistant",
                content=_redact(full_text),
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
                active_item_id=persist_item_id,
                active_subitem_id=persist_subitem_id,
            )

        if not had_error and full_text:
            try:
                eval_applied, eval_attempt = apply_eval_blocks(
                    storage,
                    slug,
                    full_text,
                    resolved_item_id,
                    resolved_subitem_id,
                    user_response_text=_redact(req.message),
                )
            except Exception:
                eval_applied, eval_attempt = False, None

            eval_blocked = eval_attempt is not None and eval_attempt.outcome in ("incorrect", "partial")
            has_practice_evidence = (not eval_blocked) and (
                (eval_attempt is not None and eval_attempt.outcome == "correct")
                or storage.has_verified_correct_attempt(slug, resolved_item_id, resolved_subitem_id)
            )
            try:
                advanced_id = apply_progress_blocks(
                    storage,
                    slug,
                    full_text,
                    resolved_item_id,
                    has_practice_evidence=has_practice_evidence,
                    scoped_subitem_id=scoped_subitem_id,
                )
                progress_active_subitem_id = advanced_id or progress_active_subitem_id
            except Exception:
                pass

            try:
                apply_preference_blocks(storage, slug, full_text)
            except Exception:
                pass

            try:
                storage.apply_takeaway_blocks(
                    slug,
                    full_text,
                    item_id=resolved_item_id,
                    subitem_id=resolved_subitem_id,
                    evidence_attempt_ids=[eval_attempt.id] if eval_attempt is not None else [],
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

        completed_subitem_payload: dict[str, Any] | None = None
        unlocked_subitem_payload: dict[str, Any] | None = None
        unlocked_challenge_payload: dict[str, Any] | None = None
        if scoped_subitem_id and previous_subitem_status != "mastered":
            try:
                after_study = storage.get_study(slug)
            except Exception:
                after_study = None
            if after_study is not None:
                completed_item = None
                completed_item_id = None
                completed_sub = None
                for item in after_study.roadmap_items:
                    for sub in item.subitems:
                        if sub.id == scoped_subitem_id:
                            completed_item = item
                            completed_item_id, completed_sub = item.id, sub
                            break
                    if completed_sub is not None:
                        break
                if completed_sub is not None and completed_sub.status == "mastered":
                    try:
                        storage.ensure_fallback_learned_card(
                            slug,
                            completed_item_id or "",
                            completed_sub.id,
                            attempt_id=eval_attempt.id if eval_attempt is not None else "",
                        )
                    except Exception:
                        pass
                    completed_subitem_payload = {
                        "id": completed_sub.id,
                        "title": completed_sub.title,
                        "item_id": completed_item_id,
                    }
                    next_item, next_sub = find_next_subitem(after_study, scoped_subitem_id)
                    if (
                        next_item is not None
                        and next_sub is not None
                        and next_sub.lock_state != "locked"
                    ):
                        unlocked_subitem_payload = {
                            "id": next_sub.id,
                            "title": next_sub.title,
                            "item_id": next_item.id,
                            "session_id": next_sub.session_id,
                        }
                    if (
                        completed_item is not None
                        and completed_item.challenge_summary is not None
                        and completed_item.challenge_summary.status not in ("locked", "completed", "skipped")
                        and all(sub.status == "mastered" for sub in completed_item.subitems)
                    ):
                        unlocked_challenge_payload = {
                            "item_id": completed_item.id,
                            "item_title": completed_item.title,
                        }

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
                    "active_subitem_id": session_subitem_id or progress_active_subitem_id,
                    "notebook_updated": notebook_updated,
                    "eval_applied": eval_applied,
                    "due_reviews_count": due_reviews_count,
                    "completed_subitem": completed_subitem_payload,
                    "unlocked_subitem": unlocked_subitem_payload,
                    "unlocked_challenge": unlocked_challenge_payload,
                },
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
        content=_redact(req.message),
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
                    yield _format_sse("error", {"message": _redact(ev.text or "Provider stream error")})
                elif ev.type == "done":
                    if ev.text and not full_chunks:
                        full_chunks.append(ev.text)
        except Exception as exc:
            had_error = True
            yield _format_sse("error", {"message": _redact(str(exc))})

        full_text = "".join(full_chunks)
        assistant_msg_id = f"s_{uuid.uuid4().hex[:10]}"
        if full_text:
            assistant_msg = SideMessage(
                id=assistant_msg_id,
                role="assistant",
                content=_redact(full_text),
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

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )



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


# ── V5: Module Coding Challenges (Arena / Desafio do Módulo) ────────────────


@app.get("/api/studies/{slug}/challenges/{item_id}", response_model=ModuleChallengeSet)
def get_module_challenge(slug: str, item_id: str) -> ModuleChallengeSet:
    storage = get_storage()
    try:
        storage.get_study(slug)
        cset = load_challenge_set(storage, slug, item_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if cset is None:
        raise HTTPException(status_code=404, detail=f"Challenge set not generated yet: {item_id}")
    return sanitize_challenge_set_for_client(cset)


@app.post(
    "/api/studies/{slug}/challenges/{item_id}/generate",
    response_model=ModuleChallengeSet,
)
async def generate_module_challenge_endpoint(
    slug: str, item_id: str, req: ChallengeGenerateRequest
) -> ModuleChallengeSet:
    try:
        return await generate_module_challenges(
            get_storage(), get_registry(), slug, item_id, req
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/studies/{slug}/challenges/{item_id}/problems/{problem_id}/run",
    response_model=ChallengeRunResponse,
)
async def run_module_challenge_problem(
    slug: str, item_id: str, problem_id: str, req: ChallengeRunRequest
) -> ChallengeRunResponse:
    try:
        return await run_or_submit_challenge_problem(
            get_storage(), get_registry(), slug, item_id, problem_id, req
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/studies/{slug}/challenges/{item_id}/problems/{problem_id}/hint",
    response_model=ChallengeHintResponse,
)
def reveal_challenge_hint(
    slug: str, item_id: str, problem_id: str
) -> ChallengeHintResponse:
    try:
        return reveal_next_hint(get_storage(), slug, item_id, problem_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put(
    "/api/studies/{slug}/challenges/{item_id}/problems/{problem_id}/draft",
    response_model=ModuleChallengeSet,
)
def save_challenge_draft(
    slug: str, item_id: str, problem_id: str, req: ChallengeSaveDraftRequest
) -> ModuleChallengeSet:
    try:
        return save_problem_draft(get_storage(), slug, item_id, problem_id, req.code)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/studies/{slug}/challenges/{item_id}/skip")
def skip_module_challenge_endpoint(slug: str, item_id: str) -> dict[str, Any]:
    try:
        cset, unlocked = skip_module_challenge(get_storage(), slug, item_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "challenge_set": cset.model_dump(mode="json"),
        "unlocked_next_module": unlocked,
    }


@app.get("/api/studies/{slug}/cheatsheet", response_model=StudyCheatsheetResponse)
def get_study_cheatsheet_endpoint(slug: str) -> StudyCheatsheetResponse:
    try:
        return get_storage().get_study_cheatsheet(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post(
    "/api/studies/{slug}/subitems/{subitem_id}/drill/run",
    response_model=SubitemDrillRunResponse,
)
async def run_subitem_drill_endpoint(
    slug: str, subitem_id: str, req: SubitemDrillRunRequest
) -> SubitemDrillRunResponse:
    storage = get_storage()
    try:
        result = await run_subitem_micro_drill(
            storage=storage,
            slug=slug,
            subitem_id=subitem_id,
            language=req.language,
            code=req.code,
            tests=req.tests,
            task_id=req.task_id,
            title=req.title,
            kind=req.kind,
            auto_advance=req.auto_advance,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if result.get("auto_mastered") and result.get("completed_subitem"):
        try:
            storage.ensure_fallback_learned_card(
                slug,
                result["completed_subitem"]["item_id"],
                subitem_id,
                attempt_id=str(result.get("attempt_id") or ""),
            )
        except Exception:
            pass
    return SubitemDrillRunResponse.model_validate(result)
