export type ProviderId = "claude" | "codex" | "opencode" | "antigravity";
export type EffortLevel = "low" | "medium" | "high";
export type RoadmapStatus = "not_seen" | "studying" | "practicing" | "mastered";
export type AiStage = "probing" | "explaining" | "practicing";
export type StudyKind = "local_repo" | "free_topic";
export type StatusOrigin = "manual" | "observed" | "initial";

export type DomainProfileId =
  | "programming"
  | "languages"
  | "math_science"
  | "business_law_finance"
  | "general";

export type ResearchMode = "model_only" | "web_research";
export type SourceKind = "youtube" | "url" | "web_search" | "local_file" | "pdf";

export type ExplanationStyle = "didactic" | "dev" | "first_principles" | "socratic";
export type VoiceTone = "partner" | "objective" | "demanding";
export type StudyPace = "free" | "checkpoints" | "predict_teach_check";
export type QaFormat = "multiple_choice" | "feynman" | "code" | "mixed";

export interface ModelOption {
  id: string;
  label: string;
  provider: ProviderId;
  default_effort: EffortLevel;
  supports_effort: boolean;
}

export interface ProviderStatus {
  provider: ProviderId;
  label: string;
  available: boolean;
  executable: string | null;
  reason?: string | null;
  models: ModelOption[];
}

export interface PromptSnippet {
  id: string;
  label: string;
  instruction: string;
}

export interface DomainProfile {
  id: DomainProfileId;
  label: string;
  description: string;
  snippets: PromptSnippet[];
  probing_guidance: string;
  teaching_guidance: string;
  mastery_criteria: string;
}

export interface CustomPreset {
  id: string;
  label: string;
  explanation_style?: ExplanationStyle;
  voice_tone?: VoiceTone;
  pace?: StudyPace;
  qa_format?: QaFormat;
}

export interface TutorConfig {
  language: string;
  explanation_style: ExplanationStyle;
  voice_tone: VoiceTone;
  pace: StudyPace;
  qa_format: QaFormat;
  primary_provider: ProviderId;
  primary_model: string;
  primary_effort: EffortLevel;
  fast_provider: ProviderId | null;
  fast_model: string | null;
  obsidian_vault_path: string;
  custom_presets: CustomPreset[];
  snippets: PromptSnippet[];
}

export interface RoadmapSubitem {
  id: string;
  title: string;
  status: RoadmapStatus;
}

export interface RoadmapItem {
  id: string;
  title: string;
  status: RoadmapStatus;
  files: string[];
  subitems?: RoadmapSubitem[];
}

export interface RoadmapSubitemPatchRequest {
  status?: RoadmapStatus;
  active?: boolean;
}

export interface SubguideCreateRequest {
  subitems?: string[];
  generate_with_ai?: boolean;
  provider?: ProviderId | null;
  model?: string | null;
  effort?: EffortLevel;
}

export interface StudyCounts {
  total: number;
  mastered: number;
  practicing: number;
  studying: number;
  not_seen: number;
}

export interface StudyFileInfo {
  name: string;
  rel_path: string;
  abs_path: string;
  exists: boolean;
  size_bytes: number;
  updated_at: string;
}

export interface SourceRecord {
  id: string;
  kind: SourceKind;
  title: string;
  url: string;
  local_path: string;
  language: string;
  excerpt: string;
  char_count: number;
  fetched_at: string;
  origin: "user_added" | "web_research";
  step_id: string | null;
}

export interface StepNotebook {
  item_id: string;
  title: string;
  status: RoadmapStatus;
  status_origin: StatusOrigin;
  file_path: string;
  content_md: string;
  evidence_count: number;
  updated_at: string;
}

export interface KnowledgeNode {
  id: string;
  label: string;
  kind: "step" | "subitem" | "concept";
  step_id: string;
  parent_id?: string | null;
  status: RoadmapStatus;
  status_origin: StatusOrigin;
  evidence_count: number;
}

export interface KnowledgeEdge {
  from_id: string;
  to_id: string;
  relation: string;
}

export interface KnowledgeGraph {
  nodes: KnowledgeNode[];
  edges: KnowledgeEdge[];
  file_path: string;
}

export interface StudySummary {
  slug: string;
  title: string;
  kind: StudyKind;
  source_path: string;
  ai_stage: AiStage;
  active_item_id: string | null;
  active_subitem_id?: string | null;
  counts: StudyCounts;
  updated_at: string;
  roadmap_origin?: string;
  domain_profile?: DomainProfileId;
  research_mode?: ResearchMode;
  data_dir?: string;
  due_reviews_count?: number;
  attempts_count?: number;
}

export interface SessionSummary {
  id: string;
  title: string;
  updated_at: string;
}

export interface StudyDetail {
  slug: string;
  title: string;
  kind: StudyKind;
  source_path: string;
  ai_stage: AiStage;
  active_item_id: string | null;
  active_subitem_id?: string | null;
  roadmap_items: RoadmapItem[];
  roadmap_md: string;
  memory_md: string;
  notes_md: string;
  sessions: SessionSummary[];
  roadmap_origin?: string;
  domain_profile?: DomainProfileId;
  research_mode?: ResearchMode;
  data_dir?: string;
  sources_count?: number;
  files_manifest?: StudyFileInfo[];
  preferred_provider?: ProviderId;
  preferred_model?: string;
  preferred_effort?: EffortLevel;
  due_reviews_count?: number;
  attempts_count?: number;
}

