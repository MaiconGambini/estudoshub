from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderId = Literal["claude", "codex", "opencode", "antigravity"]
EffortLevel = Literal["low", "medium", "high"]
DomainStatus = Literal["not_seen", "studying", "practicing", "mastered"]
AiStage = Literal["probing", "explaining", "practicing"]
ExplanationStyle = Literal["didactic", "dev", "first_principles", "socratic"]
VoiceTone = Literal["partner", "objective", "demanding"]
Pace = Literal["free", "checkpoints", "predict_teach_check"]
QaFormat = Literal["multiple_choice", "feynman", "code", "mixed"]
StudyKind = Literal["local_repo", "free_topic"]
StreamAction = Literal["chat", "nudge", "skip_explain", "start_session"]

DomainProfileId = Literal[
    "programming",
    "languages",
    "math_science",
    "business_law_finance",
    "general",
]
ResearchMode = Literal["model_only", "web_research"]
SourceKind = Literal["youtube", "url", "web_search", "local_file", "pdf"]
StatusOrigin = Literal["initial", "manual", "observed"]


class SnippetItem(BaseModel):
    id: str
    label: str
    instruction: str


def default_snippets() -> list[SnippetItem]:
    return [
        SnippetItem(
            id="analogy",
            label="+ Analogia",
            instruction="Inclua uma analogia concreta do dia a dia antes de formalizar.",
        ),
        SnippetItem(
            id="code",
            label="+ Exemplo em código",
            instruction="Mostre um exemplo curto e executável em código.",
        ),
        SnippetItem(
            id="test",
            label="Me testa agora",
            instruction="Faça uma pergunta ou desafio curto para testar se eu realmente entendi.",
        ),
        SnippetItem(
            id="slower",
            label="Vai mais devagar",
            instruction="Quebre o próximo conceito em passos menores.",
        ),
        SnippetItem(
            id="nudge",
            label="Só uma dica",
            instruction="Dê apenas uma dica mínima (nudge) sem entregar a resposta.",
        ),
        SnippetItem(
            id="summary",
            label="Resume até aqui",
            instruction="Faça um resumo objetivo dos pontos-chave vistos até agora.",
        ),
        SnippetItem(
            id="diagram",
            label="+ Diagrama",
            instruction="Explique este conceito com um diagrama visual curto em bloco mermaid (fluxograma, estados ou sequencia UML).",
        ),
    ]


class DomainProfile(BaseModel):
    id: DomainProfileId
    label: str
    description: str
    snippets: list[SnippetItem] = Field(default_factory=list)
    probing_guidance: str
    teaching_guidance: str
    mastery_criteria: str


class DomainSuggestRequest(BaseModel):
    title: str = ""
    topic_description: str = ""
    kind: StudyKind = "free_topic"


class DomainSuggestResponse(BaseModel):
    suggested: DomainProfileId
    reason: str


class SourceRecord(BaseModel):
    id: str
    kind: SourceKind
    title: str
    url: str = ""
    local_path: str = ""
    language: str = ""
    excerpt: str = ""
    char_count: int = 0
    fetched_at: str
    origin: Literal["user_added", "web_research"] = "user_added"
    step_id: str | None = None


class SourceCreateRequest(BaseModel):
    kind: Literal["youtube", "url", "local_file"]
    url: str = ""
    local_path: str = ""
    step_id: str | None = None


class ResearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    step_id: str | None = None
    max_results: int = Field(default=4, ge=1, le=10)


class ResearchResponse(BaseModel):
    ok: bool
    sources: list[SourceRecord] = Field(default_factory=list)
    error: str | None = None


class StudyFileInfo(BaseModel):
    name: str
    rel_path: str
    abs_path: str
    exists: bool
    size_bytes: int = 0
    updated_at: str = ""


class StepNotebook(BaseModel):
    item_id: str
    title: str
    status: DomainStatus = "not_seen"
    status_origin: StatusOrigin = "initial"
    file_path: str
    content_md: str
    evidence_count: int = 0
    updated_at: str = ""


class KnowledgeNode(BaseModel):
    id: str
    label: str
    kind: Literal["step", "subitem", "concept"]
    step_id: str | None = None
    parent_id: str | None = None
    status: DomainStatus = "not_seen"
    status_origin: StatusOrigin = "initial"
    evidence_count: int = 0


class KnowledgeEdge(BaseModel):
    from_id: str
    to_id: str
    relation: str


class KnowledgeGraph(BaseModel):
    nodes: list[KnowledgeNode] = Field(default_factory=list)
    edges: list[KnowledgeEdge] = Field(default_factory=list)
    file_path: str = ""


class TutorConfig(BaseModel):
    language: str = "pt-BR"
    explanation_style: ExplanationStyle = "didactic"
    voice_tone: VoiceTone = "partner"
    pace: Pace = "checkpoints"
    qa_format: QaFormat = "mixed"
    primary_provider: ProviderId = "claude"
    primary_model: str = "claude-opus-5-5"
    primary_effort: EffortLevel = "medium"
    fast_provider: ProviderId | None = None
    fast_model: str | None = None
    obsidian_vault_path: str = ""
    custom_presets: list[dict[str, Any]] = Field(default_factory=list)
    snippets: list[SnippetItem] = Field(default_factory=default_snippets)


