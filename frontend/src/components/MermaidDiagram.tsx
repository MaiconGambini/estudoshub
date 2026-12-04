import { useEffect, useId, useState } from "react";
import mermaid from "mermaid";
import DOMPurify from "dompurify";

interface MermaidDiagramProps {
  code: string;
}

let mermaidInitialized = false;

function ensureMermaidInit() {
  if (mermaidInitialized) return;
  mermaidInitialized = true;
  mermaid.initialize({
    startOnLoad: false,
    theme: "dark",
    securityLevel: "strict",
    htmlLabels: false,
    flowchart: {
      htmlLabels: false,
      curve: "basis",
      padding: 14,
    },
    themeVariables: {
      darkMode: true,
      // Precision Dark (EstudosHub)
      background: "#0a0c0f",
      mainBkg: "#11141a",
      primaryColor: "#1a1f27",
      primaryTextColor: "#e9ecf0",
      primaryBorderColor: "#c8f25b",
      lineColor: "#8d96a3",
      secondaryColor: "#11141a",
      secondaryBorderColor: "#78afff",
      tertiaryColor: "#0d1015",
      tertiaryBorderColor: "#f4be57",
      noteBkgColor: "#1a1f27",
      noteTextColor: "#e9ecf0",
      noteBorderColor: "#252b35",
      clusterBkg: "#11141a",
      clusterBorder: "#252b35",
      edgeLabelBackground: "#11141a",
      errorBkgColor: "#1a1412",
      errorTextColor: "#ff8f70",
      textColor: "#e9ecf0",
      nodeTextColor: "#e9ecf0",
      fontFamily: "Hanken Grotesk, system-ui, sans-serif",
      fontSize: "13px",
    },
  });
}

function sanitizeSvg(rawSvg: string): string {
  return DOMPurify.sanitize(rawSvg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    FORBID_TAGS: ["script", "iframe", "object", "embed", "image", "foreignObject"],
    FORBID_ATTR: ["onerror", "onload", "onclick", "onmouseover", "onfocus", "href", "xlink:href"],
  });
}

export function MermaidDiagram({ code }: MermaidDiagramProps) {
  const reactId = useId();
  const safeDomId = `extudos-mmd-${reactId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [svgHtml, setSvgHtml] = useState<string | null>(null);
  const [renderError, setRenderError] = useState<boolean>(false);
  const [showCode, setShowCode] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);
  const [expanded, setExpanded] = useState<boolean>(false);

  useEffect(() => {
    let cancelled = false;
    setRenderError(false);

    const trimmed = code.trim();
    if (!trimmed) {
      setSvgHtml(null);
      setRenderError(true);
      return;
    }

    ensureMermaidInit();
    const renderKey = `${safeDomId}-${Date.now()}`;

    mermaid
      .render(renderKey, trimmed)
      .then((res) => {
        if (cancelled) return;
        const clean = sanitizeSvg(res.svg);
        if (!clean.trim()) {
          setSvgHtml(null);
          setRenderError(true);
        } else {
          setSvgHtml(clean);
          setRenderError(false);
        }
      })
      .catch(() => {
        if (cancelled) return;
        setSvgHtml(null);
        setRenderError(true);
      });

    return () => {
      cancelled = true;
    };
  }, [code, safeDomId]);

  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExpanded(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [expanded]);

  const handleCopy = () => {
    void navigator.clipboard?.writeText(code);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  const showingSource = showCode || renderError;

  return (
    <div className="code-block mermaid-block">
      <div className="code-head">
        <span>Diagrama</span>
        <span className="code-acts">
          {!renderError && (
            <button
              type="button"
              className="code-btn"
              aria-pressed={showCode}
              onClick={() => setShowCode((v) => !v)}
            >
              {showCode ? "Diagrama" : "Código"}
            </button>
          )}
          <button type="button" className="code-btn" onClick={handleCopy}>
            {copied ? "Copiado" : "Copiar"}
          </button>
          {!renderError && svgHtml && (
            <button
              type="button"
              className="code-btn"
              onClick={() => setExpanded(true)}
            >
              Expandir
            </button>
          )}
        </span>
      </div>

      {renderError && (
        <div className="mermaid-warn" role="status">
          Não foi possível renderizar o diagrama — exibindo fonte Mermaid
        </div>
      )}

      {showingSource ? (
        <pre>
          <code className="language-mermaid">{code}</code>
        </pre>
      ) : svgHtml ? (
        <div
          className="mermaid-canvas"
          style={{ background: "var(--bg, #0a0c0f)" }}
          dangerouslySetInnerHTML={{ __html: svgHtml }}
        />
      ) : (
        <div className="mermaid-loading">Renderizando diagrama…</div>
      )}

      {expanded && svgHtml && (
        <div
          className="mermaid-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Diagrama expandido"
          onClick={() => setExpanded(false)}
        >
          <div
            className="mermaid-modal"
            style={{ background: "var(--bg, #0a0c0f)", borderColor: "var(--line, #252b35)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="code-head">
              <span>Diagrama</span>
              <span className="code-acts">
                <button type="button" className="code-btn" onClick={handleCopy}>
                  {copied ? "Copiado" : "Copiar"}
                </button>
                <button
                  type="button"
                  className="code-btn"
                  onClick={() => setExpanded(false)}
                >
                  Fechar
                </button>
              </span>
            </div>
            <div
              className="mermaid-modal-body"
              dangerouslySetInnerHTML={{ __html: svgHtml }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
