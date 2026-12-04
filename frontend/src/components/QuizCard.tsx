import { useEffect, useState } from "react";
import type { QuizBlock, QuizOptionItem } from "../lib/markdownParser";
import { MarkdownRenderer } from "./MarkdownRenderer";

export interface QuizAnswerPayload {
  question: string;
  selectedKey: string;
  selectedText: string;
  correctKey: string;
  isCorrect: boolean;
  thinkingDraft?: string;
}

interface QuizCardProps {
  block: QuizBlock;
  disabled?: boolean;
  onAnswerQuiz?: (payload: QuizAnswerPayload) => void;
  onRequestNudge?: (question: string, thinkingDraft?: string) => void;
  onSkipExplain?: (question: string, thinkingDraft?: string) => void;
}

// Precision Dark (EstudosHub): tokens com fallback, independentes da folha de estilo.
const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";
const C_AC = "var(--ac, #c8f25b)";
const C_ERR = "var(--f, #ff8f70)";
const C_LINE = "var(--line, #252b35)";

type OptVisual = "idle" | "selected" | "right" | "wrong";

function optionStyle(state: OptVisual): React.CSSProperties {
  switch (state) {
    case "selected":
      return { borderColor: C_AC, background: "var(--s2, #1a1f27)", color: "var(--tx, #e9ecf0)" };
    case "right":
      return { borderColor: C_AC, background: "rgba(200, 242, 91, 0.08)", color: "var(--tx, #e9ecf0)" };
    case "wrong":
      return { borderColor: C_ERR, background: "rgba(255, 143, 112, 0.08)", color: "var(--tx, #e9ecf0)" };
    default:
      return { background: "var(--bg, #0a0c0f)", borderColor: C_LINE };
  }
}

function optionBadgeStyle(state: OptVisual): React.CSSProperties {
  const base: React.CSSProperties = { fontFamily: MONO, fontWeight: 600, background: "transparent" };
  switch (state) {
    case "selected":
    case "right":
      return { ...base, color: C_AC };
    case "wrong":
      return { ...base, color: C_ERR };
    default:
      return { ...base, color: "var(--mu, #8d96a3)" };
  }
}

