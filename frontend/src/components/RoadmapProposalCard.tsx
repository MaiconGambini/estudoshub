import { useState } from "react";
import type { RoadmapProposalBlock } from "../lib/markdownParser";
import type { ResearchMode } from "../types/contracts";

interface RoadmapProposalCardProps {
  block: RoadmapProposalBlock;
  disabled?: boolean;
  researchMode?: ResearchMode;
  sourcesCount?: number;
  onApprove: (markdown: string) => Promise<void> | void;
  onRequestAdjust: () => void;
}

export function RoadmapProposalCard({
  block,
  disabled,
  researchMode = "model_only",
  sourcesCount = 0,
  onApprove,
  onRequestAdjust,
}: RoadmapProposalCardProps) {
  const [applying, setApplying] = useState(false);
  const [applied, setApplied] = useState(false);

  const handleApprove = async () => {
    setApplying(true);
    try {
      await onApprove(block.rawMarkdown);
      setApplied(true);
    } finally {
      setApplying(false);
    }
  };

  const provenanceLabel =
    researchMode === "web_research" && sourcesCount > 0
      ? `Com pesquisa web · ${sourcesCount} ${sourcesCount === 1 ? "fonte" : "fontes"}`
      : "Gerado pelo modelo · sem pesquisa web";

  const steps =
    block.steps && block.steps.length > 0
      ? block.steps
      : block.items.map((title) => ({ title, subitems: [] as string[] }));
  const totalSubitems = steps.reduce((acc, s) => acc + s.subitems.length, 0);

  return (
    <div
      className="qa"
      role="region"
      aria-label="Proposta de roadmap"
      style={{ background: "var(--s1, #11141a)", borderColor: "var(--line, #252b35)" }}
    >
      <div className="qa-head" style={{ borderBottomColor: "var(--line, #252b35)" }}>
        <span className="eyebrow" style={{ color: "var(--ac, #c8f25b)" }}>
          Proposta de Roadmap
        </span>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span className="badge-mono">{provenanceLabel}</span>
          <span className="hint mono" style={{ fontSize: 11 }}>
            {steps.length} {steps.length === 1 ? "passo" : "passos"}
            {totalSubitems > 0 ? ` · ${totalSubitems} subtópicos` : ""}
          </span>
        </div>
      </div>
      <div className="qa-body">
        <ol
          style={{
            margin: "0 0 16px",
            padding: 0,
            listStyle: "none",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          {steps.map((step, idx) => (
            <li
              key={idx}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                padding: "10px 12px",
                borderRadius: 10,
                background: "var(--bg, #0a0c0f)",
                border: "1px solid var(--line, #252b35)",
                fontSize: 14,
                color: "var(--tx, #e9ecf0)",
              }}
            >
              <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                <span
                  className="mono"
                  style={{ fontSize: 11, color: "var(--mu, #8d96a3)", fontVariantNumeric: "tabular-nums" }}
                >
                  {String(idx + 1).padStart(2, "0")}
                </span>
                <span style={{ fontWeight: 500 }}>
                  {step.title.replace(/\s*<!--\s*id:[^>]+-->\s*$/, "")}
                </span>
              </div>
              {step.subitems.length > 0 && (
                <ul
                  style={{
                    margin: "2px 0 0 24px",
                    padding: "0 0 0 10px",
                    listStyle: "none",
                    borderLeft: "1px solid var(--line-h, #3a4350)",
                    display: "flex",
                    flexDirection: "column",
                    gap: 4,
                  }}
                >
                  {step.subitems.map((sub, sIdx) => (
                    <li
                      key={sIdx}
                      style={{
                        display: "flex",
                        alignItems: "baseline",
                        gap: 8,
                        fontSize: 12.5,
                        color: "var(--mu, #8d96a3)",
                      }}
                    >
                      <span
                        className="mono"
                        style={{ fontSize: 10.5, color: "var(--dim, #7a8390)", fontVariantNumeric: "tabular-nums" }}
                      >
                        {idx + 1}.{sIdx + 1}
                      </span>
                      <span>{sub.replace(/\s*<!--\s*id:[^>]+-->\s*$/, "")}</span>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <button
            className="btn btn-primary"
            type="button"
            style={{
              background: "var(--ac, #c8f25b)",
              borderColor: "var(--ac, #c8f25b)",
              color: "var(--on-ac, #0a0c0f)",
            }}
            disabled={disabled || applying || applied}
            onClick={() => void handleApprove()}
          >
            {applied
              ? "Roadmap aprovado e aplicado"
              : applying
              ? "Aplicando…"
              : "Aprovar e aplicar este roadmap"}
          </button>
          {!applied && (
            <button
              className="btn btn-ghost"
              type="button"
              disabled={disabled || applying}
              onClick={onRequestAdjust}
            >
              Quero ajustar
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
