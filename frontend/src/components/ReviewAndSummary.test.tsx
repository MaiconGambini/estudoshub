// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CheckpointBlock } from "../lib/markdownParser";
import type { TaskBlock } from "../lib/markdownParser";
import type { ReviewItem, ReviewQueueResponse, SessionSummaryResponse } from "../types/contracts";
import { getReviewQueue, getSessionSummary, snoozeReview } from "../lib/apiClient";
import { CheckpointCard } from "./CheckpointCard";
import { ReviewQueuePanel } from "./ReviewQueuePanel";
import { SessionSummaryModal } from "./SessionSummaryModal";
import { TaskChallengeCard } from "./TaskChallengeCard";

vi.mock("../lib/apiClient", () => ({
  getReviewQueue: vi.fn(),
  getSessionSummary: vi.fn(),
  snoozeReview: vi.fn(),
}));

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const dueItem: ReviewItem = {
  id: "review-due",
  study_slug: "study-1",
  item_id: "step-1",
  title: "Arrays",
  reason: "Erro anterior",
  interval_days: 1,
  ease: 2.3,
  repetitions: 0,
  due_at: "2000-01-01T00:00:00Z",
  last_reviewed_at: "",
  last_outcome: "incorrect",
};

const scheduledItem: ReviewItem = {
  ...dueItem,
  id: "review-scheduled",
  item_id: "step-2",
  title: "Árvores",
  due_at: "2999-01-01T00:00:00Z",
  last_outcome: "correct",
};

const initialQueue: ReviewQueueResponse = {
  due_count: 1,
  total_count: 2,
  items: [dueItem, scheduledItem],
};

const summary: SessionSummaryResponse = {
  study_slug: "study-1",
  total_attempts: 5,
  independent_correct: 2,
  assisted_or_partial: 1,
  incorrect_count: 2,
  mastered_steps: 1,
  due_reviews: 1,
  next_review_at: "2026-12-04T12:30:00Z",
  strong_topics: ["Arrays"],
  weak_topics: ["Árvores"],
  recommended_next_action: "Reforçar árvores.",
};

function mount(node: ReactNode): { container: HTMLDivElement; root: Root; unmount: () => Promise<void> } {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  act(() => root.render(node));
  return {
    container,
    root,
    unmount: async () => {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

function buttonByText(container: ParentNode, text: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
    (candidate) => candidate.textContent?.includes(text)
  );
  if (!button) throw new Error(`button not found: ${text}`);
  return button;
}

describe("v3 review and session summary", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    vi.mocked(getReviewQueue).mockResolvedValue(initialQueue);
    vi.mocked(snoozeReview).mockResolvedValue({
      due_count: 0,
      total_count: 2,
      items: [
        { ...dueItem, due_at: "2999-01-02T00:00:00Z" },
        scheduledItem,
      ],
    });
    vi.mocked(getSessionSummary).mockResolvedValue(summary);
  });

  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("separates due and scheduled reviews, starts practice, and snoozes due item by one day", async () => {
    const onStartReview = vi.fn();
    const onToast = vi.fn();
    const onQueueChange = vi.fn();
    const { container, unmount } = mount(
      <ReviewQueuePanel
        slug="study-1"
        queue={initialQueue}
        onStartReview={onStartReview}
        onToast={onToast}
        onQueueChange={onQueueChange}
      />
    );

    expect(container.textContent).toContain("Prontas para revisar (1)");
    expect(container.textContent).toContain("Agendadas (1)");
    const dueCard = container.querySelector('[aria-label="Revisão Arrays"]');
    const scheduledCard = container.querySelector('[aria-label="Revisão Árvores"]');
    expect(dueCard?.textContent).toContain("Pronta agora");
    expect(scheduledCard?.textContent).toContain("Prevista:");

    await act(async () => buttonByText(dueCard!, "Praticar revisão").click());
    expect(onStartReview).toHaveBeenCalledWith(dueItem);

    await act(async () => buttonByText(dueCard!, "Adiar +1d").click());
    expect(snoozeReview).toHaveBeenCalledWith("study-1", "review-due", { days: 1 });
    expect(onQueueChange).toHaveBeenCalledWith(
      expect.objectContaining({ due_count: 0, total_count: 2 })
    );
    expect(onToast).toHaveBeenCalledWith('Revisão "Arrays" adiada +1d');
    await unmount();
  });

  it("shows session KPIs and strengths/weaknesses, and closes on Escape", async () => {
    const onClose = vi.fn();
    const { container, unmount } = mount(
      <SessionSummaryModal slug="study-1" open onClose={onClose} />
    );
    await act(async () => Promise.resolve());

    expect(getSessionSummary).toHaveBeenCalledWith("study-1");
    expect(container.textContent).toContain("2Acertos independentes");
    expect(container.textContent).toContain("5 tentativas totais");
    expect(container.textContent).toContain("Arrays");
    expect(container.textContent).toContain("Árvores");
    expect(container.textContent).toContain("Reforçar árvores.");

    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(onClose).toHaveBeenCalledTimes(1);
    await unmount();
  });
});