export interface CreateStudyRequest {
  title: string;
  kind: StudyKind;
  source_path?: string;
  topic_description?: string;
  domain_profile?: DomainProfileId;
  research_mode?: ResearchMode;
  initial_source_urls?: string[];
  generate_roadmap_with_ai?: boolean;
  provider?: ProviderId;
  model?: string;
  effort?: EffortLevel;
}

export interface ImageAttachment {
  id: string;
  filename: string;
  mime_type: string;
  abs_path?: string;
  url: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  thinking_draft?: string;
  snippets?: string[];
  attachments?: ImageAttachment[];
  provider?: ProviderId;
  model?: string;
  effort?: EffortLevel;
  created_at: string;
}

export interface SideMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: ProviderId;
  model?: string;
  created_at: string;
}

export interface SessionRecord {
  id: string;
  study_slug: string;
  ai_stage: AiStage;
  messages: ChatMessage[];
  side_messages: SideMessage[];
}

export interface PromptPreviewRequest {
  study_slug: string;
  active_item_id?: string | null;
  active_subitem_id?: string | null;
  active_file?: string | null;
  snippet_ids?: string[];
  config_override?: Partial<TutorConfig> | null;
  user_message?: string;
  thinking_draft?: string;
}

export interface PromptPreviewResponse {
  system_prompt: string;
  user_prompt: string;
  estimated_chars: number;
}

export type StreamAction = "chat" | "nudge" | "skip_explain" | "start_session";

export interface StreamChatRequest {
  message: string;
  thinking_draft?: string;
  snippet_ids?: string[];
  attachment_ids?: string[];
  provider: ProviderId;
  model: string;
  effort: EffortLevel;
  active_item_id?: string | null;
  active_subitem_id?: string | null;
  active_file?: string | null;
  action?: StreamAction;
}

export interface StreamSideChatRequest {
  message: string;
  provider: ProviderId;
  model: string;
  effort: EffortLevel;
  quoted_context?: string;
}

export interface ObsidianSyncResponse {
  synced: boolean;
  target_dir?: string;
  files?: string[];
  reason?: string;
}

export interface MemoryObserveResponse {
  memory_md: string;
  notes_md: string;
  observations_added: number;
}

// ─── v3: Tentativas, Revisão Espaçada & Sandbox ─────────────────────────────

export type TaskKind =
  | "quiz"
  | "checkpoint"
  | "code_full"
  | "debug_drill"
  | "parsons"
  | "feynman_rubric"
  | "language_output"
  | "short_answer";

export type AttemptOutcome = "pending" | "correct" | "partial" | "incorrect";

export interface RubricCriterionResult {
  criterion: string;
  met: boolean;
  note?: string;
}

export interface AttemptRecord {
  id: string;
  study_slug: string;
  item_id?: string | null;
  subitem_id?: string | null;
  task_id: string;
  task_kind: TaskKind;
  prompt_summary: string;
  response_text: string;
  thinking_draft: string;
  revision_number: number;
  hints_used: number;
  outcome: AttemptOutcome;
  rubric_results: RubricCriterionResult[];
  runner_passed?: boolean | null;
  confidence?: number | null;
  created_at: string;
}

export interface AttemptCreateRequest {
  item_id?: string | null;
  subitem_id?: string | null;
  task_id?: string;
  task_kind?: TaskKind;
  prompt_summary?: string;
  response_text?: string;
  thinking_draft?: string;
  revision_number?: number;
  hints_used?: number;
  outcome?: AttemptOutcome;
  rubric_results?: RubricCriterionResult[];
  runner_passed?: boolean | null;
  confidence?: number | null;
}

export interface ReviewItem {
  id: string;
  study_slug: string;
  item_id: string;
  subitem_id?: string | null;
  title: string;
  reason: string;
  interval_days: number;
  ease: number;
  repetitions: number;
  due_at: string;
  last_reviewed_at: string;
  last_outcome: AttemptOutcome;
}

export interface ReviewQueueResponse {
  due_count: number;
  total_count: number;
  items: ReviewItem[];
}

export interface ReviewCompleteRequest {
  outcome: Exclude<AttemptOutcome, "pending">;
  hints_used?: number;
}

export interface ReviewSnoozeRequest {
  days?: number;
}

export interface SessionSummaryResponse {
  study_slug: string;
  total_attempts: number;
  independent_correct: number;
  assisted_or_partial: number;
  incorrect_count: number;
  mastered_steps: number;
  due_reviews: number;
  next_review_at?: string | null;
  strong_topics: string[];
  weak_topics: string[];
  recommended_next_action: string;
}

export type RunnerLanguage = "python" | "javascript" | "rust";

export interface RunnerCapability {
  language: RunnerLanguage;
  available: boolean;
  executable?: string | null;
  version?: string | null;
}

export interface RunnerCapabilitiesResponse {
  capabilities: RunnerCapability[];
  sandbox_mode: string;
}

export interface CodeTestCase {
  name?: string;
  stdin?: string;
  expected_stdout?: string;
}

export interface CodeRunRequest {
  language: RunnerLanguage;
  code: string;
  stdin?: string;
  tests?: CodeTestCase[];
}

export interface CodeTestResult {
  name: string;
  passed: boolean;
  stdout: string;
  stderr: string;
  expected_stdout: string;
  timed_out: boolean;
}

export interface CodeRunResponse {
  executed: boolean;
  language: RunnerLanguage;
  passed_all?: boolean | null;
  stdout: string;
  stderr: string;
  exit_code?: number | null;
  timed_out: boolean;
  duration_ms: number;
  test_results: CodeTestResult[];
  error?: string | null;
}
