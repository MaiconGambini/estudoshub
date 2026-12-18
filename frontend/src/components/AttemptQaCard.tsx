import { useEffect, useMemo, useState } from "react";
import type {
  AttemptOutcome,
  AttemptRecord,
  RoadmapSubitem,
  TaskKind,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";

export interface AttemptQaCardProps {
  attempts: AttemptRecord[];
  subitems?: RoadmapSubitem[];
}

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

const KIND_LABEL: Record<TaskKind, string> = {
  quiz: "Quiz",
  checkpoint: "Checkpoint",
  code_full: "Código",
  code_drill: "Micro-Drill",
  debug_drill: "Debug",
  predict_output: "Prever Saída",
  parsons: "Parsons",
  feynman_rubric: "Feynman",
  language_output: "Idioma",
  short_answer: "Prática",
};

const OUTCOME_META: Record<
  AttemptOutcome,
  { label: string; color: string; bg: string; border: string }
> = {
  correct: {
    label: "✓ Acertou",
    color: "var(--ac, #c8f25b)",
    bg: "rgba(200, 242, 91, 0.1)",
    border: "rgba(200, 242, 91, 0.32)",
  },
  partial: {
    label: "◐ Parcial",
    color: "var(--c, #f4be57)",
    bg: "rgba(244, 190, 87, 0.1)",
    border: "rgba(244, 190, 87, 0.32)",
  },
  incorrect: {
    label: "✕ Errou",
    color: "var(--f, #ff8f70)",
    bg: "rgba(255, 143, 112, 0.1)",
    border: "rgba(255, 143, 112, 0.34)",
  },
  pending: {
    label: "… Pendente",
    color: "var(--mu, #8d96a3)",
    bg: "rgba(141, 150, 163, 0.1)",
    border: "rgba(141, 150, 163, 0.28)",
  },
};

interface ParsedQuizOption {
  key: string;
  text: string;
  raw: string;
}

function parseQuizOption(raw: string, index: number): ParsedQuizOption {
  const trimmed = raw.trim();
  const match = /^([A-Z])\s*[):.\-]\s*(.+)$/s.exec(trimmed);
  if (match) {
    return { key: match[1].toUpperCase(), text: match[2].trim(), raw: trimmed };
  }
  return {
    key: String.fromCharCode(65 + index),
    text: trimmed,
    raw: trimmed,
  };
}

function extractSelectedKey(responseText: string): string | null {
  const trimmed = responseText.trim();
  if (!trimmed) return null;
  const direct = /^([A-Z])(?:\s*[):.\-]|$)/i.exec(trimmed);
  if (direct) return direct[1].toUpperCase();
  const marcou = /\bmarcou\s+([A-Z])\b/i.exec(trimmed);
  if (marcou) return marcou[1].toUpperCase();
  const letra = /\bletra\s+([A-Z])\b/i.exec(trimmed);
  if (letra) return letra[1].toUpperCase();
  return null;
}

function extractCorrectKey(correctAnswer: string | undefined): string | null {
  const trimmed = (correctAnswer ?? "").trim();
  if (!trimmed) return null;
  const match = /^([A-Z])(?:\s*[):.\-]|$)/i.exec(trimmed);
  return match ? match[1].toUpperCase() : trimmed.toUpperCase();
}

function isCodeResponse(attempt: AttemptRecord): boolean {
  if (
    attempt.task_kind === "code_full" ||
    attempt.task_kind === "code_drill" ||
    attempt.task_kind === "debug_drill" ||
    attempt.task_kind === "predict_output" ||
    attempt.task_kind === "parsons"
  ) {
    return true;
  }
  const text = attempt.response_text ?? "";
  return text.includes("\n") && (text.includes("{") || text.includes("fn ") || text.includes("def ") || text.includes("=>"));
}

function formatSubitemBadge(subitemId: string, subitems?: RoadmapSubitem[]): string {
  const found = subitems?.find((s) => s.id === subitemId);
  if (found) return found.title;
  const idxMatch = /--(\d+-\d+)/.exec(subitemId);
  if (idxMatch) return idxMatch[1].replace("-", ".");
  return subitemId;
}

