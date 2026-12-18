import type {
  AiStage,
  ApiKeyStatusResponse,
  AttemptCreateRequest,
  AttemptRecord,
  ChallengeGenerateRequest,
  ChallengeHintResponse,
  ChallengeRunRequest,
  ChallengeRunResponse,
  CodeRunRequest,
  CodeRunResponse,
  CompletedSubitemInfo,
  CourseBuildRequest,
  CourseBuildResponse,
  CourseDiscoverResponse,
  CourseImportResponse,
  CourseOutlinePreviewResponse,
  CreateStudyRequest,
  DomainProfile,
  DomainProfileId,
  ImageAttachment,
  KnowledgeGraph,
  MemoryObserveResponse,
  ModelOption,
  ModuleChallengeSet,
  ObsidianSyncResponse,
  ProgressionMode,
  PromptPreviewRequest,
  PromptPreviewResponse,
  ProviderId,
  ProviderStatus,
  ProviderTestResponse,
  ResearchMode,
  ReviewCompleteRequest,
  ReviewQueueResponse,
  ReviewSnoozeRequest,
  RoadmapStatus,
  RoadmapSubitemPatchRequest,
  RunnerCapabilitiesResponse,
  SessionRecord,
  SessionSummaryResponse,
  SourceKind,
  SourceRecord,
  StepNotebook,
  StreamChatRequest,
  StreamSideChatRequest,
  StudyCheatsheetResponse,
  StudyDetail,
  StudyKind,
  StudySummary,
  SubguideCreateRequest,
  SubitemDrillRunRequest,
  SubitemDrillRunResponse,
  SubitemPlacementResponse,
  SubitemSessionResponse,
  TutorConfig,
  UnlockedChallengeInfo,
  UnlockedSubitemInfo,
} from "../types/contracts";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function extractErrorDetail(
  body: { detail?: unknown; message?: string },
  fallback: string
): string {
  if (typeof body.detail === "string" && body.detail.trim()) {
    return body.detail;
  }
  if (Array.isArray(body.detail)) {
    const msgs = body.detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          const msg = (item as { msg?: unknown }).msg;
          if (typeof msg === "string" && msg.trim()) return msg;
        }
        return "";
      })
      .filter(Boolean);
    if (msgs.length > 0) {
      return msgs.join("; ");
    }
  } else if (body.detail && typeof body.detail === "object") {
    try {
      return JSON.stringify(body.detail);
    } catch {
      // ignore
    }
  }
  if (typeof body.message === "string" && body.message.trim()) {
    return body.message;
  }
  return fallback;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    const raw = await res.text().catch(() => "");
    if (raw) {
      try {
        const body = JSON.parse(raw) as { detail?: unknown; message?: string };
        detail = extractErrorDetail(body, raw);
      } catch {
        detail = raw;
      }
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export async function getHealth(): Promise<{ ok: boolean; version: string }> {
  return requestJson("/api/health");
}

export async function getProviders(): Promise<{ providers: ProviderStatus[] }> {
  const data = await requestJson<{
    providers?: ProviderStatus[];
    api_providers?: ProviderStatus[];
  }>("/api/providers");
  const cli = (data.providers ?? []).map((p) => ({
    ...p,
    transport: p.transport ?? ("cli" as const),
  }));
  const api = (data.api_providers ?? []).map((p) => ({
    ...p,
    transport: p.transport ?? ("api" as const),
  }));
  const seen = new Set(cli.map((p) => p.provider));
  return { providers: [...cli, ...api.filter((p) => !seen.has(p.provider))] };
}

export async function saveProviderApiKey(
  providerId: ProviderId,
  apiKey: string
): Promise<ApiKeyStatusResponse> {
  return requestJson(`/api/providers/${encodeURIComponent(providerId)}/key`, {
    method: "PUT",
    body: JSON.stringify({ api_key: apiKey }),
  });
}

export async function deleteProviderApiKey(
  providerId: ProviderId
): Promise<ApiKeyStatusResponse> {
  return requestJson(`/api/providers/${encodeURIComponent(providerId)}/key`, {
    method: "DELETE",
  });
}

export async function testProviderConnection(
  providerId: ProviderId,
  apiKey?: string
): Promise<ProviderTestResponse> {
  return requestJson(`/api/providers/${encodeURIComponent(providerId)}/test`, {
    method: "POST",
    body: JSON.stringify(apiKey ? { api_key: apiKey } : {}),
  });
}

export async function getProviderModels(
  providerId: ProviderId
): Promise<{ provider: ProviderId; models: ModelOption[] }> {
  return requestJson(`/api/providers/${encodeURIComponent(providerId)}/models`);
}

export async function getConfig(): Promise<TutorConfig> {
  return requestJson("/api/config");
}

export async function saveConfig(config: TutorConfig): Promise<TutorConfig> {
  return requestJson("/api/config", {
    method: "PUT",
    body: JSON.stringify(config),
  });
}

export async function listStudies(): Promise<{ studies: StudySummary[] }> {
  return requestJson("/api/studies");
}

export async function createStudy(payload: CreateStudyRequest): Promise<StudyDetail> {
  return requestJson("/api/studies", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getStudy(slug: string): Promise<StudyDetail> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}`);
}

export async function deleteStudy(slug: string): Promise<{ ok: boolean }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}`, {
    method: "DELETE",
  });
}

