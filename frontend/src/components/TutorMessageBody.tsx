import { useMemo } from "react";
import { parseTutorMarkdown, type EvalBlock } from "../lib/markdownParser";
import type {
  AttemptOutcome,
  CodeRunResponse,
  ResearchMode,
  RunnerCapability,
  RunnerLanguage,
  SubitemDrillRunRequest,
  SubitemDrillRunResponse,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { QuizCard, type QuizAnswerPayload } from "./QuizCard";
import { TakeawayCard } from "./TakeawayCard";
import { CheckpointCard } from "./CheckpointCard";
import { NudgeCard } from "./NudgeCard";
import { RoadmapProposalCard } from "./RoadmapProposalCard";
import { TaskChallengeCard, type TaskSubmitPayload } from "./TaskChallengeCard";

interface TutorMessageBodyProps {
  content: string;
  isStreaming?: boolean;
  disabled?: boolean;
  researchMode?: ResearchMode;
  sourcesCount?: number;
  studySlug?: string;
  sessionId?: string;
  messageId?: string;
  nextUserMessage?: { content: string; thinking_draft?: string } | null;
  runnerCapabilities?: RunnerCapability[];
  onAnswerQuiz?: (payload: QuizAnswerPayload) => void;
  onSubmitCheckpoint: (
    answer: string,
    thinkingDraft?: string,
    meta?: { prompt?: string; title?: string; blockId?: string; revisionNumber?: number }
  ) => void;
  onSubmitTask?: (payload: TaskSubmitPayload) => void;
  onRunCode?: (payload: { language: RunnerLanguage; code: string }) => Promise<CodeRunResponse>;
  onRunDrill?: (
    payload: SubitemDrillRunRequest
  ) => Promise<SubitemDrillRunResponse>;
  onRequestNudge: (contextText: string, thinkingDraft?: string) => void;
  onSkipExplain: (contextText: string, thinkingDraft?: string) => void;
  onApproveRoadmap?: (markdown: string) => Promise<void> | void;
  onAdjustRoadmap?: () => void;
}

const EVAL_OUTCOME_META: Record<
  AttemptOutcome,
  { label: string; color: string; border: string }
> = {
  correct: {
    label: "Correto",
    color: "var(--ac, #c8f25b)",
    border: "rgba(200, 242, 91, 0.32)",
  },
  partial: {
    label: "Parcial",
    color: "var(--c, #f4be57)",
    border: "rgba(244, 190, 87, 0.32)",
  },
  incorrect: {
    label: "Ajustar",
    color: "var(--f, #ff8f70)",
    border: "rgba(255, 143, 112, 0.34)",
  },
  pending: {
    label: "Pendente",
    color: "var(--mu, #8d96a3)",
    border: "rgba(141, 150, 163, 0.3)",
  },
};

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

function CheckIcon({ met }: { met: boolean }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 20 20"
      aria-hidden="true"
      style={{
        flex: "none",
        marginTop: 2,
        color: met ? "var(--ac, #c8f25b)" : "var(--dim, #7a8390)",
      }}
    >
      {met ? (
        <path
          d="M5 10.5 8.5 14 15 6.5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      ) : (
        <circle
          cx="10"
          cy="10"
          r="6.5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeDasharray="2.5 2.5"
        />
      )}
    </svg>
  );
}

