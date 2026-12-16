// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ChallengeProblem,
  ChallengeRunResponse,
  ChallengeTestCase,
  CodeTestResult,
  ModuleChallengeSet,
  UnlockedSubitemInfo,
} from "../types/contracts";

vi.mock("../lib/apiClient", () => ({
  getModuleChallenge: vi.fn(),
  generateModuleChallenge: vi.fn(),
  runChallengeProblem: vi.fn(),
  revealChallengeHint: vi.fn(),
  saveChallengeDraft: vi.fn(),
  skipModuleChallenge: vi.fn(),
}));

import {
  generateModuleChallenge,
  getModuleChallenge,
  revealChallengeHint,
  runChallengeProblem,
  saveChallengeDraft,
  skipModuleChallenge,
} from "../lib/apiClient";
import { ModuleChallengeArena } from "./ModuleChallengeArena";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const VISIBLE_CASES: ChallengeTestCase[] = [
  {
    id: "c1",
    name: "case-1",
    input_display: "1",
    expected_display: "2",
    stdin: "1",
    expected_stdout: "2",
    hidden: false,
  },
  {
    id: "c2",
    name: "case-2",
    input_display: "2",
    expected_display: "4",
    stdin: "2",
    expected_stdout: "4",
    hidden: false,
  },
];

const HIDDEN_CASE: ChallengeTestCase = {
  id: "h1",
  name: "hidden-1",
  input_display: "3",
  expected_display: "6",
  stdin: "3",
  expected_stdout: "6",
  hidden: true,
};

function makeProblem(
  difficulty: ChallengeProblem["difficulty"],
  status: ChallengeProblem["status"],
  overrides: Partial<ChallengeProblem> = {}
): ChallengeProblem {
  return {
    id: `p-${difficulty}`,
    difficulty,
    title: `Desafio ${difficulty}`,
    statement: `Enunciado do desafio ${difficulty}.`,
    examples: [{ input: "1", output: "2", explanation: "O dobro de 1." }],
    constraints: ["n >= 1"],
    hints: ["Dica curta", "Dica longa"],
    language: "python",
    starter_code: `# ${difficulty}`,
    test_cases: [...VISIBLE_CASES, HIDDEN_CASE],
    status,
    user_code: "",
    hints_revealed: 0,
    attempts: [],
    ...overrides,
  };
}

function makeSet(overrides: Partial<ModuleChallengeSet> = {}): ModuleChallengeSet {
  return {
    study_slug: "estudo",
    item_id: "mod-1",
    item_title: "Fundamentos",
    language: "python",
    status: "available",
    skipped: false,
    problems: [
      makeProblem("easy", "available"),
      makeProblem("medium", "locked"),
      makeProblem("hard", "locked"),
    ],
    ...overrides,
  };
}

function makeRunResult(
  set: ModuleChallengeSet,
  opts: {
    passedAll: boolean;
    passedCount: number;
    aiFeedback?: string;
    stderr?: string;
    unlockedNext?: UnlockedSubitemInfo | null;
  }
): ChallengeRunResponse {
  const results: CodeTestResult[] = [
    {
      name: "case-1",
      passed: true,
      stdout: "2",
      stderr: "",
      expected_stdout: "2",
      timed_out: false,
    },
    {
      name: "case-2",
      passed: opts.passedCount >= 2,
      stdout: "",
      stderr: "",
      expected_stdout: "4",
      timed_out: false,
    },
    {
      name: "hidden-1",
      passed: opts.passedAll,
      stdout: "",
      stderr: "",
      expected_stdout: "6",
      timed_out: false,
    },
  ];
  return {
    mode: "submit",
    executed: true,
    passed_all: opts.passedAll,
    passed_count: opts.passedCount,
    total_count: 3,
    hidden_failed: opts.passedAll ? 0 : 1,
    stdout: "",
    stderr: opts.stderr ?? "",
    timed_out: false,
    duration_ms: 12,
    test_results: results,
    ai_feedback: opts.aiFeedback ?? "",
    problem_status: opts.passedAll ? "solved" : "available",
    challenge_status: "in_progress",
    unlocked_next_difficulty: null,
    unlocked_next_module: opts.unlockedNext ?? null,
    challenge_set: set,
  };
}

