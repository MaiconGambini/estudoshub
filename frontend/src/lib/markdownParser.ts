import type { AttemptOutcome, TaskKind } from "../types/contracts";

export interface QuizOptionItem {
  key: string;
  text: string;
}

export interface QuizBlock {
  type: "quiz";
  id: string;
  question: string;
  options: QuizOptionItem[];
  answer: string;
  explanation?: string;
  nudge?: string;
}

export interface CheckpointBlock {
  type: "checkpoint";
  id: string;
  prompt: string;
  nudge?: string;
  criteria?: string[];
}

export interface TaskBlock {
  type: "task";
  id: string;
  taskId: string;
  kind: TaskKind;
  title?: string;
  language?: string;
  objective?: string;
  prompt: string;
  starterCode?: string;
  blocks?: string[];
  examples?: string[];
  constraints?: string[];
  criteria?: string[];
  hints?: string[];
}

export interface EvalBlock {
  type: "eval";
  id: string;
  taskId?: string;
  outcome: AttemptOutcome;
  criteriaMet: string[];
  criteriaMissing: string[];
  nextAction?: string;
  feedbackSummary?: string;
}

export interface NudgeBlock {
  type: "nudge";
  id: string;
  text: string;
}

export interface RoadmapProposalStep {
  title: string;
  subitems: string[];
}

export interface RoadmapProposalBlock {
  type: "roadmap";
  id: string;
  items: string[];
  steps?: RoadmapProposalStep[];
  rawMarkdown: string;
}

export interface PreferenceBlock {
  type: "preference";
  id: string;
  action: "add" | "remove" | "clear";
  rule: string;
}

export interface MarkdownSegment {
  type: "markdown";
  id: string;
  content: string;
}

export type ParsedSegment =
  | MarkdownSegment
  | QuizBlock
  | CheckpointBlock
  | NudgeBlock
  | RoadmapProposalBlock
  | TaskBlock
  | EvalBlock
  | PreferenceBlock;

const BLOCK_OPEN_RE = /^:::(quiz|checkpoint|nudge|roadmap|progress|task|eval|preference)\s*$/;
const BLOCK_CLOSE_RE = /^:::\s*$/;

const VALID_TASK_KINDS = new Set<TaskKind>([
  "quiz",
  "checkpoint",
  "code_full",
  "debug_drill",
  "parsons",
  "feynman_rubric",
  "language_output",
  "short_answer",
]);

const VALID_OUTCOMES = new Set<AttemptOutcome>([
  "pending",
  "correct",
  "partial",
  "incorrect",
]);

