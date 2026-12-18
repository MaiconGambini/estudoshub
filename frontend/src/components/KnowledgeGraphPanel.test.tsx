// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  KnowledgeGraph,
  StudyCheatsheetResponse,
} from "../types/contracts";
import { KnowledgeGraphPanel } from "./KnowledgeGraphPanel";

const mockGetKnowledgeGraph = vi.fn<() => Promise<KnowledgeGraph>>();
const mockGetStudyCheatsheet = vi.fn<() => Promise<StudyCheatsheetResponse>>();

vi.mock("../lib/apiClient", () => ({
  getKnowledgeGraph: () => mockGetKnowledgeGraph(),
  getStudyCheatsheet: () => mockGetStudyCheatsheet(),
}));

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

function setInputValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value"
  )?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

function findButton(container: HTMLElement, text: string): HTMLButtonElement {
  const button = Array.from(
    container.querySelectorAll<HTMLButtonElement>("button")
  ).find((b) => b.textContent?.includes(text));
  if (!button) throw new Error(`Botão não encontrado: ${text}`);
  return button;
}

const rustGraph: KnowledgeGraph = {
  file_path: "studies/rust-ownership/graph.json",
  nodes: [
    {
      id: "step-1",
      label: "Módulo 1 · Ownership",
      kind: "step",
      step_id: "step-1",
      status: "practicing",
      status_origin: "observed",
      evidence_count: 2,
    },
    {
      id: "sub:step-1:sub-1",
      label: "Move semantics",
      kind: "subitem",
      step_id: "step-1",
      parent_id: "step-1",
      status: "mastered",
      status_origin: "observed",
      evidence_count: 2,
    },
    {
      id: "sub:step-1:sub-2",
      label: "Borrowing e Referências",
      kind: "subitem",
      step_id: "step-1",
      parent_id: "step-1",
      status: "not_seen",
      status_origin: "manual",
      evidence_count: 0,
    },
    {
      id: "concept-1",
      label: "Transferência de posse",
      kind: "concept",
      step_id: "step-1",
      parent_id: "sub:step-1:sub-1",
      status: "mastered",
      status_origin: "observed",
      evidence_count: 1,
      one_liner: "Atribuir um valor Heap move o dono e invalida a variável original.",
      mental_model: "Apenas uma chave física existe para o cofre na heap.",
      example: "let s1 = String::from(\"oi\");\nlet s2 = s1;",
      example_language: "rust",
      gotcha: "Usar s1 após o move gera erro E0382.",
      tags: ["rust", "ownership"],
    },
  ],
  edges: [
    { from_id: "step-1", to_id: "sub:step-1:sub-1", relation: "contains" },
    { from_id: "step-1", to_id: "sub:step-1:sub-2", relation: "contains" },
  ],
};

const rustCheatsheet: StudyCheatsheetResponse = {
  study_slug: "rust-ownership",
  study_title: "Rust Ownership",
  domain_profile: "programming",
  total_cards: 1,
  mastered_subtopics: 1,
  total_subtopics: 2,
  generated_at: "2026-12-17T10:00:00Z",
  modules: [
    {
      step_id: "step-1",
      title: "Módulo 1 · Ownership",
      status: "practicing",
      mastered_count: 1,
      total_count: 2,
      subtopics: [
        {
          subitem_id: "sub-1",
          title: "Move semantics",
          status: "mastered",
          cards: [
            {
              id: "card-rust-1",
              subitem_id: "sub-1",
              step_id: "step-1",
              concept: "Transferência de posse",
              one_liner:
                "Atribuir um valor Heap move o dono e invalida a variável original.",
              mental_model: "Apenas uma chave física existe para o cofre na heap.",
              example: "let s1 = String::from(\"oi\");\nlet s2 = s1;",
              example_language: "rust",
              gotcha: "Usar s1 após o move gera erro E0382.",
              tags: ["rust", "ownership"],
              source: "takeaway_block",
              mastered_at: "2026-12-17T10:00:00Z",
              evidence_attempt_ids: ["att-1"],
            },
          ],
        },
        {
          subitem_id: "sub-2",
          title: "Borrowing e Referências",
          status: "not_seen",
          cards: [],
        },
      ],
    },
  ],
};

