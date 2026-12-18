import { useState } from "react";
import type { TakeawayBlock } from "../lib/markdownParser";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface TakeawayCardProps {
  block: TakeawayBlock;
}

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

export function TakeawayCard({ block }: TakeawayCardProps) {
  const [copied, setCopied] = useState(false);
  const hasExample = Boolean(block.example && block.example.trim());
  const isCodeExample = Boolean(block.exampleLanguage && block.exampleLanguage.trim());

  const handleCopy = () => {
    if (!block.example) return;
    void navigator.clipboard?.writeText(block.example);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <section
      className="eh-takeaway-card"
      aria-label={`Resumo-chave: ${block.concept}`}
      style={{
        marginTop: 10,
        background: "var(--s1, #11141a)",
        border: "1px solid var(--line, #252b35)",
        borderLeft: "3px solid var(--ac, #c8f25b)",
        borderRadius: 10,
        padding: "12px 14px",
        display: "grid",
        gap: 8,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <span
          className="badge"
          style={{
            fontFamily: MONO,
            fontSize: 11,
            fontWeight: 600,
            letterSpacing: "0.03em",
            color: "var(--on-ac, #0a0c0f)",
            background: "var(--ac, #c8f25b)",
            borderColor: "var(--ac, #c8f25b)",
          }}
        >
          Dominado · Resumo-chave
        </span>
        <strong style={{ fontSize: 14, color: "var(--tx, #e9ecf0)" }}>
          {block.concept}
        </strong>
        {block.tags && block.tags.length > 0 && (
          <span
            style={{
              display: "flex",
              gap: 6,
              flexWrap: "wrap",
              marginLeft: "auto",
            }}
          >
            {block.tags.map((tag, idx) => (
              <span
                key={`${tag}-${idx}`}
                className="eh-tag"
                style={{
                  fontFamily: MONO,
                  fontSize: 11,
                  color: "var(--mu, #8d96a3)",
                  border: "1px solid var(--line, #252b35)",
                  borderRadius: 999,
                  padding: "1px 8px",
                }}
              >
                {tag}
              </span>
            ))}
          </span>
        )}
      </div>

      <div
        style={{
          fontSize: 14.5,
          fontWeight: 600,
          lineHeight: 1.45,
          color: "var(--tx, #e9ecf0)",
        }}
      >
        {block.oneLiner}
      </div>

      {block.mentalModel && (
        <div
          style={{
            fontSize: 13,
            color: "var(--mu, #8d96a3)",
            lineHeight: 1.45,
          }}
        >
          <strong style={{ color: "var(--tx, #e9ecf0)" }}>Modelo mental:</strong>{" "}
          {block.mentalModel}
        </div>
      )}

      {hasExample && (
        <div
          style={{
            borderRadius: 8,
            border: "1px solid var(--line, #252b35)",
            background: "var(--bg, #0a0c0f)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              padding: "6px 10px",
              borderBottom: "1px solid var(--line, #252b35)",
            }}
          >
            <span
              className="eyebrow"
              style={{
                fontFamily: MONO,
                fontSize: 11,
                color: "var(--c, #f4be57)",
                textTransform: "uppercase",
                letterSpacing: "0.04em",
              }}
            >
              Exemplo
              {isCodeExample ? ` · ${block.exampleLanguage}` : ""}
            </span>
            {isCodeExample && (
              <button
                type="button"
                className="btn btn-ghost"
                style={{ padding: "2px 8px", fontSize: 12 }}
                onClick={handleCopy}
              >
                {copied ? "Copiado" : "Copiar"}
              </button>
            )}
          </div>
          {isCodeExample ? (
            <pre
              style={{
                margin: 0,
                padding: "10px 12px",
                overflowX: "auto",
                fontFamily: MONO,
                fontSize: 12.5,
                lineHeight: 1.5,
                color: "var(--tx, #e9ecf0)",
              }}
            >
              <code>{block.example}</code>
            </pre>
          ) : (
            <div style={{ padding: "8px 12px", fontSize: 13.5 }}>
              <MarkdownRenderer content={block.example ?? ""} className="prose-inline" />
            </div>
          )}
        </div>
      )}

      {block.gotcha && (
        <div
          role="note"
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 8,
            fontSize: 12.5,
            lineHeight: 1.45,
            color: "var(--f, #ff8f70)",
            background: "rgba(255, 143, 112, 0.08)",
            border: "1px solid rgba(255, 143, 112, 0.3)",
            borderRadius: 8,
            padding: "6px 10px",
          }}
        >
          <span
            style={{
              fontFamily: MONO,
              fontWeight: 700,
              fontSize: 11,
              textTransform: "uppercase",
              letterSpacing: "0.04em",
              flex: "none",
            }}
          >
            Armadilha
          </span>
          <span>{block.gotcha}</span>
        </div>
      )}
    </section>
  );
}
