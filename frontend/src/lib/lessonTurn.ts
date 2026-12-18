import type { ChatMessage } from "../types/contracts";
import { parseTutorMarkdown } from "./markdownParser";

const CLOSING_OR_EVALUATIVE_TYPES: Record<string, true> = {
  task: true,
  quiz: true,
  checkpoint: true,
  takeaway: true,
};

export function shouldShowLessonNextChips(messages: ChatMessage[]): boolean {
  let lastAssistant: ChatMessage | undefined;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === "assistant") {
      lastAssistant = messages[i];
      break;
    }
  }
  if (!lastAssistant) return false;

  const segments = parseTutorMarkdown(lastAssistant.content);
  return !segments.some((segment) => Boolean(CLOSING_OR_EVALUATIVE_TYPES[segment.type]));
}