export async function readSourceFile(
  slug: string,
  filePath: string
): Promise<{ path: string; content: string }> {
  const safePath = filePath
    .split("/")
    .map((seg) => encodeURIComponent(seg))
    .join("/");
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/files/${safePath}`);
}

export async function updateRoadmapItem(
  slug: string,
  itemId: string,
  patch: { status?: RoadmapStatus; active?: boolean; active_subitem_id?: string | null }
): Promise<StudyDetail> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/roadmap/${encodeURIComponent(itemId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(patch),
    }
  );
}

export async function patchRoadmapSubitem(
  slug: string,
  itemId: string,
  subitemId: string,
  patch: RoadmapSubitemPatchRequest
): Promise<StudyDetail> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/roadmap/${encodeURIComponent(itemId)}/subitems/${encodeURIComponent(subitemId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(patch),
    }
  );
}

export async function createStepSubguide(
  slug: string,
  itemId: string,
  req: SubguideCreateRequest
): Promise<StudyDetail> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/roadmap/${encodeURIComponent(itemId)}/subguide`,
    {
      method: "POST",
      body: JSON.stringify(req),
    }
  );
}

export async function saveRoadmapMd(slug: string, content: string): Promise<StudyDetail> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/roadmap`, {
    method: "PUT",
    body: JSON.stringify({ content }),
  });
}

export async function saveMemoryMd(
  slug: string,
  content: string
): Promise<{ memory_md: string }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/memory`, {
    method: "PUT",
    body: JSON.stringify({ content }),
  });
}

export async function saveNotesMd(
  slug: string,
  content: string
): Promise<{ notes_md: string }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/notes`, {
    method: "PUT",
    body: JSON.stringify({ content }),
  });
}

export async function syncObsidian(slug: string): Promise<ObsidianSyncResponse> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/obsidian-sync`, {
    method: "POST",
  });
}

export async function observeMemory(slug: string): Promise<MemoryObserveResponse> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/memory/observe`, {
    method: "POST",
  });
}

export async function previewPrompt(
  payload: PromptPreviewRequest
): Promise<PromptPreviewResponse> {
  return requestJson("/api/prompt/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getSession(
  slug: string,
  sessionId = "default"
): Promise<SessionRecord> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/sessions/${encodeURIComponent(sessionId)}`
  );
}

// ─── Domínios (v2) ───────────────────────────────────────────────────────────

export async function getDomains(): Promise<{ domains: DomainProfile[] }> {
  return requestJson("/api/domains");
}

