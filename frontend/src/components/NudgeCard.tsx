import type { NudgeBlock } from "../lib/markdownParser";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface NudgeCardProps {
  block: NudgeBlock;
}

export function NudgeCard({ block }: NudgeCardProps) {
  return (
    <div
      className="nudge-box"
      role="note"
      aria-label="Dica do tutor"
      style={{
        border: "1px solid var(--line, #252b35)",
        borderStyle: "solid",
        background: "rgba(244, 190, 87, 0.06)",
        boxShadow: "inset 3px 0 0 var(--c, #f4be57)",
        color: "var(--tx, #e9ecf0)",
        borderRadius: 10,
        paddingLeft: 16,
      }}
    >
      <b style={{ color: "var(--c, #f4be57)" }}>Dica.</b>{" "}
      <MarkdownRenderer content={block.text} className="prose-inline" />
    </div>
  );
}
