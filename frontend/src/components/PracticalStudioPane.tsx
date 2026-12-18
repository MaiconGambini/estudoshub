import { useEffect, useMemo, useState } from "react";
import {
  parseTutorMarkdown,
  type CheckpointBlock,
  type QuizBlock,
  type TaskBlock,
} from "../lib/markdownParser";
import type {
  ChatMessage,
  CodeRunRequest,
  CodeRunResponse,
  LearnedCard,
  RoadmapItem,
  RoadmapSubitem,
  RunnerCapability,
  RunnerLanguage,
  StudyCheatsheetResponse,
  StudyDetail,
  SubitemDrillRunRequest,
  SubitemDrillRunResponse,
} from "../types/contracts";
import { CheatsheetPanel } from "./CheatsheetPanel";
import { IdeCodeEditor, parseCompilerDiagnostics } from "./IdeCodeEditor";
import { MarkdownRenderer } from "./MarkdownRenderer";

export interface PracticalStudioPaneProps {
  study: StudyDetail;
  activeItem?: RoadmapItem;
  activeSubitem?: RoadmapSubitem;
  messages: ChatMessage[];
  cheatsheet: StudyCheatsheetResponse | null;
  runnerCapabilities: RunnerCapability[];
  disabled?: boolean;
  onRunCode: (payload: CodeRunRequest) => Promise<CodeRunResponse>;
  onRunDrill?: (payload: SubitemDrillRunRequest) => Promise<SubitemDrillRunResponse>;
  onSendToTutor: (promptText: string) => void;
  onJumpToSubtopic: (itemId: string, subitemId: string) => void;
}

type StudioChallengeBlock = TaskBlock | CheckpointBlock | QuizBlock;

interface StudioChallenge {
  block: StudioChallengeBlock;
  messageId: string;
}

type StudioTab = "primary" | "cola";
type PendingAction = "run" | "drill" | null;

const STARTER_TEMPLATES: Record<RunnerLanguage, string> = {
  rust: "fn main() {\n    \n}\n",
  python: "def main():\n    pass\n\nif __name__ == \"__main__\":\n    main()\n",
  javascript: "function main() {\n  \n}\n\nmain();\n",
};

const STATUS_LABEL: Record<string, string> = {
  not_seen: "Não visto",
  studying: "Estudando",
  practicing: "Praticando",
  mastered: "Dominado",
};

interface ActiveLauncher {
  id: string;
  label: string;
  buildPrompt: (topic: string) => string;
}

const ACTIVE_LAUNCHERS: ActiveLauncher[] = [
  {
    id: "quiz",
    label: "⚡ Quiz rápido (1 pergunta)",
    buildPrompt: (topic) =>
      `Quiz rápido: me faça 1 pergunta objetiva sobre "${topic}" para testar se entendi o essencial.`,
  },
  {
    id: "case",
    label: "🎯 Caso prático real",
    buildPrompt: (topic) =>
      `Caso prático real: traga um cenário real sobre "${topic}" e me faça aplicar o conceito antes de mostrar a resposta.`,
  },
  {
    id: "summary",
    label: "📝 Resumir em 3 bullets",
    buildPrompt: (topic) => `Resuma "${topic}" em 3 bullets curtos e memoráveis.`,
  },
  {
    id: "advance",
    label: "✓ Já entendi, avançar",
    buildPrompt: (topic) =>
      `Já entendi "${topic}". Avance para o próximo ponto deste subtópico.`,
  },
];

function normalizeToRunnerLanguage(raw?: string): RunnerLanguage | null {
  if (!raw) return null;
  const lower = raw.trim().toLowerCase();
  if (lower === "python" || lower === "py" || lower === "python3") return "python";
  if (
    lower === "javascript" ||
    lower === "js" ||
    lower === "jsx" ||
    lower === "node" ||
    lower === "typescript" ||
    lower === "ts" ||
    lower === "tsx"
  ) {
    return "javascript";
  }
  if (lower === "rust" || lower === "rs") return "rust";
  return null;
}