class RoadmapSubitem(BaseModel):
    id: str
    title: str
    status: DomainStatus = "not_seen"


class RoadmapItem(BaseModel):
    id: str
    title: str
    status: DomainStatus = "not_seen"
    files: list[str] = Field(default_factory=list)
    subitems: list[RoadmapSubitem] = Field(default_factory=list)


class RoadmapCounts(BaseModel):
    total: int = 0
    mastered: int = 0
    practicing: int = 0
    studying: int = 0
    not_seen: int = 0


class SessionSummary(BaseModel):
    id: str
    title: str
    updated_at: str


class StudySummary(BaseModel):
    slug: str
    title: str
    kind: StudyKind
    source_path: str = ""
    domain_profile: DomainProfileId = "general"
    research_mode: ResearchMode = "model_only"
    data_dir: str = ""
    ai_stage: AiStage = "probing"
    active_item_id: str | None = None
    active_subitem_id: str | None = None
    roadmap_origin: str = "disk_scan"
    counts: RoadmapCounts = Field(default_factory=RoadmapCounts)
    due_reviews_count: int = 0
    attempts_count: int = 0
    updated_at: str


class StudyDetail(BaseModel):
    slug: str
    title: str
    kind: StudyKind
    source_path: str = ""
    topic_description: str = ""
    domain_profile: DomainProfileId = "general"
    research_mode: ResearchMode = "model_only"
    data_dir: str = ""
    sources_count: int = 0
    due_reviews_count: int = 0
    attempts_count: int = 0
    files_manifest: list[StudyFileInfo] = Field(default_factory=list)
    ai_stage: AiStage = "probing"
    active_item_id: str | None = None
    active_subitem_id: str | None = None
    roadmap_origin: str = "disk_scan"
    preferred_provider: ProviderId | None = None
    preferred_model: str | None = None
    preferred_effort: EffortLevel = "medium"
    roadmap_items: list[RoadmapItem] = Field(default_factory=list)
    roadmap_md: str = ""
    memory_md: str = ""
    notes_md: str = ""
    sessions: list[SessionSummary] = Field(default_factory=list)


class StudyCreateRequest(BaseModel):
    title: str = Field(..., min_length=1)
    kind: StudyKind = "local_repo"
    source_path: str = ""
    topic_description: str = ""
    domain_profile: DomainProfileId = "general"
    research_mode: ResearchMode = "model_only"
    initial_source_urls: list[str] = Field(default_factory=list)
    generate_roadmap_with_ai: bool = False
    provider: ProviderId | None = None
    model: str | None = None
    effort: EffortLevel = "medium"


class RoadmapItemPatchRequest(BaseModel):
    status: DomainStatus | None = None
    active: bool | None = None
    active_subitem_id: str | None = None


class RoadmapSubitemPatchRequest(BaseModel):
    status: DomainStatus | None = None
    active: bool | None = None


class SubguideCreateRequest(BaseModel):
    subitems: list[str] = Field(default_factory=list)
    generate_with_ai: bool = False
    provider: ProviderId | None = None
    model: str | None = None
    effort: EffortLevel = "medium"


class MarkdownUpdateRequest(BaseModel):
    content: str


class PromptPreviewRequest(BaseModel):
    study_slug: str
    active_item_id: str | None = None
    active_subitem_id: str | None = None
    active_file: str | None = None
    snippet_ids: list[str] = Field(default_factory=list)
    config_override: TutorConfig | None = None
    user_message: str = ""
    thinking_draft: str = ""
    action: StreamAction = "chat"


class PromptPreviewResponse(BaseModel):
    system_prompt: str
    user_prompt: str
    estimated_chars: int


class ImageAttachment(BaseModel):
    id: str
    filename: str
    mime_type: str = "image/png"
    abs_path: str = ""
    url: str = ""


class ImageAttachmentCreateRequest(BaseModel):
    filename: str = Field(default="imagem.png", max_length=180)
    mime_type: str = Field(default="image/png", max_length=64)
    data_base64: str = Field(..., min_length=1, max_length=12_000_000)


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    thinking_draft: str = ""
    snippets: list[str] = Field(default_factory=list)
    attachments: list[ImageAttachment] = Field(default_factory=list)
    provider: ProviderId = "claude"
    model: str = "claude-opus-5-5"
    effort: EffortLevel = "medium"
    created_at: str


class SideMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str
    provider: str | None = None
    model: str | None = None
    created_at: str


class SessionRecord(BaseModel):
    id: str
    study_slug: str
    ai_stage: AiStage = "probing"
    messages: list[ChatMessage] = Field(default_factory=list)
    side_messages: list[SideMessage] = Field(default_factory=list)


class StreamChatRequest(BaseModel):
    message: str
    thinking_draft: str = ""
    snippet_ids: list[str] = Field(default_factory=list)
    attachment_ids: list[str] = Field(default_factory=list, max_length=4)
    provider: ProviderId = "claude"
    model: str = "claude-opus-5-5"
    effort: EffortLevel = "medium"
    active_item_id: str | None = None
    active_subitem_id: str | None = None
    active_file: str | None = None
    action: StreamAction = "chat"


