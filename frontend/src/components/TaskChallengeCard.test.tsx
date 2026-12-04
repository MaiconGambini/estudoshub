// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TaskChallengeCard } from "./TaskChallengeCard";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

describe("TaskChallengeCard", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("permite editar codigo, rodar via onRunCode, pedir dica em camadas e enviar v1 e revisao v2", async () => {
    const onRunCode = vi.fn().mockResolvedValue({
      executed: true,
      language: "python",
      passed_all: true,
      stdout: "5\n",
      stderr: "",
      exit_code: 0,
      timed_out: false,
      duration_ms: 14,
      test_results: [],
    });
    const onSubmitTask = vi.fn();

    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <TaskChallengeCard
          block={{
            type: "task",
            id: "task-0",
            taskId: "t-py-1",
            kind: "code_full",
            title: "Soma simples",
            language: "python",
            prompt: "Implemente `soma(a, b)`.",
            starterCode: "def soma(a, b):\n  return 0",
            hints: ["Use o operador +.", "Retorne a + b."],
          }}
          runnerCapabilities={[{ language: "python", available: true }]}
          onRunCode={onRunCode}
          onSubmitTask={onSubmitTask}
        />
      );
    });

    const editor = container.querySelector<HTMLTextAreaElement>('textarea[aria-label="Editor de código"]');
    expect(editor).not.toBeNull();

    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLTextAreaElement.prototype,
        "value"
      )?.set;
      setter?.call(editor, "def soma(a, b):\n  return a + b\nprint(soma(2, 3))");
      editor!.dispatchEvent(new Event("input", { bubbles: true }));
    });

    const runBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Rodar código")
    );
    expect(runBtn).toBeDefined();
    await act(async () => {
      runBtn!.click();
    });

    expect(onRunCode).toHaveBeenCalledWith({
      language: "python",
      code: "def soma(a, b):\n  return a + b\nprint(soma(2, 3))",
    });
    expect(container.textContent).toContain("Executado com sucesso");

    const hintBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Dica (0/2)")
    );
    expect(hintBtn).toBeDefined();
    await act(async () => {
      hintBtn!.click();
    });
    expect(container.textContent).toContain("Use o operador +.");
    expect(container.textContent).toContain("Dica (1/2)");

    const submitBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Enviar tentativa")
    );
    await act(async () => {
      submitBtn!.click();
    });

    expect(onSubmitTask).toHaveBeenCalledWith(
      expect.objectContaining({
        taskId: "t-py-1",
        taskKind: "code_full",
        revisionNumber: 1,
        hintsUsed: 1,
        runnerPassed: true,
      })
    );

    const reviseBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Revisar e enviar v2")
    );
    expect(reviseBtn).toBeDefined();
    await act(async () => {
      reviseBtn!.click();
    });

    const submitV2Btn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Enviar revisão v2")
    );
    await act(async () => {
      submitV2Btn!.click();
    });

    expect(onSubmitTask).toHaveBeenCalledTimes(2);
    expect(onSubmitTask).toHaveBeenLastCalledWith(
      expect.objectContaining({
        revisionNumber: 2,
      })
    );

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it("reordena blocos parsons e submete a sequencia montada", async () => {
    const onSubmitTask = vi.fn();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <TaskChallengeCard
          block={{
            type: "task",
            id: "task-1",
            taskId: "t-parsons-1",
            kind: "parsons",
            prompt: "Ordene as linhas da função.",
            blocks: ["let mut x = 1;", "x += 2;", "x"],
          }}
          onSubmitTask={onSubmitTask}
        />
      );
    });

    const beforeItems = Array.from(container.querySelectorAll(".parsons-item span:first-child")).map(
      (el) => el.textContent
    );
    expect(beforeItems).toHaveLength(3);

    const moveDownFirst = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Mover bloco 1 para baixo"]'
    );
    await act(async () => {
      moveDownFirst!.click();
    });

    const afterItems = Array.from(container.querySelectorAll(".parsons-item span:first-child")).map(
      (el) => el.textContent
    );
    expect(afterItems[0]).toBe(beforeItems[1]);
    expect(afterItems[1]).toBe(beforeItems[0]);

    const submitBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Enviar tentativa")
    );
    await act(async () => {
      submitBtn!.click();
    });

    expect(onSubmitTask).toHaveBeenCalledWith(
      expect.objectContaining({
        taskId: "t-parsons-1",
        taskKind: "parsons",
        responseText: afterItems.join("\n"),
      })
    );

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it("abre o Modo Foco e fecha com a tecla Escape", async () => {
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <TaskChallengeCard
          block={{
            type: "task",
            id: "task-2",
            taskId: "t-focus-1",
            kind: "debug_drill",
            language: "rust",
            prompt: "Corrija o empréstimo mutável.",
            starterCode: "fn main() {}",
          }}
        />
      );
    });

    const focusBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Modo Foco")
    );
    expect(focusBtn).toBeDefined();
    await act(async () => {
      focusBtn!.click();
    });

    expect(container.querySelector('[role="dialog"][aria-label="Modo Foco"]')).not.toBeNull();

    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });

    expect(container.querySelector('[role="dialog"][aria-label="Modo Foco"]')).toBeNull();

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });
});