function unquoteScalar(value: string): string {
  const trimmed = value.trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"') && trimmed.length >= 2) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'") && trimmed.length >= 2)
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function parseKeyValues(bodyLines: string[]): Record<string, string | string[]> | null {
  const result: Record<string, string | string[]> = {};
  let currentKey: string | null = null;
  let inList = false;
  let inCodeFence = false;

  for (const rawLine of bodyLines) {
    const line = rawLine.replace(/\r$/, "");
    const trimmed = line.trim();

    if (inCodeFence) {
      if (currentKey && !inList && typeof result[currentKey] === "string") {
        result[currentKey] = `${result[currentKey]}\n${line}`;
      }
      if (/^```/.test(trimmed)) {
        inCodeFence = false;
      }
      continue;
    }

    if (!trimmed) continue;

    if (/^```/.test(trimmed) && currentKey) {
      if (!inList && typeof result[currentKey] === "string") {
        result[currentKey] = `${result[currentKey]}\n${line}`;
        inCodeFence = true;
        continue;
      }
      if (inList && Array.isArray(result[currentKey]) && result[currentKey].length === 0) {
        result[currentKey] = line;
        inList = false;
        inCodeFence = true;
        continue;
      }
    }

    const listMatch = line.match(/^\s*-\s+(.*)$/);
    if (listMatch && currentKey) {
      const existing = result[currentKey];
      const arr = Array.isArray(existing) ? existing : [];
      arr.push(unquoteScalar(listMatch[1]));
      result[currentKey] = arr;
      inList = true;
      continue;
    }

    const kvMatch = line.match(/^([a-zA-Z_][a-zA-Z0-9_-]*)\s*:\s*(.*)$/);
    if (kvMatch) {
      currentKey = kvMatch[1].toLowerCase();
      const val = kvMatch[2].trim();
      if (val === "") {
        result[currentKey] = [];
        inList = true;
      } else {
        result[currentKey] = unquoteScalar(val);
        inList = false;
      }
      continue;
    }

    if (currentKey && !inList && typeof result[currentKey] === "string") {
      result[currentKey] = `${result[currentKey]} ${trimmed}`.trim();
      continue;
    }

    return null;
  }

  return result;
}

function parseQuizBlock(id: string, bodyLines: string[]): QuizBlock | null {
  const kv = parseKeyValues(bodyLines);
  if (!kv) return null;

  const question = typeof kv.question === "string" ? kv.question.trim() : "";
  const answerRaw = typeof kv.answer === "string" ? kv.answer.trim() : "";
  const rawOptions = Array.isArray(kv.options) ? kv.options : [];

  if (!question || !answerRaw || rawOptions.length < 2) {
    return null;
  }

  const options: QuizOptionItem[] = rawOptions
    .map((entry, idx) => {
      const match = entry.match(/^([A-Za-z0-9]+)\s*[:.)]\s*(.+)$/);
      if (match) {
        return { key: match[1].toUpperCase(), text: match[2].trim() };
      }
      return { key: String.fromCharCode(65 + idx), text: entry.trim() };
    })
    .filter((opt) => opt.text.length > 0);

  if (options.length < 2) return null;

  const answer = answerRaw.toUpperCase();
  const hasMatchingOption = options.some((o) => o.key === answer);
  if (!hasMatchingOption) return null;

  const explanation = typeof kv.explanation === "string" && kv.explanation.trim() ? kv.explanation.trim() : undefined;
  const nudge = typeof kv.nudge === "string" && kv.nudge.trim() ? kv.nudge.trim() : undefined;

  return {
    type: "quiz",
    id,
    question,
    options,
    answer,
    explanation,
    nudge,
  };
}

function toStringList(value: string | string[] | undefined): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => item.trim()).filter((item) => item.length > 0);
}

function optionalText(value: string | string[] | undefined): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  return trimmed ? trimmed : undefined;
}

function stripCodeFence(raw: string): { code: string; fenceLang?: string } {
  const trimmed = raw.trim();
  const match = trimmed.match(/^```([a-zA-Z0-9_-]*)\n([\s\S]*?)\n```$/);
  if (match) {
    return {
      code: match[2],
      fenceLang: match[1] ? match[1].toLowerCase() : undefined,
    };
  }
  const singleLine = trimmed.match(/^```([a-zA-Z0-9_-]*)\n([\s\S]*?)```$/);
  if (singleLine) {
    return {
      code: singleLine[2].replace(/\n$/, ""),
      fenceLang: singleLine[1] ? singleLine[1].toLowerCase() : undefined,
    };
  }
  return { code: raw.trim() };
}

function parseCheckpointBlock(id: string, bodyLines: string[]): CheckpointBlock | null {
  const kv = parseKeyValues(bodyLines);
  if (!kv) return null;

  const prompt = typeof kv.prompt === "string" ? kv.prompt.trim() : "";
  if (!prompt) return null;

  const nudge = optionalText(kv.nudge);
  const criteria = toStringList(kv.criteria);
  return {
    type: "checkpoint",
    id,
    prompt,
    nudge,
    ...(criteria.length > 0 ? { criteria } : {}),
  };
}

