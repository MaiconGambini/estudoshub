import { useEffect, useState } from "react";
import type { CheckpointBlock } from "../lib/markdownParser";
import { MarkdownRenderer } from "./MarkdownRenderer";

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

interface CheckpointCardProps {
  block: CheckpointBlock;
  storageScope?: string;
  initialSubmission?: {
    answer: string;
    thinkingDraft?: string;
    submitted: boolean;
  } | null;
  disabled?: boolean;
  onSubmitAnswer: (
    answer: string,
    thinkingDraft?: string,
    meta?: { prompt?: string; title?: string; blockId?: string; revisionNumber?: number }
  ) => void;
  onRequestNudge?: (prompt: string, thinkingDraft?: string) => void;
  onSkipExplain?: (prompt: string, thinkingDraft?: string) => void;
}

function shortPromptHash(text: string): string {
  let h = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(36);
}

export function CheckpointCard({
  block,
  storageScope,
  initialSubmission = null,
  disabled,
  onSubmitAnswer,
  onRequestNudge,
  onSkipExplain,
}: CheckpointCardProps) {
  const storageKey = `extudos:v2:checkpoint:${storageScope || "default"}:${block.id}:${shortPromptHash(block.prompt)}`;
  const [initialDraft] = useState(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (raw) {
        const parsed = JSON.parse(raw) as {
          answer?: string;
          thinkingDraft?: string;
          submitted?: boolean;
          revisionNumber?: number;
        };
        return {
          answer: typeof parsed.answer === "string" ? parsed.answer : initialSubmission?.answer ?? "",
          thinkingDraft:
            typeof parsed.thinkingDraft === "string"
              ? parsed.thinkingDraft
              : initialSubmission?.thinkingDraft ?? "",
          submitted:
            typeof parsed.submitted === "boolean"
              ? parsed.submitted
              : Boolean(initialSubmission?.submitted),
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
      answer: initialSubmission?.answer ?? "",
      thinkingDraft: initialSubmission?.thinkingDraft ?? "",
      submitted: Boolean(initialSubmission?.submitted),
      revisionNumber: 1,
    };
  });

  const [answer, setAnswer] = useState(initialDraft.answer);
  const [thinkingDraft, setThinkingDraft] = useState(initialDraft.thinkingDraft);
  const [submitted, setSubmitted] = useState(initialDraft.submitted);
  const [revisionNumber, setRevisionNumber] = useState(initialDraft.revisionNumber);
  const [showNudge, setShowNudge] = useState(false);
  const [showThinking, setShowThinking] = useState(() => Boolean(initialDraft.thinkingDraft));

  useEffect(() => {
    try {
      if (answer || thinkingDraft || submitted) {
        localStorage.setItem(
          storageKey,
          JSON.stringify({ answer, thinkingDraft, submitted, revisionNumber })
        );
      } else {
        localStorage.removeItem(storageKey);
      }
    } catch {
      // ignore storage errors
    }
  }, [storageKey, answer, thinkingDraft, submitted, revisionNumber]);

  const handleSubmit = () => {
    const trimmed = answer.trim();
    if (!trimmed) return;
    setSubmitted(true);
    const blockWithTitle = block as CheckpointBlock & { title?: string };
    onSubmitAnswer(trimmed, thinkingDraft.trim() || undefined, {
      prompt: block.prompt,
      title: blockWithTitle.title || "Checkpoint",
      blockId: block.id,
      revisionNumber,
    });
  };

  const handleStartRevision = () => {
    setSubmitted(false);
    setRevisionNumber((prev) => prev + 1);
  };

  const handleNudge = () => {
    if (block.nudge && !thinkingDraft.trim()) {
      setShowNudge(true);
    } else {
      onRequestNudge?.(block.prompt, thinkingDraft.trim() || undefined);
    }
  };

  return (
    <section
      className="qa"
      aria-label="Checkpoint Feynman"
      style={{ background: "var(--s1, #11141a)", borderColor: "var(--line, #252b35)" }}
    >
      <div className="qa-head" style={{ borderBottomColor: "var(--line, #252b35)" }}>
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
            <path d="M12 20h9" />
            <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
          </svg>
          Checkpoint Feynman
        </span>
        <span
          className="eyebrow"
          style={{ fontFamily: MONO, fontVariantNumeric: "tabular-nums", textTransform: "none", letterSpacing: 0 }}
        >
          {submitted ? `v${revisionNumber} enviada` : `v${revisionNumber} · explique com suas palavras`}
        </span>
      </div>

      <div className="qa-body">
        <div className="qa-q">
          <MarkdownRenderer content={block.prompt} className="prose" />
        </div>

        {block.criteria && block.criteria.length > 0 && (
          <div
            className="rubric-box"
            aria-label="Critérios da rubrica"
            style={{ background: "var(--bg, #0a0c0f)", borderColor: "var(--line, #252b35)", borderRadius: 10 }}
          >
            <div className="eyebrow" style={{ marginBottom: 6, fontFamily: MONO }}>
              Critérios esperados na explicação
            </div>
            <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 4, fontSize: 13 }}>
              {block.criteria.map((criterion, idx) => (
                <li key={idx}>
                  <MarkdownRenderer content={criterion} className="prose-inline" />
                </li>
              ))}
            </ul>
          </div>
        )}

        <span className="hint">
          Sem precisar decorar termos. Escreva o que você entendeu e o tutor ajusta se faltar algo.
        </span>
        <textarea
          className="textarea"
          rows={4}
          value={answer}
          disabled={submitted || disabled}
          onChange={(e) => setAnswer(e.target.value)}
          placeholder="Escreva sua explicação aqui…"
        />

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
                disabled={submitted || disabled}
                onChange={(e) => setThinkingDraft(e.target.value)}
                placeholder="Onde você travou ou qual analogia tentou usar…"
              />
            </>
          )}
        </div>

        {showNudge && block.nudge && (
          <div className="nudge-box">
            <b>Dica.</b>{" "}
            <MarkdownRenderer content={block.nudge} className="prose-inline" />
          </div>
        )}

        {submitted && (
          <div
            className="reveal ok"
            style={{ background: "var(--s2, #1a1f27)", boxShadow: "inset 3px 0 0 var(--ac, #c8f25b)" }}
          >
            <b>Explicação v{revisionNumber} enviada.</b> A resposta do tutor aparece logo abaixo na conversa.
          </div>
        )}
      </div>

      <div className="qa-foot">
        {submitted ? (
          <button
            className="btn"
            type="button"
            disabled={disabled}
            onClick={handleStartRevision}
          >
            Revisar e enviar v{revisionNumber + 1}
          </button>
        ) : (
          <button
            className="btn btn-primary"
            type="button"
            style={{
              background: "var(--ac, #c8f25b)",
              borderColor: "var(--ac, #c8f25b)",
              color: "var(--on-ac, #0a0c0f)",
            }}
            disabled={!answer.trim() || disabled}
            onClick={handleSubmit}
          >
            {revisionNumber > 1 ? `Enviar revisão v${revisionNumber}` : "Enviar explicação"}
          </button>
        )}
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
            onSkipExplain?.(block.prompt, thinkingDraft.trim() || undefined)
          }
        >
          Pular / Me explica direto
        </button>
      </div>
    </section>
  );
}
