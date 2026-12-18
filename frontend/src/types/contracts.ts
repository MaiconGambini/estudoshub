export type ProviderId =
  | "claude"
  | "codex"
  | "opencode"
  | "antigravity"
  | "anthropic_api"
  | "openai_api"
  | "gemini_api"
  | "openrouter_api"
  | "deepseek_api";
export type ProviderTransport = "cli" | "api";
export type EffortLevel =
  | "none"
  | "minimal"
  | "low"
  | "medium"
  | "high"
  | "xhigh"
  | "max"
  | "ultra";
export type RoadmapStatus = "not_seen" | "studying" | "practicing" | "mastered";
export type AiStage = "probing" | "explaining" | "practicing";
export type StudyKind = "local_repo" | "free_topic" | "course";
export type StatusOrigin = "manual" | "observed" | "initial";

export type DomainProfileId =
  | "programming"
  | "languages"
  | "math_science"
  | "business_law_finance"
  | "skill_performance"
  | "platform_course"
  | "corporate_onboarding"
  | "general";

export type ProgressionMode = "linear_strict" | "free";
export type StepRole = "setup" | "intro" | "core" | "bridge" | "capstone";
export type SubitemLockState = "locked" | "available" | "in_progress" | "mastered";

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
  effort_levels?: EffortLevel[];
}

export interface ProviderStatus {
  provider: ProviderId;
  label: string;
  available: boolean;
  executable: string | null;
  reason?: string | null;
  transport?: ProviderTransport;
  billing_note?: string;
  configured?: boolean;
  key_hint?: string | null;
  models: ModelOption[];
}

export interface ApiKeyStatusResponse {
  provider: ProviderId;
  configured: boolean;
  key_hint?: string | null;
}

export interface ProviderTestResponse {
  ok: boolean;
  provider: ProviderId;
  latency_ms: number;
  message: string;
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
  lock_state?: SubitemLockState;
  lock_reason?: string;
  session_id?: string;
}

export interface RoadmapItem {
  id: string;
  title: string;
  status: RoadmapStatus;
  role?: StepRole;
  module_profile?: DomainProfileId | null;
  files: string[];
  subitems?: RoadmapSubitem[];
  challenge_summary?: ModuleChallengeSummary | null;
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
  one_liner?: string;
  mental_model?: string;
  example?: string;
  example_language?: string;
  gotcha?: string;
  tags?: string[];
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
  progression_mode?: ProgressionMode;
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
  progression_mode?: ProgressionMode;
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
  item_id?: string | null;
  subitem_id?: string | null;
  carryover_summary?: string;
  messages: ChatMessage[];
  side_messages: SideMessage[];
}

export interface SubitemSessionResponse {
  session: SessionRecord;
  item_id: string;
  subitem_id: string;
  carryover_summary: string;
  lock_state: SubitemLockState;
}

export interface CompletedSubitemInfo {
  id: string;
  title: string;
  item_id: string;
}

