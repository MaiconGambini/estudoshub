import { useEffect, useMemo, useRef } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { Prec, type Extension } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { tags as t } from "@lezer/highlight";
import { linter, lintGutter, type Diagnostic } from "@codemirror/lint";
import { rust } from "@codemirror/lang-rust";
import { python } from "@codemirror/lang-python";
import { javascript } from "@codemirror/lang-javascript";
import { sql } from "@codemirror/lang-sql";

export interface ExternalDiagnostic {
  line: number; // 1-based
  column?: number;
  message: string;
  severity: "error" | "warning";
}

interface IdeCodeEditorProps {
  value: string;
  onChange: (next: string) => void;
  language?: string;
  placeholder?: string;
  disabled?: boolean;
  minHeight?: string;
  maxHeight?: string;
  ariaLabel?: string;
  externalDiagnostics?: ExternalDiagnostic[];
  onSubmitShortcut?: () => void;
}

const CAN_USE_CODEMIRROR =
  typeof window !== "undefined" &&
  typeof Range !== "undefined" &&
  typeof Range.prototype.getClientRects === "function";

// Tema IDE Precision Dark (EstudosHub): editor #0a0c0f, gutter #0d1015, cursor/seleção lime.
const ideDarkTheme = EditorView.theme(
  {
    "&": {
      backgroundColor: "#0a0c0f",
      color: "#e9ecf0",
      fontFamily: "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))",
      fontSize: "13px",
      lineHeight: "1.7",
    },
    ".cm-content": {
      caretColor: "#c8f25b",
      padding: "10px 0",
    },
    ".cm-cursor, .cm-dropCursor": {
      borderLeftColor: "#c8f25b",
      borderLeftWidth: "2px",
    },
    "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": {
      backgroundColor: "rgba(200, 242, 91, 0.16)",
    },
    ".cm-activeLine": {
      backgroundColor: "rgba(255, 255, 255, 0.03)",
    },
    ".cm-gutters": {
      backgroundColor: "#0d1015",
      color: "#7a8390",
      borderRight: "1px solid #252b35",
      userSelect: "none",
    },
    ".cm-activeLineGutter": {
      backgroundColor: "rgba(255, 255, 255, 0.04)",
      color: "#e9ecf0",
    },
    ".cm-matchingBracket": {
      backgroundColor: "rgba(200, 242, 91, 0.14)",
      outline: "1px solid rgba(200, 242, 91, 0.45)",
      borderRadius: "2px",
    },
    ".cm-nonmatchingBracket": {
      backgroundColor: "rgba(255, 143, 112, 0.22)",
      outline: "1px solid #ff8f70",
    },
    ".cm-diagnostic-error": {
      borderLeft: "3px solid #ff8f70",
      backgroundColor: "#1a1412",
      color: "#ffb5a1",
      padding: "4px 8px",
      fontSize: "12px",
    },
    ".cm-diagnostic-warning": {
      borderLeft: "3px solid #f4be57",
      backgroundColor: "#1a1711",
      color: "#f8d78f",
      padding: "4px 8px",
      fontSize: "12px",
    },
    ".cm-tooltip": {
      backgroundColor: "#11141a",
      color: "#e9ecf0",
      border: "1px solid #252b35",
      borderRadius: "8px",
      boxShadow: "0 12px 30px rgba(0,0,0,0.6)",
    },
    ".cm-placeholder": {
      color: "#7a8390",
    },
  },
  { dark: true }
);

const ideHighlightStyle = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.operatorKeyword, t.moduleKeyword], color: "#78afff" },
  { tag: [t.definitionKeyword, t.modifier], color: "#78afff" },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: "#e9ecf0", fontWeight: "500" },
  { tag: [t.typeName, t.className, t.namespace, t.standard(t.typeName)], color: "#f4be57" },
  { tag: [t.string, t.special(t.string), t.regexp], color: "#c8f25b" },
  { tag: [t.number, t.bool, t.null, t.atom], color: "#ff8f70" },
  { tag: [t.propertyName, t.attributeName], color: "#c3a6ff" },
  { tag: [t.variableName], color: "#e9ecf0" },
  { tag: [t.operator, t.punctuation], color: "#8d96a3" },
  { tag: [t.comment, t.lineComment, t.blockComment, t.docComment], color: "#7a8390" },
  { tag: [t.macroName, t.meta], color: "#c3a6ff" },
  { tag: [t.invalid], color: "#ff8f70", textDecoration: "underline wavy #ff8f70" },
]);

