// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ChatMessage,
  CodeRunResponse,
  RoadmapItem,
  RoadmapSubitem,
  StudyCheatsheetResponse,
  StudyDetail,
  SubitemDrillRunRequest,
  SubitemDrillRunResponse,
} from "../types/contracts";
import { PracticalStudioPane } from "./PracticalStudioPane";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

let mountedCleanups: Array<() => Promise<void>> = [];

beforeEach(() => {
  mountedCleanups = [];
});

afterEach(async () => {
  for (const cleanup of mountedCleanups) {
    await cleanup();
  }
  mountedCleanups = [];
});

async function mount(element: ReactElement) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(element);
  });
  const unmount = async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
  };
  mountedCleanups.push(unmount);
  return { container, unmount };
}

function findButton(container: HTMLElement, text: string): HTMLButtonElement {
  const button = Array.from(
    container.querySelectorAll<HTMLButtonElement>("button")
  ).find((b) => b.textContent?.includes(text));
  if (!button) throw new Error(`Botão não encontrado: ${text}`);
  return button;
}

function setNativeValue(
  element: HTMLTextAreaElement | HTMLInputElement,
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

function makeStudy(overrides: Partial<StudyDetail>): StudyDetail {
  return {
    slug: "estudo-base",
    title: "Estudo base",
    kind: "free_topic",
    source_path: "",
    ai_stage: "practicing",
    active_item_id: "step-1",
    roadmap_items: [],
    roadmap_md: "",
    memory_md: "",
    notes_md: "",
    sessions: [],
    ...overrides,
  };
}

function makeItem(overrides: Partial<RoadmapItem> = {}): RoadmapItem {
  return {
    id: "step-1",
    title: "01 · Fundamentos",
    status: "studying",
    files: [],
    subitems: [{ id: "sub-1", title: "1.1 Primeiro passo", status: "studying" }],
    ...overrides,
  };
}

function makeSubitem(overrides: Partial<RoadmapSubitem> = {}): RoadmapSubitem {
  return {
    id: "sub-1",
    title: "1.1 Primeiro passo",
    status: "studying",
    ...overrides,
  };
}

function makeCheatsheet(overrides: Partial<StudyCheatsheetResponse> = {}): StudyCheatsheetResponse {
  return {
    study_slug: "estudo-base",
    study_title: "Estudo base",
    domain_profile: "general",
    total_cards: 1,
    mastered_subtopics: 1,
    total_subtopics: 1,
    generated_at: "2026-12-17T00:00:00Z",
    modules: [
      {
        step_id: "step-1",
        title: "01 · Fundamentos",
        status: "studying",
        mastered_count: 1,
        total_count: 1,
        subtopics: [
          {
            subitem_id: "sub-1",
            title: "1.1 Primeiro passo",
            status: "mastered",
            cards: [
              {
                id: "card-1",
                subitem_id: "sub-1",
                step_id: "step-1",
                concept: "Margem de Contribuição",
                one_liner: "Preço menos custos variáveis.",
                mental_model: "Sobra de cada venda para pagar custos fixos.",
                example: "Receita - custos variáveis",
                example_language: "",
                gotcha: "Ignorar custos variáveis.",
                tags: ["finanças"],
                source: "drill_pass",
                mastered_at: "2026-12-17T00:00:00Z",
                evidence_attempt_ids: [],
              },
            ],
          },
        ],
      },
    ],
    ...overrides,
  };
}

const TASK_MESSAGE: ChatMessage = {
  id: "msg-task",
  role: "assistant",
  content: [
    "Vamos praticar com um exercício rápido.",
    "",
    ":::task",
    "id: t-drill-1",
    "kind: code_full",
    "title: Soma simples",
    "language: python",
    "prompt: Implemente `soma(a, b)` e imprima o resultado.",
    "starter_code:",
    "```python",
    "def soma(a, b):",
    "    return 0",
    "```",
    'tests: [{"name":"Caso 1","stdin":"","expected_stdout":"5"}]',
    ":::",
  ].join("\n"),
  created_at: "2026-12-17T00:00:00Z",
};

const DRILL_RESPONSE: SubitemDrillRunResponse = {
  executed: true,
  language: "python",
  passed_all: true,
  passed_count: 1,
  total_count: 1,
  stdout: "5\n",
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
  ],
  attempt_id: "attempt-1",
  auto_mastered: true,
};

