// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RoadmapSidebar } from "./RoadmapSidebar";
import type { StudyDetail } from "../types/contracts";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

function makeStudy(overrides?: Partial<StudyDetail>): StudyDetail {
  return {
    slug: "test-study",
    title: "Estudo de Teste",
    kind: "free_topic",
    source_path: "",
    ai_stage: "explaining",
    active_item_id: "01-fundamentos",
    active_subitem_id: "sub-1-2",
    progression_mode: "linear_strict",
    roadmap_items: [
      {
        id: "01-fundamentos",
        title: "01 · Fundamentos",
        status: "studying",
        files: [],
        subitems: [
          {
            id: "sub-1-1",
            title: "1.1 · Conceito inicial",
            status: "mastered",
            lock_state: "mastered",
          },
          {
            id: "sub-1-2",
            title: "1.2 · Prática guiada",
            status: "studying",
            lock_state: "in_progress",
          },
          {
            id: "sub-1-3",
            title: "1.3 · Desafio final",
            status: "not_seen",
            lock_state: "locked",
            lock_reason: "Conclua 1.2 para desbloquear 1.3",
          },
        ],
      },
    ],
    roadmap_md: "",
    memory_md: "",
    notes_md: "",
    sessions: [],
    ...overrides,
  };
}

function renderSidebar(props: Partial<React.ComponentProps<typeof RoadmapSidebar>> = {}) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  const study = props.study ?? makeStudy();

  const defaultProps: React.ComponentProps<typeof RoadmapSidebar> = {
    study,
    activeItem: study.roadmap_items[0],
    activeFile: null,
    collapsed: false,
    editingRoadmap: false,
    roadmapDraft: "",
    expandedSteps: { "01-fundamentos": true },
    generatingSubguideFor: null,
    isStreaming: false,
    onToggleCollapse: vi.fn(),
    onToggleEditRoadmap: vi.fn(),
    onChangeRoadmapDraft: vi.fn(),
    onSaveRoadmap: vi.fn(),
    onCancelEditRoadmap: vi.fn(),
    onToggleStepExpand: vi.fn(),
    onSelectItem: vi.fn(),
    onOpenStepNotebook: vi.fn(),
    onSelectSubitem: vi.fn(),
    onOpenReview: vi.fn(),
    onLockedClick: vi.fn(),
    onToggleProgressionMode: vi.fn(),
    onPlacementPass: vi.fn(),
    onCreateSubguide: vi.fn(),
    onOpenSourceFile: vi.fn(),
    onRequestRoadmapProposal: vi.fn(),
    ...props,
  };

  act(() => {
    root.render(<RoadmapSidebar {...defaultProps} />);
  });

  return { container, root, props: defaultProps };
}