function EvalCard({ block }: { block: EvalBlock }) {
  const meta = EVAL_OUTCOME_META[block.outcome];
  const metCount = block.criteriaMet.length;
  const total = metCount + block.criteriaMissing.length;
  const pct = total > 0 ? Math.round((metCount / total) * 100) : 0;
  return (
    <section
      className="qa eval-card"
      aria-label="Avaliação Formativa"
      style={{
        position: "relative",
        overflow: "hidden",
        background: "var(--s1, #11141a)",
        borderColor: "var(--line, #252b35)",
        boxShadow: "inset 3px 0 0 var(--ac, #c8f25b)",
      }}
    >
      <div className="qa-head" style={{ borderBottomColor: "var(--line, #252b35)" }}>
        <span
          className="qa-kind"
          style={{ fontFamily: MONO, fontWeight: 600, color: "var(--ac, #c8f25b)" }}
        >
          :::eval · Avaliação Formativa
        </span>
        <span
          className="badge"
          style={{
            fontFamily: MONO,
            fontWeight: 600,
            color: meta.color,
            borderColor: meta.border,
          }}
        >
          {meta.label}
        </span>
      </div>
      <div className="qa-body" style={{ gap: 12, paddingLeft: 22 }}>
        {block.feedbackSummary && (
          <div style={{ fontSize: 13.5 }}>
            <MarkdownRenderer content={block.feedbackSummary} className="prose" />
          </div>
        )}
        {total > 0 && (
          <ul
            aria-label="Critérios da avaliação"
            style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 10 }}
          >
            {block.criteriaMet.map((c, idx) => (
              <li
                key={`met-${idx}`}
                style={{
                  display: "flex",
                  gap: 10,
                  alignItems: "flex-start",
                  color: "var(--tx, #e9ecf0)",
                }}
              >
                <CheckIcon met />
                <span>{c}</span>
              </li>
            ))}
            {block.criteriaMissing.map((c, idx) => (
              <li
                key={`miss-${idx}`}
                style={{
                  display: "flex",
                  gap: 10,
                  alignItems: "flex-start",
                  color: "var(--mu, #8d96a3)",
                }}
              >
                <CheckIcon met={false} />
                <span>{c}</span>
              </li>
            ))}
          </ul>
        )}
        {total > 0 && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 14,
              paddingTop: 12,
              borderTop: "1px solid var(--line, #252b35)",
            }}
          >
            <span
              className="mono"
              style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}
            >
              {metCount}/{total}
            </span>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={total}
              aria-valuenow={metCount}
              aria-label="Critérios atendidos"
              style={{
                flex: 1,
                height: 6,
                borderRadius: 4,
                background: "var(--line, #252b35)",
                overflow: "hidden",
              }}
            >
              <i
                style={{
                  display: "block",
                  height: "100%",
                  width: `${pct}%`,
                  borderRadius: 4,
                  background: "var(--ac, #c8f25b)",
                  transition: "width 0.6s cubic-bezier(0.22, 1, 0.36, 1)",
                }}
              />
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function TutorMessageBody({
  content,
  isStreaming,
  disabled,
  researchMode,
  sourcesCount,
  studySlug,
  sessionId,
  messageId,
  nextUserMessage,
  runnerCapabilities,
  onAnswerQuiz,
  onSubmitCheckpoint,
  onSubmitTask,
  onRunCode,
  onRunDrill,
  onRequestNudge,
  onSkipExplain,
  onApproveRoadmap,
  onAdjustRoadmap,
}: TutorMessageBodyProps) {
  const segments = useMemo(() => parseTutorMarkdown(content), [content]);
  const storageScope = `${studySlug || "study"}:${sessionId || "default"}:${messageId || "msg"}`;
  const inferredQuizKey = useMemo(() => {
    const raw = nextUserMessage?.content ?? "";
    const match = raw.match(/\bmarquei\s+([A-Za-z0-9]+)\s*:/i);
    return match ? match[1].toUpperCase() : null;
  }, [nextUserMessage?.content]);
  const inferredCheckpoint = useMemo(() => {
    const raw = (nextUserMessage?.content ?? "").trim();
    if (!raw) return null;
    if (/^(?:Preciso de uma dica sobre:|Pular e explicar direto:|Acertei o quiz|Errei o quiz)/i.test(raw)) {
      return null;
    }
    return {
      answer: raw,
      thinkingDraft: nextUserMessage?.thinking_draft || "",
      submitted: true,
    };
  }, [nextUserMessage?.content, nextUserMessage?.thinking_draft]);

  if (segments.length === 0 && isStreaming) {
    return <span className="caret" aria-label="Gerando resposta" />;
  }

  return (
    <div>
      {segments.map((seg, idx) => {
        const isLast = idx === segments.length - 1;
        if (seg.type === "markdown") {
          return (
            <div key={seg.id} className={isStreaming && isLast ? "caret" : undefined}>
              <MarkdownRenderer content={seg.content} className="prose" />
            </div>
          );
        }
        if (seg.type === "quiz") {
          return (
            <QuizCard
              key={`${storageScope}:${seg.id}`}
              block={seg}
              storageScope={storageScope}
              initialConfirmedKey={inferredQuizKey}
              initialThinkingDraft={nextUserMessage?.thinking_draft || ""}
              disabled={disabled || isStreaming}
              onAnswerQuiz={onAnswerQuiz}
              onRequestNudge={onRequestNudge}
              onSkipExplain={onSkipExplain}
            />
          );
        }
        if (seg.type === "checkpoint") {
          return (
            <CheckpointCard
              key={`${storageScope}:${seg.id}`}
              block={seg}
              storageScope={storageScope}
              initialSubmission={inferredCheckpoint}
              disabled={disabled || isStreaming}
              onSubmitAnswer={onSubmitCheckpoint}
              onRequestNudge={onRequestNudge}
              onSkipExplain={onSkipExplain}
            />
          );
        }
        if (seg.type === "roadmap") {
          return (
            <RoadmapProposalCard
              key={seg.id}
              block={seg}
              disabled={disabled || isStreaming}
              researchMode={researchMode}
              sourcesCount={sourcesCount}
              onApprove={(md) => onApproveRoadmap?.(md)}
              onRequestAdjust={() => onAdjustRoadmap?.()}
            />
          );
        }
        if (seg.type === "task") {
          return (
            <TaskChallengeCard
              key={`${storageScope}:${seg.id}`}
              block={seg}
              storageScope={storageScope}
              disabled={disabled || isStreaming}
              runnerCapabilities={runnerCapabilities}
              onSubmitTask={onSubmitTask}
              onRunCode={onRunCode}
              onRunDrill={onRunDrill}
              onRequestNudge={onRequestNudge}
              onSkipExplain={onSkipExplain}
            />
          );
        }
        if (seg.type === "takeaway") {
          return <TakeawayCard key={seg.id} block={seg} />;
        }
        if (seg.type === "eval") {
          return <EvalCard key={seg.id} block={seg} />;
        }
        if (seg.type === "preference") {
          return (
            <div
              key={seg.id}
              role="status"
              style={{
                marginTop: 10,
                padding: "8px 12px",
                borderRadius: 8,
                border: "1px solid rgba(200, 242, 91, 0.35)",
                background: "rgba(200, 242, 91, 0.08)",
                fontSize: 12.5,
                color: "var(--tx, #e9ecf0)",
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <span style={{ color: "var(--ac, #c8f25b)", fontWeight: 700 }}>✓</span>
              <span>
                <strong style={{ color: "var(--ac, #c8f25b)" }}>
                  {seg.action === "remove"
                    ? "Preferência removida:"
                    : seg.action === "clear"
                    ? "Preferências limpas para os próximos subtópicos"
                    : "Preferência salva para os próximos subtópicos:"}
                </strong>{" "}
                {seg.rule}
              </span>
            </div>
          );
        }
        return <NudgeCard key={seg.id} block={seg} />;
      })}
    </div>
  );
}