describe("CheckpointCard v3", () => {
  const block: CheckpointBlock = {
    type: "checkpoint",
    id: "checkpoint-v3",
    prompt: "Explique a regra de ownership.",
    criteria: ["Identifica o dono", "Explica o move"],
  };

  beforeEach(() => localStorage.clear());
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("shows rubric, persists draft, and sends v1 plus an editable v2", async () => {
    const onSubmitAnswer = vi.fn();
    const { container, unmount } = mount(
      <CheckpointCard block={block} onSubmitAnswer={onSubmitAnswer} />
    );

    expect(container.textContent).toContain("Identifica o dono");
    expect(container.textContent).toContain("Explica o move");
    const answer = container.querySelector<HTMLTextAreaElement>("textarea");
    expect(answer).not.toBeNull();
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      setter?.call(answer, "O valor tem um dono");
      answer!.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const cpKey = Object.keys(localStorage).find((k) =>
      k.startsWith("extudos:v2:checkpoint:default:checkpoint-v3:")
    );
    expect(cpKey).toBeDefined();
    expect(localStorage.getItem(cpKey!)).toContain("O valor tem um dono");

    await act(async () => buttonByText(container, "Enviar explicação").click());
    expect(onSubmitAnswer).toHaveBeenCalledWith("O valor tem um dono", undefined, {
      prompt: "Explique a regra de ownership.",
      title: "Checkpoint",
      blockId: "checkpoint-v3",
      revisionNumber: 1,
    });
    await act(async () => buttonByText(container, "Revisar e enviar v2").click());
    expect(answer!.disabled).toBe(false);
    await act(async () => buttonByText(container, "Enviar revisão v2").click());
    expect(onSubmitAnswer).toHaveBeenCalledTimes(2);
    expect(onSubmitAnswer).toHaveBeenLastCalledWith("O valor tem um dono", undefined, {
      prompt: "Explique a regra de ownership.",
      title: "Checkpoint",
      blockId: "checkpoint-v3",
      revisionNumber: 2,
    });
    await unmount();
  });
});

describe("TaskChallengeCard runner evidence", () => {
  it("does not treat a zero exit code without assertions as a passed attempt", async () => {
    const block: TaskBlock = {
      type: "task",
      id: "task-1",
      taskId: "task-1",
      kind: "code_full",
      language: "python",
      prompt: "Implemente uma função.",
      starterCode: "pass",
    };
    const onSubmitTask = vi.fn();
    const { container, unmount } = mount(
      <TaskChallengeCard
        block={block}
        runnerCapabilities={[{ language: "python", available: true }]}
        onRunCode={async () => ({
          executed: true,
          language: "python",
          passed_all: null,
          stdout: "",
          stderr: "",
          exit_code: 0,
          timed_out: false,
          duration_ms: 1,
          test_results: [],
          error: null,
        })}
        onSubmitTask={onSubmitTask}
      />
    );
    await act(async () => buttonByText(container, "Rodar código").click());
    await act(async () => buttonByText(container, "Enviar tentativa").click());
    expect(onSubmitTask).toHaveBeenCalledWith(
      expect.objectContaining({ runnerPassed: undefined })
    );
    await unmount();
  });
  it("invalidates runner evidence when the code changes after execution", async () => {
    const block: TaskBlock = {
      type: "task",
      id: "task-stale",
      taskId: "task-stale",
      kind: "code_full",
      language: "python",
      prompt: "Implemente uma função.",
      starterCode: "print(1)",
    };
    const onSubmitTask = vi.fn();
    const { container, unmount } = mount(
      <TaskChallengeCard
        block={block}
        runnerCapabilities={[{ language: "python", available: true }]}
        onRunCode={async () => ({
          executed: true,
          language: "python",
          passed_all: true,
          stdout: "1",
          stderr: "",
          exit_code: 0,
          timed_out: false,
          duration_ms: 1,
          test_results: [{ name: "smoke", passed: true, stdout: "1", stderr: "", expected_stdout: "1", timed_out: false }],
          error: null,
        })}
        onSubmitTask={onSubmitTask}
      />
    );
    await act(async () => buttonByText(container, "Rodar código").click());
    const editor = container.querySelector<HTMLTextAreaElement>('textarea[aria-label="Editor de código"]');
    expect(editor).not.toBeNull();
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
      setter?.call(editor, "print(2)");
      editor!.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => buttonByText(container, "Enviar tentativa").click());
    expect(onSubmitTask).toHaveBeenCalledWith(
      expect.objectContaining({ responseText: "print(2)", runnerPassed: undefined })
    );
    await unmount();
  });
});