const businessGraph: KnowledgeGraph = {
  file_path: "studies/triade-do-tempo/graph.json",
  nodes: [
    {
      id: "step-b1",
      label: "Módulo 1 · Tríade do Tempo",
      kind: "step",
      step_id: "step-b1",
      status: "mastered",
      status_origin: "manual",
      evidence_count: 1,
    },
    {
      id: "sub:step-b1:sub-b1",
      label: "Esfera da Importância",
      kind: "subitem",
      step_id: "step-b1",
      parent_id: "step-b1",
      status: "mastered",
      status_origin: "manual",
      evidence_count: 1,
    },
  ],
  edges: [{ from_id: "step-b1", to_id: "sub:step-b1:sub-b1", relation: "contains" }],
};

const businessCheatsheet: StudyCheatsheetResponse = {
  study_slug: "triade-do-tempo",
  study_title: "Tríade do Tempo",
  domain_profile: "business",
  total_cards: 1,
  mastered_subtopics: 1,
  total_subtopics: 1,
  generated_at: "2026-12-17T10:00:00Z",
  modules: [
    {
      step_id: "step-b1",
      title: "Módulo 1 · Tríade do Tempo",
      status: "mastered",
      mastered_count: 1,
      total_count: 1,
      subtopics: [
        {
          subitem_id: "sub-b1",
          title: "Esfera da Importância",
          status: "mastered",
          cards: [
            {
              id: "card-biz-1",
              subitem_id: "sub-b1",
              step_id: "step-b1",
              concept: "Priorização por Impacto",
              one_liner:
                "Reserve pelo menos 70% da semana para tarefas importantes com prazo planejado.",
              mental_model: "Importante gera resultado; urgente apenas apaga incêndio.",
              example:
                "Bloco de 90 min toda segunda às 8h para revisar OKRs antes de abrir o e-mail.",
              example_language: "",
              gotcha: "Confundir urgência de terceiros com prioridade estratégica.",
              tags: ["gestão", "foco"],
              source: "takeaway_block",
              mastered_at: "2026-12-17T10:00:00Z",
              evidence_attempt_ids: [],
            },
          ],
        },
      ],
    },
  ],
};

