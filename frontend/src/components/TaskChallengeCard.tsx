import { useEffect, useMemo, useState } from "react";
import type { TaskBlock } from "../lib/markdownParser";
import type {
  CodeRunResponse,
  RunnerCapability,
  RunnerLanguage,
  TaskKind,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";
import {
  IdeCodeEditor,
  parseCompilerDiagnostics,
} from "./IdeCodeEditor";

export interface TaskSubmitPayload {
  taskId: string;
  taskKind: TaskKind;
  title?: string;
  prompt: string;
  language?: string;
  responseText: string;
  thinkingDraft?: string;
  revisionNumber: number;
  hintsUsed: number;
  runnerPassed?: boolean;
  runnerOutput?: string;
  confidence?: number;
}

interface TaskChallengeCardProps {
  block: TaskBlock;
  storageScope?: string;
  disabled?: boolean;
  runnerCapabilities?: RunnerCapability[];
  onSubmitTask?: (payload: TaskSubmitPayload) => void;
  onRunCode?: (payload: { language: RunnerLanguage; code: string }) => Promise<CodeRunResponse>;
  onRequestNudge?: (contextText: string, thinkingDraft?: string) => void;
  onSkipExplain?: (contextText: string, thinkingDraft?: string) => void;
}

const CONFIDENCE_LABELS: Array<{ value: number; label: string }> = [
  { value: 1, label: "1 · Chute" },
  { value: 2, label: "2 · Inseguro" },
  { value: 3, label: "3 · Razoável" },
  { value: 4, label: "4 · Confiante" },
  { value: 5, label: "5 · Seguro" },
];

const KIND_LABELS: Record<TaskKind, string> = {
  quiz: "Quiz",
  checkpoint: "Checkpoint",
  code_full: "Código",
  debug_drill: "Debug Drill",
  parsons: "Parsons",
  feynman_rubric: "Feynman",
  language_output: "Idioma",
  short_answer: "Prática",
};

// Precision Dark (EstudosHub): tokens com fallback, independentes da folha de estilo.
const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";
const LIME_BTN: React.CSSProperties = {
  background: "var(--ac, #c8f25b)",
  borderColor: "var(--ac, #c8f25b)",
  color: "var(--on-ac, #0a0c0f)",
};

function normalizeRunnerLanguage(lang?: string): RunnerLanguage | null {
  if (!lang) return null;
  const lower = lang.trim().toLowerCase();
  if (lower === "python" || lower === "py") return "python";
  if (lower === "javascript" || lower === "js") return "javascript";
  if (lower === "rust" || lower === "rs") return "rust";
  return null;
}

function hashString(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function deterministicShuffle(items: string[], seed: string): string[] {
  if (items.length <= 1) return [...items];
  const arr = [...items];
  let state = hashString(seed) || 1;
  for (let i = arr.length - 1; i > 0; i -= 1) {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    const j = state % (i + 1);
    const tmp = arr[i];
    arr[i] = arr[j];
    arr[j] = tmp;
  }
  const sameOrder = arr.every((val, idx) => val === items[idx]);
  if (sameOrder && arr.length >= 2) {
    const tmp = arr[0];
    arr[0] = arr[1];
    arr[1] = tmp;
  }
  return arr;
}

export function TaskChallengeCard({
  block,
  storageScope,
  disabled,
  runnerCapabilities,
  onSubmitTask,
  onRunCode,
  onRequestNudge,
  onSkipExplain,
}: TaskChallengeCardProps) {
  const storageKey = `extudos:v2:task:${storageScope || "default"}:${block.taskId}:${hashString(block.prompt).toString(36)}`;
  const isCodeKind = block.kind === "code_full" || block.kind === "debug_drill";
  const isParsonsKind = block.kind === "parsons";

  const initialShuffledBlocks = useMemo(
    () => deterministicShuffle(block.blocks ?? [], block.taskId),
    [block.blocks, block.taskId]
  );

  const [initialState] = useState(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw) as {
          responseText?: string;
          thinkingDraft?: string;
          parsonsBlocks?: string[];
          confidence?: number;
          submitted?: boolean;
          revisionNumber?: number;
        };
        return {
          responseText:
            typeof parsed.responseText === "string"
              ? parsed.responseText
              : block.starterCode ?? "",
          thinkingDraft:
            typeof parsed.thinkingDraft === "string" ? parsed.thinkingDraft : "",
          parsonsBlocks:
            Array.isArray(parsed.parsonsBlocks) && parsed.parsonsBlocks.length > 0
              ? parsed.parsonsBlocks
              : initialShuffledBlocks,
          confidence:
            typeof parsed.confidence === "number" ? parsed.confidence : undefined,
          submitted: typeof parsed.submitted === "boolean" ? parsed.submitted : false,
          revisionNumber:
            typeof parsed.revisionNumber === "number" && parsed.revisionNumber >= 1
              ? parsed.revisionNumber
              : 1,
        };
      }
    } catch {
      // ignore storage errors
    }
    return {
      responseText: block.starterCode ?? "",
      thinkingDraft: "",
      parsonsBlocks: initialShuffledBlocks,
      confidence: undefined as number | undefined,
      submitted: false,
      revisionNumber: 1,
    };
  });

  const [responseText, setResponseText] = useState(initialState.responseText);
  const [thinkingDraft, setThinkingDraft] = useState(initialState.thinkingDraft);
  const [parsonsBlocks, setParsonsBlocks] = useState<string[]>(initialState.parsonsBlocks);
  const [confidence, setConfidence] = useState<number | undefined>(initialState.confidence);
  const [showThinking, setShowThinking] = useState(() => Boolean(initialState.thinkingDraft));

  const [revisionNumber, setRevisionNumber] = useState(initialState.revisionNumber);
  const [submitted, setSubmitted] = useState(initialState.submitted);
  const [hintsUsed, setHintsUsed] = useState(0);
  const [focusMode, setFocusMode] = useState(false);

  const [isRunning, setIsRunning] = useState(false);
  const [runResult, setRunResult] = useState<CodeRunResponse | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify({
          responseText,
          thinkingDraft,
          parsonsBlocks,
          confidence,
          submitted,
          revisionNumber,
        })
      );
    } catch {
      // ignore storage errors
    }
  }, [storageKey, responseText, thinkingDraft, parsonsBlocks, confidence, submitted, revisionNumber]);

  useEffect(() => {
    if (!focusMode) return;
    const handleKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setFocusMode(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [focusMode]);

  const runnerLang = normalizeRunnerLanguage(block.language);
  const capability = runnerLang
    ? runnerCapabilities?.find((c) => c.language === runnerLang)
    : undefined;
  const canRunLocally =
    Boolean(onRunCode) &&
    Boolean(runnerLang) &&
    (runnerCapabilities === undefined || capability?.available === true);

  const totalHints = block.hints?.length ?? 0;
  const visibleHints = block.hints ? block.hints.slice(0, hintsUsed) : [];

  const compilerDiagnostics = useMemo(
    () =>
      runResult?.stderr
        ? parseCompilerDiagnostics(runResult.stderr, block.language)
        : [],
    [runResult?.stderr, block.language]
  );

  const updateResponseText = (nextValue: string) => {
    setResponseText(nextValue);
    setRunResult(null);
    setRunError(null);
  };

  const handleResetCode = () => {
    if (submitted || disabled) return;
    setResponseText(block.starterCode ?? "");
    setRunResult(null);
    setRunError(null);
  };

  const handleMoveParsons = (index: number, delta: -1 | 1) => {
    if (submitted || disabled) return;
    const target = index + delta;
    if (target < 0 || target >= parsonsBlocks.length) return;
    setParsonsBlocks((prev) => {
      const next = [...prev];
      const tmp = next[index];
      next[index] = next[target];
      next[target] = tmp;
      return next;
    });
  };

  const handleRunCode = async () => {
    if (!onRunCode || !runnerLang || !responseText.trim() || isRunning || disabled) return;
    setIsRunning(true);
    setRunError(null);
    try {
      const res = await onRunCode({ language: runnerLang, code: responseText });
      setRunResult(res);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Erro ao executar código.");
    } finally {
      setIsRunning(false);
    }
  };

  const handleRevealNextHint = () => {
    if (totalHints > 0) {
      if (hintsUsed < totalHints) {
        setHintsUsed((prev) => prev + 1);
      }
      return;
    }
    onRequestNudge?.(block.prompt, thinkingDraft.trim() || undefined);
  };

  const effectiveResponseText = isParsonsKind
    ? parsonsBlocks.join("\n")
    : responseText.trim();

  const canSubmit = isParsonsKind
    ? parsonsBlocks.length > 0
    : effectiveResponseText.length > 0;

  const handleSubmit = () => {
    if (!canSubmit || submitted || disabled) return;
    const runnerPassed =
      runResult && typeof runResult.passed_all === "boolean"
        ? runResult.passed_all
        : undefined;
    const runnerOutput = runResult
      ? [runResult.stdout, runResult.stderr, runResult.error].filter(Boolean).join("\n").trim() ||
        undefined
      : undefined;

    setSubmitted(true);
    onSubmitTask?.({
      taskId: block.taskId,
      taskKind: block.kind,
      title: block.title,
      prompt: block.prompt,
      language: block.language,
      responseText: effectiveResponseText,
      thinkingDraft: thinkingDraft.trim() || undefined,
      revisionNumber,
      hintsUsed,
      runnerPassed,
      runnerOutput,
      confidence,
    });
  };

  const handleStartRevision = () => {
    setSubmitted(false);
    setRevisionNumber((prev) => prev + 1);
  };

  const runFailed = Boolean(
    runError ||
      (runResult &&
        (!runResult.executed || runResult.passed_all === false || (runResult.exit_code ?? 0) !== 0))
  );

  const renderBriefing = () => (
    <div style={{ display: "grid", gap: 10 }}>
      {block.title && (
        <div style={{ fontWeight: 600, fontSize: 15 }}>{block.title}</div>
      )}
      {block.objective && (
        <div className="hint" style={{ margin: 0 }}>
          <b>Objetivo:</b> {block.objective}
        </div>
      )}
      <div className="qa-q">
        <MarkdownRenderer content={block.prompt} className="prose" />
      </div>

      {block.examples && block.examples.length > 0 && (
        <div className="task-section" style={{ fontSize: 13 }}>
          <div className="eyebrow" style={{ marginBottom: 4 }}>
            Exemplos
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 3 }}>
            {block.examples.map((ex, idx) => (
              <li key={idx}>
                <MarkdownRenderer content={ex} className="prose-inline" />
              </li>
            ))}
          </ul>
        </div>
      )}

      {block.constraints && block.constraints.length > 0 && (
        <div className="task-section" style={{ fontSize: 13 }}>
          <div className="eyebrow" style={{ marginBottom: 4 }}>
            Restrições
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 3 }}>
            {block.constraints.map((c, idx) => (
              <li key={idx}>
                <MarkdownRenderer content={c} className="prose-inline" />
              </li>
            ))}
          </ul>
        </div>
      )}

      {block.criteria && block.criteria.length > 0 && (
        <div className="rubric-box" aria-label="Critérios de avaliação">
          <div className="eyebrow" style={{ marginBottom: 4 }}>
            Critérios de avaliação
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 3, fontSize: 13 }}>
            {block.criteria.map((c, idx) => (
              <li key={idx}>
                <MarkdownRenderer content={c} className="prose-inline" />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );

  const renderWorkspace = () => (
    <div style={{ display: "grid", gap: 10 }}>
      {isCodeKind && (
        <div className="task-code-wrap" style={{ display: "grid", gap: 8 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span
                className="eyebrow"
                style={{
                  fontFamily: MONO,
                  fontWeight: 600,
                  letterSpacing: "0.04em",
                  color: "var(--c, #f4be57)",
                  border: "1px solid var(--line, #252b35)",
                  borderRadius: 6,
                  padding: "3px 7px",
                  background: "var(--bg, #0a0c0f)",
                }}
              >
                {(block.language ?? "código").toUpperCase()}
              </span>
              {!canRunLocally && (
                <span className="badge" title="Sem execução local para esta linguagem">
                  Análise estática pelo tutor (sem execução)
                </span>
              )}
            </div>
            {block.starterCode !== undefined && (
              <button
                type="button"
                className="btn btn-ghost"
                disabled={submitted || disabled}
                onClick={handleResetCode}
              >
                Resetar código
              </button>
            )}
          </div>

          <IdeCodeEditor
            value={responseText}
            onChange={updateResponseText}
            language={block.language ?? "rust"}
            disabled={submitted || disabled}
            minHeight={focusMode ? "320px" : "180px"}
            maxHeight={focusMode ? "62vh" : "400px"}
            ariaLabel="Editor de código"
            placeholder="Escreva seu código aqui…"
            externalDiagnostics={compilerDiagnostics}
            onSubmitShortcut={handleSubmit}
          />

          {(runResult || runError) && (
            <div
              className={`reveal ${runFailed ? "bad" : "ok"}`}
              aria-label="Resultado da execução"
              style={{
                background: "var(--bg, #0a0c0f)",
                border: "1px solid var(--line, #252b35)",
                boxShadow: `inset 3px 0 0 ${runFailed ? "var(--f, #ff8f70)" : "var(--ac, #c8f25b)"}`,
              }}
            >
              {runError ? (
                <div>{runError}</div>
              ) : runResult ? (
                <div style={{ display: "grid", gap: 6, fontSize: 13 }}>
                  <div
                    style={{
                      fontWeight: 600,
                      fontFamily: MONO,
                      fontVariantNumeric: "tabular-nums",
                      color: runFailed ? "var(--f, #ff8f70)" : "var(--ac, #c8f25b)",
                      display: "flex",
                      alignItems: "center",
                      gap: 10,
                    }}
                  >
                    <span>
                      {!runResult.executed
                        ? runResult.error || "Execução indisponível."
                        : runResult.timed_out
                        ? "Tempo limite excedido (timeout)."
                        : runResult.passed_all === false
                        ? "Alguns testes falharam."
                        : runResult.exit_code === 0
                        ? `Executado com sucesso (${runResult.duration_ms}ms)`
                        : `Saiu com código ${runResult.exit_code}`}
                    </span>
                    {runResult.test_results.length > 0 && (
                      <span
                        style={{
                          marginLeft: "auto",
                          color: "var(--mu, #8d96a3)",
                          fontWeight: 500,
                        }}
                      >
                        {runResult.test_results.filter((t) => t.passed).length}/
                        {runResult.test_results.length} testes
                      </span>
                    )}
                  </div>
                  {runResult.stdout && (
                    <pre style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: 12 }}>
                      {runResult.stdout}
                    </pre>
                  )}
                  {runResult.stderr && (
                    <pre style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: 12, opacity: 0.85 }}>
                      {runResult.stderr}
                    </pre>
                  )}
                  {runResult.test_results.length > 0 && (
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {runResult.test_results.map((t, idx) => (
                        <li key={idx}>
                          {t.passed ? "✓" : "✗"} {t.name || `Teste ${idx + 1}`}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </div>
          )}
        </div>
      )}

      {isParsonsKind && (
        <div className="parsons-list" style={{ display: "grid", gap: 6 }} aria-label="Blocos para ordenar">
          {parsonsBlocks.map((line, idx) => (
            <div
              key={`${idx}-${line}`}
              className="parsons-item"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                padding: "8px 10px",
                border: "1px solid var(--line, #252b35)",
                borderRadius: 8,
                background: "var(--bg, #0a0c0f)",
                fontFamily: MONO,
                fontSize: 13,
              }}
            >
              <span>{line}</span>
              <span style={{ display: "flex", gap: 4 }}>
                <button
                  type="button"
                  className="btn btn-ghost"
                  aria-label={`Mover bloco ${idx + 1} para cima`}
                  disabled={idx === 0 || submitted || disabled}
                  onClick={() => handleMoveParsons(idx, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  aria-label={`Mover bloco ${idx + 1} para baixo`}
                  disabled={idx === parsonsBlocks.length - 1 || submitted || disabled}
                  onClick={() => handleMoveParsons(idx, 1)}
                >
                  ↓
                </button>
              </span>
            </div>
          ))}
        </div>
      )}

      {!isCodeKind && !isParsonsKind && (
        <div style={{ display: "grid", gap: 8 }}>
          <textarea
            className="textarea"
            rows={5}
            value={responseText}
            disabled={submitted || disabled}
            onChange={(e) => setResponseText(e.target.value)}
            placeholder="Escreva sua resposta aqui…"
          />

          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            <span className="hint" style={{ margin: 0 }}>
              Confiança (opcional):
            </span>
            {CONFIDENCE_LABELS.map((item) => (
              <button
                key={item.value}
                type="button"
                className={`btn ${confidence === item.value ? "btn-primary" : "btn-ghost"}`}
                style={{ padding: "3px 8px", fontSize: 12 }}
                disabled={submitted || disabled}
                onClick={() =>
                  setConfidence((prev) => (prev === item.value ? undefined : item.value))
                }
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="thinking-box">
        <button
          type="button"
          className="thinking-toggle"
          aria-expanded={showThinking}
          onClick={() => setShowThinking((v) => !v)}
        >
          <span>{showThinking ? "▾" : "▸"}</span>
          <span>Anote seu raciocínio antes de enviar (opcional)</span>
        </button>
        {showThinking && (
          <textarea
            className="textarea"
            rows={2}
            style={{ minHeight: 56, fontSize: 13 }}
            value={thinkingDraft}
            disabled={submitted || disabled}
            onChange={(e) => setThinkingDraft(e.target.value)}
            placeholder="Qual estratégia ou dúvida você teve ao resolver…"
          />
        )}
      </div>

      {visibleHints.length > 0 && (
        <div className="nudge-box" style={{ display: "grid", gap: 6 }}>
          {visibleHints.map((hint, idx) => (
            <div key={idx}>
              <b>Dica {idx + 1}.</b>{" "}
              <MarkdownRenderer content={hint} className="prose-inline" />
            </div>
          ))}
        </div>
      )}

      {submitted && (
        <div className="reveal ok">
          <b>Tentativa v{revisionNumber} enviada.</b> O tutor avalia sua resposta abaixo.
        </div>
      )}
    </div>
  );

  const renderFooter = (inFocus = false) => (
    <div className="qa-foot">
      {isCodeKind && canRunLocally && (
        <button
          type="button"
          className="btn"
          disabled={!responseText.trim() || isRunning || disabled}
          onClick={handleRunCode}
        >
          {isRunning ? "Rodando…" : "Rodar código"}
        </button>
      )}
      {submitted ? (
        <button
          type="button"
          className="btn"
          disabled={disabled}
          onClick={handleStartRevision}
        >
          Revisar e enviar v{revisionNumber + 1}
        </button>
      ) : (
        <button
          type="button"
          className="btn btn-primary"
          style={LIME_BTN}
          disabled={!canSubmit || disabled}
          onClick={handleSubmit}
        >
          {revisionNumber > 1 ? `Enviar revisão v${revisionNumber}` : "Enviar tentativa"}
        </button>
      )}
      <button
        type="button"
        className="btn"
        disabled={disabled || (totalHints > 0 && hintsUsed >= totalHints)}
        onClick={handleRevealNextHint}
      >
        {totalHints > 0 ? `Dica (${hintsUsed}/${totalHints})` : "Só uma dica"}
      </button>
      <button
        type="button"
        className="btn btn-ghost"
        disabled={disabled}
        onClick={() =>
          onSkipExplain?.(block.prompt, thinkingDraft.trim() || undefined)
        }
      >
        Pular / Me explica direto
      </button>
      {isCodeKind && !inFocus && (
        <button
          type="button"
          className="btn"
          style={{ marginLeft: "auto" }}
          aria-pressed={focusMode}
          onClick={() => setFocusMode(true)}
        >
          Modo Foco
        </button>
      )}
    </div>
  );

  return (
    <>
      <section
        className="qa"
        aria-label={`Desafio ${KIND_LABELS[block.kind]}`}
        style={{ background: "var(--s1, #11141a)", borderColor: "var(--line, #252b35)" }}
      >
        <div className="qa-head" style={{ borderBottomColor: "var(--line, #252b35)" }}>
          <span className="qa-kind" style={{ fontFamily: MONO, fontWeight: 600 }}>
            {KIND_LABELS[block.kind]}
          </span>
          <span
            className="eyebrow"
            style={{ fontFamily: MONO, fontVariantNumeric: "tabular-nums", textTransform: "none", letterSpacing: 0 }}
          >
            {block.kind}
            {block.language ? ` · ${block.language}` : ""} · v{revisionNumber}
          </span>
        </div>

        <div className="qa-body">
          {renderBriefing()}
          {renderWorkspace()}
        </div>

        {renderFooter()}
      </section>

      {focusMode && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Modo Foco"
          className="task-focus-overlay"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1000,
            background: "var(--bg, #0a0c0f)",
            display: "grid",
            gridTemplateRows: "auto 1fr auto",
            padding: 20,
            gap: 16,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              borderBottom: "1px solid var(--line, #252b35)",
              paddingBottom: 12,
            }}
          >
            <span style={{ fontWeight: 600 }}>
              Modo Foco · {block.title ?? KIND_LABELS[block.kind]} (v{revisionNumber})
            </span>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setFocusMode(false)}
            >
              Sair do Modo Foco (Esc)
            </button>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1.2fr",
              gap: 20,
              overflow: "auto",
            }}
          >
            <div style={{ overflow: "auto", paddingRight: 8 }}>{renderBriefing()}</div>
            <div style={{ overflow: "auto" }}>{renderWorkspace()}</div>
          </div>

          <div style={{ borderTop: "1px solid var(--line, #252b35)", paddingTop: 12 }}>
            {renderFooter(true)}
          </div>
        </div>
      )}
    </>
  );
}