export function normalizeIdeLanguage(raw?: string): string {
  const clean = (raw || "").trim().toLowerCase();
  if (clean === "rs" || clean === "rust") return "rust";
  if (clean === "py" || clean === "python" || clean === "python3") return "python";
  if (clean === "ts" || clean === "tsx" || clean === "typescript") return "typescript";
  if (clean === "js" || clean === "jsx" || clean === "javascript" || clean === "node") return "javascript";
  if (clean === "sql" || clean === "postgres" || clean === "sqlite") return "sql";
  if (clean === "go" || clean === "golang") return "go";
  return clean || "rust";
}

function languageExtension(lang: string) {
  switch (normalizeIdeLanguage(lang)) {
    case "rust":
      return rust();
    case "python":
      return python();
    case "typescript":
      return javascript({ typescript: true, jsx: true });
    case "javascript":
      return javascript({ jsx: true });
    case "sql":
      return sql();
    default:
      return javascript({ typescript: true });
  }
}

export function parseCompilerDiagnostics(
  stderr: string,
  language?: string
): ExternalDiagnostic[] {
  if (!stderr.trim()) return [];
  const norm = normalizeIdeLanguage(language);
  const out: ExternalDiagnostic[] = [];
  const lines = stderr.split(/\r?\n/);

  if (norm === "rust") {
    let lastMsg = "";
    for (const ln of lines) {
      const errMatch = ln.match(/^(error(?:\[E\d+\])?|warning):\s*(.+)$/);
      if (errMatch) {
        lastMsg = `${errMatch[1]}: ${errMatch[2].trim()}`;
        continue;
      }
      const locMatch = ln.match(/-->\s*.+:(\d+):(\d+)\s*$/);
      if (locMatch) {
        const lineNum = Number(locMatch[1]);
        const colNum = Number(locMatch[2]);
        if (lineNum >= 1) {
          out.push({
            line: lineNum,
            column: colNum,
            message: lastMsg || "Erro de compilação Rust",
            severity: lastMsg.startsWith("warning") ? "warning" : "error",
          });
        }
      }
    }
    return out;
  }

  if (norm === "python") {
    let lineNum: number | null = null;
    for (const ln of lines) {
      const m = ln.match(/File ".*main\.py", line (\d+)/);
      if (m) lineNum = Number(m[1]);
      const err = ln.match(/^([A-Za-z]+Error):\s*(.+)$/);
      if (err && lineNum !== null) {
        out.push({
          line: lineNum,
          message: `${err[1]}: ${err[2].trim()}`,
          severity: "error",
        });
      }
    }
    return out;
  }

  // JavaScript / TypeScript (Node)
  for (let i = 0; i < lines.length; i++) {
    const loc = lines[i].match(/main\.js:(\d+)/);
    if (loc) {
      const lineNum = Number(loc[1]);
      const msgLine = lines.slice(i + 1, i + 5).find((l) => /Error:/.test(l)) ?? "Erro de sintaxe/execução JS";
      out.push({ line: lineNum, message: msgLine.trim(), severity: "error" });
      break;
    }
  }
  return out;
}

