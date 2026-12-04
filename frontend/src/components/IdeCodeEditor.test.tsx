import { describe, expect, it, vi } from "vitest";
import { EditorState } from "@codemirror/state";
import { keymap } from "@codemirror/view";
import {
  createSubmitShortcutExtension,
  lintCodeRealtime,
  parseCompilerDiagnostics,
} from "./IdeCodeEditor";

describe("IdeCodeEditor lint & diagnostics", () => {
  it("detecta chaves desbalanceadas e ponto e virgula antes de '{' em Rust", () => {
    const buggyRust = [
      "fn aplicar_piso(calorias: i32) -> i32 {",
      "  let soma = calorias + 10",
      "  if soma <= 1200; {",
      "    1200",
      "  }",
    ].join("\n");

    const diags = lintCodeRealtime(buggyRust, "rust");
    expect(diags.some((d) => d.message.includes("não fechado"))).toBe(true);
    expect(diags.some((d) => d.message.includes("antes de '{'"))).toBe(true);
    expect(diags.some((d) => d.message.includes("termina com ';'"))).toBe(true);
  });

  it("nao gera falsos positivos em codigo Rust valido", () => {
    const cleanRust = [
      "fn aplicar_piso(calorias: i32, ajuste: i32) -> i32 {",
      "  let soma = calorias + ajuste;",
      "  let resultado = if soma <= 1200 {",
      "    1200",
      "  } else {",
      "    soma",
      "  };",
      "  resultado",
      "}",
    ].join("\n");

    const diags = lintCodeRealtime(cleanRust, "rust");
    expect(diags).toHaveLength(0);
  });

  it("extrai diagnosticos reais de stderr do rustc e python", () => {
    const rustcErr = [
      "error[E0384]: cannot assign twice to immutable variable `count`",
      " --> main.rs:3:5",
      "  |",
      "3 |     count = count + 1;",
    ].join("\n");
    const rustDiags = parseCompilerDiagnostics(rustcErr, "rust");
    expect(rustDiags).toHaveLength(1);
    expect(rustDiags[0]).toMatchObject({ line: 3, column: 5, severity: "error" });

    const pyErr = 'File "/tmp/main.py", line 2\nSyntaxError: invalid syntax\n';
    const pyDiags = parseCompilerDiagnostics(pyErr, "python");
    expect(pyDiags).toHaveLength(1);
    expect(pyDiags[0]).toMatchObject({ line: 2, severity: "error" });
  });

  it("prioriza Ctrl+Enter / Mod-Enter acima do defaultKeymap para enviar em vez de pular linha", () => {
    const onSubmit = vi.fn();
    const fallbackNewline = vi.fn(() => true);

    const state = EditorState.create({
      doc: "fn main() {}",
      extensions: [
        keymap.of([{ key: "Mod-Enter", run: fallbackNewline }]),
        createSubmitShortcutExtension(onSubmit),
      ],
    });

    const bindings = state.facet(keymap).flat();
    const firstModEnter = bindings.find((b) => b.key === "Mod-Enter");
    const firstCtrlEnter = bindings.find((b) => b.key === "Ctrl-Enter");

    expect(firstModEnter).toBeDefined();
    expect(firstCtrlEnter).toBeDefined();
    expect(firstModEnter?.preventDefault).toBe(true);
    expect(firstCtrlEnter?.preventDefault).toBe(true);

    // Invoca o primeiro handler na ordem de precedência do CodeMirror
    expect(firstModEnter?.run?.({} as never)).toBe(true);
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(fallbackNewline).not.toHaveBeenCalled();
  });
});
