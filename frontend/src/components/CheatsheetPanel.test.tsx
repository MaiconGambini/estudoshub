// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseTutorMarkdown } from "../lib/markdownParser";
import type {
  StudyCheatsheetResponse,
  SubitemDrillRunResponse,
} from "../types/contracts";
import { TakeawayCard } from "./TakeawayCard";
import { CheatsheetPanel } from "./CheatsheetPanel";
import { TaskChallengeCard } from "./TaskChallengeCard";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

async function mount(element: ReactElement) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(element);
  });
  return {
    container,
    unmount: async () => {
      await act(async () => {
        root.unmount();
      });
      container.remove();
    },
  };
}

function setNativeInputValue(
  element: HTMLInputElement | HTMLTextAreaElement,
  value: string
) {
  const prototype =
    element instanceof HTMLTextAreaElement
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
  setter?.call(element, value);
  element.dispatchEvent(new Event("input", { bubbles: true }));
}

function findButton(container: HTMLElement, text: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
    (b) => b.textContent?.includes(text)
  );
  if (!button) throw new Error(`Botão não encontrado: ${text}`);
  return button;
}

describe("markdownParser · :::takeaway e :::task com tests", () => {
  it("faz parse de :::takeaway com bloco de código, one_liner multilinha e tags", () => {
    const md = [
      ":::takeaway",
      "concept: Mutabilidade explícita",
      "one_liner: |",
      "  Em Rust, variáveis são imutáveis por padrão; use `let mut` para alterar.",
      "mental_model: Variáveis são caixas seladas por padrão.",
      "example: |",
      "  ```rust",
      "  let mut x = 0;",
      "  x += 1;",
      "  ```",
      "example_language: rust",
      "gotcha: Esquecer `mut` gera erro E0384.",
      "tags: [ownership, let]",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0]).toEqual({
      type: "takeaway",
      id: "takeaway-0",
      concept: "Mutabilidade explícita",
      oneLiner:
        "Em Rust, variáveis são imutáveis por padrão; use `let mut` para alterar.",
      mentalModel: "Variáveis são caixas seladas por padrão.",
      example: "let mut x = 0;\nx += 1;",
      exampleLanguage: "rust",
      gotcha: "Esquecer `mut` gera erro E0384.",
      tags: ["ownership", "let"],
    });
  });

  it("aceita alias code_snippet e exemplo não-código sem example_language", () => {
    const md = [
      ":::takeaway",
      "concept: Regra de três",
      "one_liner: Multiplique em cruz e divida pelo termo conhecido.",
      "code_snippet: Desenhe as grandezas em duas colunas e multiplique em X.",
      "tags:",
      "  - matemática",
      "  - proporção",
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    expect(segments[0]).toEqual({
      type: "takeaway",
      id: "takeaway-0",
      concept: "Regra de três",
      oneLiner: "Multiplique em cruz e divida pelo termo conhecido.",
      example: "Desenhe as grandezas em duas colunas e multiplique em X.",
      tags: ["matemática", "proporção"],
    });
  });

  it("degrada :::takeaway malformado (sem one_liner) para markdown comum", () => {
    const md = ["Antes.", "", ":::takeaway", "concept: Algo", ":::", "", "Depois."].join(
      "\n"
    );
    const segments = parseTutorMarkdown(md);
    expect(segments.every((s) => s.type === "markdown")).toBe(true);
    expect(
      segments.map((s) => (s.type === "markdown" ? s.content : "")).join("\n")
    ).toContain(":::takeaway");
  });

  it("faz parse de :::task com tests em JSON inline", () => {
    const md = [
      ":::task",
      "id: t-json",
      "kind: code_full",
      "language: python",
      "title: Soma",
      "prompt: Leia dois inteiros e imprima a soma.",
      'tests: [{"name":"Caso 1","stdin":"2 3","expected_stdout":"5"},{"name":"Caso 2","stdin":"10 20","expected_stdout":"30"}]',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    const task = segments[0];
    expect(task.type).toBe("task");
    if (task.type !== "task") return;
    expect(task.taskId).toBe("t-json");
    expect(task.language).toBe("python");
    expect(task.tests).toEqual([
      { name: "Caso 1", stdin: "2 3", expected_stdout: "5" },
      { name: "Caso 2", stdin: "10 20", expected_stdout: "30" },
    ]);
  });

  it("faz parse de :::task com tests em lista YAML de objetos", () => {
    const md = [
      ":::task",
      "id: t-yaml",
      "kind: code_full",
      "language: python",
      "prompt: Leia dois inteiros e imprima a soma.",
      "tests:",
      "  - name: Caso 1",
      '    stdin: "2 3"',
      '    expected_stdout: "5"',
      "  - name: Caso 2",
      '    stdin: "10 20"',
      '    expected_stdout: "30"',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    const task = segments[0];
    expect(task.type).toBe("task");
    if (task.type !== "task") return;
    expect(task.tests).toEqual([
      { name: "Caso 1", stdin: "2 3", expected_stdout: "5" },
      { name: "Caso 2", stdin: "10 20", expected_stdout: "30" },
    ]);
  });

  it("suporta atalho de caso único com expected_stdout no :::task", () => {
    const md = [
      ":::task",
      "id: t-short",
      "kind: code_full",
      "language: python",
      "prompt: Imprima o dobro do inteiro de entrada.",
      'stdin: "21"',
      'expected_stdout: "42"',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    const task = segments[0];
    expect(task.type).toBe("task");
    if (task.type !== "task") return;
    expect(task.tests).toEqual([
      { name: "Caso 1", stdin: "21", expected_stdout: "42" },
    ]);
  });

  it("degrada tests malformado para undefined sem quebrar o card :::task", () => {
    const md = [
      ":::task",
      "id: t-bad-tests",
      "kind: code_full",
      "language: python",
      "prompt: Faça algo válido.",
      'tests: [{"name":"Caso 1","expected_stdout":[1,2]}]',
      ":::",
    ].join("\n");

    const segments = parseTutorMarkdown(md);
    expect(segments).toHaveLength(1);
    const task = segments[0];
    expect(task.type).toBe("task");
    if (task.type !== "task") return;
    expect(task.taskId).toBe("t-bad-tests");
    expect(task.prompt).toBe("Faça algo válido.");
    expect(task.tests).toBeUndefined();
  });
});

describe("TakeawayCard", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("renderiza conceito, one-liner, tags, gotcha e botão Copiar do exemplo de código", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const { container, unmount } = await mount(
      <TakeawayCard
        block={{
          type: "takeaway",
          id: "takeaway-0",
          concept: "Mutabilidade explícita",
          oneLiner: "Em Rust, variáveis são imutáveis por padrão.",
          mentalModel: "Caixas seladas.",
          example: "let mut x = 0;\nx += 1;",
          exampleLanguage: "rust",
          gotcha: "Esquecer `mut` gera erro E0384.",
          tags: ["ownership", "let"],
        }}
      />
    );

    expect(container.querySelector(".eh-takeaway-card")).not.toBeNull();
    expect(container.textContent).toContain("Dominado · Resumo-chave");
    expect(container.textContent).toContain("Mutabilidade explícita");
    expect(container.textContent).toContain("Em Rust, variáveis são imutáveis por padrão.");
    expect(container.textContent).toContain("Modelo mental:");
    expect(container.textContent).toContain("Armadilha");
    expect(container.textContent).toContain("Esquecer `mut` gera erro E0384.");
    expect(container.textContent).toContain("ownership");
    expect(container.textContent).toContain("let");
    expect(container.textContent).toContain("Exemplo · rust");

    const copyBtn = findButton(container, "Copiar");
    await act(async () => {
      copyBtn.click();
    });

    expect(writeText).toHaveBeenCalledWith("let mut x = 0;\nx += 1;");
    expect(container.textContent).toContain("Copiado");

    await unmount();
  });

  it("renderiza exemplo não-código como callout sem botão Copiar", async () => {
    const { container, unmount } = await mount(
      <TakeawayCard
        block={{
          type: "takeaway",
          id: "takeaway-1",
          concept: "Regra de três",
          oneLiner: "Multiplique em cruz.",
          example: "Desenhe as grandezas em duas colunas.",
        }}
      />
    );

    expect(container.textContent).toContain("Exemplo");
    expect(container.textContent).not.toContain("Exemplo ·");
    expect(container.textContent).toContain("Desenhe as grandezas em duas colunas.");
    expect(
      Array.from(container.querySelectorAll("button")).some((b) =>
        b.textContent?.includes("Copiar")
      )
    ).toBe(false);

    await unmount();
  });
});

const CHEATSHEET_FIXTURE: StudyCheatsheetResponse = {
  study_slug: "rust-basics",
  study_title: "Rust Básico",
  domain_profile: "programming",
  total_cards: 2,
  mastered_subtopics: 1,
  total_subtopics: 2,
  generated_at: "2026-12-17T00:00:00Z",
  modules: [
    {
      step_id: "step-1",
      title: "Fundamentos",
      status: "studying",
      mastered_count: 1,
      total_count: 2,
      subtopics: [
        {
          subitem_id: "sub-1",
          title: "Variáveis e mutabilidade",
          status: "mastered",
          cards: [
            {
              id: "card-1",
              subitem_id: "sub-1",
              step_id: "step-1",
              concept: "Mutabilidade explícita",
              one_liner: "Em Rust, `let x` é imutável; use `let mut` para alterar.",
              mental_model: "Caixas seladas por padrão.",
              example: "let mut x = 0;\nx += 1;",
              example_language: "rust",
              gotcha: "Esquecer `mut` gera erro E0384.",
              tags: ["ownership", "let"],
              source: "takeaway_block",
              mastered_at: "2026-12-17T00:00:00Z",
              evidence_attempt_ids: [],
            },
            {
              id: "card-2",
              subitem_id: "sub-1",
              step_id: "step-1",
              concept: "Shadowing",
              one_liner: "Você pode redeclarar uma variável com o mesmo nome.",
              mental_model: "",
              example: "let x = 5;\nlet x = x + 1;",
              example_language: "rust",
              gotcha: "",
              tags: ["binding"],
              source: "fallback",
              mastered_at: "2026-12-17T00:00:00Z",
              evidence_attempt_ids: [],
            },
          ],
        },
      ],
    },
    {
      step_id: "step-2",
      title: "Ownership",
      status: "available",
      mastered_count: 0,
      total_count: 1,
      subtopics: [
        {
          subitem_id: "sub-2",
          title: "Move semantics",
          status: "available",
          cards: [],
        },
      ],
    },
  ],
};

describe("CheatsheetPanel", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("renderiza resumo, módulos numerados, cards e auto-expande módulo com cards", async () => {
    const onRefresh = vi.fn();
    const { container, unmount } = await mount(
      <CheatsheetPanel cheatsheet={CHEATSHEET_FIXTURE} onRefresh={onRefresh} />
    );

    expect(container.textContent).toContain(
      "1/2 tópicos dominados · 2 conceitos na cola"
    );
    const moduleHeads = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".eh-cheatsheet-module-head")
    );
    expect(moduleHeads).toHaveLength(2);
    expect(moduleHeads[0].textContent).toContain("01");
    expect(moduleHeads[0].textContent).toContain("Fundamentos");
    expect(moduleHeads[0].getAttribute("aria-expanded")).toBe("true");
    expect(moduleHeads[1].textContent).toContain("02");
    expect(moduleHeads[1].getAttribute("aria-expanded")).toBe("false");

    expect(container.textContent).toContain("Mutabilidade explícita");
    expect(container.textContent).toContain(
      "Em Rust, `let x` é imutável; use `let mut` para alterar."
    );
    expect(container.textContent).toContain("Shadowing");
    expect(container.textContent).toContain("Modelo mental:");
    expect(container.textContent).toContain("Esquecer `mut` gera erro E0384.");

    const refreshBtn = container.querySelector<HTMLButtonElement>(
      ".eh-cheatsheet-refresh"
    );
    await act(async () => {
      refreshBtn!.click();
    });
    expect(onRefresh).toHaveBeenCalledTimes(1);

    await unmount();
  });

  it("filtra cards pela busca em concept, one_liner, tags, gotcha e example", async () => {
    const { container, unmount } = await mount(
      <CheatsheetPanel cheatsheet={CHEATSHEET_FIXTURE} />
    );
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Buscar na cola"]'
    );
    expect(input).not.toBeNull();

    await act(async () => {
      setNativeInputValue(input!, "E0384");
    });
    expect(container.textContent).toContain("Mutabilidade explícita");
    expect(container.textContent).not.toContain("Shadowing");

    await act(async () => {
      setNativeInputValue(input!, "binding");
    });
    expect(container.textContent).toContain("Shadowing");
    expect(container.textContent).not.toContain("Mutabilidade explícita");

    await act(async () => {
      setNativeInputValue(input!, "redeclarar");
    });
    expect(container.textContent).toContain("Shadowing");
    expect(container.textContent).not.toContain("Mutabilidade explícita");

    await act(async () => {
      setNativeInputValue(input!, "5");
    });
    expect(container.textContent).toContain("Shadowing");
    expect(container.textContent).not.toContain("Mutabilidade explícita");

    await act(async () => {
      setNativeInputValue(input!, "conceito inexistente");
    });
    expect(container.textContent).toContain("Nenhum conceito encontrado");

    await unmount();
  });

  it("expande exemplo e copia código, e o badge do subtópico dispara onJumpToSubtopic", async () => {
    const onJumpToSubtopic = vi.fn();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const { container, unmount } = await mount(
      <CheatsheetPanel
        cheatsheet={CHEATSHEET_FIXTURE}
        activeSubitemId="sub-1"
        onJumpToSubtopic={onJumpToSubtopic}
      />
    );

    const jumpBtn = container.querySelector<HTMLButtonElement>(".eh-cheatsheet-jump");
    expect(jumpBtn).not.toBeNull();
    await act(async () => {
      jumpBtn!.click();
    });
    expect(onJumpToSubtopic).toHaveBeenCalledWith("step-1", "sub-1");

    const exampleToggle = container.querySelector<HTMLButtonElement>(
      ".eh-cheatsheet-example-toggle"
    );
    expect(exampleToggle?.textContent).toContain("Ver exemplo");
    await act(async () => {
      exampleToggle!.click();
    });
    expect(exampleToggle?.textContent).toContain("Ocultar exemplo");

    const copyBtn = container.querySelector<HTMLButtonElement>(".eh-cheatsheet-copy");
    expect(copyBtn).not.toBeNull();
    await act(async () => {
      copyBtn!.click();
    });
    expect(writeText).toHaveBeenCalledWith("let mut x = 0;\nx += 1;");
    expect(container.textContent).toContain("Copiado");

    await unmount();
  });

  it("mostra estado vazio quando nenhum subtópico foi dominado", async () => {
    const empty: StudyCheatsheetResponse = {
      ...CHEATSHEET_FIXTURE,
      total_cards: 0,
      mastered_subtopics: 0,
      modules: [
        {
          step_id: "step-1",
          title: "Fundamentos",
          status: "studying",
          mastered_count: 0,
          total_count: 2,
          subtopics: [],
        },
      ],
    };
    const { container, unmount } = await mount(<CheatsheetPanel cheatsheet={empty} />);
    expect(container.textContent).toContain("Nenhum resumo ainda");
    expect(container.textContent).toContain(
      "0/2 tópicos dominados · 0 conceitos na cola"
    );
    await unmount();
  });
});