export function lintCodeRealtime(code: string, language?: string): Diagnostic[] {
  const diagnostics: Diagnostic[] = [];
  if (!code.trim()) return diagnostics;
  const norm = normalizeIdeLanguage(language);

  // 1) Verificação de delimitadores balanceados e strings abertas (ignorando comentários)
  const stack: Array<{ ch: string; pos: number }> = [];
  const pairs: Record<string, string> = { "(": ")", "[": "]", "{": "}" };
  const closingToOpen: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

  let inSingle = false;
  let inDouble = false;
  let inLineComment = false;
  let inBlockComment = false;
  let stringStart = -1;

  for (let i = 0; i < code.length; i++) {
    const ch = code[i];
    const next = code[i + 1] ?? "";

    if (inLineComment) {
      if (ch === "\n") inLineComment = false;
      continue;
    }
    if (inBlockComment) {
      if (ch === "*" && next === "/") {
        inBlockComment = false;
        i++;
      }
      continue;
    }
    if (inDouble) {
      if (ch === "\\") {
        i++;
        continue;
      }
      if (ch === '"') {
        inDouble = false;
      } else if (ch === "\n" && norm !== "rust" && norm !== "python") {
        diagnostics.push({
          from: stringStart,
          to: i,
          severity: "error",
          message: "String não fechada na linha.",
        });
        inDouble = false;
      }
      continue;
    }
    if (inSingle) {
      if (ch === "\\") {
        i++;
        continue;
      }
      if (ch === "'") {
        inSingle = false;
      } else if (ch === "\n") {
        inSingle = false;
      }
      continue;
    }

    if (norm === "python" && ch === "#") {
      inLineComment = true;
      continue;
    }
    if (norm !== "python" && ch === "/" && next === "/") {
      inLineComment = true;
      i++;
      continue;
    }
    if (norm !== "python" && ch === "/" && next === "*") {
      inBlockComment = true;
      i++;
      continue;
    }
    if (ch === '"') {
      inDouble = true;
      stringStart = i;
      continue;
    }
    // Em Rust 'a pode ser lifetime — só trata aspas simples fora de Rust
    if (ch === "'" && norm !== "rust") {
      inSingle = true;
      stringStart = i;
      continue;
    }

    if (pairs[ch]) {
      stack.push({ ch, pos: i });
    } else if (closingToOpen[ch]) {
      const top = stack[stack.length - 1];
      if (!top || top.ch !== closingToOpen[ch]) {
        diagnostics.push({
          from: i,
          to: Math.min(i + 1, code.length),
          severity: "error",
          message: `Fechamento '${ch}' sem abertura correspondente.`,
        });
      } else {
        stack.pop();
      }
    }
  }

  if (inDouble && stringStart >= 0) {
    diagnostics.push({
      from: stringStart,
      to: Math.min(stringStart + 1, code.length),
      severity: "error",
      message: "Aspas duplas abertas sem fechamento.",
    });
  }
  for (const unclosed of stack) {
    diagnostics.push({
      from: unclosed.pos,
      to: Math.min(unclosed.pos + 1, code.length),
      severity: "error",
      message: `Bloco '${unclosed.ch}' aberto e não fechado (esperado '${pairs[unclosed.ch]}').`,
    });
  }

  // 2) Regras rápidas específicas por linguagem (úteis no estudo)
  const lines = code.split("\n");
  let offset = 0;
  for (let idx = 0; idx < lines.length; idx++) {
    const raw = lines[idx];
    const trimmed = raw.trim();

    if (norm === "rust") {
      // Ex.: if soma <= 1200; {
      const badIfSemi = raw.match(/\b(if|else\s+if|while|for)\b[^;{}\n]*;\s*\{/);
      if (badIfSemi && badIfSemi.index !== undefined) {
        const semiPos = offset + raw.indexOf(";", badIfSemi.index);
        diagnostics.push({
          from: semiPos,
          to: semiPos + 1,
          severity: "error",
          message: "Ponto e vírgula ';' antes de '{' quebra o bloco condicional em Rust.",
        });
      }
      // Ex.: let soma = a + b (faltando ';' em declaração simples de 1 linha)
      if (
        /^let\s+(?:mut\s+)?[a-zA-Z_][a-zA-Z0-9_]*\s*(?::[^=]+)?=\s*[^;{]+$/.test(trimmed) &&
        !trimmed.endsWith(",") &&
        !trimmed.endsWith("(") &&
        !trimmed.endsWith("[")
      ) {
        const endPos = offset + raw.length;
        diagnostics.push({
          from: Math.max(offset, endPos - 1),
          to: endPos,
          severity: "warning",
          message: "Declaração 'let' em Rust normalmente termina com ';'.",
        });
      }
    } else if (norm === "python") {
      if (
        /^(def|class|if|elif|else|for|while|try|except|finally|with)\b.*[^:\s\\]$/.test(trimmed) &&
        !trimmed.startsWith("#") &&
        !trimmed.endsWith(",") &&
        !trimmed.endsWith("(")
      ) {
        const endPos = offset + raw.length;
        diagnostics.push({
          from: Math.max(offset, endPos - 1),
          to: endPos,
          severity: "warning",
          message: "Em Python, cabeçalhos de bloco (def/if/for/while) terminam com ':'.",
        });
      }
    }
    offset += raw.length + 1;
  }

  return diagnostics;
}

export function createSubmitShortcutExtension(
  onSubmit: () => void
): Extension {
  const run = () => {
    onSubmit();
    return true;
  };
  return Prec.highest(
    keymap.of([
      { key: "Mod-Enter", run, preventDefault: true },
      { key: "Ctrl-Enter", run, preventDefault: true },
    ])
  );
}

const NO_DIAGNOSTICS: ExternalDiagnostic[] = [];

export function IdeCodeEditor({
  value,
  onChange,
  language = "rust",
  placeholder = "Escreva seu código aqui…",
  disabled = false,
  minHeight = "150px",
  maxHeight = "360px",
  ariaLabel = "Editor de código",
  externalDiagnostics = NO_DIAGNOSTICS,
  onSubmitShortcut,
}: IdeCodeEditorProps) {
  const submitShortcutRef = useRef(onSubmitShortcut);
  const disabledRef = useRef(disabled);
  useEffect(() => {
    submitShortcutRef.current = onSubmitShortcut;
  }, [onSubmitShortcut]);
  useEffect(() => {
    disabledRef.current = disabled;
  }, [disabled]);

  const hasSubmitShortcut = Boolean(onSubmitShortcut);

  const extensions = useMemo(() => {
    const langExt = languageExtension(language);
    const lintExt = linter((view) => {
      const docText = view.state.doc.toString();
      const items: Diagnostic[] = [...lintCodeRealtime(docText, language)];

      for (const ext of externalDiagnostics) {
        const lineNum = Math.max(1, Math.min(ext.line, view.state.doc.lines));
        const lineObj = view.state.doc.line(lineNum);
        const colOffset = ext.column ? Math.max(0, ext.column - 1) : 0;
        const from = Math.min(lineObj.from + colOffset, lineObj.to);
        const to = Math.max(from, lineObj.to);
        items.push({
          from,
          to,
          severity: ext.severity,
          message: ext.message,
        });
      }
      return items;
    });

    const shortcutExt = hasSubmitShortcut
      ? createSubmitShortcutExtension(() => {
          if (!disabledRef.current) {
            submitShortcutRef.current?.();
          }
        })
      : [];

    return [
      ideDarkTheme,
      syntaxHighlighting(ideHighlightStyle),
      langExt,
      lintGutter(),
      lintExt,
      EditorView.lineWrapping,
      shortcutExt,
    ];
  }, [language, externalDiagnostics, hasSubmitShortcut]);

  if (!CAN_USE_CODEMIRROR) {
    return (
      <textarea
        className="code-editor-textarea"
        aria-label={ariaLabel}
        spellCheck={false}
        rows={Math.max(6, Math.min(18, value.split("\n").length + 1))}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (
            onSubmitShortcut &&
            !disabled &&
            (e.ctrlKey || e.metaKey) &&
            e.key === "Enter"
          ) {
            e.preventDefault();
            onSubmitShortcut();
          }
        }}
        placeholder={placeholder}
      />
    );
  }

  return (
    <div className="ide-editor-wrap" aria-label={ariaLabel}>
      <CodeMirror
        value={value}
        onChange={(val) => onChange(val)}
        extensions={extensions}
        theme="none"
        editable={!disabled}
        readOnly={disabled}
        placeholder={placeholder}
        minHeight={minHeight}
        maxHeight={maxHeight}
        basicSetup={{
          lineNumbers: true,
          highlightActiveLineGutter: true,
          highlightActiveLine: true,
          foldGutter: false,
          autocompletion: true,
          bracketMatching: true,
          closeBrackets: true,
          indentOnInput: true,
          tabSize: 2,
        }}
      />
    </div>
  );
}
