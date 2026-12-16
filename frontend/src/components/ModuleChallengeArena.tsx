import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  generateModuleChallenge,
  getModuleChallenge,
  revealChallengeHint,
  runChallengeProblem,
  saveChallengeDraft,
  skipModuleChallenge,
} from "../lib/apiClient";
import type {
  ChallengeDifficulty,
  ChallengeProblem,
  ChallengeRunResponse,
  ModuleChallengeSet,
  RunnerLanguage,
  UnlockedSubitemInfo,
} from "../types/contracts";
import { IdeCodeEditor, parseCompilerDiagnostics } from "./IdeCodeEditor";
import { MarkdownRenderer } from "./MarkdownRenderer";

export interface ModuleChallengeArenaProps {
  slug: string;
  itemId: string;
  itemTitle: string;
  moduleNumber?: number;
  onBackToChat: () => void;
  onToast?: (message: string) => void;
  /** Chamado quando o backend devolve progresso novo (side bar precisa atualizar). */
  onProgress?: () => void;
  /** CTA após concluir 3/3: leva ao próximo módulo quando o backend devolveu um. */
  onCompleteChallenge?: (unlocked: UnlockedSubitemInfo | null) => void;
  /** CTA após pular: leva ao próximo módulo quando o backend devolveu um. */
  onSkipChallenge?: (unlocked: UnlockedSubitemInfo | null) => void;
}

export type ArenaLeftTab = "description" | "hints" | "tutor";
export type ArenaConsoleTab = "cases" | "result";

const DIFFICULTY_LABEL: Record<ChallengeDifficulty, string> = {
  easy: "Easy",
  medium: "Medium",
  hard: "Hard",
};

const DIFFICULTY_COLOR: Record<ChallengeDifficulty, string> = {
  easy: "#22c55e",
  medium: "#f4be57",
  hard: "#ff8f70",
};

const LANGUAGE_LABEL: Record<RunnerLanguage, string> = {
  rust: "RUST",
  python: "PYTHON",
  javascript: "JAVASCRIPT",
};

const DIFFICULTY_RANK: Record<ChallengeDifficulty, number> = {
  easy: 0,
  medium: 1,
  hard: 2,
};

function sortChallengeProblems(problems: ChallengeProblem[]): ChallengeProblem[] {
  return [...problems].sort(
    (a, b) => DIFFICULTY_RANK[a.difficulty] - DIFFICULTY_RANK[b.difficulty]
  );
}

function formatClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

