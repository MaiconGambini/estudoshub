from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderId = Literal[
    "claude",
    "codex",
    "opencode",
    "antigravity",
    "anthropic_api",
    "openai_api",
    "gemini_api",
    "openrouter_api",
    "deepseek_api",
]
EffortLevel = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
ApiTransport = Literal["cli", "api"]
DomainStatus = Literal["not_seen", "studying", "practicing", "mastered"]
AiStage = Literal["probing", "explaining", "practicing"]
ProgressionMode = Literal["linear_strict", "free"]
StepRole = Literal["setup", "intro", "core", "bridge", "capstone"]
SubitemLockState = Literal["locked", "available", "in_progress", "mastered"]
ExplanationStyle = Literal["didactic", "dev", "first_principles", "socratic"]
VoiceTone = Literal["partner", "objective", "demanding"]
Pace = Literal["free", "checkpoints", "predict_teach_check"]
QaFormat = Literal["multiple_choice", "feynman", "code", "mixed"]
StudyKind = Literal["local_repo", "free_topic", "course"]
StreamAction = Literal["chat", "nudge", "skip_explain", "start_session"]

DomainProfileId = Literal[
    "programming",
    "languages",
    "math_science",
    "business_law_finance",
    "skill_performance",
    "general",
    "platform_course",
    "corporate_onboarding",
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
    one_liner: str = ""
    mental_model: str = ""
    example: str = ""
    example_language: str = ""
    gotcha: str = ""
    tags: list[str] = Field(default_factory=list)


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
    lock_state: SubitemLockState = "available"
    lock_reason: str = ""
    session_id: str = ""


class RoadmapItem(BaseModel):
    id: str
    title: str
    status: DomainStatus = "not_seen"
    role: StepRole = "core"
    module_profile: DomainProfileId | None = None
    files: list[str] = Field(default_factory=list)
    subitems: list[RoadmapSubitem] = Field(default_factory=list)
    challenge_summary: ModuleChallengeSummary | None = None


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
    progression_mode: ProgressionMode = "linear_strict"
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
    progression_mode: ProgressionMode = "linear_strict"
    unlocked_subitem_ids: list[str] = Field(default_factory=list)
    preferred_provider: ProviderId | None = None
    preferred_model: str | None = None
    preferred_effort: EffortLevel = "medium"
    tutor_preferences: list[str] = Field(default_factory=list)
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
    domain_profile: DomainProfileId | Literal["", "auto"] | None = "general"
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


class ProgressionModePatchRequest(BaseModel):
    progression_mode: ProgressionMode


class SubitemPlacementRequest(BaseModel):
    evidence_summary: str = ""
    score_note: str = ""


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
    item_id: str | None = None
    subitem_id: str | None = None
    carryover_summary: str = ""


class SubitemSessionResponse(BaseModel):
    session: SessionRecord
    item_id: str
    subitem_id: str
    carryover_summary: str = ""
    lock_state: SubitemLockState = "available"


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
    effort_levels: list[EffortLevel] = Field(default_factory=list)


class ProviderStatusOut(BaseModel):
    provider: ProviderId
    label: str
    available: bool
    executable: str | None = None
    reason: str | None = None
    models: list[ModelOptionOut] = Field(default_factory=list)
    transport: ApiTransport = "cli"
    billing_note: str = ""
    configured: bool = False
    # Masked hint only; the raw key is never serialized to a client.
    key_hint: str | None = None


class ProvidersResponse(BaseModel):
    providers: list[ProviderStatusOut]
    api_providers: list[ProviderStatusOut] = Field(default_factory=list)


class ApiKeyPutRequest(BaseModel):
    api_key: str = Field(..., min_length=8, max_length=512)


class ApiKeyStatusResponse(BaseModel):
    provider: ProviderId
    configured: bool
    key_hint: str | None = None


class ProviderTestRequest(BaseModel):
    api_key: str | None = None


class ProviderTestResponse(BaseModel):
    ok: bool
    provider: ProviderId
    latency_ms: int = 0
    message: str = ""


class ObsidianSyncResponse(BaseModel):
    synced: bool
    target_dir: str | None = None
    files: list[str] = Field(default_factory=list)
    reason: str | None = None


# ── V3: Attempts Ledger, Spaced Repetition & Local Code Runner ───────────────

TaskKind = Literal[
    "quiz",
    "checkpoint",
    "code_drill",
    "predict_output",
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
    question_title: str = ""
    question_text: str = ""
    question_language: str = ""
    quiz_options: list[str] = Field(default_factory=list)
    correct_answer: str = ""
    quiz_explanation: str = ""
    tutor_feedback: str = ""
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
    question_title: str = ""
    question_text: str = ""
    question_language: str = ""
    quiz_options: list[str] = Field(default_factory=list)
    correct_answer: str = ""
    quiz_explanation: str = ""
    tutor_feedback: str = ""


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


# ── V4: Course Builder (crawler → chunks → BM25 → grounded course) ──────────

SourceCategory = Literal["product", "culture", "glossary", "faq", "other"]


class CourseDiscoverRequest(BaseModel):
    root_url: str = Field(..., min_length=4, max_length=2048)
    max_urls: int = Field(default=30, ge=1, le=100)


class CoursePageHint(BaseModel):
    url: str
    title_hint: str = ""
    category_hint: Literal["product", "culture"] = "product"


class CourseDiscoverResponse(BaseModel):
    root_url: str
    pages: list[CoursePageHint] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class CourseSkippedSource(BaseModel):
    url: str = ""
    filename: str = ""
    reason: str = ""


class CourseOutlineSubtopic(BaseModel):
    title: str
    chunk_id: str = ""
    quote: str = ""


class CourseOutlineModule(BaseModel):
    id: str
    title: str
    objective: str = ""
    category: Literal["product", "culture"] = "product"
    profile: DomainProfileId = "platform_course"
    subtopics: list[CourseOutlineSubtopic] = Field(default_factory=list)


class CourseDocumentPayload(BaseModel):
    filename: str = Field(..., min_length=1, max_length=260)
    content: str = Field(default="", max_length=500_000)
    content_base64: str | None = Field(default=None, max_length=4_000_000)


class CourseBuildRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    audience: str = Field(default="", max_length=300)
    product_urls: list[str] = Field(default_factory=list, max_length=100)
    culture_urls: list[str] = Field(default_factory=list, max_length=100)
    product_docs: list[CourseDocumentPayload] = Field(default_factory=list, max_length=100)
    culture_docs: list[CourseDocumentPayload] = Field(default_factory=list, max_length=100)
    outline_override: list[CourseOutlineModule] | None = None
    use_ai_outline: bool = False
    provider: ProviderId | None = None
    model: str | None = None


class CourseOutlinePreviewResponse(BaseModel):
    title: str
    modules: list[CourseOutlineModule] = Field(default_factory=list)
    skipped: list[CourseSkippedSource] = Field(default_factory=list)
    chunks_count: int = 0
    mode: str = "deterministic_grounded"


class CourseBuildResponse(BaseModel):
    study: StudyDetail
    evidence_report: dict[str, Any] = Field(default_factory=dict)
    chunks_count: int = 0
    skipped: list[CourseSkippedSource] = Field(default_factory=list)


class CourseImportRequest(BaseModel):
    filename: str = Field(default="course.estudoshub.zip", max_length=260)
    data_base64: str = Field(..., min_length=4, max_length=40_000_000)


class CourseImportResponse(BaseModel):
    study: StudyDetail
    imported_files: int = 0


# ── V5: Module Coding Challenges (Arena / Desafio do Módulo) ────────────────

ChallengeDifficulty = Literal["easy", "medium", "hard"]
ChallengeProblemStatus = Literal["locked", "available", "solved"]
ModuleChallengeStatus = Literal["locked", "available", "in_progress", "completed", "skipped"]


class ChallengeExample(BaseModel):
    input: str
    output: str
    explanation: str = ""


class ChallengeTestCase(BaseModel):
    id: str
    name: str
    input_display: str
    expected_display: str
    stdin: str = ""
    expected_stdout: str = ""
    hidden: bool = False


class ChallengeAttemptFeedback(BaseModel):
    attempt_number: int
    submitted_at: str
    code: str
    passed_all: bool
    passed_count: int
    total_count: int
    stdout: str = ""
    stderr: str = ""
    ai_feedback: str = ""
    test_results: list[CodeTestResult] = Field(default_factory=list)


class ChallengeProblem(BaseModel):
    id: str
    difficulty: ChallengeDifficulty
    title: str
    statement: str
    examples: list[ChallengeExample] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    hints: list[str] = Field(default_factory=list)
    language: RunnerLanguage = "python"
    starter_code: str = ""
    test_cases: list[ChallengeTestCase] = Field(default_factory=list)
    test_harness: str = ""
    status: ChallengeProblemStatus = "locked"
    user_code: str = ""
    hints_revealed: int = 0
    attempts: list[ChallengeAttemptFeedback] = Field(default_factory=list)


class ModuleChallengeSummary(BaseModel):
    item_id: str
    eligible: bool = True
    status: ModuleChallengeStatus = "locked"
    solved_count: int = 0
    total_count: int = 3
    problems_status: list[ChallengeProblemStatus] = Field(
        default_factory=lambda: ["locked", "locked", "locked"]
    )
    skipped: bool = False
    generated: bool = False


class ModuleChallengeSet(BaseModel):
    study_slug: str
    item_id: str
    item_title: str
    language: RunnerLanguage
    status: ModuleChallengeStatus
    skipped: bool = False
    generated_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    problems: list[ChallengeProblem] = Field(default_factory=list)


class ChallengeGenerateRequest(BaseModel):
    provider: ProviderId | None = None
    model: str | None = None
    effort: EffortLevel = "medium"
    language: RunnerLanguage | None = None
    force_regenerate: bool = False


class ChallengeRunRequest(BaseModel):
    code: str = Field(..., max_length=100_000)
    language: RunnerLanguage | None = None
    mode: Literal["run", "submit"] = "run"
    provider: ProviderId | None = None
    model: str | None = None
    effort: EffortLevel = "medium"


class ChallengeRunResponse(BaseModel):
    mode: Literal["run", "submit"]
    executed: bool
    passed_all: bool
    passed_count: int
    total_count: int
    hidden_failed: int = 0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    duration_ms: int = 0
    test_results: list[CodeTestResult] = Field(default_factory=list)
    ai_feedback: str = ""
    problem_status: ChallengeProblemStatus = "available"
    challenge_status: ModuleChallengeStatus = "in_progress"
    unlocked_next_difficulty: ChallengeDifficulty | None = None
    unlocked_next_module: dict[str, Any] | None = None
    challenge_set: ModuleChallengeSet


class ChallengeHintResponse(BaseModel):
    problem_id: str
    hints_revealed: int
    hint_text: str
    total_hints: int


class ChallengeSaveDraftRequest(BaseModel):
    code: str = Field(..., max_length=100_000)


# ── V6: LearnedCards, Cheatsheet & Subitem Micro-Drills ───────────────────────

LearnedCardSource = Literal["takeaway_block", "drill_pass", "fallback", "manual"]


class LearnedCard(BaseModel):
    id: str
    subitem_id: str
    step_id: str
    concept: str
    one_liner: str
    mental_model: str = ""
    example: str = ""
    example_language: str = ""
    gotcha: str = ""
    tags: list[str] = Field(default_factory=list)
    source: LearnedCardSource = "takeaway_block"
    mastered_at: str = ""
    evidence_attempt_ids: list[str] = Field(default_factory=list)


class CheatsheetSubtopic(BaseModel):
    subitem_id: str
    title: str
    status: str
    cards: list[LearnedCard] = Field(default_factory=list)


class CheatsheetModule(BaseModel):
    step_id: str
    title: str
    status: str
    mastered_count: int = 0
    total_count: int = 0
    subtopics: list[CheatsheetSubtopic] = Field(default_factory=list)


class StudyCheatsheetResponse(BaseModel):
    study_slug: str
    study_title: str
    domain_profile: str
    total_cards: int = 0
    mastered_subtopics: int = 0
    total_subtopics: int = 0
    generated_at: str = ""
    modules: list[CheatsheetModule] = Field(default_factory=list)


class SubitemDrillRunRequest(BaseModel):
    task_id: str = Field(default="micro-drill", max_length=64)
    title: str = Field(default="", max_length=200)
    kind: str = Field(default="code_drill", max_length=40)
    language: RunnerLanguage
    code: str = Field(..., min_length=1, max_length=20_000)
    tests: list[CodeTestCase] = Field(default_factory=list, max_length=20)
    auto_advance: bool = True


class SubitemDrillRunResponse(BaseModel):
    executed: bool
    language: RunnerLanguage
    passed_all: bool
    passed_count: int = 0
    total_count: int = 0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    duration_ms: int = 0
    error: str | None = ""
    test_results: list[CodeTestResult] = Field(default_factory=list)
    attempt_id: str = ""
    auto_mastered: bool = False
    completed_subitem: dict[str, Any] | None = None
    unlocked_subitem: dict[str, Any] | None = None
    unlocked_challenge: dict[str, Any] | None = None
