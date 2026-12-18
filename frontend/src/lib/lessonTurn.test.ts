import { describe, expect, it } from "vitest";
import type { ChatMessage } from "../types/contracts";
import { shouldShowLessonNextChips } from "./lessonTurn";

function msg(role: ChatMessage["role"], content: string, id = `${role}-${Math.random()}`): ChatMessage {
  return { id, role, content, created_at: "2026-01-01T00:00:00Z" };
}

describe("shouldShowLessonNextChips", () => {
  it("retorna false sem mensagens", () => {
    expect(shouldShowLessonNextChips([])).toBe(false);
  });

  it("retorna false quando só há mensagens do usuário", () => {
    expect(shouldShowLessonNextChips([msg("user", "Oi, me explica atenção")])).toBe(false);
  });

  it("retorna true para aula visual com prosa, Mermaid e code fences", () => {
    const lesson = [
      "# Atenção",
      "",
      "Modelo mental: **Q, K, V**.",
      "",
      "```mermaid",
      "flowchart LR",
      "  A[Token] --> B[Softmax]",
      "```",
      "",
      "```python",
      "# exemplo dentro de fence que menciona :::quiz",
      ":::quiz",
      "question: isso é só um exemplo em string?",
      ":::",
      "```",
      "",
      "Armadilha: esquecer o scaling.",
    ].join("\n");
    expect(shouldShowLessonNextChips([msg("user", "Me explica"), msg("assistant", lesson)])).toBe(
      true
    );
  });

  it("retorna false quando a última resposta tem :::quiz real", () => {
    const md = [
      "Vamos testar.",
      "",
      ":::quiz",
      "question: Quanto é 2+2?",
      "options:",
      "  - A: 4",
      "  - B: 5",
      "answer: A",
      ":::",
    ].join("\n");
    expect(shouldShowLessonNextChips([msg("assistant", md)])).toBe(false);
  });

  it("retorna false quando a última resposta tem :::task real", () => {
    const md = [
      "Sua vez.",
      "",
      ":::task",
      "id: t1",
      "kind: short_answer",
      "prompt: Explique o que é atenção.",
      ":::",
    ].join("\n");
    expect(shouldShowLessonNextChips([msg("assistant", md)])).toBe(false);
  });

  it("retorna false quando a última resposta tem :::checkpoint real", () => {
    const md = [
      ":::checkpoint",
      "prompt: Explique com suas palavras.",
      ":::",
    ].join("\n");
    expect(shouldShowLessonNextChips([msg("assistant", md)])).toBe(false);
  });

  it("retorna false quando a última resposta tem :::takeaway", () => {
    const md = [
      "Fechando.",
      "",
      ":::takeaway",
      "concept: Atenção",
      "one_liner: Peso por relevância.",
      ":::",
    ].join("\n");
    expect(shouldShowLessonNextChips([msg("assistant", md)])).toBe(false);
  });

  it("retorna true para reexplicação após dúvida do usuário", () => {
    const messages = [
      msg("user", "Me explica"),
      msg(
        "assistant",
        ["# Aula", "", "```mermaid", "flowchart LR", "  A --> B", "```"].join("\n"),
        "a1"
      ),
      msg("user", "Não entendi o passo 2"),
      msg("assistant", "Pensa assim: o passo 2 só compara os scores antes do softmax.", "a2"),
    ];
    expect(shouldShowLessonNextChips(messages)).toBe(true);
  });

  it("considera apenas a última mensagem do assistente", () => {
    const messages = [
      msg("assistant", ":::checkpoint\nprompt: Explique.\n:::", "a1"),
      msg("user", "ok"),
      msg("assistant", "Boa! Outro exemplo prático com diagrama.", "a2"),
    ];
    expect(shouldShowLessonNextChips(messages)).toBe(true);
  });
});
