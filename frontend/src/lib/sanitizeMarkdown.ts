import { marked } from "marked";
import katex from "katex";
import DOMPurify from "dompurify";
import hljs from "highlight.js/lib/core";
import rustLang from "highlight.js/lib/languages/rust";
import pythonLang from "highlight.js/lib/languages/python";
import typescriptLang from "highlight.js/lib/languages/typescript";
import javascriptLang from "highlight.js/lib/languages/javascript";
import goLang from "highlight.js/lib/languages/go";
import sqlLang from "highlight.js/lib/languages/sql";
import bashLang from "highlight.js/lib/languages/bash";
import jsonLang from "highlight.js/lib/languages/json";

hljs.registerLanguage("rust", rustLang);
hljs.registerLanguage("rs", rustLang);
hljs.registerLanguage("python", pythonLang);
hljs.registerLanguage("py", pythonLang);
hljs.registerLanguage("typescript", typescriptLang);
hljs.registerLanguage("ts", typescriptLang);
hljs.registerLanguage("tsx", typescriptLang);
hljs.registerLanguage("javascript", javascriptLang);
hljs.registerLanguage("js", javascriptLang);
hljs.registerLanguage("jsx", javascriptLang);
hljs.registerLanguage("go", goLang);
hljs.registerLanguage("golang", goLang);
hljs.registerLanguage("sql", sqlLang);
hljs.registerLanguage("bash", bashLang);
hljs.registerLanguage("sh", bashLang);
hljs.registerLanguage("json", jsonLang);

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function highlightCodeHtml(code: string, langRaw?: string): { html: string; lang: string } {
  const cleanLang = (langRaw || "").trim().toLowerCase().replace(/[^a-z0-9_+-]/g, "");
  try {
    if (cleanLang && hljs.getLanguage(cleanLang)) {
      return {
        html: hljs.highlight(code, { language: cleanLang, ignoreIllegals: true }).value,
        lang: cleanLang,
      };
    }
    if (!cleanLang && code.includes("\n") && code.length <= 8000) {
      const auto = hljs.highlightAuto(code, ["rust", "python", "typescript", "javascript", "go", "sql", "json"]);
      if (auto.relevance >= 3) {
        return { html: auto.value, lang: auto.language || "código" };
      }
    }
  } catch {
    // fallback seguro abaixo
  }
  return { html: escapeHtml(code), lang: cleanLang || "código" };
}

function decodeHtmlEntities(text: string): string {
  return text
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, "&");
}

function wrapCodeBlocks(html: string): string {
  return html.replace(
    /<pre([^>]*)><code([^>]*)>([\s\S]*?)<\/code><\/pre>/gi,
    (_full, preAttrs: string, codeAttrs: string, inner: string) => {
      const langMatch = codeAttrs.match(/class="[^"]*language-([a-z0-9_+-]+)/i);
      const rawLang = langMatch ? langMatch[1] : "";
      const plainCode = decodeHtmlEntities(inner);
      const { html: highlighted, lang } = highlightCodeHtml(plainCode, rawLang);
      const safeHighlighted = DOMPurify.sanitize(highlighted, {
        ALLOWED_TAGS: ["span"],
        ALLOWED_ATTR: ["class"],
      });
      return (
        `<div class="code-block">` +
        `<div class="code-head">` +
        `<span>${lang}</span>` +
        `<span class="code-acts">` +
        `<button type="button" class="code-btn" data-code-action="wrap" aria-pressed="false">Quebrar linhas</button>` +
        `<button type="button" class="code-btn" data-code-action="copy">Copiar</button>` +
        `</span>` +
        `</div>` +
        `<pre${preAttrs}><code class="hljs language-${lang}">${safeHighlighted}</code></pre>` +
        `</div>`
      );
    }
  );
}

/**
 * Renderiza Markdown + LaTeX (KaTeX) e sanitiza todo o HTML com DOMPurify
 * para prevenir XSS armazenado sem quebrar blocos de código ou fórmulas.
 */
export function renderSafeMarkdown(raw: string): string {
  const mathTokens: string[] = [];
  const stashMath = (tex: string, displayMode: boolean) => {
    const idx = mathTokens.length;
    try {
      const rendered = katex.renderToString(tex, {
        displayMode,
        throwOnError: false,
        strict: false,
        trust: false,
      });
      mathTokens.push(rendered);
    } catch {
      const escaped = tex.replace(/</g, "&lt;").replace(/>/g, "&gt;");
      mathTokens.push(displayMode ? `$$${escaped}$$` : `$${escaped}$`);
    }
    return `@@EXTUDOS_MATH_${idx}@@`;
  };

  // Protege blocos de código para não substituir $ dentro de código
  const codeTokens: string[] = [];
  let text = raw.replace(/```[\s\S]*?```|`[^`\n]+`/g, (match) => {
    const idx = codeTokens.length;
    codeTokens.push(match);
    return `@@EXTUDOS_CODE_${idx}@@`;
  });

  // Display math $$...$$
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, tex: string) =>
    stashMath(tex.trim(), true)
  );
  // Inline math $...$
  text = text.replace(/(?<!\\)\$([^$\n]+?)\$/g, (_, tex: string) =>
    stashMath(tex.trim(), false)
  );

  // Restaura código antes do marked
  text = text.replace(
    /@@EXTUDOS_CODE_(\d+)@@/g,
    (_, idx: string) => codeTokens[Number(idx)] ?? ""
  );

  const rawHtml = marked.parse(text, {
    async: false,
    gfm: true,
    breaks: true,
  }) as string;

  // Sanitiza todo o HTML gerado pelo Markdown antes de envolver code blocks e restaurar KaTeX
  const sanitizedHtml = DOMPurify.sanitize(rawHtml, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ["script", "iframe", "object", "embed", "style", "form"],
    FORBID_ATTR: ["onerror", "onload", "onclick", "onmouseover", "onfocus"],
  });

  const withCodeToolbar = wrapCodeBlocks(sanitizedHtml);

  // Restaura matemática renderizada pelo KaTeX
  return withCodeToolbar.replace(
    /@@EXTUDOS_MATH_(\d+)@@/g,
    (_, idx: string) => mathTokens[Number(idx)] ?? ""
  );
}
