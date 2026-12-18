import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  createAttempt,
  createStepSubguide,
  getConfig,
  getDomains,
  getExportCourseUrl,
  getProviders,
  getReviewQueue,
  getRunnerCapabilities,
  getSession,
  getStudy,
  getStudyCheatsheet,
  getSubitemSession,
  observeMemory,
  passSubitemPlacement,
  patchProgressionMode,
  patchRoadmapSubitem,
  previewPrompt,
  readSourceFile,
  runCodeSandbox,
  runSubitemDrill,
  saveConfig,
  saveMemoryMd,
  saveNotesMd,
  saveRoadmapMd,
  streamChat,
  streamSideChat,
  syncObsidian,
  updateRoadmapItem,
  uploadAttachment,
} from "../lib/apiClient";
import { shouldShowLessonNextChips } from "../lib/lessonTurn";
import type {
  AiStage,
  ChatMessage,
  CompletedSubitemInfo,
  DomainProfile,
  EffortLevel,
  ExplanationStyle,
  ImageAttachment,
  ProgressionMode,
  PromptPreviewResponse,
  ProviderId,
  ProviderStatus,
  QaFormat,
  ReviewItem,
  ReviewQueueResponse,
  RoadmapItem,
  RoadmapSubitem,
  RunnerCapability,
  SideMessage,
  StreamAction,
  StudyCheatsheetResponse,
  StudyDetail,
  StudyPace,
  SubitemDrillRunRequest,
  SubitemDrillRunResponse,
  TutorConfig,
  UnlockedChallengeInfo,
  UnlockedSubitemInfo,
  VoiceTone,
} from "../types/contracts";
import { EstudosHubLogo } from "../components/EstudosHubLogo";
import { AiConnectionsPanel } from "../components/AiConnectionsPanel";
import { CliSetupAlert } from "../components/CliSetupAlert";
import { ModelSelector } from "../components/ModelSelector";
import { TutorMessageBody } from "../components/TutorMessageBody";
import { IdeCodeEditor } from "../components/IdeCodeEditor";
import { MarkdownRenderer } from "../components/MarkdownRenderer";
import { StepNotebookPanel } from "../components/StepNotebookPanel";
import { KnowledgeGraphPanel } from "../components/KnowledgeGraphPanel";
import { SourcesPanel } from "../components/SourcesPanel";
import { ReviewQueuePanel } from "../components/ReviewQueuePanel";
import { SessionSummaryModal } from "../components/SessionSummaryModal";
import { RoadmapSidebar, stripLeadingIndex } from "../components/RoadmapSidebar";
import { UnlockBannerCard } from "../components/UnlockBannerCard";
import { ModuleChallengeArena } from "../components/ModuleChallengeArena";
import { CheatsheetPanel } from "../components/CheatsheetPanel";
import { PracticalStudioPane } from "../components/PracticalStudioPane";
import type { QuizAnswerPayload } from "../components/QuizCard";
import type { TaskSubmitPayload } from "../components/TaskChallengeCard";

interface StudyRoomViewProps {
  slug: string;
  onBackToHub: () => void;
  onToast: (msg: string) => void;
}

const STAGE_LABEL: Record<AiStage, string> = {
  probing: "Sondando",
  explaining: "Explicando",
  practicing: "Praticando",
};

const EFFORT_LABEL: Record<EffortLevel, string> = {
  none: "Off",
  minimal: "Mín",
  low: "Baixo",
  medium: "Médio",
  high: "Alto",
  xhigh: "X-Alto",
  max: "Máx",
  ultra: "Ultra",
};

// Precision Dark (EstudosHub): cor por estágio do tutor. Lime fica reservado
// para dominado e CTA principal; explicar = estudando (azul).
const STAGE_COLOR: Record<AiStage, string> = {
  probing: "var(--mu, #8d96a3)",
  explaining: "var(--p, #78afff)",
  practicing: "var(--c, #f4be57)",
};

const MONO_FONT = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

const COL_STORAGE_KEY = "extudos.cols";
const DEF_COLS = { l: 300, r: 280 };
const MIN_COL = 280;
const MAX_COL = 460;
const CENTER_MIN = 560;
const SPLIT_W = 6;

function clampStoredWidth(val: unknown, fallback: number, min: number): number {
  if (typeof val !== "number" || !Number.isFinite(val)) return fallback;
  return Math.round(Math.max(min, Math.min(MAX_COL, val)));
}

const STUDIO_SPLIT_STORAGE_KEY = "extudos:studio-split:v1";

function readStoredStudioSplit(): boolean | null {
  try {
    const raw = localStorage.getItem(STUDIO_SPLIT_STORAGE_KEY);
    if (raw === "1" || raw === "true") return true;
    if (raw === "0" || raw === "false") return false;
  } catch {
    // ignore storage errors
  }
  return null;
}

function persistStudioSplit(on: boolean) {
  try {
    localStorage.setItem(STUDIO_SPLIT_STORAGE_KEY, on ? "1" : "0");
  } catch {
    // ignore storage errors
  }
}

type EnrichedQuizPayload = QuizAnswerPayload & {
  taskId?: string;
  quizOptions?: string[];
  correctAnswer?: string;
  quizExplanation?: string;
};

type CheckpointSubmitMeta = {
  prompt?: string;
  title?: string;
  blockId?: string;
  revisionNumber?: number;
  criteria?: string[];
};

function formatMessageTime(iso?: string | null): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

function detectMessageActivityBadge(
  content: string
): { label: string; tone: "drill" | "quiz" | "checkpoint" | "takeaway" } | null {
  if (/:::takeaway\b/i.test(content)) return { label: "★ Resumo-chave", tone: "takeaway" };
  if (/:::task\b/i.test(content)) return { label: "⚡ Exercício", tone: "drill" };
  if (/:::quiz\b/i.test(content)) return { label: "✓ Quiz", tone: "quiz" };
  if (/:::checkpoint\b/i.test(content)) return { label: "✎ Checkpoint", tone: "checkpoint" };
  return null;
}

