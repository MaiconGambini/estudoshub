// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QuizCard } from "./QuizCard";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

describe("QuizCard", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("seleciona opção sem enviar e só dispara onAnswerQuiz ao clicar em Confirmar resposta com thinkingDraft", async () => {
    const onAnswerQuiz = vi.fn();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <QuizCard
          block={{
            type: "quiz",
            id: "quiz-1",
            question: "O que acontece com `let count = 0; count = count + 1;`?",
            options: [
              { key: "A", text: "Compila normalmente" },
              { key: "B", text: "Erro de compilação por imutabilidade" },
            ],
            answer: "B",
            explanation: "Variáveis são imutáveis por padrão em Rust.",
          }}
          onAnswerQuiz={onAnswerQuiz}
        />
      );
    });

    const toggleBtn = container.querySelector<HTMLButtonElement>(".thinking-toggle");
    expect(toggleBtn).not.toBeNull();
    await act(async () => {
      toggleBtn!.click();
    });

    const textarea = container.querySelector<HTMLTextAreaElement>("textarea");
    expect(textarea).not.toBeNull();
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLTextAreaElement.prototype,
        "value"
      )?.set;
      setter?.call(textarea, "chutei porque ainda nao vi let");
      textarea!.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(localStorage.getItem("extudos:quiz:quiz-1")).toBe("chutei porque ainda nao vi let");

    const optionButtons = container.querySelectorAll<HTMLButtonElement>("button.opt");
    expect(optionButtons).toHaveLength(2);
    await act(async () => {
      optionButtons[0].click();
    });

    // Clicar apenas seleciona; não dispara onAnswerQuiz ainda
    expect(onAnswerQuiz).not.toHaveBeenCalled();
    expect(optionButtons[0].className).toContain("selected");

    const confirmBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Confirmar resposta")
    );
    expect(confirmBtn).toBeDefined();
    await act(async () => {
      confirmBtn!.click();
    });

    expect(onAnswerQuiz).toHaveBeenCalledTimes(1);
    expect(onAnswerQuiz).toHaveBeenCalledWith({
      question: "O que acontece com `let count = 0; count = count + 1;`?",
      selectedKey: "A",
      selectedText: "Compila normalmente",
      correctKey: "B",
      isCorrect: false,
      thinkingDraft: "chutei porque ainda nao vi let",
    });
    expect(container.textContent).toContain("Resposta enviada ao tutor");
    expect(container.querySelector(".qa-foot")).toBeNull();

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it("oferece retry com dica quando erra na 1a tentativa e ha nudge, antes de revelar gabarito", async () => {
    const onAnswerQuiz = vi.fn();
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <QuizCard
          block={{
            type: "quiz",
            id: "quiz-retry",
            question: "Qual palavra-chave permite mutabilidade em Rust?",
            options: [
              { key: "A", text: "var" },
              { key: "B", text: "mut" },
            ],
            answer: "B",
            explanation: "`let mut` declara uma ligação mutável.",
            nudge: "Pense na abreviação de mutable.",
          }}
          onAnswerQuiz={onAnswerQuiz}
        />
      );
    });

    const optionButtons = container.querySelectorAll<HTMLButtonElement>("button.opt");
    await act(async () => {
      optionButtons[0].click();
    });

    const confirmBtn1 = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Confirmar resposta")
    );
    await act(async () => {
      confirmBtn1!.click();
    });

    // Não chamou onAnswerQuiz ainda; mostrou dica + Tentar novamente + Ver resposta e continuar
    expect(onAnswerQuiz).not.toHaveBeenCalled();
    expect(container.textContent).toContain("Pense na abreviação de mutable.");
    expect(container.textContent).toContain("Tentar novamente");
    expect(container.textContent).toContain("Ver resposta e continuar");

    const retryBtn = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Tentar novamente")
    );
    await act(async () => {
      retryBtn!.click();
    });

    // Seleciona a correta na 2a tentativa e confirma
    const optionButtons2 = container.querySelectorAll<HTMLButtonElement>("button.opt");
    await act(async () => {
      optionButtons2[1].click();
    });
    const confirmBtn2 = Array.from(container.querySelectorAll<HTMLButtonElement>("button")).find(
      (b) => b.textContent?.includes("Confirmar resposta")
    );
    await act(async () => {
      confirmBtn2!.click();
    });

    expect(onAnswerQuiz).toHaveBeenCalledTimes(1);
    expect(onAnswerQuiz).toHaveBeenCalledWith(
      expect.objectContaining({
        selectedKey: "B",
        isCorrect: true,
      })
    );
    expect(container.textContent).toContain("Correto.");

    await act(async () => {
      root.unmount();
    });
    container.remove();
  });
});
