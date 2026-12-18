import { describe, expect, it } from "vitest";
import { parseTutorMarkdown } from "./markdownParser";

describe("parseTutorMarkdown", () => {
  it("renderiza texto markdown puro sem blocos", () => {
    const md = "# Scaled Dot-Product Attention\n\nCada token gera **Q**, **K** e **V**.";
    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0]).toEqual({
      type: "markdown",
      id: "md-0",
      content: md,
    });
  });

  it("faz parse de bloco :::quiz válido no meio de prosa", () => {
    const md = [
      "Introdução ao tema.",
      "",
      ":::quiz",
      "question: Por que dividimos o produto escalar QK^T por sqrt(d_k)?",
      "options:",
      "  - A: Para acelerar a multiplicacao de matrizes na GPU",
      "  - B: Para evitar que o softmax sature em regioes de gradiente quase nulo",
      "  - C: Para garantir que os pesos fiquem negativos",
      "answer: B",
      "explanation: Quando d_k e grande, a variancia cresce proporcionalmente a d_k.",
      "nudge: Pense na variancia da soma de d_k variaveis aleatorias.",
      ":::",
      "",
      "Seguindo adiante.",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(3);
    expect(segments[0].type).toBe("markdown");
    expect(segments[1]).toEqual({
      type: "quiz",
      id: "quiz-0",
      question: "Por que dividimos o produto escalar QK^T por sqrt(d_k)?",
      options: [
        { key: "A", text: "Para acelerar a multiplicacao de matrizes na GPU" },
        { key: "B", text: "Para evitar que o softmax sature em regioes de gradiente quase nulo" },
        { key: "C", text: "Para garantir que os pesos fiquem negativos" },
      ],
      answer: "B",
      explanation: "Quando d_k e grande, a variancia cresce proporcionalmente a d_k.",
      nudge: "Pense na variancia da soma de d_k variaveis aleatorias.",
    });
    expect(segments[2].type).toBe("markdown");
  });

  it("faz parse de bloco :::checkpoint válido", () => {
    const md = [
      ":::checkpoint",
      "prompt: Explique com suas palavras por que cada token precisa de Q, K e V.",
      "nudge: Compare Query, Key e Value com uma busca em banco.",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toEqual([
      {
        type: "checkpoint",
        id: "checkpoint-0",
        prompt: "Explique com suas palavras por que cada token precisa de Q, K e V.",
        nudge: "Compare Query, Key e Value com uma busca em banco.",
      },
    ]);
  });

  it("faz parse de bloco :::nudge válido", () => {
    const md = [
      ":::nudge",
      "Compare o que acontece com exp(100) vs exp(1) dentro do softmax.",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toEqual([
      {
        type: "nudge",
        id: "nudge-0",
        text: "Compare o que acontece com exp(100) vs exp(1) dentro do softmax.",
      },
    ]);
  });

  it("degrada graciosamente bloco truncado no meio do streaming", () => {
    const md = [
      "Explicação inicial.",
      "",
      ":::quiz",
      "question: O que faz o softmax?",
      "options:",
      "  - A: Normaliza pesos",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("markdown");
    if (segments[0].type === "markdown") {
      expect(segments[0].content).toContain(":::quiz");
      expect(segments[0].content).toContain("Normaliza pesos");
    }
  });

  it("degrada graciosamente bloco malformado sem options ou sem answer", () => {
    const md = [
      ":::quiz",
      "question: Pergunta sem opcoes nem resposta",
      "foo bar baz invalido",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("markdown");
    if (segments[0].type === "markdown") {
      expect(segments[0].content).toContain("Pergunta sem opcoes nem resposta");
    }
  });

  it("preserva LaTeX com barras invertidas duplas dentro das opções", () => {
    const md = [
      ":::quiz",
      "question: Qual a escala aplicada em $\\frac{QK^T}{\\sqrt{d_k}}$?",
      "options:",
      "  - A: $\\\\frac{1}{\\\\sqrt{d_k}}$",
      "  - B: $\\\\sqrt{d_k}$",
      "answer: A",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("quiz");
    if (segments[0].type === "quiz") {
      expect(segments[0].options[0].text).toBe("$\\\\frac{1}{\\\\sqrt{d_k}}$");
      expect(segments[0].options[1].text).toBe("$\\\\sqrt{d_k}$");
    }
  });

  it("preserva blocos de código cercados por crases na pergunta do quiz", () => {
    const md = [
      ":::quiz",
      "question: O que acontece ao compilar o trecho abaixo?",
      "```rust",
      "let count: i32 = 0;",
      "count = count + 1;",
      "```",
      "options:",
      "  - A: Compila normalmente",
      "  - B: Erro porque count é imutável",
      "answer: B",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("quiz");
    if (segments[0].type === "quiz") {
      expect(segments[0].question).toContain("```rust\nlet count: i32 = 0;\ncount = count + 1;\n```");
    }
  });

  it("oculta blocos :::progress fechados e truncados em streaming", () => {
    const closedMd = [
      "Ótima resposta! Vamos avançar.",
      "",
      ":::progress",
      "subitem: 1.1",
      "status: mastered",
      "next_subitem: 1.2",
      ":::",
    ].join("\n");

    const closedSegments = parseTutorMarkdown(closedMd);
    expect(closedSegments).toEqual([
      {
        type: "markdown",
        id: "md-0",
        content: "Ótima resposta! Vamos avançar.",
      },
    ]);

    const streamingMd = [
      "Explicação em andamento.",
      "",
      ":::progress",
      "subitem: 1.2",
    ].join("\n");

    const streamingSegments = parseTutorMarkdown(streamingMd);
    expect(streamingSegments).toEqual([
      {
        type: "markdown",
        id: "md-0",
        content: "Explicação em andamento.",
      },
    ]);
  });

  it("faz parse de :::roadmap com subtópicos indentados preservando rawMarkdown e steps", () => {
    const md = [
      ":::roadmap",
      "- [ ] 01 · Base do Rust e Cargo",
      "  - [ ] 1.1 · Cargo e Workspaces",
      "  - [ ] 1.2 · Imutabilidade por padrão",
      "- [ ] 02 · Ownership e Borrowing",
      "  - [ ] 2.1 · Regras de posse",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("roadmap");
    if (segments[0].type === "roadmap") {
      expect(segments[0].items).toEqual([
        "01 · Base do Rust e Cargo",
        "02 · Ownership e Borrowing",
      ]);
      expect(segments[0].steps).toEqual([
        {
          title: "01 · Base do Rust e Cargo",
          subitems: ["1.1 · Cargo e Workspaces", "1.2 · Imutabilidade por padrão"],
        },
        {
          title: "02 · Ownership e Borrowing",
          subitems: ["2.1 · Regras de posse"],
        },
      ]);
      expect(segments[0].rawMarkdown).toBe(
        [
          "- [ ] 01 · Base do Rust e Cargo",
          "  - [ ] 1.1 · Cargo e Workspaces",
          "  - [ ] 1.2 · Imutabilidade por padrão",
          "- [ ] 02 · Ownership e Borrowing",
          "  - [ ] 2.1 · Regras de posse",
        ].join("\n")
      );
    }
  });

  it("faz parse de :::checkpoint com criteria (rubrica)", () => {
    const md = [
      ":::checkpoint",
      "prompt: Explique ownership em Rust.",
      "criteria:",
      "  - Menciona dono único por valor",
      "  - Explica quando a memória é liberada",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toEqual([
      {
        type: "checkpoint",
        id: "checkpoint-0",
        prompt: "Explique ownership em Rust.",
        nudge: undefined,
        criteria: [
          "Menciona dono único por valor",
          "Explica quando a memória é liberada",
        ],
      },
    ]);
  });

  it("faz parse de :::task code_full com starter_code cercado multiline, exemplos, criterios e dicas", () => {
    const md = [
      ":::task",
      "id: t-mut-01",
      "kind: code_full",
      "title: Contador mutável seguro",
      "language: rust",
      "objective: Aplicar let mut apenas onde há reatribuição",
      "prompt: Implemente `increment_twice(n: i32) -> i32`.",
      "starter_code:",
      "```rust",
      "fn increment_twice(n: i32) -> i32 {",
      "    // seu codigo",
      "}",
      "```",
      "examples:",
      "  - Entrada: 3 -> Saida: 5",
      "constraints:",
      "  - Sem variavel global",
      "criteria:",
      "  - Usa let mut corretamente",
      "hints:",
      "  - Variaveis nascem imutaveis.",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toEqual([
      {
        type: "task",
        id: "task-0",
        taskId: "t-mut-01",
        kind: "code_full",
        title: "Contador mutável seguro",
        language: "rust",
        objective: "Aplicar let mut apenas onde há reatribuição",
        prompt: "Implemente `increment_twice(n: i32) -> i32`.",
        starterCode: "fn increment_twice(n: i32) -> i32 {\n    // seu codigo\n}",
        examples: ["Entrada: 3 -> Saida: 5"],
        constraints: ["Sem variavel global"],
        criteria: ["Usa let mut corretamente"],
        hints: ["Variaveis nascem imutaveis."],
      },
    ]);
  });

  it("degrada :::task truncado durante streaming para markdown", () => {
    const md = [
      ":::task",
      "id: t-1",
      "kind: code_full",
      "prompt: Implemente soma",
      "starter_code:",
      "```python",
      "def soma(a, b):",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("markdown");
  });

  it("faz parse de :::eval com criterios atendidos e pendentes", () => {
    const md = [
      ":::eval",
      "task_id: t-mut-01",
      "outcome: partial",
      "criteria_met:",
      "  - Usa let mut corretamente",
      "criteria_missing:",
      "  - Retorna expressao sem return desnecessario",
      "next_action: revise",
      "feedback_summary: Quase la, remova o return.",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toEqual([
      {
        type: "eval",
        id: "eval-0",
        taskId: "t-mut-01",
        outcome: "partial",
        criteriaMet: ["Usa let mut corretamente"],
        criteriaMissing: ["Retorna expressao sem return desnecessario"],
        nextAction: "revise",
        feedbackSummary: "Quase la, remova o return.",
      },
    ]);
  });

  it("decodifica escapes \\n e \\t em expected_stdout e stdin de :::task YAML com aspas duplas", () => {
    const md = [
      ":::task",
      "id: slice-parametro-emprestado",
      "kind: debug_drill",
      "title: Empreste a lista em vez de entregar",
      "language: rust",
      "prompt: Corrija a assinatura.",
      "tests:",
      "- name: soma e tamanho",
      '  stdin: "1\\n2\\n"',
      '  expected_stdout: "237\\n3\\n"',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0].type).toBe("task");
    if (segments[0].type === "task") {
      expect(segments[0].tests).toEqual([
        { name: "soma e tamanho", stdin: "1\n2\n", expected_stdout: "237\n3\n" },
      ]);
    }
  });

  it("preserva kind code_drill sem starter_code e predict_output com tests", () => {
    const md = [
      ":::task",
      "id: drill-01",
      "kind: code_drill",
      "language: rust",
      "prompt: Escreva uma função que soma um slice.",
      ":::",
      "",
      ":::task",
      "id: pred-01",
      "kind: predict_output",
      "language: rust",
      "prompt: Preveja e confirme a saída.",
      "tests:",
      "- name: saida",
      '  expected_stdout: "42\\n"',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md).filter((s) => s.type === "task");
    expect(segments).toHaveLength(2);
    if (segments[0].type === "task" && segments[1].type === "task") {
      expect(segments[0].kind).toBe("code_drill");
      expect(segments[1].kind).toBe("predict_output");
      expect(segments[1].tests).toEqual([{ name: "saida", expected_stdout: "42\n" }]);
    }
  });
});