export function StudyRoomView({ slug, onBackToHub, onToast }: StudyRoomViewProps) {
  const [study, setStudy] = useState<StudyDetail | null>(null);
  const [providers, setProviders] = useState<ProviderStatus[]>([]);
  const [config, setConfig] = useState<TutorConfig | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sideMessages, setSideMessages] = useState<SideMessage[]>([]);
  const [aiStage, setAiStage] = useState<AiStage>("probing");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [cliError, setCliError] = useState<string | null>(null);
  const [recheckingProviders, setRecheckingProviders] = useState(false);

  // Modelo ativo no composer
  const [activeProvider, setActiveProvider] = useState<ProviderId>("claude");
  const [activeModel, setActiveModel] = useState<string>("claude-opus-5-5");
  const [activeEffort, setActiveEffort] = useState<EffortLevel>("medium");

  // Composer principal
  const [inputMsg, setInputMsg] = useState("");
  const [composerCodeMode, setComposerCodeMode] = useState(false);
  const [composerCodeLang, setComposerCodeLang] = useState("rust");
  const [pendingAttachments, setPendingAttachments] = useState<ImageAttachment[]>([]);
  const [uploadingImage, setUploadingImage] = useState(false);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const [selectedSnippets, setSelectedSnippets] = useState<string[]>([]);
  const [domains, setDomains] = useState<DomainProfile[]>([]);
  const [sourcesCount, setSourcesCount] = useState(0);
  const [centerView, setCenterView] = useState<
    "chat" | "notebook" | "graph" | "challenge"
  >("chat");
  const [studioSplit, setStudioSplit] = useState<boolean>(
    () => readStoredStudioSplit() ?? false
  );
  const [activeChallengeItemId, setActiveChallengeItemId] = useState<string | null>(
    null
  );
  const [refreshKey, setRefreshKey] = useState(0);
  const [activeSessionId, setActiveSessionId] = useState<string>("default");
  const [carryoverSummary, setCarryoverSummary] = useState<string | null>(null);
  const [reviewTarget, setReviewTarget] = useState<{
    itemId: string;
    subitemId: string;
    subitemTitle: string;
  } | null>(null);
  const [unlockBanner, setUnlockBanner] = useState<{
    completed: CompletedSubitemInfo;
    unlocked: UnlockedSubitemInfo | null;
    unlockedChallenge: UnlockedChallengeInfo | null;
  } | null>(null);
  const [expandedSteps, setExpandedSteps] = useState<Record<string, boolean>>({});
  const [generatingSubguideFor, setGeneratingSubguideFor] = useState<string | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const chatAbortRef = useRef<AbortController | null>(null);
  const stageScrollRef = useRef<HTMLDivElement>(null);
  const autoStartedRef = useRef(false);
  const composerInputRef = useRef<HTMLTextAreaElement>(null);

  // Colunas & splitters
  const roomRef = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState<{ l: number; r: number }>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(COL_STORAGE_KEY) || "null") as {
        l?: number;
        r?: number;
      } | null;
      if (saved) {
        return {
          l: clampStoredWidth(saved.l, DEF_COLS.l, MIN_COL),
          r: clampStoredWidth(saved.r, DEF_COLS.r, 240),
        };
      }
    } catch {
      // ignore
    }
    return DEF_COLS;
  });
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth < 1100 : false
  );
  const [draggingSide, setDraggingSide] = useState<"l" | "r" | null>(null);

  // Esquerda: roadmap editor e arquivo fonte
  const [editingRoadmap, setEditingRoadmap] = useState(false);
  const [roadmapDraft, setRoadmapDraft] = useState("");
  const [activeFile, setActiveFile] = useState<string | null>(null);
  const [fileModal, setFileModal] = useState<{ path: string; content: string } | null>(
    null
  );

  // Direita: abas, cola (o que aprendi), side-chat, fontes, memória, arquivos e revisões
  const [rightTab, setRightTab] = useState<"cola" | "chat" | "sources" | "memory" | "files" | "reviews">("cola");
  const [cheatsheet, setCheatsheet] = useState<StudyCheatsheetResponse | null>(null);
  const [loadingCheatsheet, setLoadingCheatsheet] = useState(false);
  const [runnerCapabilities, setRunnerCapabilities] = useState<RunnerCapability[]>([]);
  const [reviewQueue, setReviewQueue] = useState<ReviewQueueResponse | null>(null);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [sideInput, setSideInput] = useState("");
  const [sideStreaming, setSideStreaming] = useState(false);
  const [sideStreamText, setSideStreamText] = useState("");
  const sideAbortRef = useRef<AbortController | null>(null);

  const [memoryDraft, setMemoryDraft] = useState("");
  const [memorySaveState, setMemorySaveState] = useState<"saved" | "dirty" | "saving">("saved");
  const [notesDraft, setNotesDraft] = useState("");
  const [notesSaveState, setNotesSaveState] = useState<"saved" | "dirty" | "saving">("saved");
  const [observingMemory, setObservingMemory] = useState(false);
  const [savingMemory, setSavingMemory] = useState(false);
  const [savingNotes, setSavingNotes] = useState(false);
  const [syncingObsidian, setSyncingObsidian] = useState(false);

  // Gaveta Perfil & Modal Prompt & Conexões IA
  const [profileOpen, setProfileOpen] = useState(false);
  const [promptOpen, setPromptOpen] = useState(false);
  const [connectionsOpen, setConnectionsOpen] = useState(false);
  const [promptPreview, setPromptPreview] = useState<PromptPreviewResponse | null>(null);
  const [loadingPrompt, setLoadingPrompt] = useState(false);

  const refreshCheatsheet = useCallback(async (studySlug: string) => {
    setLoadingCheatsheet(true);
    try {
      const data = await getStudyCheatsheet(studySlug);
      setCheatsheet(data);
    } catch {
      // keep previous cheatsheet on transient failure
    } finally {
      setLoadingCheatsheet(false);
    }
  }, []);

  const loadRoom = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [
        studyData,
        sessionData,
        providersData,
        cfgData,
        domainsData,
        runnerData,
        reviewsData,
        cheatsheetData,
      ] = await Promise.all([
        getStudy(slug),
        getSession(slug, "default"),
        getProviders(),
        getConfig(),
        getDomains().catch(() => ({ domains: [] as DomainProfile[] })),
        getRunnerCapabilities().catch(() => ({
          capabilities: [] as RunnerCapability[],
          sandbox_mode: "none",
        })),
        getReviewQueue(slug).catch(() => null),
        getStudyCheatsheet(slug).catch(() => null),
      ]);
      setStudy(studyData);
      if (readStoredStudioSplit() === null) {
        const programmingStudy =
          studyData.domain_profile === "programming" ||
          studyData.kind === "local_repo";
        const autoSplit =
          programmingStudy &&
          typeof window !== "undefined" &&
          window.innerWidth >= 1280;
        setStudioSplit(autoSplit);
        if (autoSplit && typeof window !== "undefined" && window.innerWidth < 1680) {
          setRightCollapsed(true);
        }
      } else if (
        readStoredStudioSplit() === true &&
        typeof window !== "undefined" &&
        window.innerWidth < 1680
      ) {
        setRightCollapsed(true);
      }
      setCheatsheet(cheatsheetData);
      setRoadmapDraft(studyData.roadmap_md);
      setMemoryDraft(studyData.memory_md);
      setMemorySaveState("saved");
      setNotesDraft(studyData.notes_md);
      setNotesSaveState("saved");
      setSourcesCount(studyData.sources_count ?? 0);
      setDomains(domainsData.domains);
      setRunnerCapabilities(runnerData.capabilities);
      setReviewQueue(reviewsData);
      setMessages(sessionData.messages);
      setSideMessages(sessionData.side_messages);
      setActiveSessionId(sessionData.id || "default");
      setCarryoverSummary(sessionData.carryover_summary || null);
      setAiStage(sessionData.ai_stage || studyData.ai_stage);
      if (studyData.active_subitem_id) {
        try {
          const subRes = await getSubitemSession(slug, studyData.active_subitem_id);
          setActiveSessionId(subRes.session.id);
          setMessages(subRes.session.messages);
          setSideMessages(subRes.session.side_messages);
          setCarryoverSummary(subRes.carryover_summary || null);
          setAiStage(subRes.session.ai_stage || studyData.ai_stage);
        } catch {
          // fallback para sessão default se a sessão isolada falhar
        }
      }
      setProviders(providersData.providers);
      setConfig(cfgData);
      const chosenProvider = studyData.preferred_provider ?? cfgData.primary_provider;
      const chosenModel = studyData.preferred_model ?? cfgData.primary_model;
      const chosenEffort = studyData.preferred_effort ?? cfgData.primary_effort;
      setActiveProvider(chosenProvider);
      setActiveModel(chosenModel);
      setActiveEffort(chosenEffort);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Erro ao carregar sala de estudo."
      );
    } finally {
      setLoading(false);
    }
  }, [slug]);

  useEffect(() => {
    void loadRoom();
  }, [loadRoom]);

  // Aborta streams em andamento ao desmontar ou trocar de estudo (LOW-6)
  useEffect(() => {
    return () => {
      chatAbortRef.current?.abort();
      sideAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setProfileOpen(false);
        setPromptOpen(false);
        setConnectionsOpen(false);
        setSummaryOpen(false);
        setFileModal(null);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // Persistência das larguras das colunas
  useEffect(() => {
    try {
      localStorage.setItem(COL_STORAGE_KEY, JSON.stringify(cols));
    } catch {
      // ignore
    }
  }, [cols]);

  // Drag de splitters
  useEffect(() => {
    if (!draggingSide) return;

    const onPointerMove = (e: PointerEvent) => {
      const room = roomRef.current;
      if (!room) return;
      const rect = room.getBoundingClientRect();
      const raw =
        draggingSide === "l" ? e.clientX - rect.left : rect.right - e.clientX;
      const otherW =
        draggingSide === "l"
          ? rightCollapsed
            ? 48
            : cols.r
          : leftCollapsed
          ? 48
          : cols.l;
      const maxByCenter = rect.width - otherW - CENTER_MIN - SPLIT_W * 2;
      const clamped = Math.round(
        Math.max(MIN_COL, Math.min(MAX_COL, Math.min(raw, maxByCenter)))
      );
      setCols((prev) => ({ ...prev, [draggingSide]: clamped }));
    };

    const onPointerUp = () => setDraggingSide(null);

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
    };
  }, [draggingSide, cols.l, cols.r, leftCollapsed, rightCollapsed]);

  const activeItem: RoadmapItem | undefined = useMemo(() => {
    if (!study) return undefined;
    return (
      study.roadmap_items.find((i) => i.id === study.active_item_id) ??
      study.roadmap_items[0]
    );
  }, [study]);

  const challengeItem = useMemo(() => {
    if (!study) return null;
    const target = activeChallengeItemId
      ? study.roadmap_items.find((it) => it.id === activeChallengeItemId)
      : null;
    return target ?? activeItem ?? null;
  }, [study, activeChallengeItemId, activeItem]);

  const challengeModuleNumber = useMemo(() => {
    if (!study || !challengeItem) return undefined;
    const idx = study.roadmap_items.findIndex((it) => it.id === challengeItem.id);
    return idx >= 0 ? idx + 1 : undefined;
  }, [study, challengeItem]);

  const activeSnippets = useMemo(() => {
    const domId = activeItem?.module_profile ?? study?.domain_profile ?? "general";
    const dom = domains.find((d) => d.id === domId);
    if (dom && dom.snippets.length > 0) return dom.snippets;
    return config?.snippets ?? [];
  }, [activeItem?.module_profile, study?.domain_profile, domains, config?.snippets]);

  const activeSubitem = useMemo(() => {
    if (!study?.active_subitem_id) return undefined;
    for (const item of study.roadmap_items) {
      const found = item.subitems?.find((s) => s.id === study.active_subitem_id);
      if (found) return found;
    }
    return undefined;
  }, [study]);

  const scrollToBottom = () => {
    requestAnimationFrame(() => {
      if (stageScrollRef.current) {
        stageScrollRef.current.scrollTop = stageScrollRef.current.scrollHeight;
      }
    });
  };

  const sendMainTurn = async (
    text: string,
    action: StreamAction = "chat",
    extraSnippets?: string[],
    overrideActiveItemId?: string | null,
    thinkingDraftOverride?: string,
    overrideAttachments?: ImageAttachment[],
    overrideSessionId?: string,
    overrideSubitemId?: string | null
  ) => {
    if (!study || isStreaming) return;
    const trimmed = text.trim();
    const usedAttachments = overrideAttachments ?? (action === "chat" ? pendingAttachments : []);
    if (!trimmed && usedAttachments.length === 0 && action === "chat") return;

    const usedSnippets = extraSnippets ?? selectedSnippets;
    const resolvedItemId =
      overrideActiveItemId !== undefined ? overrideActiveItemId : activeItem?.id ?? null;
    const resolvedSessionId = overrideSessionId ?? activeSessionId;
    const resolvedSubitemId =
      overrideSubitemId !== undefined ? overrideSubitemId : study.active_subitem_id ?? null;
    const isAutoStart = action === "start_session" && !trimmed;
    const thinkingValue = thinkingDraftOverride?.trim() || undefined;
    const userMsg: ChatMessage | null = isAutoStart
      ? null
      : {
          id: `local-u-${Date.now()}`,
          role: "user",
          content:
            trimmed ||
            (usedAttachments.length > 0
              ? "Analise a imagem anexada."
              : action === "nudge"
              ? "Só uma dica"
              : "Me explica direto"),
          thinking_draft: thinkingValue,
          snippets: usedSnippets,
          attachments: usedAttachments,
          provider: activeProvider,
          model: activeModel,
          effort: activeEffort,
          created_at: new Date().toISOString(),
        };

    if (userMsg) {
      setMessages((prev) => [...prev, userMsg]);
    }
    if (action === "chat") {
      setInputMsg("");
      setPendingAttachments([]);
    }
    setCliError(null);
    setIsStreaming(true);
    setStreamingText("");
    scrollToBottom();

    const controller = new AbortController();
    chatAbortRef.current = controller;

    let accumulated = "";
    let finalized = false;
    const commitPartialMain = (idPrefix: string) => {
      if (finalized || !accumulated.trim()) return;
      finalized = true;
      setMessages((prev) => [
        ...prev,
        {
          id: `${idPrefix}-${Date.now()}`,
          role: "assistant",
          content: accumulated,
          provider: activeProvider,
          model: activeModel,
          effort: activeEffort,
          created_at: new Date().toISOString(),
        },
      ]);
      setStreamingText("");
    };

    try {
      await streamChat(
        study.slug,
        resolvedSessionId,
        {
          message: userMsg?.content ?? "",
          thinking_draft: userMsg?.thinking_draft ?? "",
          snippet_ids: usedSnippets,
          attachment_ids: usedAttachments.map((a) => a.id),
          provider: activeProvider,
          model: activeModel,
          effort: activeEffort,
          active_item_id: resolvedItemId,
          active_subitem_id: resolvedSubitemId,
          active_file: activeFile,
          action,
        },
        {
          onToken: (tok) => {
            accumulated += tok;
            setStreamingText(accumulated);
            scrollToBottom();
          },
          onStage: (st) => {
            setAiStage(st);
          },
          onDone: (payload) => {
            const finalText = payload.full_text || accumulated;
            if (payload.ai_stage) setAiStage(payload.ai_stage);
            if (!finalized && finalText) {
              finalized = true;
              setMessages((prev) => [
                ...prev,
                {
                  id: payload.message_id || `local-a-${Date.now()}`,
                  role: "assistant",
                  content: finalText,
                  provider: activeProvider,
                  model: activeModel,
                  effort: activeEffort,
                  created_at: new Date().toISOString(),
                },
              ]);
            }
            setStreamingText("");
            void refreshStudyManifest(study.slug);
            void refreshCheatsheet(study.slug);
            void getReviewQueue(study.slug)
              .then(setReviewQueue)
              .catch(() => {});
            setRefreshKey((k) => k + 1);
            if (payload.completed_subitem) {
              setUnlockBanner({
                completed: payload.completed_subitem,
                unlocked: payload.unlocked_subitem ?? null,
                unlockedChallenge: payload.unlocked_challenge ?? null,
              });
              scrollToBottom();
            }
          },
          onError: (errMsg) => {
            commitPartialMain("local-err");
            setCliError(errMsg);
            onToast(errMsg);
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        commitPartialMain("local-abort");
        onToast("Geração interrompida");
      } else {
        commitPartialMain("local-err");
        const msg = err instanceof Error ? err.message : "Erro ao enviar mensagem";
        setCliError(msg);
        onToast(msg);
      }
    } finally {
      setIsStreaming(false);
      setStreamingText("");
      chatAbortRef.current = null;
    }
  };

  const handleRecheckProviders = async () => {
    setRecheckingProviders(true);
    try {
      const res = await getProviders();
      setProviders(res.providers);
      const count = res.providers.filter((p) => p.available).length;
      if (count > 0) setCliError(null);
      onToast(
        count > 0
          ? `${count} CLI(s) detectada(s) no PATH`
          : "Nenhuma CLI detectada no PATH ainda"
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao verificar CLIs");
    } finally {
      setRecheckingProviders(false);
    }
  };

  const handleStopStream = () => {
    chatAbortRef.current?.abort();
  };

  // Auto-inicia sondagem e proposta de roadmap quando abre estudo novo sem roadmap definido
  useEffect(() => {
    if (
      !loading &&
      study &&
      !isStreaming &&
      messages.length === 0 &&
      study.roadmap_items.length === 0 &&
      !autoStartedRef.current
    ) {
      autoStartedRef.current = true;
      void sendMainTurn("", "start_session", []);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, study, messages.length]);

  const handleApproveRoadmapProposal = async (markdownList: string) => {
    if (!study) return;
    const fullMd = `# Roadmap — ${study.title}\n\n${markdownList.trim()}\n`;
    try {
      const updated = await saveRoadmapMd(study.slug, fullMd);
      setStudy(updated);
      setRoadmapDraft(updated.roadmap_md);
      onToast(`Roadmap aprovado (${updated.roadmap_items.length} passos aplicados)`);
      const firstItem = updated.roadmap_items[0];
      const firstLabel = firstItem ? firstItem.title : "passo 01";
      await sendMainTurn(
        `Roadmap aprovado e aplicado! Pode começar pelo primeiro passo: ${firstLabel}.`,
        "chat",
        [],
        firstItem?.id ?? null
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao aplicar roadmap");
    }
  };

  const composerLooksLikeCode =
    inputMsg.includes("\n") &&
    /[{};]|^\s*(fn |def |class |function |const |let |import |SELECT )/m.test(inputMsg);

  const inferredStudyLang = useMemo(() => {
    const hay = `${study?.slug ?? ""} ${study?.title ?? ""}`.toLowerCase();
    if (/\brust\b|cargo/.test(hay)) return "rust";
    if (/\bpython\b|\bpy\b|fastapi|django|pytorch/.test(hay)) return "python";
    if (/\btypescript\b|\bts\b|\breact\b|\bnext/.test(hay)) return "typescript";
    if (/\bjavascript\b|\bnode\b|\bjs\b/.test(hay)) return "javascript";
    if (/\bsql\b|postgres|sqlite/.test(hay)) return "sql";
    if (/\bgolang\b|\bgo\b/.test(hay)) return "go";
    return "rust";
  }, [study?.slug, study?.title]);

  useEffect(() => {
    setComposerCodeLang(inferredStudyLang);
  }, [inferredStudyLang]);

  const formatUserContentForDisplay = (raw: string): { isRich: boolean; markdown: string } => {
    if (raw.includes("```")) {
      return { isRich: true, markdown: raw };
    }
    const lines = raw.trim().split("\n");
    const looksRawCode =
      lines.length >= 2 &&
      /[{};]|^\s*(fn |pub fn |def |class |function |const |let |import |SELECT |impl |struct )/m.test(raw);
    if (looksRawCode) {
      return { isRich: true, markdown: `\`\`\`${inferredStudyLang}\n${raw.trim()}\n\`\`\`` };
    }
    return { isRich: false, markdown: raw };
  };

  const handleAttachFiles = async (files: FileList | File[]) => {
    if (!study) return;
    const imgFiles = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (imgFiles.length === 0) return;
    const roomLeft = Math.max(0, 4 - pendingAttachments.length);
    if (roomLeft === 0) {
      onToast("Máximo de 4 imagens por mensagem.");
      return;
    }
    setUploadingImage(true);
    try {
      const uploaded: ImageAttachment[] = [];
      for (const f of imgFiles.slice(0, roomLeft)) {
        const saved = await uploadAttachment(study.slug, f);
        uploaded.push(saved);
      }
      if (uploaded.length > 0) {
        setPendingAttachments((prev) => [...prev, ...uploaded]);
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao anexar imagem");
    } finally {
      setUploadingImage(false);
    }
  };

  const handleSendComposerCode = () => {
    const trimmed = inputMsg.trim();
    if (!trimmed || isStreaming) return;
    const payload = trimmed.startsWith("```")
      ? trimmed
      : `\`\`\`${composerCodeLang}\n${trimmed}\n\`\`\``;
    void sendMainTurn(payload, "chat");
  };

  useEffect(() => {
    const el = composerInputRef.current;
    if (!el) return;
    el.style.height = "auto";
    const maxHeight = Math.min(Math.floor(window.innerHeight * 0.42), 320);
    el.style.height = `${Math.min(el.scrollHeight, maxHeight)}px`;
  }, [inputMsg, centerView, composerCodeMode]);

  const handleAdjustRoadmapProposal = () => {
    setInputMsg("Quero ajustar o roadmap: ");
    composerInputRef.current?.focus();
  };

  const handleSubmitTask = async (payload: TaskSubmitPayload) => {
    if (!study) return;
    await createAttempt(study.slug, {
      item_id: activeItem?.id ?? null,
      subitem_id: study.active_subitem_id ?? null,
      task_id: payload.taskId,
      task_kind: payload.taskKind,
      question_title: payload.title ?? "",
      question_text: payload.prompt,
      question_language: payload.language ?? "",
      prompt_summary: payload.prompt.slice(0, 240),
      response_text: payload.responseText,
      thinking_draft: payload.thinkingDraft ?? "",
      revision_number: payload.revisionNumber,
      hints_used: payload.hintsUsed,
      outcome: "pending",
      runner_passed: payload.runnerPassed ?? null,
      confidence: payload.confidence ?? null,
    }).catch(() => {});

    const lines: string[] = [
      `[Tentativa ${payload.taskKind} · ${payload.title || payload.taskId} · v${payload.revisionNumber}]`,
    ];
    if (payload.hintsUsed > 0) {
      lines.push(`Dicas usadas: ${payload.hintsUsed}`);
    }
    if (payload.confidence !== undefined) {
      lines.push(`Confiança declarada: ${payload.confidence}/5`);
    }
    if (payload.runnerPassed !== undefined) {
      lines.push(`Runner local: ${payload.runnerPassed ? "PASSOU" : "FALHOU"}`);
    }
    if (payload.runnerOutput) {
      lines.push(`Saída do runner:\n\`\`\`\n${payload.runnerOutput.slice(0, 1200)}\n\`\`\``);
    }
    const langTag = payload.language ? payload.language.trim() : "";
    lines.push(`Resposta:\n\`\`\`${langTag}\n${payload.responseText}\n\`\`\``);
    lines.push(
      "Avalie minha tentativa usando :::eval (se ainda houver erro, dê pista acionável sem entregar a solução pronta)."
    );
    await sendMainTurn(
      lines.join("\n"),
      "chat",
      undefined,
      undefined,
      payload.thinkingDraft
    );
  };

  const handleStartReview = async (item: ReviewItem) => {
    if (!study || isStreaming) return;
    setExpandedSteps((prev) => ({ ...prev, [item.item_id]: true }));
    try {
      const updated = item.subitem_id
        ? await patchRoadmapSubitem(study.slug, item.item_id, item.subitem_id, {
            active: true,
          })
        : await updateRoadmapItem(study.slug, item.item_id, { active: true });
      setStudy(updated);
    } catch {
      // prossegue com o item_id mesmo se o foco falhar
    }
    setCenterView("chat");
    const reasonSuffix = item.reason ? ` (${item.reason})` : "";
    await sendMainTurn(
      `Quero praticar uma revisão espaçada do conceito "${item.title}"${reasonSuffix}. Crie uma QUESTÃO ou VARIANTE NOVA (não repetida) sobre esse conceito para eu resolver agora, sem revelar dica inicial.`,
      "chat",
      undefined,
      item.item_id
    );
  };

  const handleSendSideChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!study || sideStreaming) return;
    const trimmed = sideInput.trim();
    if (!trimmed) return;

    const sideProv = config?.fast_provider ?? activeProvider;
    const sideMod = config?.fast_model ?? activeModel;

    const userBubble: SideMessage = {
      id: `side-u-${Date.now()}`,
      role: "user",
      content: trimmed,
      created_at: new Date().toISOString(),
    };
    setSideMessages((prev) => [...prev, userBubble]);
    setSideInput("");
    setSideStreaming(true);
    setSideStreamText("");

    const controller = new AbortController();
    sideAbortRef.current = controller;

    let accumulated = "";
    let sideFinalized = false;
    const commitPartialSide = (idPrefix: string) => {
      if (sideFinalized || !accumulated.trim()) return;
      sideFinalized = true;
      setSideMessages((prev) => [
        ...prev,
        {
          id: `${idPrefix}-${Date.now()}`,
          role: "assistant",
          content: accumulated,
          provider: sideProv,
          model: sideMod,
          created_at: new Date().toISOString(),
        },
      ]);
      setSideStreamText("");
    };

    try {
      await streamSideChat(
        study.slug,
        activeSessionId,
        {
          message: trimmed,
          provider: sideProv,
          model: sideMod,
          effort: "low",
          quoted_context: activeItem ? `${activeItem.title}` : "",
        },
        {
          onToken: (tok) => {
            accumulated += tok;
            setSideStreamText(accumulated);
          },
          onDone: (payload) => {
            const finalText = payload.full_text || accumulated;
            if (!sideFinalized && finalText) {
              sideFinalized = true;
              setSideMessages((prev) => [
                ...prev,
                {
                  id: payload.message_id || `side-a-${Date.now()}`,
                  role: "assistant",
                  content: finalText,
                  provider: sideProv,
                  model: sideMod,
                  created_at: new Date().toISOString(),
                },
              ]);
            }
            setSideStreamText("");
          },
          onError: (errMsg) => {
            commitPartialSide("side-err");
            onToast(errMsg);
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        commitPartialSide("side-abort");
      } else {
        commitPartialSide("side-err");
        onToast(err instanceof Error ? err.message : "Erro no side-chat");
      }
    } finally {
      setSideStreaming(false);
      setSideStreamText("");
      sideAbortRef.current = null;
    }
  };

  const handleSelectItem = async (item: RoadmapItem) => {
    if (!study) return;
    setExpandedSteps((prev) => ({ ...prev, [item.id]: true }));
    try {
      const updated = await updateRoadmapItem(study.slug, item.id, { active: true });
      setStudy(updated);
      setActiveFile(item.files[0] ?? null);

      const updatedItem = updated.roadmap_items.find((r) => r.id === item.id) ?? item;
      const subitems = updatedItem.subitems ?? [];
      const isUnlocked = (s: RoadmapSubitem) => s.lock_state !== "locked";
      const firstNonMasteredUnlocked = subitems.find(
        (s) => isUnlocked(s) && s.status !== "mastered"
      );
      const activeSub = subitems.find(
        (s) => s.id === updated.active_subitem_id && isUnlocked(s)
      );
      const targetSub =
        firstNonMasteredUnlocked ?? activeSub ?? subitems.find(isUnlocked);

      if (targetSub) {
        try {
          const subRes = await getSubitemSession(study.slug, targetSub.id);
          setActiveSessionId(subRes.session.id);
          setMessages(subRes.session.messages);
          setSideMessages(subRes.session.side_messages);
          setCarryoverSummary(subRes.carryover_summary || null);
          setAiStage(subRes.session.ai_stage || updated.ai_stage);
          setStudy((prev) =>
            prev
              ? {
                  ...prev,
                  active_subitem_id: subRes.subitem_id || targetSub.id,
                }
              : prev
          );
        } catch {
          // fallback para sessão default se a sessão do subtópico falhar
        }
      } else if (activeSessionId !== "default") {
        try {
          const defaultSession = await getSession(study.slug, "default");
          setActiveSessionId(defaultSession.id || "default");
          setMessages(defaultSession.messages);
          setSideMessages(defaultSession.side_messages);
          setCarryoverSummary(defaultSession.carryover_summary || null);
          setAiStage(defaultSession.ai_stage || updated.ai_stage);
        } catch {
          // ignore
        }
      }

      setRefreshKey((k) => k + 1);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao selecionar tópico");
    }
  };

  const handleSelectSubitem = async (
    itemId: string,
    subitemId: string,
    autoStartIfEmpty = false
  ) => {
    if (!study) return;
    setExpandedSteps((prev) => ({ ...prev, [itemId]: true }));
    try {
      const res = await getSubitemSession(study.slug, subitemId);
      const nextItemId = res.item_id || itemId;
      const nextSubitemId = res.subitem_id || subitemId;
      setActiveSessionId(res.session.id);
      setMessages(res.session.messages);
      setSideMessages(res.session.side_messages);
      setAiStage(res.session.ai_stage || study.ai_stage);
      setCarryoverSummary(res.carryover_summary || null);
      setReviewTarget(null);
      setUnlockBanner(null);
      setCenterView("chat");
      setStudy((prev) =>
        prev
          ? {
              ...prev,
              active_item_id: nextItemId,
              active_subitem_id: nextSubitemId,
            }
          : prev
      );
      setRefreshKey((k) => k + 1);
      void refreshStudyManifest(study.slug);
      if (autoStartIfEmpty && res.session.messages.length === 0) {
        void sendMainTurn(
          "",
          "start_session",
          [],
          nextItemId,
          undefined,
          undefined,
          res.session.id,
          nextSubitemId
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        onToast(err.message || "Conclua o subtópico anterior para desbloquear.");
      } else {
        onToast(err instanceof Error ? err.message : "Erro ao focar subtópico");
      }
    }
  };

  const handleOpenReview = (item: RoadmapItem, sub: RoadmapSubitem) => {
    setReviewTarget({
      itemId: item.id,
      subitemId: sub.id,
      subitemTitle: sub.title,
    });
    setCenterView("notebook");
  };

  const handleOpenChallenge = (item: RoadmapItem) => {
    setActiveChallengeItemId(item.id);
    setCenterView("challenge");
  };

  const handleOpenChallengeFromUnlock = (challenge: UnlockedChallengeInfo) => {
    setUnlockBanner(null);
    setActiveChallengeItemId(challenge.item_id);
    setCenterView("challenge");
  };

  const handleAdvanceFromChallenge = (unlocked: UnlockedSubitemInfo | null) => {
    if (!study) return;
    void refreshStudyManifest(study.slug);
    setCenterView("chat");
    if (unlocked) {
      void handleSelectSubitem(unlocked.item_id, unlocked.id, true);
    }
  };

  const handleToggleProgressionMode = async (mode: ProgressionMode) => {
    if (!study) return;
    try {
      const updated = await patchProgressionMode(study.slug, mode);
      setStudy(updated);
      setRefreshKey((k) => k + 1);
      onToast(
        mode === "free"
          ? "Modo livre ativado: todos os subtópicos liberados"
          : "Trava progressiva ativada"
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao alterar modo de progressão");
    }
  };

  const handlePlacementPass = async (_item: RoadmapItem, sub: RoadmapSubitem) => {
    if (!study) return;
    try {
      const res = await passSubitemPlacement(study.slug, sub.id, {
        evidence_summary: "Marcado como já dominado pelo aluno",
        score_note: "Placement pass",
      });
      setStudy(res.study);
      void refreshCheatsheet(study.slug);
      if (res.completed_subitem) {
        setUnlockBanner({
          completed: res.completed_subitem,
          unlocked: res.unlocked_subitem ?? null,
          unlockedChallenge: null,
        });
      }
      setRefreshKey((k) => k + 1);
      onToast(`${sub.title} marcado como dominado`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao concluir subtópico");
    }
  };

  const handlePlacementQuiz = (item: RoadmapItem, sub: RoadmapSubitem) => {
    if (!study) return;
    setCenterView("chat");
    void sendMainTurn(
      `Quero fazer uma checagem rápida de 1 pergunta para validar se já domino "${sub.title}" (${item.title}). Me faça 1 pergunta objetiva ou prática curta.`,
      "chat"
    );
  };

  const handleCreateSubguide = async (itemId: string) => {
    if (!study || generatingSubguideFor) return;
    setGeneratingSubguideFor(itemId);
    try {
      const updated = await createStepSubguide(study.slug, itemId, {
        generate_with_ai: true,
        provider: activeProvider,
        model: activeModel,
        effort: activeEffort,
      });
      setStudy(updated);
      setExpandedSteps((prev) => ({ ...prev, [itemId]: true }));
      setRefreshKey((k) => k + 1);
      onToast("Guia de subtópicos criado");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao criar guia de subtópicos");
    } finally {
      setGeneratingSubguideFor(null);
    }
  };

  const handleSaveRoadmap = async () => {
    if (!study) return;
    try {
      const updated = await saveRoadmapMd(study.slug, roadmapDraft);
      setStudy(updated);
      setEditingRoadmap(false);
      onToast("roadmap.md salvo");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao salvar roadmap.md");
    }
  };

  const handleOpenSourceFile = async (filePath: string) => {
    if (!study) return;
    setActiveFile(filePath);
    try {
      const res = await readSourceFile(study.slug, filePath);
      setFileModal(res);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao ler arquivo");
    }
  };

  const refreshStudyManifest = async (slugToRefresh: string) => {
    try {
      const fresh = await getStudy(slugToRefresh);
      setStudy(fresh);
    } catch {
      // mantém estado atual se a atualização silenciosa falhar
    }
  };

  const handleSaveMemory = async () => {
    if (!study) return;
    setSavingMemory(true);
    setMemorySaveState("saving");
    try {
      const res = await saveMemoryMd(study.slug, memoryDraft);
      setMemoryDraft(res.memory_md);
      setMemorySaveState("saved");
      void refreshStudyManifest(study.slug);
      onToast("memory.md salvo");
    } catch (err) {
      setMemorySaveState("dirty");
      onToast(err instanceof Error ? err.message : "Erro ao salvar memória");
    } finally {
      setSavingMemory(false);
    }
  };

  const handleObserveMemory = async () => {
    if (!study) return;
    setObservingMemory(true);
    try {
      const res = await observeMemory(study.slug);
      setMemoryDraft(res.memory_md);
      setMemorySaveState("saved");
      setNotesDraft(res.notes_md);
      setNotesSaveState("saved");
      void refreshStudyManifest(study.slug);
      setRefreshKey((k) => k + 1);
      onToast(`Memória atualizada (${res.observations_added} observações)`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao atualizar memória");
    } finally {
      setObservingMemory(false);
    }
  };

  const handleSaveNotes = async () => {
    if (!study) return;
    setSavingNotes(true);
    setNotesSaveState("saving");
    try {
      const res = await saveNotesMd(study.slug, notesDraft);
      setNotesDraft(res.notes_md);
      setNotesSaveState("saved");
      void refreshStudyManifest(study.slug);
      onToast("notes.md salvo");
    } catch (err) {
      setNotesSaveState("dirty");
      onToast(err instanceof Error ? err.message : "Erro ao salvar notas");
    } finally {
      setSavingNotes(false);
    }
  };

  const handleSyncObsidian = async () => {
    if (!study) return;
    setSyncingObsidian(true);
    try {
      const res = await syncObsidian(study.slug);
      if (res.synced) {
        onToast(`Sincronizado com Obsidian (${res.files?.length ?? 0} arquivos)`);
      } else {
        onToast("Configure o caminho do Vault Obsidian nas Configurações do Hub");
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao sincronizar Obsidian");
    } finally {
      setSyncingObsidian(false);
    }
  };

  const handleUpdateConfig = async (patch: Partial<TutorConfig>) => {
    if (!config) return;
    const next = { ...config, ...patch };
    setConfig(next);
    try {
      const saved = await saveConfig(next);
      setConfig(saved);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao salvar perfil");
    }
  };

  const handleOpenPromptPreview = async () => {
    if (!study) return;
    setPromptOpen(true);
    setLoadingPrompt(true);
    try {
      const res = await previewPrompt({
        study_slug: study.slug,
        active_item_id: activeItem?.id ?? null,
        active_subitem_id: study.active_subitem_id ?? null,
        active_file: activeFile,
        snippet_ids: selectedSnippets,
        config_override: config,
        user_message: inputMsg || "Me explica o próximo conceito",
        thinking_draft: "",
      });
      setPromptPreview(res);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao gerar prévia do prompt");
    } finally {
      setLoadingPrompt(false);
    }
  };

  if (loading) {
    return (
      <div className="study-shell" style={{ padding: 48 }}>
        <p className="hint">Carregando sala de estudo…</p>
      </div>
    );
  }

  if (loadError || !study) {
    return (
      <div className="study-shell" style={{ padding: 48 }}>
        <p style={{ color: "var(--err)", marginBottom: 16 }}>
          {loadError ?? "Estudo não encontrado."}
        </p>
        <button className="btn" type="button" onClick={onBackToHub}>
          Voltar ao Hub
        </button>
      </div>
    );
  }

  const roomClasses = [
    "room",
    centerView === "challenge" ? "challenge-mode" : "",
    leftCollapsed ? "l-off" : "",
    rightCollapsed ? "r-off" : "",
    draggingSide ? "dragging" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const obsidianConfigured = Boolean(config?.obsidian_vault_path?.trim());

  const chatStudioSplit = centerView === "chat" && studioSplit;
  const showLessonChips =
    !isStreaming && centerView === "chat" && !unlockBanner && shouldShowLessonNextChips(messages);
  const handleToggleStudioSplit = () => {
    const next = !studioSplit;
    setStudioSplit(next);
    persistStudioSplit(next);
    if (next && typeof window !== "undefined" && window.innerWidth < 1600) {
      setRightCollapsed(true);
    }
  };

  const runDrillSubitemId = study.active_subitem_id ?? null;
  const handleRunDrillForActive = runDrillSubitemId
    ? async (payload: SubitemDrillRunRequest): Promise<SubitemDrillRunResponse> => {
        const res = await runSubitemDrill(study.slug, runDrillSubitemId, payload);
        if (res.auto_mastered) {
          void refreshStudyManifest(study.slug);
          void refreshCheatsheet(study.slug);
          setRefreshKey((k) => k + 1);
          if (res.completed_subitem) {
            const ch = res.unlocked_challenge as
              | { item_id: string; item_title?: string; title?: string }
              | null
              | undefined;
            setUnlockBanner({
              completed: res.completed_subitem,
              unlocked: res.unlocked_subitem ?? null,
              unlockedChallenge: ch
                ? {
                    item_id: ch.item_id,
                    item_title: ch.item_title || ch.title || "",
                  }
                : null,
            });
          }
          onToast("Testes aprovados! Subtópico dominado.");
        }
        return res;
      }
    : undefined;

  // Composer Precision Dark: alternador segmentado + snippets na faixa de controle.
  const segBtnStyle = (on: boolean): React.CSSProperties =>
    on ? { background: "var(--s3, #222934)", color: "var(--tx, #e9ecf0)" } : {};

  const composerModeSeg = (
    <div
      className="seg"
      role="group"
      aria-label="Modo do composer"
      style={{
        background: "var(--bg, #0a0c0f)",
        borderColor: "var(--line, #252b35)",
        borderRadius: 10,
        flex: "none",
      }}
    >
      <button
        type="button"
        aria-pressed={!composerCodeMode}
        style={segBtnStyle(!composerCodeMode)}
        onClick={() => setComposerCodeMode(false)}
      >
        Texto
      </button>
      <button
        type="button"
        aria-pressed={composerCodeMode}
        title="Abrir editor IDE com syntax highlighting e lint"
        style={{ fontFamily: MONO_FONT, ...segBtnStyle(composerCodeMode) }}
        onClick={() => setComposerCodeMode(true)}
      >
        &lt;/&gt; Código
      </button>
      <button
        type="button"
        disabled={uploadingImage || isStreaming}
        title="Anexar imagem (ou cole com Ctrl+V)"
        style={segBtnStyle(pendingAttachments.length > 0)}
        onClick={() => imageInputRef.current?.click()}
      >
        {uploadingImage
          ? "…"
          : pendingAttachments.length > 0
          ? `Imagem (${pendingAttachments.length})`
          : "Imagem"}
      </button>
    </div>
  );

  const composerSnippets =
    activeSnippets.length > 0 ? (
      <div
        className="snips"
        role="group"
        aria-label="Prompt Snippets"
        style={{ flex: "1 1 160px", minWidth: 0 }}
      >
        {activeSnippets.map((snip) => {
          const active = selectedSnippets.includes(snip.id);
          return (
            <button
              key={snip.id}
              type="button"
              className="snip mod"
              aria-pressed={active}
              style={{
                fontFamily: MONO_FONT,
                borderRadius: 8,
                borderColor: active ? "var(--line-max, #424c5c)" : undefined,
                color: active ? "var(--tx, #e9ecf0)" : undefined,
              }}
              onClick={() =>
                setSelectedSnippets((prev) =>
                  prev.includes(snip.id)
                    ? prev.filter((id) => id !== snip.id)
                    : [...prev, snip.id]
                )
              }
            >
              {snip.label}
            </button>
          );
        })}
      </div>
    ) : null;

  const composerFootStyle: React.CSSProperties = {
    display: "flex",
    alignItems: "center",
    gap: 10,
    flexWrap: "wrap",
  };

  return (
    <div className="study-shell">
      <header className="topbar">
        <button
          type="button"
          className="brand-link"
          aria-label="Voltar ao Hub"
          title="Voltar ao Hub"
          onClick={onBackToHub}
          style={{
            display: "inline-flex",
            alignItems: "center",
            background: "none",
            border: 0,
            padding: 0,
            cursor: "pointer",
            color: "inherit",
            flex: "none",
          }}
        >
          <EstudosHubLogo size="sm" />
        </button>
        <nav
          className="crumbs"
          aria-label="Navegação"
          style={{
            paddingLeft: 14,
            borderLeft: "1px solid var(--line, #252b35)",
            minHeight: 24,
          }}
        >
          <button type="button" onClick={onBackToHub}>
            Hub
          </button>
          <span className="sep">/</span>
          <span className="mono" style={{ fontSize: 12 }}>
            {study.slug}
          </span>
          {activeItem && (
            <>
              <span className="sep">/</span>
              <b>{activeItem.title}</b>
            </>
          )}
        </nav>

        <span
          className="stage-ind"
          role="status"
          aria-live="polite"
          title="Estágio conduzido automaticamente pelo tutor"
        >
          <i
            aria-hidden="true"
            style={{ background: STAGE_COLOR[aiStage] ?? "var(--mu, #8d96a3)" }}
          />
          Tutor: <b style={{ color: STAGE_COLOR[aiStage] ?? undefined }}>{STAGE_LABEL[aiStage] ?? aiStage}</b>
        </span>

        <div className="divider" aria-hidden="true" />

        <div className="tb-group">
          <button
            className="btn"
            type="button"
            onClick={() => setSummaryOpen(true)}
          >
            Resumo
          </button>
          <button
            className="btn"
            type="button"
            onClick={() => setProfileOpen(true)}
          >
            Perfil do Tutor
          </button>
          <button
            className="btn"
            type="button"
            onClick={() => void handleOpenPromptPreview()}
          >
            Ver Prompt Final
          </button>
          <button
            className="btn"
            type="button"
            onClick={() => setConnectionsOpen(true)}
          >
            IA / Conexões
          </button>
          <button
            className="btn"
            type="button"
            disabled={syncingObsidian || !obsidianConfigured}
            title={
              obsidianConfigured
                ? "Exportar roadmap, memória e notas para o Obsidian"
                : "Configure o Vault Obsidian nas Configurações do Hub"
            }
            onClick={() => void handleSyncObsidian()}
          >
            {syncingObsidian ? "Sincronizando…" : "Sync Obsidian"}
          </button>
        </div>
      </header>

      {(() => {
        const dueCount = reviewQueue?.due_count ?? study.due_reviews_count ?? 0;
        if (dueCount <= 0) return null;
        const firstDue =
          reviewQueue?.items.find(
            (it) => !it.due_at || Date.parse(it.due_at) <= Date.now()
          ) ?? reviewQueue?.items[0];
        return (
          <div className="review-banner" role="status" aria-live="polite">
            <span className="review-banner-text">
              <strong className="mono">{dueCount}</strong>{" "}
              {dueCount === 1 ? "revisão pronta" : "revisões prontas"} na fila espaçada
            </span>
            <div className="review-banner-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  setRightCollapsed(false);
                  setRightTab("reviews");
                }}
              >
                Ver fila
              </button>
              {firstDue && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={isStreaming}
                  onClick={() => void handleStartReview(firstDue)}
                >
                  Revisar agora
                </button>
              )}
            </div>
          </div>
        );
      })()}

      <div
        ref={roomRef}
        className={roomClasses}
        style={
          {
            "--lw": `${cols.l}px`,
            "--rw": `${cols.r}px`,
          } as React.CSSProperties
        }
      >
        {/* ESQUERDA: Roadmap & Arquivos */}
        <RoadmapSidebar
          study={study}
          activeItem={activeItem}
          activeFile={activeFile}
          collapsed={leftCollapsed}
          editingRoadmap={editingRoadmap}
          roadmapDraft={roadmapDraft}
          expandedSteps={expandedSteps}
          generatingSubguideFor={generatingSubguideFor}
          isStreaming={isStreaming}
          onToggleCollapse={() => setLeftCollapsed((v) => !v)}
          onToggleEditRoadmap={() => {
            setRoadmapDraft(study.roadmap_md);
            setEditingRoadmap((v) => !v);
          }}
          onChangeRoadmapDraft={setRoadmapDraft}
          onSaveRoadmap={() => void handleSaveRoadmap()}
          onCancelEditRoadmap={() => setEditingRoadmap(false)}
          onToggleStepExpand={(itemId) =>
            setExpandedSteps((prev) => ({
              ...prev,
              [itemId]: !(prev[itemId] ?? itemId === activeItem?.id),
            }))
          }
          onSelectItem={(item) => void handleSelectItem(item)}
          onOpenStepNotebook={(item) => {
            setReviewTarget(null);
            void handleSelectItem(item);
            setCenterView("notebook");
          }}
          onSelectSubitem={(item, sub) => void handleSelectSubitem(item.id, sub.id)}
          onOpenReview={(item, sub) => handleOpenReview(item, sub)}
          onLockedClick={(_item, sub, reason) =>
            onToast(reason || sub.lock_reason || "Conclua o subtópico anterior para desbloquear.")
          }
          onToggleProgressionMode={(mode) => void handleToggleProgressionMode(mode)}
          onPlacementPass={(item, sub) => void handlePlacementPass(item, sub)}
          onPlacementQuiz={handlePlacementQuiz}
          onCreateSubguide={(itemId) => void handleCreateSubguide(itemId)}
          onOpenSourceFile={(fp) => void handleOpenSourceFile(fp)}
          onRequestRoadmapProposal={() => void sendMainTurn("", "start_session", [])}
          onOpenChallenge={handleOpenChallenge}
          activeChallengeItemId={activeChallengeItemId}
          onChallengeLockedClick={(_item, reason) =>
            onToast(
              reason ||
                "Conclua todos os subtópicos do módulo para liberar o Desafio"
            )
          }
        />

        {/* SPLITTER ESQUERDO */}
        <div
          className={`split split-l ${draggingSide === "l" ? "active" : ""}`}
          role="separator"
          aria-orientation="vertical"
          aria-label="Redimensionar roadmap (duplo-clique restaura)"
          aria-valuemin={MIN_COL}
          aria-valuemax={MAX_COL}
          aria-valuenow={cols.l}
          aria-disabled={leftCollapsed}
          tabIndex={0}
          onPointerDown={(e) => {
            if (leftCollapsed) return;
            e.preventDefault();
            setDraggingSide("l");
          }}
          onDoubleClick={() => setCols((prev) => ({ ...prev, l: DEF_COLS.l }))}
        />

        {/* CENTRO: Conversa, Caderno do Passo & Mapa/Grafo */}
        <main className={`center${chatStudioSplit ? " eh-studio-split" : ""}`}>
          <div className="center-tabs">
            <div className="seg" role="tablist" aria-label="Vista central">
              <button
                type="button"
                role="tab"
                aria-selected={centerView === "chat"}
                aria-pressed={centerView === "chat"}
                onClick={() => setCenterView("chat")}
              >
                Aula (Chat)
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={centerView === "notebook"}
                aria-pressed={centerView === "notebook"}
                onClick={() => setCenterView("notebook")}
              >
                Caderno do Passo
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={centerView === "graph"}
                aria-pressed={centerView === "graph"}
                onClick={() => setCenterView("graph")}
              >
                Mapa / Grafo
              </button>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {centerView === "chat" && (
                <button
                  type="button"
                  className={`eh-studio-toggle${studioSplit ? " is-active" : ""}`}
                  aria-pressed={studioSplit}
                  title={
                    studioSplit
                      ? "Fechar Estúdio Split"
                      : "Abrir Estúdio Prático ao lado da aula"
                  }
                  onClick={handleToggleStudioSplit}
                >
                  ◫ Estúdio Split
                </button>
              )}
              {study.kind === "course" && (
                <>
                  <span className="tag" style={{ fontSize: 11 }}>
                    Curso aterrado
                  </span>
                  <a
                    href={getExportCourseUrl(study.slug)}
                    download
                    className="btn btn-ghost"
                    style={{
                      minHeight: 26,
                      padding: "0 8px",
                      fontSize: 11,
                      textDecoration: "none",
                    }}
                  >
                    Exportar .zip
                  </a>
                </>
              )}
              {study.data_dir && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  style={{ minHeight: 26, padding: "0 8px", fontSize: 11 }}
                  title={study.data_dir}
                  onClick={() => {
                    void navigator.clipboard?.writeText(study.data_dir ?? "");
                    onToast("Pasta do estudo copiada");
                  }}
                >
                  Copiar pasta do estudo
                </button>
              )}
            </div>
          </div>

          <div
            className={`stage${chatStudioSplit ? " eh-studio-chat-col" : ""}`}
            ref={stageScrollRef}
          >
            {centerView === "challenge" ? (
              challengeItem ? (
                <ModuleChallengeArena
                  slug={study.slug}
                  itemId={challengeItem.id}
                  itemTitle={stripLeadingIndex(challengeItem.title)}
                  moduleNumber={challengeModuleNumber}
                  onBackToChat={() => setCenterView("chat")}
                  onToast={onToast}
                  onProgress={() => void refreshStudyManifest(study.slug)}
                  onCompleteChallenge={handleAdvanceFromChallenge}
                  onSkipChallenge={handleAdvanceFromChallenge}
                />
              ) : (
                <div className="arena-empty">
                  <p className="arena-empty-title">
                    Escolha um módulo no roadmap para abrir o Desafio.
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => setCenterView("chat")}
                  >
                    ← Voltar para a Aula
                  </button>
                </div>
              )
            ) : centerView === "notebook" ? (
              <StepNotebookPanel
                slug={study.slug}
                itemId={reviewTarget?.itemId ?? activeItem?.id ?? null}
                subitems={
                  study.roadmap_items.find(
                    (it) => it.id === (reviewTarget?.itemId ?? activeItem?.id)
                  )?.subitems
                }
                refreshKey={refreshKey}
                filterSubitemId={reviewTarget?.subitemId ?? null}
                onClearFilterSubitem={() => setReviewTarget(null)}
                onReviewMistakesInChat={(summary) => {
                  setCenterView("chat");
                  void sendMainTurn(summary, "chat");
                }}
                reviewBanner={
                  reviewTarget
                    ? {
                        subitemTitle: reviewTarget.subitemTitle,
                        activeSubitemTitle:
                          study.roadmap_items
                            .flatMap((it) => it.subitems ?? [])
                            .find((s) => s.id === study.active_subitem_id)?.title ??
                          activeItem?.title ??
                          "Aula atual",
                        onReturnToActive: () => {
                          setReviewTarget(null);
                          setCenterView("chat");
                        },
                      }
                    : null
                }
                onToast={onToast}
              />
            ) : centerView === "graph" ? (
              <KnowledgeGraphPanel
                slug={study.slug}
                cheatsheet={cheatsheet}
                activeItemId={activeItem?.id ?? null}
                activeSubitemId={study.active_subitem_id ?? null}
                refreshKey={refreshKey}
                onSelectStep={(stepId) => {
                  const found = study.roadmap_items.find((i) => i.id === stepId);
                  if (found) void handleSelectItem(found);
                  setCenterView("notebook");
                }}
                onSelectSubitem={(stepId, subitemId) => {
                  void handleSelectSubitem(stepId, subitemId);
                  setCenterView("chat");
                }}
                onToast={onToast}
              />
            ) : (
            <div className="read">
              <div className="stage-banner">
                <div>
                  <b>{activeItem ? activeItem.title : study.title}</b>
                  {activeSubitem && (
                    <div className="stage-subtopic-pill" title={activeSubitem.title}>
                      <span className="mono" style={{ fontSize: 10.5, color: "var(--mu)" }}>
                        Foco
                      </span>
                      <span>{activeSubitem.title}</span>
                    </div>
                  )}
                  <div className="steps">
                    <span className={aiStage === "probing" ? "on" : ""}>
                      1. Sondar
                    </span>
                    <span className={aiStage === "explaining" ? "on" : ""}>
                      2. Explicar
                    </span>
                    <span className={aiStage === "practicing" ? "on" : ""}>
                      3. Praticar
                    </span>
                  </div>
                </div>
              </div>

              {messages.length === 0 && !isStreaming && carryoverSummary && (
                <details className="carryover-pill">
                  <summary>Contexto herdado do subtópico anterior</summary>
                  <div className="carryover-pill-body">{carryoverSummary}</div>
                </details>
              )}

              {messages.length === 0 && !isStreaming && (
                <div className="qa" style={{ padding: 24, display: "grid", gap: 12 }}>
                  <div>
                    <p style={{ margin: "0 0 6px", fontWeight: 600 }}>
                      Sessão pronta para começar
                    </p>
                    <p className="hint" style={{ margin: 0 }}>
                      Clique para receber a aula visual completa deste subtópico (modelo mental,
                      diagrama, exemplos passo a passo e armadilhas) antes de partir para a
                      prática.
                    </p>
                  </div>
                  <div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => void sendMainTurn("", "start_session", [])}
                    >
                      Começar aula agora →
                    </button>
                  </div>
                </div>
              )}

              <div className="thread">
                {(() => {
                  let userTurnCount = 0;
                  return messages.map((m, msgIdx) => {
                    const nextMsg = messages[msgIdx + 1];
                    const nextUserMessage =
                      nextMsg && nextMsg.role === "user"
                        ? { content: nextMsg.content, thinking_draft: nextMsg.thinking_draft }
                        : null;
                    const isUser = m.role === "user";
                    if (isUser) userTurnCount += 1;
                    const currentTurn = userTurnCount;
                    const msgTime = formatMessageTime(m.created_at);
                    const isAttemptMsg = isUser && m.content.trim().startsWith("[Tentativa ");
                    const activityBadge = !isUser ? detectMessageActivityBadge(m.content) : null;
                    return (
                      <div key={m.id} className="eh-msg-group">
                        {isUser && (
                          <div
                            className="eh-turn-divider"
                            role="separator"
                            aria-label={`${isAttemptMsg ? "Tentativa" : "Pergunta"} ${currentTurn}`}
                          >
                            <span className="eh-turn-pill">
                              {isAttemptMsg ? `Tentativa #${currentTurn}` : `Pergunta #${currentTurn}`}
                              {msgTime ? ` · ${msgTime}` : ""}
                            </span>
                          </div>
                        )}
                        <div className={`msg ${isUser ? "me" : "ai"}`}>
                          <div className={`av ${isUser ? "me" : "ai"}`}>
                            {isUser ? "EU" : "IA"}
                          </div>
                          <div>
                            <div className="who">
                              <span>{isUser ? "Você" : "Tutor"}</span>
                              {m.model && (
                                <span className="mono">
                                  · {m.model}
                                  {m.effort ? ` (${EFFORT_LABEL[m.effort] ?? m.effort})` : ""}
                                </span>
                              )}
                              {!isUser && msgTime && (
                                <span className="mono eh-msg-time">· {msgTime}</span>
                              )}
                              {activityBadge && (
                                <span className={`eh-msg-activity-badge tone-${activityBadge.tone}`}>
                                  {activityBadge.label}
                                </span>
                              )}
                            </div>

                      {m.thinking_draft && (
                        <details className="draft">
                          <summary>Raciocínio / Rascunho</summary>
                          <div>{m.thinking_draft}</div>
                        </details>
                      )}

                      {m.role === "user" ? (
                        <div>
                          {m.attachments && m.attachments.length > 0 && (
                            <div className="msg-attachments">
                              {m.attachments.map((att) => (
                                <a
                                  key={att.id}
                                  href={att.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  title="Abrir imagem em tamanho original"
                                >
                                  <img
                                    src={att.url}
                                    alt={att.filename}
                                    className="msg-attachment-img"
                                  />
                                </a>
                              ))}
                            </div>
                          )}
                          {(() => {
                            const display = formatUserContentForDisplay(m.content);
                            return display.isRich ? (
                              <MarkdownRenderer content={display.markdown} className="prose user-code-msg" />
                            ) : (
                              <div className="txt">{m.content}</div>
                            );
                          })()}
                        </div>
                      ) : (
                        <TutorMessageBody
                          content={m.content}
                          disabled={isStreaming}
                          researchMode={study.research_mode}
                          sourcesCount={sourcesCount}
                          studySlug={study.slug}
                          sessionId={activeSessionId}
                          messageId={m.id}
                          nextUserMessage={nextUserMessage}
                          runnerCapabilities={runnerCapabilities}
                          onAnswerQuiz={(payload) => {
                            const q = payload as EnrichedQuizPayload;
                            void (async () => {
                              await createAttempt(study.slug, {
                                item_id: activeItem?.id ?? null,
                                subitem_id: study.active_subitem_id ?? null,
                                task_id: q.taskId ?? "",
                                task_kind: "quiz",
                                prompt_summary: q.question.slice(0, 240),
                                question_text: q.question,
                                quiz_options: q.quizOptions ?? [],
                                correct_answer: q.correctAnswer ?? q.correctKey ?? "",
                                quiz_explanation: q.quizExplanation ?? "",
                                response_text: `${q.selectedKey}: ${q.selectedText}`,
                                thinking_draft: q.thinkingDraft ?? "",
                                revision_number: 1,
                                hints_used: 0,
                                outcome: q.isCorrect ? "correct" : "incorrect",
                              }).catch(() => {});
                              const statusLine = q.isCorrect
                                ? `Acertei o quiz (marquei ${q.selectedKey}: ${q.selectedText}).`
                                : `Errei o quiz (marquei ${q.selectedKey}: ${q.selectedText}; a resposta correta era ${q.correctKey}).`;
                              await sendMainTurn(
                                statusLine,
                                "chat",
                                undefined,
                                undefined,
                                q.thinkingDraft
                              );
                            })();
                          }}
                          onSubmitCheckpoint={(
                            ans: string,
                            thinking?: string,
                            meta?: CheckpointSubmitMeta
                          ) => {
                            void (async () => {
                              await createAttempt(study.slug, {
                                item_id: activeItem?.id ?? null,
                                subitem_id: study.active_subitem_id ?? null,
                                task_id: meta?.blockId ?? "",
                                task_kind: "checkpoint",
                                question_title: meta?.title || "Checkpoint",
                                question_text: meta?.prompt || "",
                                prompt_summary: (
                                  meta?.prompt ||
                                  activeItem?.title ||
                                  "Checkpoint"
                                ).slice(0, 180),
                                response_text: ans,
                                thinking_draft: thinking ?? "",
                                revision_number: meta?.revisionNumber ?? 1,
                                hints_used: 0,
                                outcome: "pending",
                              }).catch(() => {});
                              await sendMainTurn(ans, "chat", undefined, undefined, thinking);
                            })();
                          }}
                          onSubmitTask={(payload) => void handleSubmitTask(payload)}
                          onRunCode={(payload) => runCodeSandbox(payload)}
                          onRunDrill={handleRunDrillForActive}
                          onRequestNudge={(ctx, thinking) =>
                            void sendMainTurn(
                              `Preciso de uma dica sobre: ${ctx}`,
                              "nudge",
                              undefined,
                              undefined,
                              thinking
                            )
                          }
                          onSkipExplain={(ctx, thinking) =>
                            void sendMainTurn(
                              `Pular e explicar direto: ${ctx}`,
                              "skip_explain",
                              undefined,
                              undefined,
                              thinking
                            )
                          }
                          onApproveRoadmap={handleApproveRoadmapProposal}
                          onAdjustRoadmap={handleAdjustRoadmapProposal}
                        />
                      )}

                      {m.snippets && m.snippets.length > 0 && (
                        <div className="tags">
                          {m.snippets.map((s) => (
                            <span key={s}>{s}</span>
                          ))}
                        </div>
                      )}
                          </div>
                        </div>
                      </div>
                    );
                  });
                })()}

                {isStreaming && (
                  <div className="msg">
                    <div className="av ai">IA</div>
                    <div>
                      <div className="who">
                        <span>Tutor</span>
                        <span className="mono">· {activeModel}</span>
                      </div>
                      <TutorMessageBody
                        content={streamingText}
                        isStreaming
                        disabled
                        studySlug={study.slug}
                        sessionId={activeSessionId}
                        messageId="streaming"
                        onSubmitCheckpoint={() => {}}
                        onRequestNudge={() => {}}
                        onSkipExplain={() => {}}
                      />
                    </div>
                  </div>
                )}

                {unlockBanner && !isStreaming && (
                  <UnlockBannerCard
                    completed={unlockBanner.completed}
                    unlocked={unlockBanner.unlocked}
                    unlockedChallenge={unlockBanner.unlockedChallenge}
                    onOpenChallenge={handleOpenChallengeFromUnlock}
                    onAdvance={(unlocked) => {
                      setUnlockBanner(null);
                      void handleSelectSubitem(unlocked.item_id, unlocked.id, true);
                    }}
                    onReviewInNotebook={(completed) => {
                      setUnlockBanner(null);
                      setReviewTarget({
                        itemId: completed.item_id,
                        subitemId: completed.id,
                        subitemTitle: completed.title,
                      });
                      setCenterView("notebook");
                    }}
                    onOpenSummary={() => {
                      setUnlockBanner(null);
                      setSummaryOpen(true);
                    }}
                    onDismiss={() => setUnlockBanner(null)}
                  />
                )}
              </div>
            </div>
            )}
          </div>

          {centerView === "chat" && (
          <div className="composer">
            <div className="composer-in">
              <CliSetupAlert
                providers={providers}
                activeProvider={activeProvider}
                runtimeError={cliError}
                compact
                checking={recheckingProviders}
                onRecheck={() => void handleRecheckProviders()}
                onDismissError={() => setCliError(null)}
                onOpenConnections={() => setConnectionsOpen(true)}
                onCopy={(cmd, lbl) => {
                  void navigator.clipboard?.writeText(cmd);
                  onToast(`Comando ${lbl} copiado`);
                }}
              />
              {pendingAttachments.length > 0 && (
                <div className="composer-attachments">
                  {pendingAttachments.map((att) => (
                    <div key={att.id} className="composer-att-thumb">
                      <img src={att.url} alt={att.filename} />
                      <button
                        type="button"
                        aria-label={`Remover ${att.filename}`}
                        onClick={() =>
                          setPendingAttachments((prev) => prev.filter((x) => x.id !== att.id))
                        }
                      >
                        ×
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <input
                ref={imageInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                multiple
                style={{ display: "none" }}
                onChange={(e) => {
                  if (e.target.files) void handleAttachFiles(e.target.files);
                  e.target.value = "";
                }}
              />

              {showLessonChips && (
                <div className="eh-lesson-next-chips" role="group" aria-label="Próximo passo da aula">
                  <button
                    type="button"
                    className="eh-lesson-chip is-primary"
                    onClick={() =>
                      void sendMainTurn(
                        "Entendi a explicação, bora praticar! Começa com um exercício bem fácil (aquecimento).",
                        "chat"
                      )
                    }
                  >
                    Entendi, bora praticar →
                  </button>
                  <button
                    type="button"
                    className="eh-lesson-chip"
                    onClick={() =>
                      void sendMainTurn(
                        "Me explica de novo com outro exemplo prático e mais um diagrama visual.",
                        "chat"
                      )
                    }
                  >
                    Outro exemplo / diagrama
                  </button>
                </div>
              )}

              {composerCodeMode ? (
                <div className="composer-code-shell">
                  <div className="composer-code-bar">
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span className="eyebrow">Editor IDE · Syntax &amp; Lint</span>
                      <select
                        className="composer-lang-sel"
                        aria-label="Linguagem do código"
                        value={composerCodeLang}
                        onChange={(e) => setComposerCodeLang(e.target.value)}
                      >
                        <option value="rust">Rust</option>
                        <option value="python">Python</option>
                        <option value="typescript">TypeScript</option>
                        <option value="javascript">JavaScript</option>
                        <option value="sql">SQL</option>
                        <option value="go">Go</option>
                      </select>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ minHeight: 26, padding: "0 8px", fontSize: 11.5 }}
                        onClick={() => setComposerCodeMode(false)}
                      >
                        Voltar ao texto
                      </button>
                      {isStreaming ? (
                        <button
                          className="btn"
                          type="button"
                          style={{ minHeight: 28, fontSize: 12 }}
                          onClick={handleStopStream}
                        >
                          Parar geração
                        </button>
                      ) : (
                        <button
                          className="btn btn-primary"
                          type="button"
                          style={{
                            minHeight: 28,
                            fontSize: 12,
                            background: "var(--ac, #c8f25b)",
                            borderColor: "var(--ac, #c8f25b)",
                            color: "var(--on-ac, #0a0c0f)",
                          }}
                          disabled={!inputMsg.trim()}
                          onClick={handleSendComposerCode}
                        >
                          Enviar código (Ctrl+Enter)
                        </button>
                      )}
                    </div>
                  </div>
                  <IdeCodeEditor
                    value={inputMsg}
                    onChange={setInputMsg}
                    language={composerCodeLang}
                    disabled={isStreaming}
                    minHeight="140px"
                    maxHeight="340px"
                    ariaLabel="Editor de código no chat"
                    placeholder={`Escreva seu código ${composerCodeLang} aqui (syntax highlight + lint em tempo real)…`}
                    onSubmitShortcut={handleSendComposerCode}
                  />
                  <div
                    className="composer-foot"
                    style={{
                      ...composerFootStyle,
                      padding: "8px 10px",
                      borderTop: "1px solid var(--line, #252b35)",
                      background: "var(--s1, #11141a)",
                    }}
                  >
                    {composerSnippets}
                    <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 8, flex: "none" }}>
                      {composerModeSeg}
                    </span>
                  </div>
                </div>
              ) : (
                <form
                  className="box"
                  style={{
                    flexDirection: "column",
                    alignItems: "stretch",
                    gap: 6,
                    padding: "8px 10px 8px 12px",
                    borderRadius: 14,
                    background: "var(--s1, #11141a)",
                    borderColor: "var(--line, #252b35)",
                  }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    void sendMainTurn(inputMsg, "chat");
                  }}
                >
                  <textarea
                    ref={composerInputRef}
                    rows={1}
                    style={{ flex: "none", width: "100%" }}
                    className={composerLooksLikeCode ? "is-code" : undefined}
                    spellCheck={!composerLooksLikeCode}
                    value={inputMsg}
                    onChange={(e) => setInputMsg(e.target.value)}
                    onPaste={(e) => {
                      const items = e.clipboardData?.items;
                      if (!items) return;
                      const pastedImgs: File[] = [];
                      for (const item of Array.from(items)) {
                        if (item.type.startsWith("image/")) {
                          const file = item.getAsFile();
                          if (file) pastedImgs.push(file);
                        }
                      }
                      if (pastedImgs.length > 0) {
                        e.preventDefault();
                        void handleAttachFiles(pastedImgs);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Tab" && (inputMsg.includes("\n") || inputMsg.includes("{") || inputMsg.includes("```"))) {
                        e.preventDefault();
                        const el = e.currentTarget;
                        const start = el.selectionStart;
                        const end = el.selectionEnd;
                        const next = `${inputMsg.slice(0, start)}  ${inputMsg.slice(end)}`;
                        setInputMsg(next);
                        requestAnimationFrame(() => {
                          el.selectionStart = start + 2;
                          el.selectionEnd = start + 2;
                        });
                        return;
                      }
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        void sendMainTurn(inputMsg, "chat");
                      }
                    }}
                    placeholder="Pergunte sobre a aula, cole imagem (Ctrl+V) ou clique em </> Código…"
                  />

                  <div className="composer-foot" style={composerFootStyle}>
                    {composerSnippets}
                    <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 8, flex: "none" }}>
                      {composerModeSeg}
                      {isStreaming ? (
                        <button
                          className="btn"
                          type="button"
                          onClick={handleStopStream}
                          aria-label="Parar geração"
                        >
                          Parar geração
                        </button>
                      ) : (
                        <button
                          className="btn btn-primary btn-icon"
                          type="submit"
                          style={{
                            background: "var(--ac, #c8f25b)",
                            borderColor: "var(--ac, #c8f25b)",
                            color: "var(--on-ac, #0a0c0f)",
                            borderRadius: 10,
                          }}
                          disabled={!inputMsg.trim() && pendingAttachments.length === 0}
                          aria-label="Enviar"
                        >
                          <svg
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2.2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M12 19V5M6 11l6-6 6 6" />
                          </svg>
                        </button>
                      )}
                    </span>
                  </div>
                </form>
              )}

              <div className="composer-meta">
                <span>
                  {composerCodeMode
                    ? "Ctrl+Enter envia código · Lint e auto-indent ativos"
                    : "Enter envia · Shift+Enter quebra linha · </> Código abre editor IDE"}
                </span>
                <div className="meta-right">
                  <ModelSelector
                    providers={providers}
                    provider={activeProvider}
                    model={activeModel}
                    effort={activeEffort}
                    onChange={({ provider, model, effort }) => {
                      setActiveProvider(provider);
                      setActiveModel(model);
                      setActiveEffort(effort);
                    }}
                  />
                </div>
              </div>
            </div>
          </div>
          )}

          {chatStudioSplit && (
            <div className="eh-studio-work-col">
              <PracticalStudioPane
                study={study}
                activeItem={activeItem}
                activeSubitem={activeSubitem}
                messages={messages}
                cheatsheet={cheatsheet}
                runnerCapabilities={runnerCapabilities}
                disabled={isStreaming}
                onRunCode={(payload) => runCodeSandbox(payload)}
                onRunDrill={handleRunDrillForActive}
                onSendToTutor={(promptText) => void sendMainTurn(promptText, "chat")}
                onJumpToSubtopic={(itemId, subitemId) => {
                  void handleSelectSubitem(itemId, subitemId);
                }}
              />
            </div>
          )}
        </main>

        {/* SPLITTER DIREITO */}
        <div
          className={`split split-r ${draggingSide === "r" ? "active" : ""}`}
          role="separator"
          aria-orientation="vertical"
          aria-label="Redimensionar painel lateral (duplo-clique restaura)"
          aria-valuemin={MIN_COL}
          aria-valuemax={MAX_COL}
          aria-valuenow={cols.r}
          aria-disabled={rightCollapsed}
          tabIndex={0}
          onPointerDown={(e) => {
            if (rightCollapsed) return;
            e.preventDefault();
            setDraggingSide("r");
          }}
          onDoubleClick={() => setCols((prev) => ({ ...prev, r: DEF_COLS.r }))}
        />

        {/* DIREITA: Side-chat, Memória, Notas */}
        <aside className="col col-right" aria-label="Side-chat, memória e notas">
          <div className="col-head">
            <button
              className="btn btn-ghost btn-icon flip"
              type="button"
              aria-label={rightCollapsed ? "Expandir painel lateral" : "Recolher painel lateral"}
              aria-expanded={!rightCollapsed}
              onClick={() => setRightCollapsed((v) => !v)}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                aria-hidden="true"
              >
                <path d="m9 6 6 6-6 6" />
              </svg>
            </button>
            <span className="eyebrow">
              Paralelo · {config?.fast_model ?? activeModel}
            </span>
          </div>

          <span className="rail-hint">Cola & Side-chat</span>

          <div className="tabs" role="tablist" aria-label="Painel lateral">
            <button
              role="tab"
              aria-selected={rightTab === "cola"}
              onClick={() => {
                setRightTab("cola");
                void refreshCheatsheet(study.slug);
              }}
            >
              Cola{(cheatsheet?.total_cards ?? 0) > 0 ? ` (${cheatsheet?.total_cards})` : ""}
            </button>
            <button
              role="tab"
              aria-selected={rightTab === "chat"}
              onClick={() => setRightTab("chat")}
            >
              Side-chat
            </button>
            <button
              role="tab"
              aria-selected={rightTab === "sources"}
              onClick={() => setRightTab("sources")}
            >
              Fontes{sourcesCount > 0 ? ` (${sourcesCount})` : ""}
            </button>
            <button
              role="tab"
              aria-selected={rightTab === "memory"}
              onClick={() => setRightTab("memory")}
            >
              Memória
            </button>
            <button
              role="tab"
              aria-selected={rightTab === "files"}
              onClick={() => {
                setRightTab("files");
                void refreshStudyManifest(study.slug);
              }}
            >
              Arquivos
            </button>
            <button
              role="tab"
              aria-selected={rightTab === "reviews"}
              onClick={() => setRightTab("reviews")}
            >
              Revisões
              {(reviewQueue?.due_count ?? study.due_reviews_count ?? 0) > 0
                ? ` (${reviewQueue?.due_count ?? study.due_reviews_count ?? 0})`
                : ""}
            </button>
          </div>

          <div className="col-body">
            {rightTab === "cola" && (
              <section className="pane" role="tabpanel">
                <CheatsheetPanel
                  cheatsheet={cheatsheet}
                  loading={loadingCheatsheet}
                  activeItemId={activeItem?.id ?? null}
                  activeSubitemId={study.active_subitem_id ?? null}
                  onRefresh={() => void refreshCheatsheet(study.slug)}
                  onJumpToSubtopic={(itemId, subitemId) => {
                    void handleSelectSubitem(itemId, subitemId);
                  }}
                />
              </section>
            )}
            {rightTab === "chat" && (
              <section className="pane" role="tabpanel">
                <p className="hint" style={{ margin: 0 }}>
                  Dúvidas paralelas ficam aqui, sem poluir a linha principal da aula.
                </p>
                <div className="side-msgs">
                  {sideMessages.map((sm) => (
                    <div
                      key={sm.id}
                      className={`bubble ${sm.role === "user" ? "me" : "ai"}`}
                    >
                      {sm.role === "assistant" && sm.model && (
                        <small>{sm.model}</small>
                      )}
                      {sm.role === "user" ? (
                        sm.content
                      ) : (
                        <MarkdownRenderer content={sm.content} className="prose" />
                      )}
                    </div>
                  ))}
                  {sideStreaming && (
                    <div className="bubble ai caret">
                      <small>{config?.fast_model ?? activeModel}</small>
                      <MarkdownRenderer content={sideStreamText} className="prose" />
                    </div>
                  )}
                </div>

                <form
                  className="side-form"
                  onSubmit={(e) => void handleSendSideChat(e)}
                >
                  <input
                    className="input"
                    value={sideInput}
                    onChange={(e) => setSideInput(e.target.value)}
                    placeholder="Dúvida rápida…"
                  />
                  {sideStreaming ? (
                    <button
                      className="btn"
                      type="button"
                      onClick={() => sideAbortRef.current?.abort()}
                    >
                      Parar
                    </button>
                  ) : (
                    <button
                      className="btn btn-icon"
                      type="submit"
                      disabled={!sideInput.trim()}
                      aria-label="Enviar dúvida"
                    >
                      →
                    </button>
                  )}
                </form>
              </section>
            )}

            {rightTab === "sources" && (
              <SourcesPanel
                slug={study.slug}
                activeItemId={activeItem?.id ?? null}
                onSourcesChanged={(count) => {
                  setSourcesCount(count);
                  void refreshStudyManifest(study.slug);
                }}
                onToast={onToast}
              />
            )}

            {rightTab === "memory" && (
              <section className="pane" role="tabpanel">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span className="eyebrow">memory.md</span>
                    <span className="hint mono" style={{ fontSize: 10.5 }}>
                      {memorySaveState === "saving"
                        ? "Salvando…"
                        : memorySaveState === "dirty"
                        ? "Não salvo"
                        : "Salvo"}
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      className="btn"
                      type="button"
                      style={{ minHeight: 30, fontSize: 12 }}
                      disabled={observingMemory}
                      onClick={() => void handleObserveMemory()}
                    >
                      {observingMemory ? "Atualizando…" : "Atualizar memória agora"}
                    </button>
                    <button
                      className="btn btn-primary"
                      type="button"
                      style={{ minHeight: 30, fontSize: 12 }}
                      disabled={savingMemory}
                      onClick={() => void handleSaveMemory()}
                    >
                      Salvar
                    </button>
                  </div>
                </div>
                <textarea
                  className="textarea notes"
                  value={memoryDraft}
                  onChange={(e) => {
                    setMemoryDraft(e.target.value);
                    setMemorySaveState("dirty");
                  }}
                />
              </section>
            )}

            {rightTab === "files" && (
              <section className="pane" role="tabpanel">
                {study.data_dir && (
                  <div className="path-bar">
                    <span title={study.data_dir}>Pasta: {study.data_dir}</span>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                      onClick={() => {
                        void navigator.clipboard?.writeText(study.data_dir ?? "");
                        onToast("Caminho copiado");
                      }}
                    >
                      Copiar
                    </button>
                  </div>
                )}

                {study.files_manifest && study.files_manifest.length > 0 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <span className="eyebrow">Arquivos do estudo (EstudosHub)</span>
                    {study.files_manifest.map((f) => (
                      <div key={f.rel_path} className="file-manifest-row">
                        <div style={{ minWidth: 0 }}>
                          <div
                            className="mono"
                            style={{
                              fontSize: 12,
                              color: f.exists ? "var(--tx, #e9ecf0)" : "var(--mu, #8d96a3)",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {f.rel_path}
                          </div>
                          <div className="hint mono" style={{ fontSize: 10.5 }}>
                            {f.exists ? `${f.size_bytes} bytes` : "ainda não criado"}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                          onClick={() => {
                            void navigator.clipboard?.writeText(f.abs_path);
                            onToast(`Caminho de ${f.rel_path} copiado`);
                          }}
                        >
                          Copiar caminho
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    paddingTop: 8,
                    borderTop: "1px solid var(--line)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span className="eyebrow">notes.md</span>
                    <span className="hint mono" style={{ fontSize: 10.5 }}>
                      {notesSaveState === "saving"
                        ? "Salvando…"
                        : notesSaveState === "dirty"
                        ? "Não salvo"
                        : "Salvo"}
                    </span>
                  </div>
                  <button
                    className="btn btn-primary"
                    type="button"
                    style={{ minHeight: 30, fontSize: 12 }}
                    disabled={savingNotes}
                    onClick={() => void handleSaveNotes()}
                  >
                    {savingNotes ? "Salvando…" : "Salvar notas"}
                  </button>
                </div>
                <textarea
                  className="textarea notes"
                  value={notesDraft}
                  onChange={(e) => {
                    setNotesDraft(e.target.value);
                    setNotesSaveState("dirty");
                  }}
                />
              </section>
            )}

            {rightTab === "reviews" && (
              <ReviewQueuePanel
                slug={study.slug}
                queue={reviewQueue}
                refreshKey={refreshKey}
                disabled={isStreaming}
                onQueueChange={setReviewQueue}
                onStartReview={(item) => void handleStartReview(item)}
                onToast={onToast}
              />
            )}
          </div>
        </aside>
      </div>

      {/* Gaveta Perfil do Tutor (5 alavancas) */}
      {profileOpen && <div className="scrim" onClick={() => setProfileOpen(false)} />}
      <aside
        className={`drawer ${profileOpen ? "open" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawerTitle"
      >
        <div className="drawer-head">
          <div>
            <h2 id="drawerTitle">Perfil do Tutor</h2>
            <span className="hint">tutor.config.json · 5 alavancas</span>
          </div>
          <button
            className="btn btn-ghost btn-icon"
            type="button"
            aria-label="Fechar"
            onClick={() => setProfileOpen(false)}
          >
            ✕
          </button>
        </div>

        {config && (
          <div className="drawer-body">
            <div className="lever">
              <div className="lever-label">
                Idioma <span>language</span>
              </div>
              <div className="chips">
                {["pt-BR", "en-US"].map((lang) => (
                  <button
                    key={lang}
                    type="button"
                    aria-pressed={config.language === lang}
                    onClick={() => void handleUpdateConfig({ language: lang })}
                  >
                    {lang}
                  </button>
                ))}
              </div>
            </div>

            <div className="lever">
              <div className="lever-label">
                Estilo de Explicação <span>explanation_style</span>
              </div>
              <div className="chips">
                {(
                  [
                    ["didactic", "Didático"],
                    ["dev", "Direto / Dev"],
                    ["first_principles", "Primeiros Princípios"],
                    ["socratic", "Socrático"],
                  ] as [ExplanationStyle, string][]
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={config.explanation_style === val}
                    onClick={() =>
                      void handleUpdateConfig({ explanation_style: val })
                    }
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="lever">
              <div className="lever-label">
                Tom de Voz <span>voice_tone</span>
              </div>
              <div className="chips">
                {(
                  [
                    ["partner", "Parceiro"],
                    ["objective", "Objetivo"],
                    ["demanding", "Exigente"],
                  ] as [VoiceTone, string][]
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={config.voice_tone === val}
                    onClick={() => void handleUpdateConfig({ voice_tone: val })}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="lever">
              <div className="lever-label">
                Ritmo / Cadência <span>pace</span>
              </div>
              <div className="chips">
                {(
                  [
                    ["free", "Livre"],
                    ["checkpoints", "Checkpoints"],
                    ["predict_teach_check", "Predict → Teach → Check"],
                  ] as [StudyPace, string][]
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={config.pace === val}
                    onClick={() => void handleUpdateConfig({ pace: val })}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <div className="lever">
              <div className="lever-label">
                Formato de Q&A <span>qa_format</span>
              </div>
              <div className="chips">
                {(
                  [
                    ["mixed", "Misto"],
                    ["multiple_choice", "Múltipla escolha"],
                    ["feynman", "Feynman"],
                    ["code", "Código"],
                  ] as [QaFormat, string][]
                ).map(([val, lbl]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={config.qa_format === val}
                    onClick={() => void handleUpdateConfig({ qa_format: val })}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
            </div>

            <button
              className="btn"
              type="button"
              onClick={() => {
                setProfileOpen(false);
                void handleOpenPromptPreview();
              }}
            >
              Ver Prompt Final Montado
            </button>
          </div>
        )}
      </aside>

      {/* Modal Ver Prompt Final */}
      {promptOpen && (
        <>
          <div className="scrim" onClick={() => setPromptOpen(false)} />
          <div
            className="modal wide"
            role="dialog"
            aria-modal="true"
            aria-labelledby="pmT"
          >
            <div className="modal-head">
              <div>
                <h2 id="pmT">Prompt final montado</h2>
                <span className="hint">
                  Exatamente o que vai para{" "}
                  <b style={{ color: "var(--white)" }}>{activeModel}</b>.
                </span>
              </div>
              <button
                className="btn btn-ghost btn-icon"
                type="button"
                aria-label="Fechar"
                onClick={() => setPromptOpen(false)}
              >
                ✕
              </button>
            </div>
            <pre className="pp">
              {loadingPrompt
                ? "Gerando prévia…"
                : promptPreview
                ? `=== SYSTEM PROMPT ===\n${promptPreview.system_prompt}\n\n=== USER PROMPT ===\n${promptPreview.user_prompt}`
                : "Sem dados."}
            </pre>
            <div className="modal-foot" style={{ justifyContent: "space-between" }}>
              <span className="tokens">
                {promptPreview
                  ? `${promptPreview.estimated_chars} caracteres`
                  : ""}
              </span>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  className="btn"
                  type="button"
                  onClick={() => {
                    setPromptOpen(false);
                    setProfileOpen(true);
                  }}
                >
                  Ajustar Perfil do Tutor
                </button>
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={!promptPreview}
                  onClick={() => {
                    if (!promptPreview) return;
                    void navigator.clipboard.writeText(
                      `${promptPreview.system_prompt}\n\n${promptPreview.user_prompt}`
                    );
                    onToast("Prompt copiado");
                  }}
                >
                  Copiar prompt
                </button>
              </div>
            </div>
          </div>
        </>
      )}

      {/* Modal Conexões de IA */}
      {connectionsOpen && (
        <>
          <div className="scrim" onClick={() => setConnectionsOpen(false)} />
          <div
            className="modal wide"
            role="dialog"
            aria-modal="true"
            aria-labelledby="connModalTitle"
          >
            <div className="modal-head">
              <div>
                <h2 id="connModalTitle">Conexões de IA</h2>
                <span className="hint">Gerencie CLIs locais e API keys sem sair da aula</span>
              </div>
              <button
                className="btn btn-ghost btn-icon"
                type="button"
                aria-label="Fechar"
                onClick={() => setConnectionsOpen(false)}
              >
                ✕
              </button>
            </div>
            <div style={{ overflowY: "auto", maxHeight: "65vh", paddingRight: 4 }}>
              <AiConnectionsPanel
                providers={providers}
                checkingProviders={recheckingProviders}
                onRefreshProviders={handleRecheckProviders}
                onToast={onToast}
              />
            </div>
            <div className="modal-foot">
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => setConnectionsOpen(false)}
              >
                Fechar
              </button>
            </div>
          </div>
        </>
      )}

      {/* Modal Arquivo Fonte Read-Only */}
      {fileModal && (
        <>
          <div className="scrim" onClick={() => setFileModal(null)} />
          <div
            className="modal wide"
            role="dialog"
            aria-modal="true"
            aria-labelledby="fmT"
          >
            <div className="modal-head">
              <div>
                <h2 id="fmT" className="mono" style={{ fontSize: 15 }}>
                  {fileModal.path}
                </h2>
                <span className="hint">Arquivo local em modo somente leitura</span>
              </div>
              <button
                className="btn btn-ghost btn-icon"
                type="button"
                aria-label="Fechar"
                onClick={() => setFileModal(null)}
              >
                ✕
              </button>
            </div>
            <pre className="pp">{fileModal.content}</pre>
            <div className="modal-foot">
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => setFileModal(null)}
              >
                Fechar
              </button>
            </div>
          </div>
        </>
      )}
      <SessionSummaryModal
        slug={study.slug}
        open={summaryOpen}
        onClose={() => setSummaryOpen(false)}
        onStartReviewNow={() => {
          const firstDue =
            reviewQueue?.items.find(
              (it) => !it.due_at || Date.parse(it.due_at) <= Date.now()
            ) ?? reviewQueue?.items[0];
          if (firstDue) {
            void handleStartReview(firstDue);
          } else {
            setRightCollapsed(false);
            setRightTab("reviews");
          }
        }}
      />
    </div>
  );
}