function inferStudyRunnerLanguage(
  study: StudyDetail,
  capabilities: RunnerCapability[]
): RunnerLanguage {
  const haystack = `${study.title} ${study.slug}`.toLowerCase();
  if (/(^|[^a-z])(rust|rs)([^a-z]|$)/.test(haystack)) return "rust";
  if (/(^|[^a-z])(javascript|typescript|node|nodejs|js|ts)([^a-z]|$)/.test(haystack)) {
    return "javascript";
  }
  if (/(^|[^a-z])(python|py)([^a-z]|$)/.test(haystack)) return "python";
  return capabilities.find((c) => c.available)?.language ?? "python";
}

function findLatestInteractiveBlock(
  messages: ChatMessage[],
  isProgramming: boolean
): StudioChallenge | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i];
    if (message.role !== "assistant") continue;
    const segments = parseTutorMarkdown(message.content);
    for (let j = segments.length - 1; j >= 0; j -= 1) {
      const segment = segments[j];
      if (segment.type === "task") {
        return { block: segment, messageId: message.id };
      }
      if (!isProgramming && (segment.type === "quiz" || segment.type === "checkpoint")) {
        return { block: segment, messageId: message.id };
      }
    }
  }
  return null;
}

function collectModuleCards(
  cheatsheet: StudyCheatsheetResponse | null,
  itemId: string | null
): LearnedCard[] {
  if (!cheatsheet || !itemId) return [];
  const module = cheatsheet.modules.find((m) => m.step_id === itemId);
  if (!module) return [];
  return (module.subtopics ?? []).flatMap((subtopic) => subtopic.cards ?? []);
}

function countAllCards(cheatsheet: StudyCheatsheetResponse | null): number {
  if (!cheatsheet) return 0;
  if (typeof cheatsheet.total_cards === "number" && cheatsheet.total_cards >= 0) {
    return cheatsheet.total_cards;
  }
  return cheatsheet.modules.reduce(
    (sum, m) =>
      sum + (m.subtopics ?? []).reduce((acc, s) => acc + (s.cards?.length ?? 0), 0),
    0
  );
}

function summarizeRunnerOutput(
  run: CodeRunResponse | null,
  drill: SubitemDrillRunResponse | null
): string | null {
  if (drill) {
    const parts = [`Testes: ${drill.passed_count}/${drill.total_count} aprovados.`];
    if (drill.stdout.trim()) parts.push(`stdout:\n${drill.stdout.trim()}`);
    if (drill.stderr.trim()) parts.push(`stderr:\n${drill.stderr.trim()}`);
    if (drill.error) parts.push(`erro: ${drill.error}`);
    return parts.join("\n");
  }
  if (run) {
    const parts: string[] = [];
    const status =
      run.passed_all === true
        ? "aprovado nos testes"
        : run.passed_all === false
        ? "falhou nos testes"
        : run.executed
        ? `exit ${run.exit_code ?? 0}`
        : "não executado";
    parts.push(`Execução: ${status}${run.timed_out ? " (timeout)" : ""}.`);
    if (run.stdout.trim()) parts.push(`stdout:\n${run.stdout.trim()}`);
    if (run.stderr.trim()) parts.push(`stderr:\n${run.stderr.trim()}`);
    if (run.error) parts.push(`erro: ${run.error}`);
    return parts.join("\n");
  }
  return null;
}

function PinnedChallengeCard({ challenge }: { challenge: StudioChallenge }) {
  const { block } = challenge;
  if (block.type === "quiz") {
    return (
      <article className="eh-studio-card eh-studio-challenge" aria-label="Desafio Atual">
        <div className="eh-studio-card-head">
          <span className="eh-studio-eyebrow">Desafio Atual</span>
          <span className="eh-studio-badge">Quiz</span>
        </div>
        <div className="eh-studio-task-prompt">
          <MarkdownRenderer content={block.question} className="prose-inline" />
        </div>
      </article>
    );
  }

  const criteria = block.criteria ?? [];
  const title =
    block.type === "task" ? block.title || "Desafio atual" : "Checkpoint";
  return (
    <article className="eh-studio-card eh-studio-challenge" aria-label="Desafio Atual">
      <div className="eh-studio-card-head">
        <span className="eh-studio-eyebrow">Desafio Atual</span>
        <span className="eh-studio-badge">
          {block.type === "task" ? block.kind : "checkpoint"}
        </span>
      </div>
      <strong className="eh-studio-card-title">{title}</strong>
      <div className="eh-studio-task-prompt">
        <MarkdownRenderer content={block.prompt} className="prose-inline" />
      </div>
      {criteria.length > 0 && (
        <ul className="eh-studio-criteria" aria-label="Critérios do desafio">
          {criteria.map((criterion, idx) => (
            <li key={idx}>{criterion}</li>
          ))}
        </ul>
      )}
    </article>
  );
}