describe("KnowledgeGraphPanel", () => {
  const writeTextMock = vi.fn().mockResolvedValue(undefined);
  const mounted: Array<{ unmount: () => Promise<void> }> = [];

  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });
  });

  afterEach(async () => {
    while (mounted.length > 0) {
      const item = mounted.pop();
      if (item) await item.unmount();
    }
  });

  it("renderiza em Grade Visual por padrão com banner de domínio e barra de progresso", async () => {
    mockGetKnowledgeGraph.mockResolvedValue(rustGraph);
    const m = await mount(
      <KnowledgeGraphPanel
        slug="rust-ownership"
        activeItemId="step-1"
        cheatsheet={rustCheatsheet}
        onSelectStep={vi.fn()}
        onToast={vi.fn()}
      />
    );
    mounted.push(m);

    const gridBtn = findButton(m.container, "Grade Visual");
    expect(gridBtn.getAttribute("aria-pressed")).toBe("true");
    expect(mockGetStudyCheatsheet).not.toHaveBeenCalled();

    const banner = m.container.querySelector('[data-testid="mastery-banner"]');
    expect(banner?.textContent).toContain("1/2 subtópicos dominados (50%)");
    expect(banner?.textContent).toContain("1 conceitos consolidados");

    const progress = banner?.querySelector('[role="progressbar"]');
    expect(progress?.getAttribute("aria-valuenow")).toBe("50");

    expect(m.container.querySelector('[data-testid="skill-grid"]')).not.toBeNull();
    expect(m.container.textContent).toContain("Módulo 1 · Ownership");
    expect(m.container.textContent).toContain("1/2 dominados");
  });

  it("abre o Inspetor ao clicar em subtópico dominado (programação: rust) com Copy e Abrir aula", async () => {
    mockGetKnowledgeGraph.mockResolvedValue(rustGraph);
    const onSelectSubitem = vi.fn();
    const onToast = vi.fn();

    const m = await mount(
      <KnowledgeGraphPanel
        slug="rust-ownership"
        activeItemId={null}
        cheatsheet={rustCheatsheet}
        onSelectStep={vi.fn()}
        onSelectSubitem={onSelectSubitem}
        onToast={onToast}
      />
    );
    mounted.push(m);

    await act(async () => {
      findButton(m.container, "Move semantics").click();
    });

    const inspector = m.container.querySelector('[data-testid="concept-inspector"]');
    expect(inspector).not.toBeNull();
    expect(inspector?.textContent).toContain("Regra-chave:");
    expect(inspector?.textContent).toContain(
      "Atribuir um valor Heap move o dono e invalida a variável original."
    );
    expect(inspector?.textContent).toContain("Modelo mental:");
    expect(inspector?.textContent).toContain(
      "Apenas uma chave física existe para o cofre na heap."
    );
    expect(inspector?.textContent).toContain("Armadilha:");
    expect(inspector?.textContent).toContain("Usar s1 após o move gera erro E0382.");

    const preCode = inspector?.querySelector("pre code");
    expect(preCode?.textContent).toContain("let s2 = s1;");

    await act(async () => {
      findButton(inspector as HTMLElement, "Copiar").click();
    });
    expect(writeTextMock).toHaveBeenCalledWith(
      "let s1 = String::from(\"oi\");\nlet s2 = s1;"
    );
    expect(onToast).toHaveBeenCalledWith("Exemplo copiado");

    await act(async () => {
      findButton(inspector as HTMLElement, "Abrir aula →").click();
    });
    expect(onSelectSubitem).toHaveBeenCalledWith("step-1", "sub-1");
  });

  it("exibe LearnedCard não-técnico (business, example_language='') em bloco legível sem <pre><code>", async () => {
    mockGetKnowledgeGraph.mockResolvedValue(businessGraph);
    mockGetStudyCheatsheet.mockResolvedValue(businessCheatsheet);

    const m = await mount(
      <KnowledgeGraphPanel
        slug="triade-do-tempo"
        activeItemId={null}
        onSelectStep={vi.fn()}
        onToast={vi.fn()}
      />
    );
    mounted.push(m);

    expect(mockGetStudyCheatsheet).toHaveBeenCalledTimes(1);

    await act(async () => {
      findButton(m.container, "Priorização por Impacto").click();
    });

    const inspector = m.container.querySelector('[data-testid="concept-inspector"]');
    expect(inspector).not.toBeNull();
    expect(inspector?.querySelector("pre code")).toBeNull();
    expect(inspector?.textContent).toContain(
      "Reserve pelo menos 70% da semana para tarefas importantes com prazo planejado."
    );
    expect(inspector?.textContent).toContain(
      "Bloco de 90 min toda segunda às 8h para revisar OKRs antes de abrir o e-mail."
    );
  });

  it("mostra aviso de não consolidado para subtópico sem cards e permite fechar inspetor", async () => {
    mockGetKnowledgeGraph.mockResolvedValue(rustGraph);
    const m = await mount(
      <KnowledgeGraphPanel
        slug="rust-ownership"
        activeItemId={null}
        cheatsheet={rustCheatsheet}
        onSelectStep={vi.fn()}
        onToast={vi.fn()}
      />
    );
    mounted.push(m);

    await act(async () => {
      findButton(m.container, "Borrowing e Referências").click();
    });

    const inspector = m.container.querySelector('[data-testid="concept-inspector"]');
    expect(inspector?.textContent).toContain(
      "Ainda não consolidado — abra a aula para praticar e gerar seu card de domínio."
    );

    const closeBtn = m.container.querySelector<HTMLButtonElement>(
      'button[aria-label="Fechar inspetor"]'
    );
    expect(closeBtn).not.toBeNull();
    await act(async () => {
      closeBtn?.click();
    });
    expect(m.container.querySelector('[data-testid="concept-inspector"]')).toBeNull();
  });

  it("filtra por busca textual e alterna entre Grade Visual, Grafo SVG e Lista", async () => {
    mockGetKnowledgeGraph.mockResolvedValue(rustGraph);
    const m = await mount(
      <KnowledgeGraphPanel
        slug="rust-ownership"
        activeItemId={null}
        cheatsheet={rustCheatsheet}
        onSelectStep={vi.fn()}
        onToast={vi.fn()}
      />
    );
    mounted.push(m);

    const searchInput = m.container.querySelector<HTMLInputElement>(
      'input[aria-label="Filtrar conceitos ou subtópicos"]'
    );
    expect(searchInput).not.toBeNull();

    await act(async () => {
      setInputValue(searchInput!, "E0382");
    });

    const grid = m.container.querySelector('[data-testid="skill-grid"]');
    expect(grid?.textContent).toContain("Move semantics");
    expect(grid?.textContent).not.toContain("Borrowing e Referências");

    await act(async () => {
      setInputValue(searchInput!, "");
    });

    await act(async () => {
      findButton(m.container, "Grafo SVG").click();
    });
    expect(m.container.querySelector("svg")).not.toBeNull();

    await act(async () => {
      findButton(m.container, "Lista").click();
    });
    expect(m.container.textContent).toContain(
      "Atribuir um valor Heap move o dono e invalida a variável original."
    );
  });
});