export async function suggestDomain(payload: {
  title: string;
  topic_description?: string;
  kind: StudyKind;
}): Promise<{ suggested: DomainProfileId; reason: string }> {
  return requestJson("/api/domains/suggest", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ─── Fontes & Pesquisa Web (v2) ──────────────────────────────────────────────

export async function listSources(
  slug: string
): Promise<{ sources: SourceRecord[]; research_mode: ResearchMode }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/sources`);
}

export async function addSource(
  slug: string,
  payload: {
    kind: Extract<SourceKind, "youtube" | "url" | "local_file">;
    url?: string;
    local_path?: string;
    step_id?: string | null;
  }
): Promise<{ source: SourceRecord }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/sources`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function deleteSource(
  slug: string,
  sourceId: string
): Promise<{ ok: boolean }> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/sources/${encodeURIComponent(sourceId)}`,
    { method: "DELETE" }
  );
}

export async function researchStudy(
  slug: string,
  payload: { query: string; step_id?: string | null; max_results?: number }
): Promise<{ ok: boolean; sources: SourceRecord[]; error: string | null }> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/research`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ─── Caderno por Passo & Grafo (v2) ──────────────────────────────────────────

export async function getStepNotebook(
  slug: string,
  itemId: string
): Promise<StepNotebook> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/steps/${encodeURIComponent(itemId)}`
  );
}

export async function saveStepNotebook(
  slug: string,
  itemId: string,
  content: string
): Promise<StepNotebook> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/steps/${encodeURIComponent(itemId)}`,
    {
      method: "PUT",
      body: JSON.stringify({ content }),
    }
  );
}

export async function getKnowledgeGraph(slug: string): Promise<KnowledgeGraph> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/graph`);
}

export async function uploadAttachment(
  slug: string,
  file: File
): Promise<ImageAttachment> {
  const dataBase64 = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Não foi possível ler a imagem."));
    reader.readAsDataURL(file);
  });
  return requestJson<ImageAttachment>(
    `/api/studies/${encodeURIComponent(slug)}/attachments`,
    {
      method: "POST",
      body: JSON.stringify({
        filename: file.name || "imagem.png",
        mime_type: file.type || "image/png",
        data_base64: dataBase64,
      }),
    }
  );
}

export interface StreamDonePayload {
  message_id: string;
  full_text: string;
  ai_stage?: AiStage;
  active_subitem_id?: string | null;
  notebook_updated?: boolean;
  eval_applied?: boolean;
  due_reviews_count?: number;
  completed_subitem?: CompletedSubitemInfo | null;
  unlocked_subitem?: UnlockedSubitemInfo | null;
  unlocked_challenge?: UnlockedChallengeInfo | null;
}

export interface StreamHandlers {
  onToken?: (text: string) => void;
  onStage?: (stage: AiStage) => void;
  onDone?: (payload: StreamDonePayload) => void;
  onError?: (message: string) => void;
}

async function consumeSse(
  url: string,
  body: unknown,
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    const raw = await res.text().catch(() => "");
    if (raw) {
      try {
        const json = JSON.parse(raw) as { detail?: unknown; message?: string };
        detail = extractErrorDetail(json, raw);
      } catch {
        detail = raw;
      }
    }
    throw new ApiError(res.status, detail);
  }

  if (!res.body) {
    throw new Error("Stream sem corpo de resposta.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processFrame = (frame: string) => {
    let eventName = "message";
    const dataLines: string[] = [];

    for (const rawLine of frame.split("\n")) {
      const line = rawLine.replace(/\r$/, "");
      if (!line || line.startsWith(":")) continue;
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(rawData) as Record<string, unknown>;
    } catch {
      if (eventName === "token") handlers.onToken?.(rawData);
      return;
    }

    if (eventName === "token" && typeof parsed.text === "string") {
      handlers.onToken?.(parsed.text);
    } else if (eventName === "stage" && typeof parsed.stage === "string") {
      handlers.onStage?.(parsed.stage as AiStage);
    } else if (eventName === "done") {
      handlers.onDone?.({
        message_id: String(parsed.message_id ?? ""),
        full_text: String(parsed.full_text ?? ""),
        ai_stage: typeof parsed.ai_stage === "string" ? (parsed.ai_stage as AiStage) : undefined,
        active_subitem_id:
          typeof parsed.active_subitem_id === "string"
            ? parsed.active_subitem_id
            : parsed.active_subitem_id === null
            ? null
            : undefined,
        notebook_updated:
          typeof parsed.notebook_updated === "boolean" ? parsed.notebook_updated : undefined,
        eval_applied:
          typeof parsed.eval_applied === "boolean" ? parsed.eval_applied : undefined,
        due_reviews_count:
          typeof parsed.due_reviews_count === "number" ? parsed.due_reviews_count : undefined,
        completed_subitem:
          parsed.completed_subitem && typeof parsed.completed_subitem === "object"
            ? (parsed.completed_subitem as CompletedSubitemInfo)
            : null,
        unlocked_subitem:
          parsed.unlocked_subitem && typeof parsed.unlocked_subitem === "object"
            ? (parsed.unlocked_subitem as UnlockedSubitemInfo)
            : null,
      });
    } else if (eventName === "error") {
      handlers.onError?.(String(parsed.message ?? "Erro no streaming"));
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      processFrame(frame);
    }
  }

  if (buffer.trim()) {
    processFrame(buffer);
  }
}

export async function streamChat(
  slug: string,
  sessionId: string,
  payload: StreamChatRequest,
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const url = `/api/studies/${encodeURIComponent(slug)}/sessions/${encodeURIComponent(
    sessionId
  )}/stream`;
  return consumeSse(url, payload, handlers, signal);
}

export async function streamSideChat(
  slug: string,
  sessionId: string,
  payload: StreamSideChatRequest,
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const url = `/api/studies/${encodeURIComponent(slug)}/sessions/${encodeURIComponent(
    sessionId
  )}/side-chat/stream`;
  return consumeSse(url, payload, handlers, signal);
}

// ─── v3: Tentativas, Revisão Espaçada & Sandbox ─────────────────────────────

export async function listAttempts(
  slug: string,
  itemId?: string | null
): Promise<AttemptRecord[]> {
  const qs = itemId ? `?item_id=${encodeURIComponent(itemId)}` : "";
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/attempts${qs}`);
}