describe("TaskChallengeCard · drill com testes", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    document.body.innerHTML = "";
  });

  const DRILL_TESTS = [
    { name: "Caso 1", stdin: "2 3", expected_stdout: "5" },
    { name: "Caso 2", stdin: "10 20", expected_stdout: "30" },
  ];

  it("executa onRunDrill e marca o card como dominado automaticamente ao passar todos os testes", async () => {
    const onRunDrill = vi.fn().mockResolvedValue({
      executed: true,
      language: "python",
      passed_all: true,
      passed_count: 2,
      total_count: 2,
      stdout: "",
      stderr: "",
      timed_out: false,
      duration_ms: 12,
      error: "",
      test_results: [
        {
          name: "Caso 1",
          passed: true,
          stdout: "5\n",
          stderr: "",
          expected_stdout: "5",
          timed_out: false,
        },
        {
          name: "Caso 2",
          passed: true,
          stdout: "30\n",
          stderr: "",
          expected_stdout: "30",
          timed_out: false,
        },
      ],
      attempt_id: "att-1",
      auto_mastered: true,
    } satisfies SubitemDrillRunResponse);

    const onSubmitTask = vi.fn();
    const { container, unmount } = await mount(
      <TaskChallengeCard
        block={{
          type: "task",
          id: "task-drill",
          taskId: "t-py-tests",
          kind: "code_full",
          title: "Soma com testes",
          language: "python",
          prompt: "Leia dois inteiros e imprima a soma.",
          starterCode: "a, b = map(int, input().split())\nprint(a + b)",
          tests: DRILL_TESTS,
        }}
        onRunDrill={onRunDrill}
        onSubmitTask={onSubmitTask}
      />
    );

    const runTestsBtn = findButton(container, "▶ Rodar testes (2)");
    await act(async () => {
      runTestsBtn.click();
    });

    expect(onRunDrill).toHaveBeenCalledTimes(1);
    expect(onRunDrill).toHaveBeenCalledWith({
      task_id: "t-py-tests",
      title: "Soma com testes",
      kind: "code_full",
      language: "python",
      code: "a, b = map(int, input().split())\nprint(a + b)",
      tests: DRILL_TESTS,
      auto_advance: true,
    });

    expect(container.textContent).toContain("✓ Todos os testes passaram!");
    expect(container.textContent).toContain("Subtópico dominado automaticamente!");
    expect(container.textContent).toContain("✓ Caso 1");
    expect(container.textContent).toContain("✓ Caso 2");
    expect(container.querySelector(".eh-drill-result")).not.toBeNull();
    expect(
      Array.from(container.querySelectorAll("button")).some((b) =>
        b.textContent?.includes("Enviar tentativa")
      )
    ).toBe(false);

    await unmount();
  });

  it("mostra chips vermelhos com esperado vs obtido quando alguns testes falham", async () => {
    const onRunDrill = vi.fn().mockResolvedValue({
      executed: true,
      language: "python",
      passed_all: false,
      passed_count: 1,
      total_count: 2,
      stdout: "",
      stderr: "",
      timed_out: false,
      duration_ms: 9,
      error: "",
      test_results: [
        {
          name: "Caso 1",
          passed: true,
          stdout: "5\n",
          stderr: "",
          expected_stdout: "5",
          timed_out: false,
        },
        {
          name: "Caso 2",
          passed: false,
          stdout: "0\n",
          stderr: "",
          expected_stdout: "30",
          timed_out: false,
        },
      ],
      attempt_id: "att-2",
      auto_mastered: false,
    } satisfies SubitemDrillRunResponse);

    const { container, unmount } = await mount(
      <TaskChallengeCard
        block={{
          type: "task",
          id: "task-drill-fail",
          taskId: "t-py-fail",
          kind: "code_full",
          title: "Soma com testes",
          language: "python",
          prompt: "Leia dois inteiros e imprima a soma.",
          starterCode: "print(5)",
          tests: DRILL_TESTS,
        }}
        onRunDrill={onRunDrill}
      />
    );

    await act(async () => {
      findButton(container, "▶ Rodar testes (2)").click();
    });

    expect(container.textContent).toContain("1/2 testes passaram");
    expect(container.textContent).toContain("✓ Caso 1");
    expect(container.textContent).toContain("✗ Caso 2");
    expect(container.textContent).toContain('esperado: "30" · obtido: "0\\n"');
    expect(container.textContent).not.toContain("Subtópico dominado automaticamente!");
    expect(findButton(container, "Enviar tentativa")).toBeDefined();

    await unmount();
  });
});