function parseTaskBlock(id: string, bodyLines: string[]): TaskBlock | null {
  const kv = parseKeyValues(bodyLines);
  if (!kv) return null;

  const prompt = optionalText(kv.prompt);
  if (!prompt) return null;

  const rawStarter = typeof kv.starter_code === "string" ? kv.starter_code : undefined;
  const parsedStarter = rawStarter ? stripCodeFence(rawStarter) : undefined;
  const starterCode = parsedStarter?.code ? parsedStarter.code : undefined;

  const blocks = toStringList(kv.blocks);
  const examples = toStringList(kv.examples);
  const constraints = toStringList(kv.constraints);
  const criteria = toStringList(kv.criteria);
  const hints = toStringList(kv.hints);

  const rawKind = optionalText(kv.kind)?.toLowerCase() as TaskKind | undefined;
  let kind: TaskKind;
  if (rawKind && VALID_TASK_KINDS.has(rawKind)) {
    kind = rawKind;
  } else if (blocks.length > 0) {
    kind = "parsons";
  } else if (starterCode) {
    kind = "code_full";
  } else {
    kind = "short_answer";
  }

  const taskId = optionalText(kv.id) ?? id;
  const language = optionalText(kv.language)?.toLowerCase() ?? parsedStarter?.fenceLang;

  return {
    type: "task",
    id,
    taskId,
    kind,
    title: optionalText(kv.title),
    language,
    objective: optionalText(kv.objective),
    prompt,
    starterCode,
    ...(blocks.length > 0 ? { blocks } : {}),
    ...(examples.length > 0 ? { examples } : {}),
    ...(constraints.length > 0 ? { constraints } : {}),
    ...(criteria.length > 0 ? { criteria } : {}),
    ...(hints.length > 0 ? { hints } : {}),
  };
}

function parseEvalBlock(id: string, bodyLines: string[]): EvalBlock | null {
  const kv = parseKeyValues(bodyLines);
  if (!kv) return null;

  const rawOutcome = optionalText(kv.outcome)?.toLowerCase() as AttemptOutcome | undefined;
  if (!rawOutcome || !VALID_OUTCOMES.has(rawOutcome)) return null;

  return {
    type: "eval",
    id,
    taskId: optionalText(kv.task_id),
    outcome: rawOutcome,
    criteriaMet: toStringList(kv.criteria_met),
    criteriaMissing: toStringList(kv.criteria_missing),
    nextAction: optionalText(kv.next_action),
    feedbackSummary: optionalText(kv.feedback_summary),
  };
}

function parsePreferenceBlock(id: string, bodyLines: string[]): PreferenceBlock | null {
  const kv = parseKeyValues(bodyLines);
  const rawAction = (kv && optionalText(kv.action)?.toLowerCase()) || "add";
  const action: "add" | "remove" | "clear" =
    rawAction === "remove" || rawAction === "clear" ? rawAction : "add";
  const rule =
    (kv &&
      (optionalText(kv.rule) ||
        optionalText(kv.preference) ||
        optionalText(kv.text) ||
        optionalText(kv.instruction))) ||
    bodyLines.join(" ").trim();
  if (action !== "clear" && !rule) return null;
  return { type: "preference", id, action, rule };
}

function parseNudgeBlock(id: string, bodyLines: string[]): NudgeBlock | null {
  const rawText = bodyLines.join("\n").trim();
  if (!rawText) return null;

  const kv = parseKeyValues(bodyLines);
  if (kv && typeof kv.text === "string" && kv.text.trim()) {
    return { type: "nudge", id, text: kv.text.trim() };
  }

  return { type: "nudge", id, text: rawText };
}

function parseRoadmapBlock(id: string, bodyLines: string[]): RoadmapProposalBlock | null {
  const items: string[] = [];
  const steps: RoadmapProposalStep[] = [];
  const normalizedLines: string[] = [];

  for (const raw of bodyLines) {
    const lineNoCr = raw.replace(/\r$/, "");
    const trimmed = lineNoCr.trim();
    if (!trimmed) continue;

    const isIndented = /^(?:\s{2,}|\t)/.test(lineNoCr);
    const match = trimmed.match(/^(?:[-*+]\s+(?:\[[ xX~p?]\]\s+)?|\d+(?:\.\d+)?[.)]\s+)(.+)$/);
    if (!match) continue;
    const label = match[1].trim();
    if (label.length < 3) continue;

    if (isIndented && steps.length > 0) {
      steps[steps.length - 1].subitems.push(label);
      normalizedLines.push(`  - [ ] ${label}`);
    } else {
      items.push(label);
      steps.push({ title: label, subitems: [] });
      normalizedLines.push(`- [ ] ${label}`);
    }
  }

  if (items.length === 0) return null;
  return {
    type: "roadmap",
    id,
    items,
    steps,
    rawMarkdown: normalizedLines.join("\n"),
  };
}