export async function createAttempt(
  slug: string,
  payload: AttemptCreateRequest
): Promise<AttemptRecord> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/attempts`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getReviewQueue(slug: string): Promise<ReviewQueueResponse> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/reviews`);
}

export async function completeReview(
  slug: string,
  reviewId: string,
  payload: ReviewCompleteRequest
): Promise<ReviewQueueResponse> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/reviews/${encodeURIComponent(reviewId)}/complete`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function snoozeReview(
  slug: string,
  reviewId: string,
  payload: ReviewSnoozeRequest = { days: 1 }
): Promise<ReviewQueueResponse> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/reviews/${encodeURIComponent(reviewId)}/snooze`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}

export async function getSessionSummary(slug: string): Promise<SessionSummaryResponse> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/session-summary`);
}

export async function getRunnerCapabilities(): Promise<RunnerCapabilitiesResponse> {
  return requestJson("/api/runner/capabilities");
}

export async function runCodeSandbox(payload: CodeRunRequest): Promise<CodeRunResponse> {
  return requestJson("/api/runner/execute", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ─── v4: Trava Progressiva & Sessões Isoladas por Subtópico ──────────────────

export async function getSubitemSession(
  slug: string,
  subitemId: string
): Promise<SubitemSessionResponse> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/subitems/${encodeURIComponent(subitemId)}/session`
  );
}

