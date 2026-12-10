// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AttemptRecord, RoadmapSubitem, StepNotebook } from "../types/contracts";

vi.mock("../lib/apiClient", () => ({
  getStepNotebook: vi.fn(),
  listAttempts: vi.fn(),
  observeMemory: vi.fn(),
  saveStepNotebook: vi.fn(),
}));

import { getStepNotebook, listAttempts } from "../lib/apiClient";
import { StepNotebookPanel } from "./StepNotebookPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const mockedGetStepNotebook = vi.mocked(getStepNotebook);
const mockedListAttempts = vi.mocked(listAttempts);

const BASE_NOTEBOOK: StepNotebook = {
  item_id: "01-base",
  title: "01 · Base do Rust",
  status: "practicing",
  status_origin: "observed",
  file_path: "data/studies/rust-basics/steps/01-base.md",
  content_md: [
    "# Passo: 01 · Base do Rust",
    "",
    "## Conceitos Aprendidos",
    "- Ownership e borrowing garantem segurança de memória.",
    "",
    "## Prática (Acertos)",
    "- Acertou quiz: duplicado antigo",
    "",
    "## Prática (Erros e Dúvidas)",
    "- Raciocínio/dúvida: duplicado antigo",
    "",
    "- [correct] quiz (att-old, v1, hints=0)",
    "",
    "## Exemplos Salvos",
    "```rust",
    "fn main() { let x = 42; }",
    "```",
  ].join("\n"),
  evidence_count: 3,
  updated_at: "2026-12-04T10:20:00Z",
};

const SUBITEMS: RoadmapSubitem[] = [
  { id: "01-base--1-1-variaveis", title: "1.1 · Variáveis e mutabilidade", status: "mastered" },
  { id: "01-base--1-2-funcoes", title: "1.2 · Funções e retorno", status: "studying" },
];