export function QuizCard({
  block,
  disabled,
  onAnswerQuiz,
  onRequestNudge,
  onSkipExplain,
}: QuizCardProps) {
  const storageKey = `extudos:quiz:${block.id}`;
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [confirmedKey, setConfirmedKey] = useState<string | null>(null);
  const [attemptsCount, setAttemptsCount] = useState(0);
  const [retryPrompted, setRetryPrompted] = useState(false);
  const [showNudge, setShowNudge] = useState(false);
  const [thinkingDraft, setThinkingDraft] = useState(() => {
    try {
      return localStorage.getItem(storageKey) ?? "";
    } catch {
      return "";
    }
  });
  const [showThinking, setShowThinking] = useState(() => Boolean(thinkingDraft));

  useEffect(() => {
    try {
      if (thinkingDraft) {
        localStorage.setItem(storageKey, thinkingDraft);
      } else {
        localStorage.removeItem(storageKey);
      }
    } catch {
      // ignore storage errors
    }
  }, [storageKey, thinkingDraft]);

  const isAnswered = confirmedKey !== null;
  const isCorrect = confirmedKey === block.answer;

  const finalizeAnswer = (opt: QuizOptionItem) => {
    setConfirmedKey(opt.key);
    setRetryPrompted(false);
    onAnswerQuiz?.({
      question: block.question,
      selectedKey: opt.key,
      selectedText: opt.text,
      correctKey: block.answer,
      isCorrect: opt.key === block.answer,
      thinkingDraft: thinkingDraft.trim() || undefined,
    });
  };

  const handleSelectOption = (opt: QuizOptionItem) => {
    if (isAnswered || retryPrompted || disabled) return;
    setPendingKey(opt.key);
  };

  const handleConfirm = () => {
    if (!pendingKey || isAnswered || retryPrompted || disabled) return;
    const opt = block.options.find((o) => o.key === pendingKey);
    if (!opt) return;

    const right = opt.key === block.answer;
    if (!right && attemptsCount === 0 && block.nudge) {
      setAttemptsCount(1);
      setRetryPrompted(true);
      setShowNudge(true);
      return;
    }

    finalizeAnswer(opt);
  };

  const handleRetry = () => {
    if (disabled) return;
    setRetryPrompted(false);
    setPendingKey(null);
  };

  const handleRevealAndContinue = () => {
    if (!pendingKey || disabled) return;
    const opt = block.options.find((o) => o.key === pendingKey);
    if (!opt) return;
    finalizeAnswer(opt);
  };

  const handleNudge = () => {
    if (block.nudge && !thinkingDraft.trim()) {
      setShowNudge(true);
    } else {
      onRequestNudge?.(block.question, thinkingDraft.trim() || undefined);
    }
  };

  return (
    <section
      className={`qa ${isAnswered ? "done" : ""}`}
      aria-label="Quiz"
      style={{ background: "var(--s1, #11141a)", borderColor: C_LINE }}
    >
      <div className="qa-head" style={{ borderBottomColor: C_LINE }}>
        <span className="qa-kind" style={{ fontFamily: MONO, fontWeight: 600 }}>
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="9" />
            <path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h0" />
          </svg>
          Quiz
        </span>
        <span
          className="eyebrow"
          style={{ fontFamily: MONO, fontVariantNumeric: "tabular-nums", textTransform: "none", letterSpacing: 0 }}
        >
          {isAnswered
            ? isCorrect
              ? "correto"
              : "revisado"
            : `verificação · ${block.options.length} opções`}
        </span>
      </div>

      <div className="qa-body">
        <div className="qa-q">
          <MarkdownRenderer content={block.question} className="prose" />
        </div>

        <div className="thinking-box">
          <button
            type="button"
            className="thinking-toggle"
            aria-expanded={showThinking}
            onClick={() => setShowThinking((v) => !v)}
          >
            <span>{showThinking ? "▾" : "▸"}</span>
            <span>Anote seu raciocínio antes de responder (opcional)</span>
          </button>
          {showThinking && (
            <>
              <span className="hint">
                A IA usa isso para entender seu caminho, não só o acerto.
              </span>
              <textarea
                className="textarea"
                rows={2}
                style={{ minHeight: 56, fontSize: 13 }}
                value={thinkingDraft}
                disabled={isAnswered || disabled}
                onChange={(e) => setThinkingDraft(e.target.value)}
                placeholder="Ex.: Acho que é a letra B porque..."
              />
            </>
          )}
        </div>

        {block.options.map((opt) => {
          const isPicked = (confirmedKey ?? pendingKey) === opt.key;
          const isRight = opt.key === block.answer;
          let cls = "opt";
          let visual: OptVisual = "idle";
          if (isAnswered) {
            if (isRight) {
              cls += " right";
              visual = "right";
            } else if (isPicked) {
              cls += " wrong";
              visual = "wrong";
            }
          } else if (retryPrompted && isPicked) {
            cls += " wrong";
            visual = "wrong";
          } else if (isPicked) {
            cls += " selected";
            visual = "selected";
          }
          return (
            <button
              key={opt.key}
              type="button"
              className={cls}
              style={optionStyle(visual)}
              aria-pressed={isPicked}
              disabled={isAnswered || retryPrompted || disabled}
              onClick={() => handleSelectOption(opt)}
            >
              <span className="l" style={optionBadgeStyle(visual)}>
                {opt.key}
              </span>
              <span>
                <MarkdownRenderer content={opt.text} className="prose-inline" />
              </span>
            </button>
          );
        })}

        {retryPrompted && (
          <div className="nudge-box" role="status">
            <b>Ainda não é essa ({pendingKey}).</b>{" "}
            {block.nudge ? (
              <>
                <span>Dica: </span>
                <MarkdownRenderer content={block.nudge} className="prose-inline" />
              </>
            ) : null}
            <div style={{ display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={disabled}
                onClick={handleRetry}
              >
                Tentar novamente
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={disabled}
                onClick={handleRevealAndContinue}
              >
                Ver resposta e continuar
              </button>
            </div>
          </div>
        )}

        {showNudge && !retryPrompted && block.nudge && (
          <div className="nudge-box">
            <b>Dica.</b>{" "}
            <MarkdownRenderer content={block.nudge} className="prose-inline" />
          </div>
        )}

        {isAnswered && (
          <div
            className={`reveal ${isCorrect ? "ok" : "bad"}`}
            style={{
              background: "var(--s2, #1a1f27)",
              boxShadow: `inset 3px 0 0 ${isCorrect ? C_AC : C_ERR}`,
            }}
          >
            <b>{isCorrect ? "Correto." : `Resposta: ${block.answer}.`}</b>{" "}
            {block.explanation ? (
              <MarkdownRenderer
                content={block.explanation}
                className="prose-inline"
              />
            ) : null}
            {onAnswerQuiz && (
              <div className="hint" style={{ marginTop: 6 }}>
                Resposta enviada ao tutor — continuando a aula abaixo.
              </div>
            )}
          </div>
        )}
      </div>

      {!isAnswered && !retryPrompted && (
        <div className="qa-foot">
          <button
            className="btn btn-primary"
            type="button"
            style={{ background: C_AC, borderColor: C_AC, color: "var(--on-ac, #0a0c0f)" }}
            disabled={!pendingKey || disabled}
            onClick={handleConfirm}
          >
            Confirmar resposta
          </button>
          <button
            className="btn"
            type="button"
            disabled={disabled}
            onClick={handleNudge}
          >
            Só uma dica
          </button>
          <button
            className="btn btn-ghost"
            type="button"
            disabled={disabled}
            onClick={() =>
              onSkipExplain?.(block.question, thinkingDraft.trim() || undefined)
            }
          >
            Pular / Me explica direto
          </button>
        </div>
      )}
    </section>
  );
}
