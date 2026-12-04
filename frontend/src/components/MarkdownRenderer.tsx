import { useMemo } from "react";
import { renderSafeMarkdown } from "../lib/sanitizeMarkdown";
import { MermaidDiagram } from "./MermaidDiagram";

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

type RenderSegment =
  | { type: "md"; content: string }
  | { type: "mermaid"; code: string };

function splitMermaidSegments(raw: string): RenderSegment[] {
  if (!raw) return [];
  const lines = raw.split("\n");
  const segments: RenderSegment[] = [];
  let mdLines: string[] = [];
  let inOtherFence = false;

  const flushMd = () => {
    const joined = mdLines.join("\n");
    if (joined.trim()) {
      segments.push({ type: "md", content: joined });
    }
    mdLines = [];
  };

  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.replace(/\r$/, "").trim();

    if (!inOtherFence && /^```mermaid\s*$/i.test(trimmed)) {
      let j = i + 1;
      let closed = false;
      const codeLines: string[] = [];
      while (j < lines.length) {
        if (/^```\s*$/.test(lines[j].replace(/\r$/, "").trim())) {
          closed = true;
          break;
        }
        codeLines.push(lines[j]);
        j += 1;
      }

      if (closed) {
        flushMd();
        segments.push({ type: "mermaid", code: codeLines.join("\n") });
        i = j + 1;
        continue;
      }
      // Bloco mermaid ainda aberto durante streaming: degrada como código normal
      mdLines.push(line, ...codeLines);
      break;
    }

    if (/^```/.test(trimmed)) {
      inOtherFence = !inOtherFence;
    }

    mdLines.push(line);
    i += 1;
  }

  flushMd();
  return segments;
}

export function MarkdownRenderer({
  content,
  className = "prose",
}: MarkdownRendererProps) {
  const segments = useMemo(() => splitMermaidSegments(content), [content]);
  const hasMermaid = segments.some((s) => s.type === "mermaid");
  const singleHtml = useMemo(
    () => (hasMermaid ? "" : renderSafeMarkdown(content)),
    [content, hasMermaid]
  );

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const btn = (e.target as HTMLElement).closest<HTMLButtonElement>(
      "button[data-code-action]"
    );
    if (!btn) return;
    const action = btn.dataset.codeAction;
    const block = btn.closest(".code-block");
    if (!block) return;

    if (action === "wrap") {
      const next = !block.classList.contains("wrap-lines");
      block.classList.toggle("wrap-lines", next);
      btn.setAttribute("aria-pressed", String(next));
      btn.textContent = next ? "Não quebrar" : "Quebrar linhas";
    } else if (action === "copy") {
      const codeEl = block.querySelector("pre code");
      const text = codeEl?.textContent ?? "";
      void navigator.clipboard?.writeText(text);
      const prev = btn.textContent;
      btn.textContent = "Copiado";
      window.setTimeout(() => {
        btn.textContent = prev || "Copiar";
      }, 1500);
    }
  };

  if (!hasMermaid) {
    return (
      <div
        className={className}
        onClick={handleClick}
        dangerouslySetInnerHTML={{ __html: singleHtml }}
      />
    );
  }

  return (
    <div className={className} onClick={handleClick}>
      {segments.map((seg, idx) =>
        seg.type === "mermaid" ? (
          <MermaidDiagram key={`mmd-${idx}`} code={seg.code} />
        ) : (
          <div
            key={`md-${idx}`}
            dangerouslySetInnerHTML={{ __html: renderSafeMarkdown(seg.content) }}
          />
        )
      )}
    </div>
  );
}