const RUN_RESPONSE: CodeRunResponse = {
  executed: true,
  language: "python",
  passed_all: null,
  stdout: "5\n",
  stderr: "",
  exit_code: 0,
  timed_out: false,
  duration_ms: 9,
  test_results: [],
  error: null,
};

describe("PracticalStudioPane", () => {
  it("modo programação carrega o starter do :::task, executa código e roda testes do drill", async () => {
    const onRunCode = vi.fn(async () => RUN_RESPONSE);
    const onRunDrill = vi.fn(async (_payload: SubitemDrillRunRequest) => DRILL_RESPONSE);
    const onSendToTutor = vi.fn();
    const onJumpToSubtopic = vi.fn();
    const item = makeItem();
    const subitem = makeSubitem({
      title: "1.1 Empréstimos",
      status: "studying",
    });
    const study = makeStudy({
      slug: "rust-ownership",
      title: "Rust Ownership",
      kind: "local_repo",
      domain_profile: "programming",
      active_item_id: item.id,
      roadmap_items: [item],
    });

    const { container } = await mount(
      <PracticalStudioPane
        study={study}
        activeItem={item}
        activeSubitem={subitem}
        messages={[TASK_MESSAGE]}
        cheatsheet={makeCheatsheet()}
        runnerCapabilities={[{ language: "python", available: true }]}
        onRunCode={onRunCode}
        onRunDrill={onRunDrill}
        onSendToTutor={onSendToTutor}
        onJumpToSubtopic={onJumpToSubtopic}
      />
    );

    expect(container.textContent).toContain("Lab de Código");
    expect(container.textContent).toContain("Cola do Módulo (1)");
    expect(container.textContent).toContain("Soma simples");

    const editor = container.querySelector<HTMLTextAreaElement>(
      'textarea[aria-label="Editor do Estúdio Prático"]'
    );
    expect(editor).not.toBeNull();
    expect(editor!.value).toBe("def soma(a, b):\n    return 0");

    const updatedCode = "def soma(a, b):\n    return a + b\n";
    await act(async () => {
      setNativeValue(editor!, updatedCode);
    });
    expect(editor!.value).toBe(updatedCode);

    const runButton = findButton(container, "▶ Executar");
    await act(async () => {
      runButton.click();
    });
    expect(onRunCode).toHaveBeenCalledTimes(1);
    expect(onRunCode).toHaveBeenCalledWith({
      language: "python",
      code: updatedCode,
    });
    expect(container.textContent).toContain("Console de saída");
    expect(container.textContent).toContain("5");

    const testsButton = findButton(container, "Rodar testes (1)");
    await act(async () => {
      testsButton.click();
    });
    expect(onRunDrill).toHaveBeenCalledTimes(1);
    expect(onRunDrill).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: "t-drill-1",
        language: "python",
        code: updatedCode,
        auto_advance: true,
        tests: [{ name: "Caso 1", stdin: "", expected_stdout: "5" }],
      })
    );
    expect(container.textContent).toContain("✓ Subtópico dominado automaticamente!");
    expect(container.textContent).toContain("Caso 1");
    expect(container.querySelector(".eh-studio-test-chip.is-pass")).not.toBeNull();
    expect(editor!.value).toBe(updatedCode);
  });

  it("modo não-programação mostra Prática & Foco, envia prompts e lista conceitos dominados do módulo", async () => {
    const onRunCode = vi.fn(async () => RUN_RESPONSE);
    const onSendToTutor = vi.fn();
    const onJumpToSubtopic = vi.fn();
    const item = makeItem({
      title: "01 · Fundamentos de Unit Economics",
      subitems: [
        { id: "sub-1", title: "1.1 Margem de Contribuição", status: "practicing" },
      ],
    });
    const subitem = makeSubitem({
      title: "1.1 Margem de Contribuição",
      status: "practicing",
    });
    const study = makeStudy({
      slug: "unit-economics",
      title: "Unit Economics",
      kind: "course",
      domain_profile: "business_law_finance",
      active_item_id: item.id,
      roadmap_items: [item],
    });
    const challengeMessage: ChatMessage = {
      id: "msg-biz-task",
      role: "assistant",
      content: [
        ":::task",
        "id: t-biz-1",
        "kind: short_answer",
        "title: Diagnóstico de margem",
        "prompt: Explique como interpretar uma margem de contribuição negativa.",
        "criteria:",
        "  - Cita a fórmula de margem de contribuição",
        ":::",
      ].join("\n"),
      created_at: "2026-12-17T00:00:00Z",
    };

    const { container } = await mount(
      <PracticalStudioPane
        study={study}
        activeItem={item}
        activeSubitem={subitem}
        messages={[challengeMessage]}
        cheatsheet={makeCheatsheet({ domain_profile: "business_law_finance" })}
        runnerCapabilities={[]}
        onRunCode={onRunCode}
        onSendToTutor={onSendToTutor}
        onJumpToSubtopic={onJumpToSubtopic}
      />
    );

    expect(container.textContent).toContain("Prática & Foco");
    expect(container.textContent).toContain("Cola do Estudo (1)");
    expect(
      container.querySelector('textarea[aria-label="Editor do Estúdio Prático"]')
    ).toBeNull();
    expect(container.textContent).toContain("Subtópico Atual");
    expect(container.textContent).toContain("1.1 Margem de Contribuição");
    expect(container.textContent).toContain("Praticando");

    const quizButton = findButton(container, "⚡ Quiz rápido (1 pergunta)");
    const caseButton = findButton(container, "🎯 Caso prático real");
    const summaryButton = findButton(container, "📝 Resumir em 3 bullets");
    const advanceButton = findButton(container, "✓ Já entendi, avançar");
    expect(caseButton).toBeDefined();
    expect(summaryButton).toBeDefined();
    expect(advanceButton).toBeDefined();

    await act(async () => {
      quizButton.click();
    });
    expect(onSendToTutor).toHaveBeenCalledTimes(1);
    expect(onSendToTutor).toHaveBeenCalledWith(
      expect.stringContaining("Quiz rápido")
    );
    expect(onSendToTutor).toHaveBeenCalledWith(
      expect.stringContaining("1.1 Margem de Contribuição")
    );

    expect(container.textContent).toContain("Desafio Atual");
    expect(container.textContent).toContain("Diagnóstico de margem");
    expect(container.textContent).toContain(
      "Explique como interpretar uma margem de contribuição negativa."
    );
    expect(container.textContent).toContain("Cita a fórmula de margem de contribuição");

    expect(container.textContent).toContain("Dominado neste módulo");
    expect(container.textContent).toContain("Margem de Contribuição");
    expect(container.textContent).toContain("Preço menos custos variáveis.");
    expect(container.textContent).toContain("Receita - custos variáveis");
    expect(container.textContent).toContain("Ignorar custos variáveis.");

    const colaTab = findButton(container, "Cola do Estudo (1)");
    await act(async () => {
      colaTab.click();
    });
    expect(colaTab.getAttribute("aria-selected")).toBe("true");
    expect(container.querySelector(".eh-cheatsheet-panel")).not.toBeNull();
    expect(
      container.querySelector('input[aria-label="Buscar na cola"]')
    ).not.toBeNull();
    expect(container.textContent).toContain("Cola · O que aprendi");
  });
});