function deriveShortTitle(attempt: AttemptRecord): string {
  const explicit = attempt.question_title?.trim();
  if (explicit) return explicit;
  const raw = (attempt.prompt_summary || attempt.question_text || "").trim();
  if (raw) {
    const firstLine = raw
      .replace(/```[\s\S]*?```/g, "")
      .split(/\r?\n/)[0]
      ?.replace(/^[#>*\s`]+/, "")
      .trim();
    if (firstLine) {
      return firstLine.length > 72 ? `${firstLine.slice(0, 71)}…` : firstLine;
    }
  }
  return KIND_LABEL[attempt.task_kind] ?? (attempt.task_id || "Exercício");
}

const OUTCOME_ICON: Record<AttemptOutcome, string> = {
  correct: "✓",
  partial: "◐",
  incorrect: "✕",
  pending: "…",
};

export function AttemptQaCard({ attempts, subitems }: AttemptQaCardProps) {
  const sorted = useMemo(
    () =>
      [...attempts].sort((a, b) => {
        const revDiff = (a.revision_number || 1) - (b.revision_number || 1);
        if (revDiff !== 0) return revDiff;
        return a.created_at.localeCompare(b.created_at);
      }),
    [attempts]
  );

  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, sorted.length - 1));

  useEffect(() => {
    setActiveIndex(Math.max(0, sorted.length - 1));
  }, [sorted.length]);

  if (sorted.length === 0) return null;

  const safeIndex = Math.min(activeIndex, sorted.length - 1);
  const active = sorted[safeIndex];
  const outcomeMeta = OUTCOME_META[active.outcome] ?? OUTCOME_META.pending;

  const hasDuplicateRev =
    new Set(sorted.map((r) => r.revision_number || 1)).size < sorted.length;
  const activeRevNumber = hasDuplicateRev
    ? safeIndex + 1
    : active.revision_number || 1;

  const inheritedTitleAttempt = sorted.find((a) => a.question_title?.trim());
  const inheritedQuestionText = sorted.find((a) => a.question_text?.trim())?.question_text?.trim();
  const inheritedPromptSummary = sorted.find((a) => a.prompt_summary?.trim())?.prompt_summary?.trim();
  const inheritedQuizOptions = sorted.find((a) => a.quiz_options && a.quiz_options.length > 0)?.quiz_options;
  const inheritedCorrectAnswer = sorted.find((a) => a.correct_answer?.trim())?.correct_answer?.trim();
  const inheritedQuizExplanation = sorted.find((a) => a.quiz_explanation?.trim())?.quiz_explanation?.trim();

  const title = active.question_title?.trim()
    ? active.question_title.trim()
    : inheritedTitleAttempt
    ? deriveShortTitle(inheritedTitleAttempt)
    : deriveShortTitle(active);
  const questionBody =
    active.question_text?.trim() ||
    inheritedQuestionText ||
    active.prompt_summary?.trim() ||
    inheritedPromptSummary ||
    "";
  const subitemBadge = active.subitem_id ? formatSubitemBadge(active.subitem_id, subitems) : null;
  const tutorFeedback = active.tutor_feedback?.trim() || "";
  const quizExplanation = active.quiz_explanation?.trim() || inheritedQuizExplanation || "";

  const rubricNotes = (active.rubric_results ?? [])
    .map((r) => r.note?.trim() ?? "")
    .filter(Boolean);
  let hoistedRubricNote = "";
  if (!tutorFeedback && rubricNotes.length > 1 && new Set(rubricNotes).size === 1) {
    hoistedRubricNote = rubricNotes[0];
  }
  const footerFeedback = tutorFeedback || quizExplanation || hoistedRubricNote;

  const effectiveQuizOptions =
    active.quiz_options && active.quiz_options.length > 0
      ? active.quiz_options
      : inheritedQuizOptions;
  const parsedOptions =
    active.task_kind === "quiz" && effectiveQuizOptions && effectiveQuizOptions.length > 0
      ? effectiveQuizOptions.map(parseQuizOption)
      : [];
  const selectedKey = extractSelectedKey(active.response_text ?? "");
  const correctKey = extractCorrectKey(active.correct_answer ?? inheritedCorrectAnswer);

  return (
    <article
      className="qa-card"
      data-outcome={active.outcome}
      style={{ borderLeftColor: outcomeMeta.color }}
    >
      <header className="qa-card-header">
        <div className="qa-card-title-group">
          <span
            className="badge-mono"
            style={{
              fontFamily: MONO,
              fontSize: 11,
              fontWeight: 600,
              color: "var(--p, #78afff)",
              borderColor: "rgba(120, 175, 255, 0.28)",
            }}
          >
            {KIND_LABEL[active.task_kind] ?? active.task_kind}
          </span>
          {active.question_language && (
            <span className="badge-mono" style={{ fontFamily: MONO, fontSize: 11 }}>
              {active.question_language}
            </span>
          )}
          {subitemBadge && (
            <span
              className="badge-mono qa-subitem-badge"
              title={subitemBadge}
              style={{ fontFamily: MONO, fontSize: 11 }}
            >
              {subitemBadge}
            </span>
          )}
          <strong className="qa-card-title">{title}</strong>
        </div>

        <div className="qa-card-meta-group">
          {sorted.length > 1 && (
            <div
              className="qa-rev-pills"
              role="group"
              aria-label="Revisões da tentativa"
            >
              {sorted.map((rev, idx) => {
                const isSelected = idx === safeIndex;
                const revLabel = hasDuplicateRev ? idx + 1 : rev.revision_number || 1;
                const revIcon = OUTCOME_ICON[rev.outcome] ?? "";
                return (
                  <button
                    key={rev.id}
                    type="button"
                    className={`qa-rev-pill${isSelected ? " active" : ""}`}
                    aria-pressed={isSelected}
                    onClick={() => setActiveIndex(idx)}
                  >
                    v{revLabel} {revIcon}
                  </button>
                );
              })}
            </div>
          )}

          {active.runner_passed !== null && active.runner_passed !== undefined && (
            <span
              className={`badge-mono ${active.runner_passed ? "is-ok" : "is-err"}`}
              style={{ fontFamily: MONO, fontSize: 11 }}
            >
              runner: {active.runner_passed ? "ok" : "falhou"}
            </span>
          )}

          {active.hints_used > 0 && (
            <span className="badge-mono" style={{ fontFamily: MONO, fontSize: 11 }}>
              dicas: {active.hints_used}
            </span>
          )}

          <span
            className="badge-mono"
            style={{
              fontFamily: MONO,
              fontSize: 11,
              fontWeight: 600,
              color: outcomeMeta.color,
              background: outcomeMeta.bg,
              border: `1px solid ${outcomeMeta.border}`,
              borderRadius: 999,
              padding: "2px 9px",
            }}
          >
            {outcomeMeta.label}
          </span>
        </div>
      </header>

      {/* Block 1 — Pergunta / Desafio do Tutor */}
      <div className="qa-bubble-tutor">
        <div className="qa-bubble-head">
          <span
            className="eyebrow"
            style={{ fontFamily: MONO, fontSize: 11, color: "var(--p, #78afff)" }}
          >
            Tutor
          </span>
        </div>

        {questionBody ? (
          <div className="qa-tutor-body">
            <MarkdownRenderer content={questionBody} className="prose" />
          </div>
        ) : (
          <p className="hint" style={{ margin: 0, fontSize: 12.5 }}>
            Enunciado não registrado.
          </p>
        )}

        {parsedOptions.length > 0 && (
          <ul
            className="qa-quiz-options"
            aria-label="Alternativas do quiz"
          >
            {parsedOptions.map((opt) => {
              const isCorrectOpt = correctKey !== null && opt.key === correctKey;
              const isPickedOpt =
                (selectedKey !== null && opt.key === selectedKey) ||
                (active.response_text ?? "").trim() === opt.raw;
              const isWrongPick = isPickedOpt && !isCorrectOpt;

              const optClass = [
                "qa-quiz-opt",
                isCorrectOpt ? "is-correct" : isWrongPick ? "is-wrong" : "",
              ]
                .filter(Boolean)
                .join(" ");

              return (
                <li
                  key={opt.key}
                  className={optClass}
                  data-option-state={
                    isCorrectOpt ? "correct" : isWrongPick ? "wrong" : "idle"
                  }
                >
                  <span
                    className="qa-quiz-opt-key"
                    style={{
                      fontFamily: MONO,
                      fontWeight: 700,
                      color: isCorrectOpt
                        ? "var(--ac, #c8f25b)"
                        : isWrongPick
                        ? "var(--f, #ff8f70)"
                        : "var(--mu, #8d96a3)",
                    }}
                  >
                    {opt.key}
                  </span>
                  <span style={{ flex: 1 }}>{opt.text}</span>
                  {isCorrectOpt && (
                    <span style={{ fontFamily: MONO, fontSize: 11, color: "var(--ac, #c8f25b)" }}>
                      ✓
                    </span>
                  )}
                  {isWrongPick && (
                    <span style={{ fontFamily: MONO, fontSize: 11, color: "var(--f, #ff8f70)" }}>
                      ✕ sua escolha
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Block 2 — Sua Resposta */}
      <div className="qa-bubble-student">
        <div className="qa-bubble-head">
          <span
            className="eyebrow"
            style={{ fontFamily: MONO, fontSize: 11, color: "var(--mu, #8d96a3)" }}
          >
            Você · v{activeRevNumber}
          </span>
        </div>

        {active.response_text?.trim() ? (
          isCodeResponse(active) ? (
            <pre
              className="mono qa-code-response"
              style={{
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              <code>{active.response_text}</code>
            </pre>
          ) : (
            <div
              className="qa-response-text"
              style={{
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              {active.response_text}
            </div>
          )
        ) : (
          <p className="hint" style={{ margin: 0, fontSize: 12.5, fontStyle: "italic" }}>
            Resposta registrada via chat
          </p>
        )}

        {active.thinking_draft?.trim() && (
          <div className="qa-thinking-note">
            <div
              className="qa-thinking-label"
              style={{ fontFamily: MONO }}
            >
              💭 Seu raciocínio
            </div>
            <div
              className="qa-thinking-text"
              style={{
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              {active.thinking_draft}
            </div>
          </div>
        )}
      </div>

      {/* Block 3 — Resultado & Rubrica */}
      {((active.rubric_results && active.rubric_results.length > 0) || footerFeedback) && (
        <div
          className="qa-rubric"
          style={{
            background: outcomeMeta.bg,
            borderColor: outcomeMeta.border,
          }}
        >
          {active.rubric_results && active.rubric_results.length > 0 && (
            <ul
              className="qa-rubric-list"
              aria-label="Critérios da rubrica"
            >
              {active.rubric_results.map((r, rIdx) => {
                const note = r.note?.trim() ?? "";
                const showNote =
                  Boolean(note) && note !== tutorFeedback && note !== hoistedRubricNote;
                return (
                  <li
                    key={`${active.id}-r-${rIdx}`}
                    className="qa-rubric-item"
                  >
                    <strong
                      style={{
                        color: r.met ? "var(--ac, #c8f25b)" : "var(--f, #ff8f70)",
                        flex: "none",
                      }}
                    >
                      {r.met ? "✓" : "✕"}
                    </strong>
                    <span>
                      {r.criterion}
                      {showNote ? (
                        <span style={{ color: "var(--mu, #8d96a3)" }}> — {note}</span>
                      ) : null}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}

          {footerFeedback && (
            <div
              className="qa-feedback-footer"
              style={{
                paddingTop:
                  active.rubric_results && active.rubric_results.length > 0 ? 8 : 0,
                borderTop:
                  active.rubric_results && active.rubric_results.length > 0
                    ? "1px solid var(--line, #252b35)"
                    : "none",
              }}
            >
              <strong style={{ color: "var(--mu, #8d96a3)", fontWeight: 600 }}>
                Nota do tutor:{" "}
              </strong>
              <span>{footerFeedback}</span>
            </div>
          )}
        </div>
      )}
    </article>
  );
}