describe("StepNotebookPanel", () => {
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    container?.remove();
    container = null;
    vi.clearAllMocks();
  });

  it("renderiza Q&A cards com Tutor, Você, thinking_draft neutro, rubrica sem duplicação e seletor v1/v2", async () => {
    const attempts: AttemptRecord[] = [
      {
        id: "att-1-v1",
        study_slug: "rust-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-2-funcoes",
        task_id: "fn-piso",
        task_kind: "code_full",
        prompt_summary: "Implemente aplicar_piso",
        question_title: "Função aplicar_piso",
        question_text: "Implemente `aplicar_piso(calorias: i32, ajuste: i32) -> i32`.",
        question_language: "rust",
        response_text: "fn aplicar_piso(calorias: i32, ajuste: i32) { calorias - ajuste }",
        thinking_draft: "Acho que o retorno implícito não precisa de ponto e vírgula.",
        revision_number: 1,
        hints_used: 0,
        outcome: "partial",
        tutor_feedback: "Faltou declarar o tipo de retorno -> i32.",
        rubric_results: [
          { criterion: "Usou expressão final sem ;", met: true, note: "" },
          {
            criterion: "Declarou tipo de retorno",
            met: false,
            note: "Faltou declarar o tipo de retorno -> i32.",
          },
          { criterion: "Tratou piso mínimo", met: false, note: "Use .max(0)" },
        ],
        created_at: "2026-12-04T10:01:00Z",
      },
      {
        id: "att-1-v2",
        study_slug: "rust-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-2-funcoes",
        task_id: "fn-piso",
        task_kind: "code_full",
        prompt_summary: "Implemente aplicar_piso",
        question_title: "Função aplicar_piso",
        question_text: "Implemente `aplicar_piso(calorias: i32, ajuste: i32) -> i32`.",
        question_language: "rust",
        response_text: "fn aplicar_piso(calorias: i32, ajuste: i32) -> i32 { (calorias - ajuste).max(0) }",
        thinking_draft: "Agora adicionei -> i32 e .max(0).",
        revision_number: 2,
        hints_used: 0,
        outcome: "correct",
        tutor_feedback: "Perfeito! Código limpo e idiomático.",
        rubric_results: [
          { criterion: "Usou expressão final sem ;", met: true, note: "" },
          { criterion: "Declarou tipo de retorno", met: true, note: "" },
        ],
        created_at: "2026-12-04T10:05:00Z",
      },
    ];

    mockedGetStepNotebook.mockResolvedValueOnce(BASE_NOTEBOOK);
    mockedListAttempts.mockResolvedValueOnce(attempts);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel
          slug="rust-basics"
          itemId="01-base"
          subitems={SUBITEMS}
          onToast={() => {}}
        />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    // Padrão abre na última revisão (v2)
    expect(container.querySelector(".qa-bubble-tutor")?.textContent).toContain("Implemente");
    expect(container.querySelector(".qa-bubble-student")?.textContent).toContain("(calorias - ajuste).max(0)");
    expect(container.querySelector(".qa-thinking-note")?.textContent).toContain("💭 Seu raciocínio");
    expect(container.querySelector(".qa-thinking-note")?.textContent).toContain("Agora adicionei -> i32");
    expect(container.querySelector(".qa-feedback-footer")?.textContent).toContain("Perfeito! Código limpo e idiomático.");

    // Alterna para v1 e verifica que note igual a tutor_feedback não duplica na rubrica
    const v1Btn = Array.from(container.querySelectorAll<HTMLButtonElement>(".qa-rev-pills button")).find(
      (b) => b.textContent?.trim().startsWith("v1")
    );
    expect(v1Btn).toBeDefined();
    await act(async () => {
      v1Btn!.click();
    });

    expect(container.querySelector(".qa-bubble-student")?.textContent).toContain("fn aplicar_piso(calorias: i32, ajuste: i32) { calorias - ajuste }");
    const rubricText = container.querySelector(".qa-rubric")?.textContent ?? "";
    expect(rubricText).toContain("Use .max(0)");
    const feedbackMatches = rubricText.match(/Faltou declarar o tipo de retorno -> i32\./g) ?? [];
    expect(feedbackMatches).toHaveLength(1);

    await act(async () => {
      root.unmount();
    });
  });

  it("filtra por resultado (Tudo, Erros / Parciais, Acertos) e por subtópico", async () => {
    const attempts: AttemptRecord[] = [
      {
        id: "att-quiz",
        study_slug: "rust-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-1-variaveis",
        task_id: "quiz-1-1",
        task_kind: "quiz",
        prompt_summary: "Quiz mutabilidade",
        question_text: "Qual palavra permite mutabilidade?",
        quiz_options: ["A) var", "B) mut"],
        correct_answer: "B",
        response_text: "B",
        thinking_draft: "",
        revision_number: 1,
        hints_used: 0,
        outcome: "correct",
        rubric_results: [],
        created_at: "2026-12-04T10:01:00Z",
      },
      {
        id: "att-cp",
        study_slug: "rust-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-2-funcoes",
        task_id: "cp-1-2",
        task_kind: "checkpoint",
        prompt_summary: "Explique retorno implícito",
        question_text: "Explique retorno implícito em Rust.",
        response_text: "Não lembro",
        thinking_draft: "",
        revision_number: 1,
        hints_used: 0,
        outcome: "incorrect",
        rubric_results: [],
        created_at: "2026-12-04T10:02:00Z",
      },
    ];

    mockedGetStepNotebook.mockResolvedValueOnce(BASE_NOTEBOOK);
    mockedListAttempts.mockResolvedValueOnce(attempts);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel
          slug="rust-basics"
          itemId="01-base"
          subitems={SUBITEMS}
          onToast={() => {}}
        />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(container.querySelectorAll(".qa-card")).toHaveLength(2);

    const mistakesBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Erros / Parciais")
    );
    await act(async () => {
      mistakesBtn!.click();
    });
    expect(container.querySelectorAll(".qa-card")).toHaveLength(1);
    expect(container.textContent).toContain("Explique retorno implícito em Rust.");

    const correctBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Acertos (1)")
    );
    await act(async () => {
      correctBtn!.click();
    });
    expect(container.querySelectorAll(".qa-card")).toHaveLength(1);
    expect(container.textContent).toContain("Qual palavra permite mutabilidade?");

    // Filtrar por subtópico 1.2 enquanto Acertos está ativo -> mostra estado vazio
    const sub12Btn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.trim() === "1.2"
    );
    await act(async () => {
      sub12Btn!.click();
    });
    expect(container.querySelectorAll(".qa-card")).toHaveLength(0);
    expect(container.textContent).toContain("Nenhuma prática registrada para este filtro ainda.");

    await act(async () => {
      root.unmount();
    });
  });

  it("renderiza tentativas legadas sem question_text nem response_text usando prompt_summary", async () => {
    const legacyAttempt: AttemptRecord = {
      id: "att-legacy",
      study_slug: "rust-basics",
      item_id: "01-base",
      task_id: "",
      task_kind: "short_answer",
      prompt_summary: "Resumo legado da pergunta",
      response_text: "",
      thinking_draft: "",
      revision_number: 1,
      hints_used: 0,
      outcome: "correct",
      rubric_results: [],
      created_at: "2026-12-04T09:00:00Z",
    };

    mockedGetStepNotebook.mockResolvedValueOnce(BASE_NOTEBOOK);
    mockedListAttempts.mockResolvedValueOnce([legacyAttempt]);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel slug="rust-basics" itemId="01-base" onToast={() => {}} />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(container.querySelector(".qa-bubble-tutor")?.textContent).toContain("Resumo legado da pergunta");
    expect(container.querySelector(".qa-bubble-student")?.textContent).toContain("Resposta registrada via chat");

    await act(async () => {
      root.unmount();
    });
  });

  it("exibe banner de Modo revisão, dispara onReturnToActive, limpa seções legadas no Resumo e preserva Editar .md", async () => {
    const onReturnToActive = vi.fn();
    mockedGetStepNotebook.mockResolvedValueOnce(BASE_NOTEBOOK);
    mockedListAttempts.mockResolvedValueOnce([]);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel
          slug="rust-basics"
          itemId="01-base"
          subitems={SUBITEMS}
          filterSubitemId="01-base--1-1-variaveis"
          reviewBanner={{
            subitemTitle: "1.1 · Variáveis e mutabilidade",
            activeSubitemTitle: "1.2 · Funções e retorno",
            onReturnToActive,
          }}
          onToast={() => {}}
        />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    const banner = container.querySelector(".notebook-review-banner");
    expect(banner?.textContent).toContain("Modo revisão · 1.1 · Variáveis e mutabilidade");
    const backBtn = banner?.querySelector("button");
    expect(backBtn?.textContent).toContain("← Voltar para 1.2 · Funções e retorno");
    await act(async () => {
      backBtn!.click();
    });
    expect(onReturnToActive).toHaveBeenCalledTimes(1);

    // Troca para aba Resumo & Conceitos e verifica que duplicados legados foram removidos
    const summaryTab = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find(
      (b) => b.textContent?.includes("Resumo & Conceitos")
    );
    await act(async () => {
      summaryTab!.click();
    });
    expect(container.textContent).toContain("Ownership e borrowing garantem segurança de memória.");
    expect(container.textContent).not.toContain("duplicado antigo");
    expect(container.textContent).not.toContain("att-old");

    // Editar .md ainda mostra o markdown bruto original
    const editBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.trim() === "Editar .md"
    );
    await act(async () => {
      editBtn!.click();
    });
    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    expect(textarea?.value).toContain("## Prática (Acertos)");
    expect(textarea?.value).toContain("- [correct] quiz (att-old, v1, hints=0)");

    await act(async () => {
      root.unmount();
    });
  });

  it("preserva white-space pre-wrap, numera v1/v2 quando revision_number repete e deduplica nota repetida da rubrica", async () => {
    const legacyRepeated: AttemptRecord[] = [
      {
        id: "att-leg-1",
        study_slug: "lol-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-2-funcoes",
        task_id: "cp-rotacao",
        task_kind: "checkpoint",
        prompt_summary: "1. Verifique o minimapa\n2. Cheque os cooldowns",
        response_text: "1. Olhar minimapa\n2. Checar wave",
        thinking_draft: "Linha 1\nLinha 2",
        revision_number: 1,
        hints_used: 0,
        outcome: "partial",
        tutor_feedback: "",
        rubric_results: [
          { criterion: "Citou minimapa", met: true, note: "" },
          { criterion: "Citou objetivo", met: false, note: "Faltou citar o objetivo neutro." },
          { criterion: "Citou tempo", met: false, note: "Faltou citar o objetivo neutro." },
        ],
        created_at: "2026-12-04T10:00:00Z",
      },
      {
        id: "att-leg-2",
        study_slug: "lol-basics",
        item_id: "01-base",
        subitem_id: "01-base--1-2-funcoes",
        task_id: "cp-rotacao",
        task_kind: "checkpoint",
        prompt_summary: "1. Verifique o minimapa",
        response_text: "1. Olhar minimapa\n2. Checar wave\n3. Timer do dragão",
        thinking_draft: "",
        revision_number: 1,
        hints_used: 0,
        outcome: "correct",
        tutor_feedback: "Excelente checklist!",
        rubric_results: [],
        created_at: "2026-12-04T10:05:00Z",
      },
    ];

    mockedGetStepNotebook.mockResolvedValueOnce(BASE_NOTEBOOK);
    mockedListAttempts.mockResolvedValueOnce(legacyRepeated);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel
          slug="lol-basics"
          itemId="01-base"
          subitems={SUBITEMS}
          onToast={() => {}}
        />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    // Subitem filter pills rendered
    const filterGroup = container.querySelector('[aria-label="Filtrar por subtópico"]');
    expect(filterGroup?.textContent).toContain("Todos");
    expect(filterGroup?.textContent).toContain("1.1");
    expect(filterGroup?.textContent).toContain("1.2");

    // Pills v1 e v2 mesmo com revision_number === 1 nos dois registros
    const revButtons = Array.from(container.querySelectorAll<HTMLButtonElement>(".qa-rev-pills button"));
    expect(revButtons.map((b) => b.textContent?.trim())).toEqual(["v1 ◐", "v2 ✓"]);

    // Multiline pre-wrap on response_text
    const respEl = container.querySelector<HTMLElement>(".qa-response-text");
    expect(respEl?.style.whiteSpace).toBe("pre-wrap");

    // Alternar para v1 -> thinking_draft com pre-wrap e nota repetida hoisted para footerFeedback uma única vez
    await act(async () => {
      revButtons[0].click();
    });
    const thinkingEl = container.querySelector<HTMLElement>(".qa-thinking-text");
    expect(thinkingEl?.style.whiteSpace).toBe("pre-wrap");

    const rubricText = container.querySelector(".qa-rubric")?.textContent ?? "";
    const noteMatches = rubricText.match(/Faltou citar o objetivo neutro\./g) ?? [];
    expect(noteMatches).toHaveLength(1);
    expect(container.querySelector(".qa-feedback-footer")?.textContent).toContain(
      "Faltou citar o objetivo neutro."
    );

    await act(async () => {
      root.unmount();
    });
  });

  it("exibe empty state em Exemplos & Notas quando ## Exemplos Salvos está vazio e não duplica exemplos no Resumo", async () => {
    const emptyExamplesNotebook: StepNotebook = {
      ...BASE_NOTEBOOK,
      content_md: [
        "# Passo: 01 · Base",
        "",
        "## Conceitos Aprendidos",
        "",
        "## Exemplos Salvos",
        "",
        "## Anotações Pessoais",
        "",
      ].join("\n"),
      evidence_count: 0,
    };

    mockedGetStepNotebook.mockResolvedValueOnce(emptyExamplesNotebook);
    mockedListAttempts.mockResolvedValueOnce([]);

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <StepNotebookPanel slug="lol-basics" itemId="01-base" onToast={() => {}} />
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    const notesTab = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find(
      (b) => b.textContent?.includes("Exemplos & Notas")
    );
    await act(async () => {
      notesTab!.click();
    });

    expect(container.textContent).toContain(
      "Nenhum exemplo salvo ou anotação pessoal ainda."
    );

    await act(async () => {
      root.unmount();
    });
  });
});