class SideChatStreamRequest(BaseModel):
    message: str
    provider: ProviderId = "claude"
    model: str = "claude-opus-5-5"
    effort: EffortLevel = "medium"
    quoted_context: str = ""


class ModelOptionOut(BaseModel):
    id: str
    label: str
    provider: ProviderId
    default_effort: EffortLevel = "medium"
    supports_effort: bool = True


class ProviderStatusOut(BaseModel):
    provider: ProviderId
    label: str
    available: bool
    executable: str | None = None
    reason: str | None = None
    models: list[ModelOptionOut] = Field(default_factory=list)


class ProvidersResponse(BaseModel):
    providers: list[ProviderStatusOut]


class ObsidianSyncResponse(BaseModel):
    synced: bool
    target_dir: str | None = None
    files: list[str] = Field(default_factory=list)
    reason: str | None = None


# ── V3: Attempts Ledger, Spaced Repetition & Local Code Runner ───────────────

TaskKind = Literal[
    "quiz",
    "checkpoint",
    "code_full",
    "debug_drill",
    "parsons",
    "feynman_rubric",
    "language_output",
    "short_answer",
]
AttemptOutcome = Literal["pending", "correct", "partial", "incorrect"]


class RubricCriterionResult(BaseModel):
    criterion: str
    met: bool
    note: str = ""


class AttemptRecord(BaseModel):
    id: str
    study_slug: str
    item_id: str | None = None
    subitem_id: str | None = None
    task_id: str = ""
    task_kind: TaskKind = "short_answer"
    prompt_summary: str = ""
    response_text: str = ""
    thinking_draft: str = ""
    revision_number: int = 1
    hints_used: int = 0
    outcome: AttemptOutcome = "pending"
    rubric_results: list[RubricCriterionResult] = Field(default_factory=list)
    runner_passed: bool | None = None
    confidence: int | None = None
    created_at: str


class AttemptCreateRequest(BaseModel):
    item_id: str | None = None
    subitem_id: str | None = None
    task_id: str = ""
    task_kind: TaskKind = "short_answer"
    prompt_summary: str = ""
    response_text: str = ""
    thinking_draft: str = ""
    revision_number: int = 1
    hints_used: int = 0
    outcome: AttemptOutcome = "pending"
    rubric_results: list[RubricCriterionResult] = Field(default_factory=list)
    runner_passed: bool | None = None
    confidence: int | None = None


class ReviewItem(BaseModel):
    id: str
    study_slug: str
    item_id: str
    subitem_id: str | None = None
    title: str
    reason: str = ""
    interval_days: int = 1
    ease: float = 2.3
    repetitions: int = 0
    due_at: str
    last_reviewed_at: str = ""
    last_outcome: AttemptOutcome = "pending"


class ReviewQueueResponse(BaseModel):
    due_count: int = 0
    total_count: int = 0
    items: list[ReviewItem] = Field(default_factory=list)


class ReviewCompleteRequest(BaseModel):
    outcome: Literal["correct", "partial", "incorrect"]
    hints_used: int = 0


class ReviewSnoozeRequest(BaseModel):
    days: int = Field(default=1, ge=1, le=30)


class SessionSummaryResponse(BaseModel):
    study_slug: str
    total_attempts: int = 0
    independent_correct: int = 0
    assisted_or_partial: int = 0
    incorrect_count: int = 0
    mastered_steps: int = 0
    due_reviews: int = 0
    next_review_at: str | None = None
    strong_topics: list[str] = Field(default_factory=list)
    weak_topics: list[str] = Field(default_factory=list)
    recommended_next_action: str = ""


RunnerLanguage = Literal["python", "javascript", "rust"]


class RunnerCapability(BaseModel):
    language: RunnerLanguage
    available: bool
    executable: str | None = None
    version: str | None = None


class RunnerCapabilitiesResponse(BaseModel):
    capabilities: list[RunnerCapability] = Field(default_factory=list)
    sandbox_mode: str = "isolated_subprocess_tempdir"


class CodeTestCase(BaseModel):
    name: str = Field(default="", max_length=120)
    stdin: str = Field(default="", max_length=4000)
    expected_stdout: str = Field(default="", max_length=4000)


class CodeRunRequest(BaseModel):
    language: RunnerLanguage
    code: str = Field(..., min_length=1, max_length=20000)
    stdin: str = Field(default="", max_length=8000)
    tests: list[CodeTestCase] = Field(default_factory=list, max_length=20)


class CodeTestResult(BaseModel):
    name: str
    passed: bool
    stdout: str = ""
    stderr: str = ""
    expected_stdout: str = ""
    timed_out: bool = False


class CodeRunResponse(BaseModel):
    executed: bool
    language: RunnerLanguage
    passed_all: bool | None = None
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    timed_out: bool = False
    duration_ms: int = 0
    test_results: list[CodeTestResult] = Field(default_factory=list)
    error: str | None = None
