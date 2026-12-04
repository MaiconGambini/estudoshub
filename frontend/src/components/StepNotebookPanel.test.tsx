// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AttemptRecord, StepNotebook } from "../types/contracts";

vi.mock("../lib/apiClient", () => ({
  getStepNotebook: vi.fn(),
  listAttempts: vi.fn(),
  observeMemory: vi.fn(),
  saveStepNotebook: vi.fn(),
}));

import { getStepNotebook, listAttempts } from "../lib/apiClient";
import { StepNotebookPanel } from "./StepNotebookPanel";

const mockedGetStepNotebook = vi.mocked(getStepNotebook);
const mockedListAttempts = vi.mocked(listAttempts);

function makeAttempt(n: number, outcome: AttemptRecord["outcome"] = "correct"): AttemptRecord {
  return {
    id: `att-${n}`,
    study_slug: "rust-basics",
    item_id: "01-base",
    task_id: `task-${n}`,
    task_kind: "code_full",
    prompt_summary: `Desafio numero ${n}`,
    response_text: `fn sol_${n}() -> i32 { ${n} }`,
    thinking_draft: "",
    revision_number: 1,
    hints_used: 0,
    outcome,
    rubric_results: [
      { criterion: `Criterio ${n}`, met: outcome === "correct", note: outcome === "correct" ? "" : `Faltou ${n}` },
    ],
    created_at: `2026-12-04T10:${String(n).padStart(2, "0")}:00Z`,
  };
}

describe("StepNotebookPanel", () => {
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    container?.remove();
    container = null;
    vi.clearAllMocks();
  });

  it("exibe as 12 tentativas mais recentes em ordem newest-first quando ha mais de 12", async () => {
    const notebook: StepNotebook = {
      item_id: "01-base",
      title: "01 · Base do Rust",
      status: "practicing",
      status_origin: "observed",
      file_path: "data/studies/rust-basics/steps/01-base.md",
      content_md: "# Passo: 01 · Base do Rust\n\n## Conceitos Aprendidos\n- Ownership\n",
      evidence_count: 15,
      updated_at: "2026-12-04T10:20:00Z",
    };

    // Backend list_attempts retorna mais recente primeiro: [15, 14, ..., 1]
    const newestFirst = Array.from({ length: 15 }, (_, idx) =>
      makeAttempt(15 - idx, idx === 0 ? "partial" : "correct")
    );

    mockedGetStepNotebook.mockResolvedValueOnce(notebook);
    mockedListAttempts.mockResolvedValueOnce(newestFirst);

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

    const summaries = Array.from(container.querySelectorAll(".attempt-summary")).map(
      (el) => el.textContent?.trim()
    );
    expect(summaries).toHaveLength(12);
    expect(summaries[0]).toBe("Desafio numero 15");
    expect(summaries[11]).toBe("Desafio numero 4");
    expect(summaries).not.toContain("Desafio numero 1");
    expect(summaries).not.toContain("Desafio numero 2");
    expect(summaries).not.toContain("Desafio numero 3");

    // Detalhes da tentativa mais recente incluem rubrica e código enviado
    expect(container.textContent).toContain("fn sol_15() -> i32 { 15 }");
    expect(container.textContent).toContain("Faltou 15");

    await act(async () => {
      root.unmount();
    });
  });
});