async function renderArena(
  props: Partial<React.ComponentProps<typeof ModuleChallengeArena>> = {}
) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);

  await act(async () => {
    root.render(
      <ModuleChallengeArena
        slug="estudo"
        itemId="mod-1"
        itemTitle="Fundamentos"
        moduleNumber={3}
        onBackToChat={vi.fn()}
        {...props}
      />
    );
  });
  await act(async () => {});

  return { container, root };
}

function findButton(container: HTMLElement, text: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll("button")).find((b) =>
    (b.textContent ?? "").includes(text)
  );
  if (!button) throw new Error(`Botão não encontrado: ${text}`);
  return button;
}

function difficultyPills(container: HTMLElement): HTMLButtonElement[] {
  return Array.from(container.querySelectorAll<HTMLButtonElement>(".arena-diff-pill"));
}

describe("ModuleChallengeArena", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    vi.clearAllMocks();
    vi.mocked(getModuleChallenge).mockResolvedValue(null);
    vi.mocked(generateModuleChallenge).mockResolvedValue(makeSet());
    vi.mocked(saveChallengeDraft).mockResolvedValue(makeSet());
  });

  it("gera os desafios ao abrir e mantém o stepper sequencial: Easy ativo, Medium/Hard travados", async () => {
    const { container } = await renderArena();

    expect(getModuleChallenge).toHaveBeenCalledWith("estudo", "mod-1");
    expect(generateModuleChallenge).toHaveBeenCalledWith("estudo", "mod-1");

    const pills = difficultyPills(container);
    expect(pills).toHaveLength(3);
    expect(pills[0].getAttribute("aria-selected")).toBe("true");
    expect(pills[1].getAttribute("aria-disabled")).toBe("true");
    expect(pills[1].disabled).toBe(true);
    expect(pills[2].getAttribute("aria-disabled")).toBe("true");
    expect(pills[2].disabled).toBe(true);

    // Easy é o problema ativo por padrão.
    expect(container.textContent).toContain("Desafio easy");
    expect(container.textContent).toContain("Desafio do Módulo · 03");
  });

  it("executa apenas os casos visíveis no Rodar e mostra o resultado", async () => {
    vi.mocked(runChallengeProblem).mockResolvedValue(
      makeRunResult(makeSet(), { passedAll: true, passedCount: 3 })
    );

    const { container } = await renderArena();
    const runBtn = findButton(container, "Rodar");

    await act(async () => {
      runBtn.click();
    });

    expect(runChallengeProblem).toHaveBeenCalledWith("estudo", "mod-1", "p-easy", {
      code: "# easy",
      mode: "run",
    });

    const resultTab = findButton(container, "Resultado");
    expect(resultTab.className).toContain("is-active");
    expect(container.textContent).toContain("✓ Aceito");
    expect(container.textContent).toContain("3/3 testes");
    // Casos ocultos são rotulados explicitamente no painel de resultado.
    expect(container.textContent).toContain("Caso oculto 1");
  });

  it("ao falhar no Submeter troca para a aba Tutor IA com o feedback da IA", async () => {
    const failedSet = makeSet({
      problems: [
        makeProblem("easy", "available", {
          hints_revealed: 0,
          attempts: [
            {
              attempt_number: 1,
              submitted_at: "2026-12-10T12:00:00Z",
              code: "# easy",
              passed_all: false,
              passed_count: 2,
              total_count: 3,
              stdout: "",
              stderr: "Traceback (most recent call last)",
              ai_feedback: "Revise o caso de borda: entrada 0.",
              test_results: [],
            },
          ],
        }),
        makeProblem("medium", "locked"),
        makeProblem("hard", "locked"),
      ],
    });
    vi.mocked(runChallengeProblem).mockResolvedValue(
      makeRunResult(failedSet, {
        passedAll: false,
        passedCount: 2,
        stderr: "Traceback (most recent call last)",
        aiFeedback: "Revise o caso de borda: entrada 0.",
      })
    );

    const { container } = await renderArena();
    const submitBtn = findButton(container, "Submeter");

    await act(async () => {
      submitBtn.click();
    });

    expect(runChallengeProblem).toHaveBeenCalledWith("estudo", "mod-1", "p-easy", {
      code: "# easy",
      mode: "submit",
    });

    const tutorTab = findButton(container, "Tutor IA (1)");
    expect(tutorTab.className).toContain("is-active");
    expect(container.textContent).toContain("Revise o caso de borda");
    expect(container.textContent).toContain("2/3 testes");
    expect(container.textContent).toContain("✗ Falhou");
  });

  it("ao passar o Easy libera o Medium no stepper e oferece o próximo desafio", async () => {
    const passedSet = makeSet({
      problems: [
        makeProblem("easy", "solved"),
        makeProblem("medium", "available"),
        makeProblem("hard", "locked"),
      ],
    });
    vi.mocked(runChallengeProblem).mockResolvedValue(
      makeRunResult(passedSet, { passedAll: true, passedCount: 3 })
    );

    const { container } = await renderArena();
    await act(async () => {
      findButton(container, "Submeter").click();
    });

    const pills = difficultyPills(container);
    expect(pills[1].disabled).toBe(false);
    expect(pills[1].getAttribute("aria-disabled")).toBeNull();
    expect(pills[2].disabled).toBe(true);

    const nextCta = findButton(container, "Próximo desafio: Medium");
    await act(async () => {
      nextCta.click();
    });

    expect(difficultyPills(container)[1].getAttribute("aria-selected")).toBe("true");
    expect(container.textContent).toContain("Desafio medium");
  });

  it("revela dicas uma por vez e atualiza o contador", async () => {
    const baseSet = makeSet({
      problems: [
        makeProblem("easy", "available", {
          hints: ["Comece pelo caso base.", "Dica longa"],
        }),
        makeProblem("medium", "locked"),
        makeProblem("hard", "locked"),
      ],
    });
    vi.mocked(generateModuleChallenge).mockResolvedValue(baseSet);
    vi.mocked(revealChallengeHint).mockResolvedValue({
      problem_id: "p-easy",
      hints_revealed: 1,
      hint_text: "Comece pelo caso base.",
      total_hints: 2,
    });

    const { container } = await renderArena();

    await act(async () => {
      findButton(container, "Dicas (0/2)").click();
    });

    await act(async () => {
      findButton(container, "Revelar próxima dica (0/2)").click();
    });

    expect(revealChallengeHint).toHaveBeenCalledWith("estudo", "mod-1", "p-easy");
    expect(container.textContent).toContain("Dica 1");
    expect(container.textContent).toContain("Comece pelo caso base.");
    expect(container.textContent).toContain("Revelar próxima dica (1/2)");
  });

  it("pula o desafio somente após confirmação em 2 passos e expõe o próximo módulo", async () => {
    const skippedSet = makeSet({ status: "skipped", skipped: true });
    const unlocked: UnlockedSubitemInfo = {
      id: "sub-2-1",
      title: "Módulo 02",
      item_id: "mod-2",
    };
    vi.mocked(skipModuleChallenge).mockResolvedValue({
      challenge_set: skippedSet,
      unlocked_next_module: unlocked,
    });
    const onSkipChallenge = vi.fn();

    const { container } = await renderArena({ onSkipChallenge });

    await act(async () => {
      findButton(container, "Pular desafio").click();
    });
    expect(skipModuleChallenge).not.toHaveBeenCalled();
    expect(findButton(container, "Confirmar pular")).toBeTruthy();

    await act(async () => {
      findButton(container, "Confirmar pular").click();
    });

    expect(skipModuleChallenge).toHaveBeenCalledWith("estudo", "mod-1");
    expect(container.textContent).toContain("Desafio do módulo pulado");
    expect(container.textContent).toContain("Próximo módulo liberado: Módulo 02");

    await act(async () => {
      findButton(container, "Avançar para Módulo 02").click();
    });
    expect(onSkipChallenge).toHaveBeenCalledWith(unlocked);
  });
});