describe("RoadmapSidebar", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renderiza subtópico bloqueado com aria-disabled='true', tooltip lock_reason e não dispara onSelectSubitem", async () => {
    const onSelectSubitem = vi.fn();
    const onLockedClick = vi.fn();
    const { container } = renderSidebar({ onSelectSubitem, onLockedClick });

    const lockedBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.subitem-title")
    ).find((b) => b.textContent?.includes("Desafio final"));

    expect(lockedBtn).toBeDefined();
    expect(lockedBtn!.getAttribute("aria-disabled")).toBe("true");
    expect(lockedBtn!.getAttribute("title")).toBe("Conclua 1.2 para desbloquear 1.3");

    await act(async () => {
      lockedBtn!.click();
    });

    expect(onSelectSubitem).not.toHaveBeenCalled();
    expect(onLockedClick).toHaveBeenCalledTimes(1);
    expect(onLockedClick.mock.calls[0][2]).toBe("Conclua 1.2 para desbloquear 1.3");
  });

  it("dispara onSelectSubitem ao clicar em subtópico available ou in_progress", async () => {
    const onSelectSubitem = vi.fn();
    const { container } = renderSidebar({ onSelectSubitem });

    const activeBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.subitem-title")
    ).find((b) => b.textContent?.includes("Prática guiada"));

    expect(activeBtn).toBeDefined();
    await act(async () => {
      activeBtn!.click();
    });

    expect(onSelectSubitem).toHaveBeenCalledTimes(1);
    expect(onSelectSubitem.mock.calls[0][1].id).toBe("sub-1-2");
  });

  it("dispara onSelectSubitem (chat) ao clicar em subtópico mastered e onOpenReview no ícone de caderno", async () => {
    const onOpenReview = vi.fn();
    const onSelectSubitem = vi.fn();
    const { container } = renderSidebar({ onOpenReview, onSelectSubitem });

    const masteredBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.subitem-title")
    ).find((b) => b.textContent?.includes("Conceito inicial"));

    expect(masteredBtn).toBeDefined();
    await act(async () => {
      masteredBtn!.click();
    });

    expect(onSelectSubitem).toHaveBeenCalledTimes(1);
    expect(onSelectSubitem.mock.calls[0][1].id).toBe("sub-1-1");
    expect(onOpenReview).not.toHaveBeenCalled();

    const notebookBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Abrir Caderno de Conceito inicial"]'
    );
    expect(notebookBtn).not.toBeNull();
    await act(async () => {
      notebookBtn!.click();
    });

    expect(onOpenReview).toHaveBeenCalledTimes(1);
    expect(onOpenReview.mock.calls[0][1].id).toBe("sub-1-1");
  });

  it("remove numeração duplicada em módulos e subtópicos ('01 ·' e '1.1 ·')", () => {
    const { container } = renderSidebar();
    const text = container.textContent ?? "";

    expect(text).not.toContain("01 01");
    expect(text).not.toContain("1.1 1.1");
    expect(text).not.toContain("1.2 1.2");
    expect(text).not.toContain("1.3 1.3");
    expect(text).toContain("Conceito inicial");
    expect(text).toContain("Fundamentos");
  });

  it("chama onToggleProgressionMode('free') ao clicar em 'Modo livre'", async () => {
    const onToggleProgressionMode = vi.fn();
    const { container } = renderSidebar({ onToggleProgressionMode });

    const freeBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.hi-mode-btn")
    ).find((b) => b.textContent?.trim() === "Modo livre");

    expect(freeBtn).toBeDefined();
    await act(async () => {
      freeBtn!.click();
    });

    expect(onToggleProgressionMode).toHaveBeenCalledWith("free");
  });

  it("exige confirmação em 2 passos para 'Já domino isso' antes de disparar onPlacementPass", async () => {
    const onPlacementPass = vi.fn();
    const onPlacementQuiz = vi.fn();
    const { container } = renderSidebar({ onPlacementPass, onPlacementQuiz });

    const placementBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.hi-placement-btn")
    ).find((b) => b.textContent?.trim() === "Já domino isso");
    expect(placementBtn).toBeDefined();

    // 1o clique abre confirmação inline sem chamar onPlacementPass
    await act(async () => {
      placementBtn!.click();
    });
    expect(onPlacementPass).not.toHaveBeenCalled();
    expect(container.querySelector(".hi-placement-confirm")).not.toBeNull();

    // Cancelar fecha sem chamar onPlacementPass
    const cancelBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".hi-placement-confirm button")
    ).find((b) => b.textContent?.trim() === "Cancelar");
    await act(async () => {
      cancelBtn!.click();
    });
    expect(onPlacementPass).not.toHaveBeenCalled();
    expect(container.querySelector(".hi-placement-confirm")).toBeNull();

    // Reabre e clica em Confirmar domínio -> dispara onPlacementPass
    const placementBtnAgain = Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.hi-placement-btn")
    ).find((b) => b.textContent?.trim() === "Já domino isso");
    await act(async () => {
      placementBtnAgain!.click();
    });
    const confirmBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>(".hi-placement-confirm button")
    ).find((b) => b.textContent?.trim() === "Confirmar domínio");
    await act(async () => {
      confirmBtn!.click();
    });
    expect(onPlacementPass).toHaveBeenCalledTimes(1);
    expect(onPlacementPass.mock.calls[0][1].id).toBe("sub-1-2");
  });
});