export async function patchProgressionMode(
  slug: string,
  progressionMode: ProgressionMode
): Promise<StudyDetail> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/progression-mode`, {
    method: "PATCH",
    body: JSON.stringify({ progression_mode: progressionMode }),
  });
}

export async function passSubitemPlacement(
  slug: string,
  subitemId: string,
  payload: { evidence_summary?: string; score_note?: string } = {}
): Promise<SubitemPlacementResponse> {
  const res = await requestJson<SubitemPlacementResponse | StudyDetail>(
    `/api/studies/${encodeURIComponent(slug)}/subitems/${encodeURIComponent(subitemId)}/placement-pass`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
  if ("study" in res && res.study) {
    return res;
  }
  return { study: res as StudyDetail, completed_subitem: null, unlocked_subitem: null };
}

// ─── v4: MVP Criador de Cursos & Export/Import .estudoshub.zip ───────────────

export async function discoverCoursePages(
  rootUrl: string,
  maxUrls = 30
): Promise<CourseDiscoverResponse> {
  return requestJson("/api/courses/discover", {
    method: "POST",
    body: JSON.stringify({ root_url: rootUrl, max_urls: maxUrls }),
  });
}

export async function previewCourseOutline(
  payload: CourseBuildRequest
): Promise<CourseOutlinePreviewResponse> {
  return requestJson("/api/courses/outline", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function buildCourse(
  payload: CourseBuildRequest
): Promise<CourseBuildResponse> {
  return requestJson("/api/courses/build", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function importCourseZip(
  filename: string,
  dataBase64: string
): Promise<CourseImportResponse> {
  return requestJson("/api/courses/import", {
    method: "POST",
    body: JSON.stringify({ filename, data_base64: dataBase64 }),
  });
}

export function getExportCourseUrl(slug: string): string {
  return `/api/studies/${encodeURIComponent(slug)}/export-course`;
}

// ─── v5: Desafio do Módulo (Arena estilo LeetCode) ──────────────────────────

function challengeBase(slug: string, itemId: string): string {
  return `/api/studies/${encodeURIComponent(slug)}/challenges/${encodeURIComponent(itemId)}`;
}

export async function getModuleChallenge(
  slug: string,
  itemId: string
): Promise<ModuleChallengeSet | null> {
  try {
    return await requestJson<ModuleChallengeSet>(challengeBase(slug, itemId));
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export async function generateModuleChallenge(
  slug: string,
  itemId: string,
  body: ChallengeGenerateRequest = {}
): Promise<ModuleChallengeSet> {
  return requestJson(`${challengeBase(slug, itemId)}/generate`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function runChallengeProblem(
  slug: string,
  itemId: string,
  problemId: string,
  body: ChallengeRunRequest
): Promise<ChallengeRunResponse> {
  return requestJson(
    `${challengeBase(slug, itemId)}/problems/${encodeURIComponent(problemId)}/run`,
    {
      method: "POST",
      body: JSON.stringify(body),
    }
  );
}

export async function revealChallengeHint(
  slug: string,
  itemId: string,
  problemId: string
): Promise<ChallengeHintResponse> {
  return requestJson(
    `${challengeBase(slug, itemId)}/problems/${encodeURIComponent(problemId)}/hint`,
    { method: "POST", body: JSON.stringify({}) }
  );
}

export async function saveChallengeDraft(
  slug: string,
  itemId: string,
  problemId: string,
  code: string
): Promise<ModuleChallengeSet> {
  return requestJson(
    `${challengeBase(slug, itemId)}/problems/${encodeURIComponent(problemId)}/draft`,
    {
      method: "PUT",
      body: JSON.stringify({ code }),
    }
  );
}

export async function skipModuleChallenge(
  slug: string,
  itemId: string
): Promise<{
  challenge_set: ModuleChallengeSet;
  unlocked_next_module?: UnlockedSubitemInfo | null;
}> {
  return requestJson(`${challengeBase(slug, itemId)}/skip`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

// ─── v6: Cheatsheet ("Cola do Estudo") & Subitem Micro-Drills ───────────────

export async function getStudyCheatsheet(slug: string): Promise<StudyCheatsheetResponse> {
  return requestJson(`/api/studies/${encodeURIComponent(slug)}/cheatsheet`);
}

export async function runSubitemDrill(
  slug: string,
  subitemId: string,
  payload: SubitemDrillRunRequest
): Promise<SubitemDrillRunResponse> {
  return requestJson(
    `/api/studies/${encodeURIComponent(slug)}/subitems/${encodeURIComponent(subitemId)}/drill/run`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}