/**
 * Faz o parse de uma resposta Markdown contendo blocos opcionais `:::quiz`, `:::checkpoint`, `:::nudge` e `:::roadmap`.
 * Degradação graciosa obrigatória: qualquer bloco incompleto (streaming) ou malformado vira Markdown comum,
 * sem jamais lançar exceção ou ocultar conteúdo.
 */
export function parseTutorMarkdown(input: string): ParsedSegment[] {
  if (!input) return [];

  const lines = input.split("\n");
  const segments: ParsedSegment[] = [];
  let mdBuffer: string[] = [];
  let blockIndex = 0;

  const flushMarkdown = () => {
    const content = mdBuffer.join("\n").trim();
    if (content) {
      segments.push({
        type: "markdown",
        id: `md-${segments.length}`,
        content,
      });
    }
    mdBuffer = [];
  };

  let i = 0;
  let inCodeFence = false;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (/^```/.test(trimmed)) {
      inCodeFence = !inCodeFence;
      mdBuffer.push(line);
      i += 1;
      continue;
    }

    if (!inCodeFence) {
      const openMatch = trimmed.match(BLOCK_OPEN_RE);
      if (openMatch) {
        const kind = openMatch[1] as
          | "quiz"
          | "checkpoint"
          | "nudge"
          | "roadmap"
          | "progress"
          | "task"
          | "eval"
          | "preference";
        const bodyLines: string[] = [];
        let j = i + 1;
        let closed = false;

        while (j < lines.length) {
          if (BLOCK_CLOSE_RE.test(lines[j].trim())) {
            closed = true;
            break;
          }
          bodyLines.push(lines[j]);
          j += 1;
        }

        if (kind === "progress") {
          // Oculta blocos :::progress mesmo quando ainda em streaming (sem fechamento)
          if (!closed) {
            break;
          }
          i = j + 1;
          continue;
        }

        if (kind === "preference" && !closed) {
          // Aguarda fechamento de :::preference em streaming para renderizar a pill limpa
          break;
        }

        if (!closed) {
          // Bloco ainda em streaming ou sem fechamento: degrada para markdown normal
          mdBuffer.push(line, ...bodyLines);
          break;
        }

        const blockId = `${kind}-${blockIndex++}`;
        let parsed: ParsedSegment | null = null;
        try {
          if (kind === "quiz") parsed = parseQuizBlock(blockId, bodyLines);
          else if (kind === "checkpoint") parsed = parseCheckpointBlock(blockId, bodyLines);
          else if (kind === "nudge") parsed = parseNudgeBlock(blockId, bodyLines);
          else if (kind === "roadmap") parsed = parseRoadmapBlock(blockId, bodyLines);
          else if (kind === "task") parsed = parseTaskBlock(blockId, bodyLines);
          else if (kind === "eval") parsed = parseEvalBlock(blockId, bodyLines);
          else if (kind === "preference") parsed = parsePreferenceBlock(blockId, bodyLines);
        } catch {
          parsed = null;
        }

        if (parsed) {
          flushMarkdown();
          segments.push(parsed);
        } else {
          // Bloco malformado ou incompleto: degrada para markdown normal
          mdBuffer.push(line, ...bodyLines, lines[j]);
        }

        i = j + 1;
        continue;
      }
    }

    mdBuffer.push(line);
    i += 1;
  }

  flushMarkdown();
  return segments;
}