export function ModuleChallengeArena({
  slug,
  itemId,
  itemTitle,
  moduleNumber,
  onBackToChat,
  onToast,
  onProgress,
  onCompleteChallenge,
  onSkipChallenge,
}: ModuleChallengeArenaProps) {
  const [challengeSet, setChallengeSet] = useState<ModuleChallengeSet | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeProblemId, setActiveProblemId] = useState<string | null>(null);
  const [leftTab, setLeftTab] = useState<ArenaLeftTab>("description");
  const [consoleTab, setConsoleTab] = useState<ArenaConsoleTab>("cases");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<"run" | "submit" | "hint" | "skip" | "regen" | null>(
    null
  );
  const [lastRun, setLastRun] = useState<ChallengeRunResponse | null>(null);
  const [selectedCase, setSelectedCase] = useState(0);
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const [confirmingSkip, setConfirmingSkip] = useState(false);
  const [confirmingRegen, setConfirmingRegen] = useState(false);
  const [tutorBadge, setTutorBadge] = useState(false);
  const [unlockedNext, setUnlockedNext] = useState<UnlockedSubitemInfo | null>(null);

  const lastProblemIdRef = useRef<string | null>(null);
  const inFlightRef = useRef(false);
  const loadRequestRef = useRef(0);
  const initialLoadKeyRef = useRef<string | null>(null);
  const savedCodeRef = useRef<{ problemId: string; code: string } | null>(null);
  const activeTargetRef = useRef<{ slug: string; itemId: string }>({ slug, itemId });
  const latestDraftRef = useRef<{
    slug: string;
    itemId: string;
    problemId: string | null;
    code: string;
  }>({ slug, itemId, problemId: null, code: "" });

  const loadChallenge = useCallback(
    async (generateIfMissing: boolean) => {
      const requestId = ++loadRequestRef.current;
      setLoading(true);
      setLoadError(null);
      try {
        let loaded = await getModuleChallenge(slug, itemId);
        if (!loaded && generateIfMissing) {
          loaded = await generateModuleChallenge(slug, itemId);
        }
        if (requestId !== loadRequestRef.current) return;
        if (loaded) {
          setChallengeSet(loaded);
          lastProblemIdRef.current = null;
        }
      } catch (err) {
        if (requestId === loadRequestRef.current) {
          setLoadError(errorMessage(err, "Erro ao carregar o desafio do módulo"));
        }
      } finally {
        if (requestId === loadRequestRef.current) setLoading(false);
      }
    },
    [slug, itemId]
  );

  useEffect(() => {
    // StrictMode monta o efeito duas vezes: gera o desafio só uma vez por módulo.
    const loadKey = `${slug}::${itemId}`;
    if (initialLoadKeyRef.current === loadKey) return;
    initialLoadKeyRef.current = loadKey;
    void loadChallenge(true);
  }, [loadChallenge, slug, itemId]);

  // Troca de módulo dentro da arena: zera o estado antes de buscar o novo set.
  useEffect(() => {
    activeTargetRef.current = { slug, itemId };
    inFlightRef.current = false;
    setBusy(null);
    setChallengeSet(null);
    setActiveProblemId(null);
    setLastRun(null);
    setUnlockedNext(null);
    setLeftTab("description");
    setTutorBadge(false);
    setConfirmingSkip(false);
    setConfirmingRegen(false);
    lastProblemIdRef.current = null;
    savedCodeRef.current = null;
  }, [slug, itemId]);

  const problems = useMemo(
    () => sortChallengeProblems(challengeSet?.problems ?? []),
    [challengeSet]
  );

  const activeIndex = useMemo(() => {
    if (!activeProblemId) return -1;
    return problems.findIndex((p) => p.id === activeProblemId);
  }, [problems, activeProblemId]);

  const activeProblem = activeIndex >= 0 ? problems[activeIndex] : null;

  const visibleCases = useMemo(
    () => (activeProblem?.test_cases ?? []).filter((tc) => !tc.hidden),
    [activeProblem]
  );
  const hiddenCount = useMemo(
    () => (activeProblem?.test_cases ?? []).filter((tc) => tc.hidden).length,
    [activeProblem]
  );

  const attempts = activeProblem?.attempts ?? [];
  const allSolved = problems.length > 0 && problems.every((p) => p.status === "solved");

  // Garante um problema ativo (o primeiro não bloqueado) quando o set chega.
  useEffect(() => {
    if (problems.length === 0) {
      setActiveProblemId(null);
      return;
    }
    setActiveProblemId((prev) => {
      const current = prev ? problems.find((p) => p.id === prev) : undefined;
      if (current && current.status !== "locked") return prev;
      const firstOpen = problems.find((p) => p.status !== "locked");
      return (firstOpen ?? problems[0]).id;
    });
  }, [problems]);

  // Sincroniza o editor apenas ao trocar de problema (nunca após submit/autosave).
  useEffect(() => {
    if (!activeProblem) return;
    if (lastProblemIdRef.current === activeProblem.id) return;
    lastProblemIdRef.current = activeProblem.id;
    const initial = activeProblem.user_code || activeProblem.starter_code;
    setCode(initial);
    savedCodeRef.current = { problemId: activeProblem.id, code: initial };
    setSaveState("idle");
    setLastRun(null);
    setSelectedCase(0);
    setConsoleTab("cases");
    setConfirmingSkip(false);
    setConfirmingRegen(false);
  }, [activeProblem]);

  const flushPendingDraft = () => {
    const latest = latestDraftRef.current;
    const saved = savedCodeRef.current;
    if (!latest.problemId || !saved || saved.problemId !== latest.problemId) return;
    if (latest.code === saved.code) return;
    const { slug: tSlug, itemId: tItem, problemId: tProb, code: tCode } = latest;
    savedCodeRef.current = { problemId: tProb, code: tCode };
    void saveChallengeDraft(tSlug, tItem, tProb, tCode).catch(() => {});
  };

  // Auto-salvo com debounce de 900ms (com flush ao trocar de problema ou desmontar).
  useEffect(() => {
    latestDraftRef.current = {
      slug,
      itemId,
      problemId: activeProblem?.id ?? null,
      code,
    };
    if (!activeProblem) return;
    const saved = savedCodeRef.current;
    if (!saved || saved.problemId !== activeProblem.id) return;
    if (code === saved.code) {
      setSaveState((prev) => (prev === "saving" ? "idle" : prev));
      return;
    }

    setSaveState("saving");
    const problemId = activeProblem.id;
    const reqSlug = slug;
    const reqItemId = itemId;
    const timer = window.setTimeout(() => {
      void saveChallengeDraft(reqSlug, reqItemId, problemId, code)
        .then((next) => {
          if (
            activeTargetRef.current.slug !== reqSlug ||
            activeTargetRef.current.itemId !== reqItemId
          ) {
            return;
          }
          savedCodeRef.current = { problemId, code };
          setChallengeSet(next);
          setSaveState("saved");
        })
        .catch(() => {
          if (
            activeTargetRef.current.slug === reqSlug &&
            activeTargetRef.current.itemId === reqItemId
          ) {
            setSaveState("idle");
          }
        });
    }, 900);

    return () => window.clearTimeout(timer);
  }, [code, activeProblem, slug, itemId]);

  useEffect(() => {
    return () => {
      flushPendingDraft();
    };
  }, []);

  const selectProblem = (problem: ChallengeProblem) => {
    if (problem.status === "locked" || busy) return;
    flushPendingDraft();
    setActiveProblemId(problem.id);
    setLeftTab("description");
    setTutorBadge(false);
  };

  const handleRun = async (submit: boolean) => {
    if (!activeProblem || inFlightRef.current) return;
    const reqSlug = slug;
    const reqItemId = itemId;
    inFlightRef.current = true;
    setBusy(submit ? "submit" : "run");
    try {
      const res = await runChallengeProblem(reqSlug, reqItemId, activeProblem.id, {
        code,
        mode: submit ? "submit" : "run",
      });
      if (
        activeTargetRef.current.slug !== reqSlug ||
        activeTargetRef.current.itemId !== reqItemId
      ) {
        return;
      }
      savedCodeRef.current = { problemId: activeProblem.id, code };
      setLastRun(res);
      setSelectedCase(0);
      setConsoleTab("result");
      if (res.challenge_set) {
        setChallengeSet(res.challenge_set);
      }
      if (res.unlocked_next_module) {
        setUnlockedNext(res.unlocked_next_module);
      }
      if (submit) {
        if (!res.passed_all && res.ai_feedback) {
          setLeftTab("tutor");
          setTutorBadge(true);
        }
        onProgress?.();
      }
    } catch (err) {
      if (
        activeTargetRef.current.slug === reqSlug &&
        activeTargetRef.current.itemId === reqItemId
      ) {
        onToast?.(errorMessage(err, "Erro ao executar o código"));
      }
    } finally {
      if (
        activeTargetRef.current.slug === reqSlug &&
        activeTargetRef.current.itemId === reqItemId
      ) {
        inFlightRef.current = false;
        setBusy(null);
      }
    }
  };

  const handleRevealHint = async () => {
    if (!activeProblem || inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy("hint");
    try {
      const res = await revealChallengeHint(slug, itemId, activeProblem.id);
      setChallengeSet((prev) =>
        prev
          ? {
              ...prev,
              problems: prev.problems.map((problem) =>
                problem.id === res.problem_id
                  ? { ...problem, hints_revealed: res.hints_revealed }
                  : problem
              ),
            }
          : prev
      );
      setLeftTab("hints");
    } catch (err) {
      onToast?.(errorMessage(err, "Erro ao revelar dica"));
    } finally {
      inFlightRef.current = false;
      setBusy(null);
    }
  };

  const handleSkip = async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy("skip");
    setConfirmingSkip(false);
    try {
      const res = await skipModuleChallenge(slug, itemId);
      setChallengeSet(res.challenge_set);
      setUnlockedNext(res.unlocked_next_module ?? null);
      onProgress?.();
      onToast?.("Desafio do módulo pulado");
    } catch (err) {
      onToast?.(errorMessage(err, "Erro ao pular o desafio"));
    } finally {
      inFlightRef.current = false;
      setBusy(null);
    }
  };

  const handleRegenerate = async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setBusy("regen");
    setConfirmingRegen(false);
    try {
      const next = await generateModuleChallenge(slug, itemId, {
        force_regenerate: true,
      });
      setChallengeSet(next);
      lastProblemIdRef.current = null;
      setLastRun(null);
      setUnlockedNext(null);
      onProgress?.();
      onToast?.("Desafios regenerados");
    } catch (err) {
      onToast?.(errorMessage(err, "Erro ao regerar o desafio"));
    } finally {
      inFlightRef.current = false;
      setBusy(null);
    }
  };

  const resetCode = () => {
    if (!activeProblem) return;
    setCode(activeProblem.starter_code);
  };

  const nextProblem =
    activeIndex >= 0 && activeIndex + 1 < problems.length
      ? problems[activeIndex + 1]
      : null;
  const nextProblemUnlocked = Boolean(nextProblem && nextProblem.status !== "locked");

  const diagnostics = useMemo(
    () => parseCompilerDiagnostics(lastRun?.stderr ?? "", activeProblem?.language),
    [lastRun?.stderr, activeProblem?.language]
  );

  const selectedResult = lastRun?.test_results[selectedCase] ?? null;
  const moduleLabel = String(moduleNumber ?? 1).padStart(2, "0");

  return (
    <section className="arena-shell" aria-label="Desafio do Módulo">
      <header className="arena-topbar">
        <div className="arena-topbar-left">
          <button
            type="button"
            className="btn btn-ghost arena-back"
            onClick={onBackToChat}
          >
            ← Voltar para a Aula
          </button>
          <div className="arena-title-badge">
            <span className="mono arena-module-tag">
              Desafio do Módulo · {moduleLabel}
            </span>
            <strong className="arena-module-title" title={itemTitle}>
              {itemTitle}
            </strong>
          </div>
        </div>

        <div className="arena-stepper" role="tablist" aria-label="Desafios do módulo">
          {problems.map((problem, idx) => {
            const locked = problem.status === "locked";
            const solved = problem.status === "solved";
            const active = problem.id === activeProblem?.id;
            return (
              <button
                key={problem.id}
                type="button"
                role="tab"
                className={[
                  "arena-diff-pill",
                  active ? "is-active" : "",
                  solved ? "is-solved" : "",
                  locked ? "is-locked" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                data-difficulty={problem.difficulty}
                aria-selected={active}
                aria-disabled={locked ? "true" : undefined}
                disabled={locked || busy !== null}
                title={
                  locked
                    ? "Resolva o desafio anterior para liberar"
                    : problem.title
                }
                onClick={() => selectProblem(problem)}
              >
                <span
                  className="arena-diff-dot"
                  style={{ background: DIFFICULTY_COLOR[problem.difficulty] }}
                  aria-hidden="true"
                />
                <span className="arena-diff-label">
                  {idx + 1} · {DIFFICULTY_LABEL[problem.difficulty]}
                </span>
                {solved && (
                  <span className="arena-diff-check" aria-hidden="true">
                    ✓
                  </span>
                )}
                {locked && (
                  <svg
                    className="arena-diff-lock"
                    width="11"
                    height="11"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    aria-hidden="true"
                  >
                    <rect x="4" y="11" width="16" height="10" rx="2" />
                    <path d="M8 11V7a4 4 0 0 1 8 0v4" />
                  </svg>
                )}
              </button>
            );
          })}
        </div>

        <div className="arena-actions">
          <button
            type="button"
            className="btn btn-ghost arena-run"
            disabled={!activeProblem || busy !== null}
            onClick={() => void handleRun(false)}
          >
            {busy === "run" ? "Rodando…" : "▶ Rodar"}
          </button>
          <button
            type="button"
            className="btn btn-primary arena-submit"
            disabled={!activeProblem || busy !== null}
            onClick={() => void handleRun(true)}
          >
            {busy === "submit" ? "Submetendo…" : "✓ Submeter"}
          </button>
          {confirmingSkip ? (
            <span className="arena-inline-confirm" role="group" aria-label="Confirmar pular desafio">
              <button
                type="button"
                className="btn btn-ghost arena-danger"
                disabled={busy !== null}
                onClick={() => void handleSkip()}
              >
                Confirmar pular
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setConfirmingSkip(false)}
              >
                Cancelar
              </button>
            </span>
          ) : (
            <button
              type="button"
              className="btn btn-ghost arena-skip"
              disabled={busy !== null || !challengeSet}
              onClick={() => {
                setConfirmingRegen(false);
                setConfirmingSkip(true);
              }}
            >
              Pular desafio
            </button>
          )}
          {confirmingRegen ? (
            <span className="arena-inline-confirm" role="group" aria-label="Confirmar regerar desafio">
              <button
                type="button"
                className="btn btn-ghost arena-danger"
                disabled={busy !== null}
                onClick={() => void handleRegenerate()}
              >
                Confirmar regerar
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setConfirmingRegen(false)}
              >
                Cancelar
              </button>
            </span>
          ) : (
            <button
              type="button"
              className="btn btn-ghost arena-regen"
              disabled={busy !== null}
              onClick={() => {
                setConfirmingSkip(false);
                setConfirmingRegen(true);
              }}
            >
              Regerar
            </button>
          )}
        </div>
      </header>

      {!challengeSet ? (
        <div className="arena-empty" role="status" aria-live="polite">
          {loadError ? (
            <>
              <p className="arena-empty-title" role="alert">
                Não foi possível preparar o desafio deste módulo.
              </p>
              <p className="hint">{loadError}</p>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void loadChallenge(true)}
              >
                Tentar novamente
              </button>
            </>
          ) : (
            <>
              <span className="arena-spinner" aria-hidden="true" />
              <p className="arena-empty-title">
                Gerando 3 desafios (Easy, Medium e Hard) baseados nos subtópicos do
                módulo…
              </p>
              <p className="hint">
                {loading
                  ? "Isso acontece só na primeira abertura do desafio."
                  : "Nenhum desafio disponível para este módulo."}
              </p>
            </>
          )}
        </div>
      ) : !activeProblem ? (
        <div className="arena-empty">
          <p className="arena-empty-title">Este módulo ainda não tem desafios.</p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy !== null}
            onClick={() => void handleRegenerate()}
          >
            Gerar desafios
          </button>
        </div>
      ) : (
        <>
          {challengeSet.skipped && (
            <div className="arena-notice" role="status">
              <span>
                Desafio do módulo pulado.
                {unlockedNext
                  ? ` Próximo módulo liberado: ${unlockedNext.title}`
                  : " Você pode regerar quando quiser."}
              </span>
              {unlockedNext ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => onSkipChallenge?.(unlockedNext)}
                >
                  Avançar para {unlockedNext.title} →
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setConfirmingRegen(true)}
                >
                  Regerar desafio
                </button>
              )}
            </div>
          )}

          <div className="arena-split">
            <div className="arena-left">
              <div className="arena-left-tabs" role="tablist" aria-label="Conteúdo do desafio">
                <button
                  type="button"
                  role="tab"
                  className={leftTab === "description" ? "is-active" : ""}
                  aria-selected={leftTab === "description"}
                  onClick={() => setLeftTab("description")}
                >
                  Descrição
                </button>
                <button
                  type="button"
                  role="tab"
                  className={leftTab === "hints" ? "is-active" : ""}
                  aria-selected={leftTab === "hints"}
                  onClick={() => {
                    setLeftTab("hints");
                    setTutorBadge(false);
                  }}
                >
                  Dicas ({activeProblem.hints_revealed}/{activeProblem.hints.length})
                </button>
                <button
                  type="button"
                  role="tab"
                  className={leftTab === "tutor" ? "is-active" : ""}
                  aria-selected={leftTab === "tutor"}
                  onClick={() => {
                    setLeftTab("tutor");
                    setTutorBadge(false);
                  }}
                >
                  Tutor IA ({attempts.length})
                  {tutorBadge && (
                    <span className="arena-tab-badge" aria-label="Nova análise da IA" />
                  )}
                </button>
              </div>

              <div className="arena-left-body">
                {leftTab === "description" && (
                  <div className="arena-description">
                    <h2 className="arena-problem-title">{activeProblem.title}</h2>
                    <div className="arena-problem-meta">
                      <span
                        className="arena-badge"
                        data-difficulty={activeProblem.difficulty}
                      >
                        {DIFFICULTY_LABEL[activeProblem.difficulty]}
                      </span>
                      <span className="arena-lang-badge mono">
                        {LANGUAGE_LABEL[activeProblem.language] ??
                          activeProblem.language.toUpperCase()}
                      </span>
                    </div>

                    <MarkdownRenderer
                      content={activeProblem.statement}
                      className="arena-prose prose"
                    />

                    {activeProblem.examples.length > 0 && (
                      <>
                        <h4 className="arena-section-label">Exemplos</h4>
                        {activeProblem.examples.map((example, idx) => (
                          <div className="arena-example" key={idx}>
                            <div className="arena-example-head">Exemplo {idx + 1}</div>
                            <div className="arena-io-row">
                              <span>Input</span>
                              <pre className="mono">{example.input}</pre>
                            </div>
                            <div className="arena-io-row">
                              <span>Output</span>
                              <pre className="mono">{example.output}</pre>
                            </div>
                            {example.explanation && (
                              <div className="arena-io-row">
                                <span>Explicação</span>
                                <p>{example.explanation}</p>
                              </div>
                            )}
                          </div>
                        ))}
                      </>
                    )}

                    {activeProblem.constraints.length > 0 && (
                      <>
                        <h4 className="arena-section-label">Restrições</h4>
                        <ul className="arena-constraints">
                          {activeProblem.constraints.map((item, idx) => (
                            <li key={idx} className="mono">
                              {item}
                            </li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                )}

                {leftTab === "hints" && (
                  <div className="arena-hints">
                    {activeProblem.hints
                      .slice(0, activeProblem.hints_revealed)
                      .map((hint, idx) => (
                        <div className="arena-hint" key={idx}>
                          <div className="arena-hint-head">Dica {idx + 1}</div>
                          <p>{hint}</p>
                        </div>
                      ))}
                    {activeProblem.hints_revealed === 0 && (
                      <p className="hint">
                        Dicas são reveladas uma por vez. Use quando travar — elas contam
                        para o seu histórico.
                      </p>
                    )}
                    {activeProblem.hints.length === 0 ? (
                      <p className="hint">Este desafio não tem dicas.</p>
                    ) : activeProblem.hints_revealed < activeProblem.hints.length ? (
                      <button
                        type="button"
                        className="btn btn-ghost arena-hint-btn"
                        disabled={busy === "hint"}
                        onClick={() => void handleRevealHint()}
                      >
                        {busy === "hint"
                          ? "Revelando…"
                          : `Revelar próxima dica (${activeProblem.hints_revealed}/${activeProblem.hints.length})`}
                      </button>
                    ) : (
                      <p className="hint">Todas as dicas foram reveladas.</p>
                    )}
                  </div>
                )}

                {leftTab === "tutor" && (
                  <div className="arena-tutor">
                    {attempts.length === 0 ? (
                      <p className="hint">
                        Nenhuma tentativa ainda. Clique em <b>✓ Submeter</b> para rodar
                        também os casos ocultos e receber a análise do tutor.
                      </p>
                    ) : (
                      [...attempts]
                        .sort((a, b) => b.attempt_number - a.attempt_number)
                        .map((attempt) => (
                          <article
                            key={attempt.attempt_number}
                            className="arena-attempt"
                            data-passed={attempt.passed_all ? "true" : "false"}
                          >
                            <header className="arena-attempt-head">
                              <span className="mono arena-attempt-version">
                                v{attempt.attempt_number}
                              </span>
                              <span
                                className={`arena-attempt-badge ${
                                  attempt.passed_all ? "is-pass" : "is-fail"
                                }`}
                              >
                                {attempt.passed_count}/{attempt.total_count} testes
                              </span>
                              <span className="mono arena-attempt-time">
                                {formatClock(attempt.submitted_at)}
                              </span>
                            </header>
                            {attempt.stderr && (
                              <pre className="arena-stderr">{attempt.stderr}</pre>
                            )}
                            {attempt.ai_feedback && (
                              <div className="arena-ai-feedback">
                                <div className="arena-ai-head">Tutor IA · o que ajustar</div>
                                <MarkdownRenderer
                                  content={attempt.ai_feedback}
                                  className="arena-prose prose"
                                />
                              </div>
                            )}
                          </article>
                        ))
                    )}
                  </div>
                )}
              </div>
            </div>

            <div className="arena-right">
              <div className="arena-editor">
                <div className="arena-editor-head">
                  <span className="mono arena-editor-lang">
                    {LANGUAGE_LABEL[activeProblem.language] ??
                      activeProblem.language.toUpperCase()}
                  </span>
                  <span className="arena-editor-spacer" />
                  <span
                    className={`arena-save-state mono ${saveState === "saving" ? "is-saving" : ""}`}
                    aria-live="polite"
                  >
                    {saveState === "saving"
                      ? "Salvando…"
                      : saveState === "saved"
                      ? "Auto-salvo"
                      : "Auto-salvo"}
                  </span>
                  <button
                    type="button"
                    className="btn btn-ghost arena-reset"
                    onClick={resetCode}
                  >
                    Resetar código
                  </button>
                </div>
                <div className="arena-editor-body">
                  <IdeCodeEditor
                    value={code}
                    onChange={setCode}
                    language={activeProblem.language}
                    ariaLabel="Código da solução"
                    minHeight="300px"
                    maxHeight="100%"
                    externalDiagnostics={diagnostics}
                    onSubmitShortcut={() => void handleRun(false)}
                  />
                </div>
              </div>

              <div className="arena-console">
                <div className="arena-console-tabs" role="tablist" aria-label="Testes e resultado">
                  <button
                    type="button"
                    role="tab"
                    className={consoleTab === "cases" ? "is-active" : ""}
                    aria-selected={consoleTab === "cases"}
                    onClick={() => setConsoleTab("cases")}
                  >
                    Casos de Teste
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className={consoleTab === "result" ? "is-active" : ""}
                    aria-selected={consoleTab === "result"}
                    onClick={() => setConsoleTab("result")}
                  >
                    Resultado
                  </button>
                </div>

                <div className="arena-console-body">
                  {consoleTab === "cases" ? (
                    <div className="arena-cases">
                      {visibleCases.length === 0 ? (
                        <p className="hint">Sem casos de teste visíveis neste desafio.</p>
                      ) : (
                        <>
                          <div className="arena-case-pills">
                            {visibleCases.map((testCase, idx) => (
                              <button
                                key={testCase.id}
                                type="button"
                                className={`arena-case-pill ${
                                  selectedCase === idx ? "is-active" : ""
                                }`}
                                onClick={() => setSelectedCase(idx)}
                              >
                                Case {idx + 1}
                              </button>
                            ))}
                          </div>
                          {visibleCases[selectedCase] && (
                            <div className="arena-case-detail">
                              <div className="arena-io-row">
                                <span>Input</span>
                                <pre className="mono">
                                  {visibleCases[selectedCase].input_display || "—"}
                                </pre>
                              </div>
                              <div className="arena-io-row">
                                <span>Esperado</span>
                                <pre className="mono">
                                  {visibleCases[selectedCase].expected_display || "—"}
                                </pre>
                              </div>
                            </div>
                          )}
                          {hiddenCount > 0 && (
                            <p className="arena-hidden-note">
                              + {hiddenCount} caso(s) oculto(s) avaliados no Submeter
                            </p>
                          )}
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="arena-result">
                      {!lastRun ? (
                        <p className="hint">
                          Rode os casos de teste para ver o resultado.
                        </p>
                      ) : (
                        <>
                          <div
                            className={`arena-result-banner ${
                              lastRun.passed_all ? "is-pass" : "is-fail"
                            }`}
                            role="status"
                          >
                            <span className="mono">
                              {lastRun.passed_all
                                ? `✓ Aceito · ${lastRun.passed_count}/${lastRun.total_count} testes (${lastRun.duration_ms}ms)`
                                : `✗ Falhou · ${lastRun.passed_count}/${lastRun.total_count} testes`}
                            </span>
                            {lastRun.timed_out && (
                              <span className="arena-timeout mono">tempo esgotado</span>
                            )}
                          </div>

                          {lastRun.stderr && (
                            <pre className="arena-stderr">{lastRun.stderr}</pre>
                          )}

                          {lastRun.test_results.length > 0 && (
                            <div className="arena-case-pills">
                              {lastRun.test_results.map((result, idx) => (
                                <button
                                  key={`${result.name}-${idx}`}
                                  type="button"
                                  className={[
                                    "arena-case-pill",
                                    result.passed ? "is-pass" : "is-fail",
                                    selectedCase === idx ? "is-active" : "",
                                  ]
                                    .filter(Boolean)
                                    .join(" ")}
                                  onClick={() => setSelectedCase(idx)}
                                >
                                  {result.passed ? "✓" : "✗"}{" "}
                                  {idx < visibleCases.length
                                    ? `Case ${idx + 1}`
                                    : `Caso oculto ${idx - visibleCases.length + 1}`}
                                </button>
                              ))}
                            </div>
                          )}

                          {selectedResult && (
                            <div className="arena-case-detail">
                              <div className="arena-io-row">
                                <span>Esperado</span>
                                <pre className="mono">
                                  {selectedResult.expected_stdout || "—"}
                                </pre>
                              </div>
                              <div className="arena-io-row">
                                <span>Seu Output</span>
                                <pre className="mono">
                                  {selectedResult.stdout || "(vazio)"}
                                </pre>
                              </div>
                              {selectedResult.stderr && (
                                <div className="arena-io-row">
                                  <span>stderr</span>
                                  <pre className="mono">{selectedResult.stderr}</pre>
                                </div>
                              )}
                            </div>
                          )}

                          {lastRun.passed_all && nextProblem && nextProblemUnlocked && (
                            <button
                              type="button"
                              className="btn btn-ghost arena-next-cta"
                              onClick={() => selectProblem(nextProblem)}
                            >
                              Próximo desafio:{" "}
                              {DIFFICULTY_LABEL[nextProblem.difficulty]} →
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              </div>

              {allSolved && (
                <div className="arena-celebration" role="status">
                  <span>
                    Módulo concluído ({problems.filter((p) => p.status === "solved").length}/
                    {problems.length})!
                  </span>
                  {unlockedNext ? (
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => onCompleteChallenge?.(unlockedNext)}
                    >
                      Avançar para o próximo módulo →
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={() => onCompleteChallenge?.(null)}
                    >
                      Voltar para a aula
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