export function PracticalStudioPane({
  study,
  activeItem,
  activeSubitem,
  messages,
  cheatsheet,
  runnerCapabilities,
  disabled = false,
  onRunCode,
  onRunDrill,
  onSendToTutor,
  onJumpToSubtopic,
}: PracticalStudioPaneProps) {
  const isProgramming =
    study.domain_profile === "programming" || study.kind === "local_repo";

  const [tab, setTab] = useState<StudioTab>("primary");
  const [codeByKey, setCodeByKey] = useState<Record<string, string>>({});
  const [runResult, setRunResult] = useState<CodeRunResponse | null>(null);
  const [drillResult, setDrillResult] = useState<SubitemDrillRunResponse | null>(
    null
  );
  const [runError, setRunError] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<PendingAction>(null);

  const challenge = useMemo(
    () => findLatestInteractiveBlock(messages, isProgramming),
    [messages, isProgramming]
  );
  const activeTask =
    isProgramming && challenge && challenge.block.type === "task"
      ? challenge.block
      : null;

  const defaultRunnerLanguage = useMemo(
    () => inferStudyRunnerLanguage(study, runnerCapabilities),
    [study, runnerCapabilities]
  );
  const runnerLanguage: RunnerLanguage =
    normalizeToRunnerLanguage(activeTask?.language) ?? defaultRunnerLanguage;
  const editorLanguage = activeTask?.language?.trim() || runnerLanguage;

  const subitemContextId = activeSubitem?.id ?? activeItem?.id ?? "root";
  const taskKey =
    activeTask && challenge
      ? `${study.slug}:task:${challenge.messageId}:${activeTask.taskId}`
      : `${study.slug}:${subitemContextId}:__sandbox__`;
  const drillTests = activeTask?.tests ?? [];
  const canRunDrillTests = drillTests.length > 0 && Boolean(onRunDrill);
  const defaultCode = activeTask?.starterCode ?? STARTER_TEMPLATES[runnerLanguage];
  const code = codeByKey[taskKey] ?? defaultCode;

  useEffect(() => {
    setTab("primary");
  }, [study.slug, isProgramming]);

  useEffect(() => {
    setRunResult(null);
    setDrillResult(null);
    setRunError(null);
  }, [taskKey]);

  const compilerDiagnostics = useMemo(() => {
    const stderr = runResult?.stderr || drillResult?.stderr || "";
    return stderr ? parseCompilerDiagnostics(stderr, editorLanguage) : [];
  }, [runResult?.stderr, drillResult?.stderr, editorLanguage]);

  const handleCodeChange = (next: string) => {
    setCodeByKey((prev) => ({ ...prev, [taskKey]: next }));
  };

  const handleRunCode = async () => {
    if (disabled || pendingAction !== null) return;
    setPendingAction("run");
    setRunError(null);
    setDrillResult(null);
    try {
      const res = await onRunCode({ language: runnerLanguage, code });
      setRunResult(res);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Erro ao executar código.");
    } finally {
      setPendingAction(null);
    }
  };

  const handleRunTests = async () => {
    if (!activeTask || !onRunDrill || drillTests.length === 0) return;
    if (disabled || pendingAction !== null) return;
    setPendingAction("drill");
    setRunError(null);
    setRunResult(null);
    try {
      const res = await onRunDrill({
        task_id: activeTask.taskId,
        title: activeTask.title,
        kind: activeTask.kind,
        language: runnerLanguage,
        code,
        tests: drillTests,
        auto_advance: true,
      });
      setDrillResult(res);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Erro ao rodar os testes.");
    } finally {
      setPendingAction(null);
    }
  };

  const handleSendToTutor = () => {
    if (disabled) return;
    const lines: string[] = [];
    lines.push(
      activeTask
        ? `Ao vivo do Lab de Código — desafio "${activeTask.title || activeTask.taskId}" (${runnerLanguage}):`
        : `Ao vivo do Lab de Código (${runnerLanguage}):`
    );
    lines.push("");
    lines.push(`\`\`\`${runnerLanguage}`);
    lines.push(code);
    lines.push("```");
    const output = summarizeRunnerOutput(runResult, drillResult);
    if (output) {
      lines.push("");
      lines.push(output);
    }
    lines.push("");
    lines.push("Me ajude a revisar / explicar o que está acontecendo.");
    onSendToTutor(lines.join("\n"));
  };

  const moduleCards = useMemo(
    () => collectModuleCards(cheatsheet, activeItem?.id ?? null),
    [cheatsheet, activeItem?.id]
  );
  const totalCardCount = useMemo(() => countAllCards(cheatsheet), [cheatsheet]);

  const primaryTabLabel = isProgramming ? "Lab de Código" : "Prática & Foco";
  const colaTabLabel = isProgramming
    ? `Cola do Módulo (${moduleCards.length})`
    : `Cola do Estudo (${totalCardCount})`;

  const topicTitle =
    activeSubitem?.title || activeItem?.title || study.title;
  const statusValue: string =
    activeSubitem?.status ?? activeItem?.status ?? "studying";
  const statusLabel = STATUS_LABEL[statusValue] ?? "Em foco";

  const runPassed =
    runResult !== null &&
    (runResult.passed_all === true ||
      (runResult.passed_all == null &&
        runResult.executed &&
        (runResult.exit_code ?? 0) === 0 &&
        !runResult.timed_out));
  const runFailed =
    runResult !== null &&
    (runResult.passed_all === false ||
      !runResult.executed ||
      (runResult.passed_all == null &&
        ((runResult.exit_code ?? 0) !== 0 || runResult.timed_out)));

  return (
    <aside className="eh-studio-pane" aria-label="Estúdio Prático">
      <div className="eh-studio-pane-tabs" role="tablist" aria-label="Estúdio Prático">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "primary"}
          aria-pressed={tab === "primary"}
          onClick={() => setTab("primary")}
        >
          {primaryTabLabel}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "cola"}
          aria-pressed={tab === "cola"}
          onClick={() => setTab("cola")}
        >
          {colaTabLabel}
        </button>
      </div>

      <div className="eh-studio-pane-body">
        {tab === "cola" ? (
          <CheatsheetPanel
            cheatsheet={cheatsheet}
            activeItemId={activeItem?.id ?? null}
            activeSubitemId={activeSubitem?.id ?? null}
            onJumpToSubtopic={onJumpToSubtopic}
          />
        ) : isProgramming ? (
          <>
            <section className="eh-studio-card eh-studio-lab-head" aria-label="Lab de código">
              {activeTask ? (
                <>
                  <div className="eh-studio-task-title-row">
                    <strong className="eh-studio-task-title">
                      {activeTask.title || "Desafio de código"}
                    </strong>
                    <span className="eh-studio-badge">{editorLanguage}</span>
                  </div>
                  <div className="eh-studio-task-prompt">
                    <MarkdownRenderer
                      content={activeTask.prompt || activeTask.objective || ""}
                      className="prose-inline"
                    />
                  </div>
                </>
              ) : (
                <>
                  <div className="eh-studio-task-title-row">
                    <strong className="eh-studio-task-title">
                      Sandbox livre · teste suas ideias ao vivo
                    </strong>
                    <span className="eh-studio-badge">{editorLanguage}</span>
                  </div>
                  <p className="hint eh-studio-sandbox-hint">
                    Edite e execute código sem sair da aula — a saída aparece aqui embaixo.
                  </p>
                </>
              )}
            </section>

            <div className="eh-studio-editor">
              <IdeCodeEditor
                value={code}
                onChange={handleCodeChange}
                language={editorLanguage}
                disabled={disabled}
                minHeight="200px"
                maxHeight="360px"
                ariaLabel="Editor do Estúdio Prático"
                externalDiagnostics={compilerDiagnostics}
              />
            </div>

            <div className="eh-studio-actions" role="group" aria-label="Ações do lab">
              {canRunDrillTests && (
                <button
                  type="button"
                  className="btn btn-primary eh-studio-run-tests"
                  disabled={disabled || pendingAction !== null}
                  onClick={() => void handleRunTests()}
                >
                  {pendingAction === "drill"
                    ? "Rodando testes…"
                    : `▶ Rodar testes (${drillTests.length})`}
                </button>
              )}
              <button
                type="button"
                className="btn eh-studio-run-code"
                disabled={disabled || pendingAction !== null}
                onClick={() => void handleRunCode()}
              >
                {pendingAction === "run" ? "Executando…" : "▶ Executar"}
              </button>
              <button
                type="button"
                className="btn btn-ghost eh-studio-send-tutor"
                disabled={disabled}
                onClick={handleSendToTutor}
              >
                Enviar pro Tutor
              </button>
            </div>

            <section className="eh-studio-console" aria-label="Console de saída">
              <div className="eh-studio-console-head">
                <span className="eh-studio-eyebrow">Console de saída</span>
                {drillResult ? (
                  <span
                    className={`eh-studio-badge ${
                      drillResult.passed_all ? "is-pass" : "is-fail"
                    }`}
                  >
                    {drillResult.passed_all ? "✓" : "✗"} {drillResult.passed_count}/
                    {drillResult.total_count} testes
                  </span>
                ) : runResult ? (
                  <span
                    className={`eh-studio-badge ${
                      runFailed ? "is-fail" : runPassed ? "is-pass" : ""
                    }`}
                  >
                    {runFailed
                      ? "✗ Falhou"
                      : runPassed
                      ? "✓ OK"
                      : `exit ${runResult.exit_code ?? "?"}`}
                  </span>
                ) : null}
              </div>

              {runError && (
                <div className="eh-studio-error" role="alert">
                  {runError}
                </div>
              )}

              {!runResult && !drillResult && !runError && (
                <p className="hint eh-studio-console-empty">
                  Execute o código ou rode os testes para ver a saída aqui.
                </p>
              )}

              {drillResult && (
                <div className="eh-studio-result-block">
                  <div className="eh-studio-test-list" role="list" aria-label="Resultados dos testes">
                    {drillResult.test_results.map((test, idx) => (
                      <div
                        key={`${test.name}-${idx}`}
                        role="listitem"
                        className={`eh-studio-test-chip ${
                          test.passed ? "is-pass" : "is-fail"
                        }`}
                      >
                        <span className="eh-studio-test-name">
                          {test.passed ? "✓" : "✗"}{" "}
                          {test.name || `Teste ${idx + 1}`}
                        </span>
                        {!test.passed && (
                          <span className="eh-studio-test-detail">
                            esperado {JSON.stringify(test.expected_stdout ?? "")} · obtido{" "}
                            {JSON.stringify(test.stdout ?? "")}
                            {test.timed_out ? " · timeout" : ""}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                  {drillResult.passed_all && (
                    <div className="eh-studio-mastered-banner" role="status">
                      ✓ Subtópico dominado automaticamente!
                    </div>
                  )}
                  {drillResult.stdout && (
                    <pre className="eh-studio-stdout">{drillResult.stdout}</pre>
                  )}
                  {drillResult.stderr && (
                    <pre className="eh-studio-stderr">{drillResult.stderr}</pre>
                  )}
                  {drillResult.error && (
                    <div className="eh-studio-error" role="alert">
                      {drillResult.error}
                    </div>
                  )}
                </div>
              )}

              {runResult && (
                <div className="eh-studio-result-block">
                  <div className="eh-studio-run-meta">
                    <span>
                      {runResult.executed ? "Executado" : "Não executado"} ·{" "}
                      {runResult.language} · {runResult.duration_ms}ms
                    </span>
                    {runResult.timed_out && <span className="eh-studio-badge is-fail">timeout</span>}
                  </div>
                  {runResult.stdout && (
                    <pre className="eh-studio-stdout">{runResult.stdout}</pre>
                  )}
                  {runResult.stderr && (
                    <pre className="eh-studio-stderr">{runResult.stderr}</pre>
                  )}
                  {runResult.error && (
                    <div className="eh-studio-error" role="alert">
                      {runResult.error}
                    </div>
                  )}
                  {runResult.test_results.length > 0 && (
                    <div className="eh-studio-test-list" role="list">
                      {runResult.test_results.map((test, idx) => (
                        <div
                          key={`${test.name}-${idx}`}
                          role="listitem"
                          className={`eh-studio-test-chip ${
                            test.passed ? "is-pass" : "is-fail"
                          }`}
                        >
                          <span className="eh-studio-test-name">
                            {test.passed ? "✓" : "✗"}{" "}
                            {test.name || `Teste ${idx + 1}`}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {compilerDiagnostics.length > 0 && (
                <div className="eh-studio-diagnostics" aria-label="Diagnósticos">
                  <span className="eh-studio-eyebrow">Diagnósticos</span>
                  <ul>
                    {compilerDiagnostics.map((diag, idx) => (
                      <li
                        key={`${diag.line}-${idx}`}
                        className={
                          diag.severity === "error" ? "is-error" : "is-warning"
                        }
                      >
                        linha {diag.line}
                        {diag.column ? `:${diag.column}` : ""}: {diag.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          </>
        ) : (
          <>
            <section className="eh-studio-card eh-studio-focus-card" aria-label="Subtópico Atual">
              <div className="eh-studio-card-head">
                <span className="eh-studio-eyebrow">Subtópico Atual</span>
                <span className={`eh-studio-status-pill is-${statusValue}`}>
                  {statusLabel}
                </span>
              </div>
              <strong className="eh-studio-focus-title">{topicTitle}</strong>
              <div
                className="eh-studio-launchers"
                role="group"
                aria-label="Atalhos de aprendizagem ativa"
              >
                {ACTIVE_LAUNCHERS.map((launcher) => (
                  <button
                    key={launcher.id}
                    type="button"
                    className="btn eh-studio-launcher"
                    disabled={disabled}
                    onClick={() => onSendToTutor(launcher.buildPrompt(topicTitle))}
                  >
                    {launcher.label}
                  </button>
                ))}
              </div>
            </section>

            {challenge && <PinnedChallengeCard challenge={challenge} />}

            <section className="eh-studio-learned" aria-label="Dominado neste módulo">
              <div className="eh-studio-section-head">
                <span className="eh-studio-eyebrow">Dominado neste módulo</span>
                <span className="eh-studio-badge">{moduleCards.length}</span>
              </div>
              {moduleCards.length === 0 ? (
                <p className="hint eh-studio-learned-empty">
                  Nenhum conceito dominado neste módulo ainda. Domine um subtópico para
                  colecionar seus primeiros resumos-chave.
                </p>
              ) : (
                <div className="eh-studio-learned-list">
                  {moduleCards.map((card) => (
                    <article
                      key={card.id}
                      className="eh-studio-learned-card"
                      aria-label={card.concept}
                    >
                      <strong className="eh-studio-learned-concept">
                        {card.concept}
                      </strong>
                      <p className="eh-studio-learned-one-liner">{card.one_liner}</p>
                      {card.example &&
                        (card.example_language?.trim() ? (
                          <pre className="eh-studio-learned-example">
                            <code>{card.example}</code>
                          </pre>
                        ) : (
                          <div className="eh-studio-learned-example is-text">
                            {card.example}
                          </div>
                        ))}
                      {card.gotcha && (
                        <div className="eh-studio-learned-gotcha">
                          <strong>Armadilha:</strong> {card.gotcha}
                        </div>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </aside>
  );
}