export interface UnlockedSubitemInfo {
  id: string;
  title: string;
  item_id: string;
  session_id?: string;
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
  | "code_drill"
  | "debug_drill"
  | "predict_output"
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
  question_title?: string;
  question_text?: string;
  question_language?: string;
  quiz_options?: string[];
  correct_answer?: string;
  quiz_explanation?: string;
  tutor_feedback?: string;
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
  question_title?: string;
  question_text?: string;
  question_language?: string;
  quiz_options?: string[];
  correct_answer?: string;
  quiz_explanation?: string;
  tutor_feedback?: string;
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

// ─── v6: LearnedCards, Cheatsheet ("Cola do Estudo") & Subitem Drills ────────

export interface LearnedCard {
  id: string;
  subitem_id: string;
  step_id: string;
  concept: string;
  one_liner: string;
  mental_model: string;
  example: string;
  example_language: string;
  gotcha: string;
  tags: string[];
  source: "takeaway_block" | "drill_pass" | "fallback" | "manual";
  mastered_at: string;
  evidence_attempt_ids: string[];
}

export interface CheatsheetSubtopic {
  subitem_id: string;
  title: string;
  status: string;
  cards: LearnedCard[];
}

export interface CheatsheetModule {
  step_id: string;
  title: string;
  status: string;
  mastered_count: number;
  total_count: number;
  subtopics: CheatsheetSubtopic[];
}

export interface StudyCheatsheetResponse {
  study_slug: string;
  study_title: string;
  domain_profile: string;
  total_cards: number;
  mastered_subtopics: number;
  total_subtopics: number;
  generated_at: string;
  modules: CheatsheetModule[];
}

export interface SubitemDrillRunRequest {
  task_id?: string;
  title?: string;
  kind?: string;
  language: RunnerLanguage;
  code: string;
  tests: CodeTestCase[];
  auto_advance?: boolean;
}

export interface SubitemDrillRunResponse {
  executed: boolean;
  language: RunnerLanguage;
  passed_all: boolean;
  passed_count: number;
  total_count: number;
  stdout: string;
  stderr: string;
  timed_out: boolean;
  duration_ms: number;
  error: string;
  test_results: CodeTestResult[];
  attempt_id: string;
  auto_mastered: boolean;
  completed_subitem?: { id: string; title: string; item_id: string } | null;
  unlocked_subitem?: { id: string; title: string; item_id: string; session_id: string } | null;
  unlocked_challenge?: { item_id: string; title: string } | null;
}

// ─── v4: MVP Criador de Cursos (Base / Plataforma) & .estudoshub.zip ─────────

export interface CourseDiscoveredPage {
  url: string;
  title_hint: string;
  category_hint: "product" | "culture";
}

export interface CourseDiscoverResponse {
  root_url: string;
  pages: CourseDiscoveredPage[];
  diagnostics?: {
    apex_redirect?: boolean;
    sitemap_urls?: number;
    js_rendered_suspect?: boolean;
    auth_wall_detected?: boolean;
    filtered_noise_count?: number;
    [key: string]: unknown;
  };
}

export interface CourseSkippedSource {
  url?: string;
  filename?: string;
  reason: string;
}

export interface CourseOutlineSubtopic {
  title: string;
  chunk_id?: string;
  quote?: string;
}

export interface CourseOutlineModule {
  id: string;
  title: string;
  objective?: string;
  category: "product" | "culture";
  profile: DomainProfileId;
  subtopics: CourseOutlineSubtopic[];
}

export interface CourseDocInput {
  filename: string;
  content?: string;
  content_base64?: string;
}

export interface CourseBuildRequest {
  title: string;
  audience?: string;
  product_urls?: string[];
  culture_urls?: string[];
  product_docs?: CourseDocInput[];
  culture_docs?: CourseDocInput[];
  outline_override?: CourseOutlineModule[];
  use_ai_outline?: boolean;
  provider?: ProviderId;
  model?: string;
}

export interface CourseOutlinePreviewResponse {
  title: string;
  modules: CourseOutlineModule[];
  skipped: CourseSkippedSource[];
  chunks_count: number;
  mode: string;
}

export interface CourseEvidenceReport {
  verified_count: number;
  rejected_count: number;
  coverage_ratio: number;
}

export interface CourseBuildResponse {
  study: StudyDetail;
  evidence_report: CourseEvidenceReport;
  chunks_count: number;
  skipped?: CourseSkippedSource[];
}

export interface SubitemPlacementResponse {
  study: StudyDetail;
  completed_subitem?: CompletedSubitemInfo | null;
  unlocked_subitem?: UnlockedSubitemInfo | null;
}

export interface CourseImportResponse {
  study: StudyDetail;
  imported_files: number;
}

// ─── v5: Desafio do Módulo (LeetCode-style Arena) ───────────────────────────

export type ChallengeDifficulty = "easy" | "medium" | "hard";
export type ChallengeProblemStatus = "locked" | "available" | "solved";
export type ModuleChallengeStatus =
  | "locked"
  | "available"
  | "in_progress"
  | "completed"
  | "skipped";

export interface ChallengeExample {
  input: string;
  output: string;
  explanation?: string;
}

export interface ChallengeTestCase {
  id: string;
  name: string;
  input_display: string;
  expected_display: string;
  stdin?: string;
  expected_stdout?: string;
  hidden: boolean;
}

export interface ChallengeAttemptFeedback {
  attempt_number: number;
  submitted_at: string;
  code: string;
  passed_all: boolean;
  passed_count: number;
  total_count: number;
  stdout: string;
  stderr: string;
  ai_feedback: string;
  test_results: CodeTestResult[];
}

export interface ChallengeProblem {
  id: string;
  difficulty: ChallengeDifficulty;
  title: string;
  statement: string;
  examples: ChallengeExample[];
  constraints: string[];
  hints: string[];
  language: RunnerLanguage;
  starter_code: string;
  test_cases: ChallengeTestCase[];
  test_harness?: string;
  status: ChallengeProblemStatus;
  user_code: string;
  hints_revealed: number;
  attempts: ChallengeAttemptFeedback[];
}

export interface ModuleChallengeSummary {
  item_id: string;
  eligible: boolean;
  status: ModuleChallengeStatus;
  solved_count: number;
  total_count: number;
  problems_status: ChallengeProblemStatus[];
  skipped: boolean;
  generated: boolean;
}

export interface ModuleChallengeSet {
  study_slug: string;
  item_id: string;
  item_title: string;
  language: RunnerLanguage;
  status: ModuleChallengeStatus;
  skipped: boolean;
  generated_by?: string;
  created_at?: string;
  updated_at?: string;
  problems: ChallengeProblem[];
}

export interface UnlockedChallengeInfo {
  item_id: string;
  item_title: string;
}

export interface ChallengeGenerateRequest {
  force_regenerate?: boolean;
  provider?: ProviderId | null;
  model?: string | null;
  effort?: EffortLevel;
  language?: RunnerLanguage | null;
}

export interface ChallengeRunRequest {
  code: string;
  language?: RunnerLanguage | null;
  mode?: "run" | "submit";
  provider?: ProviderId | null;
  model?: string | null;
  effort?: EffortLevel;
}

export interface ChallengeRunResponse {
  mode: "run" | "submit";
  executed: boolean;
  passed_all: boolean;
  passed_count: number;
  total_count: number;
  hidden_failed: number;
  stdout: string;
  stderr: string;
  timed_out: boolean;
  duration_ms: number;
  test_results: CodeTestResult[];
  ai_feedback: string;
  problem_status: ChallengeProblemStatus;
  challenge_status: ModuleChallengeStatus;
  unlocked_next_difficulty?: ChallengeDifficulty | null;
  unlocked_next_module?: UnlockedSubitemInfo | null;
  challenge_set: ModuleChallengeSet;
}

export interface ChallengeHintResponse {
  problem_id: string;
  hints_revealed: number;
  hint_text: string;
  total_hints: number;
}
