import { useEffect, useMemo, useState } from "react";
import type { AttemptOutcome, AttemptRecord, RoadmapSubitem } from "../types/contracts";
import { AttemptQaCard } from "./AttemptQaCard";

export interface StepPracticeTimelineProps {
  attempts: AttemptRecord[];
  subitems?: RoadmapSubitem[];
  initialSubitemFilter?: string | null;
  onFilterSubitemChange?: (id: string | null) => void;
  onReviewMistakesInChat?: (summary: string) => void;
}

type OutcomeFilter = "all" | "mistakes" | "correct";

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

function formatSubitemPill(sub: RoadmapSubitem): string {
  const match = /^(\d+\.\d+)\b/.exec(sub.title.trim());
  if (match) return match[1];
  const idMatch = /--(\d+-\d+)/.exec(sub.id);
  if (idMatch) return idMatch[1].replace("-", ".");
  return sub.title.length > 18 ? `${sub.title.slice(0, 17)}…` : sub.title;
}

interface ExerciseGroup {
  key: string;
  attempts: AttemptRecord[];
  latestOutcome: AttemptOutcome;
  latestCreatedAt: string;
  subitemIds: Set<string>;
}

export function StepPracticeTimeline({
  attempts,
  subitems,
  initialSubitemFilter = null,
  onFilterSubitemChange,
  onReviewMistakesInChat,
}: StepPracticeTimelineProps) {
  const [outcomeFilter, setOutcomeFilter] = useState<OutcomeFilter>("all");
  const [subitemFilter, setSubitemFilter] = useState<string | null>(initialSubitemFilter);
  const [sortOrder, setSortOrder] = useState<"newest" | "oldest">("newest");

  useEffect(() => {
    setSubitemFilter(initialSubitemFilter ?? null);
  }, [initialSubitemFilter]);

  const groups = useMemo<ExerciseGroup[]>(() => {
    const map = new Map<string, AttemptRecord[]>();
    for (const att of attempts) {
      const key = att.task_id?.trim() ? `task:${att.task_id.trim()}` : `id:${att.id}`;
      const list = map.get(key);
      if (list) {
        list.push(att);
      } else {
        map.set(key, [att]);
      }
    }

    const result: ExerciseGroup[] = [];
    for (const [key, list] of map.entries()) {
      const sorted = [...list].sort((a, b) => {
        const revDiff = (a.revision_number || 1) - (b.revision_number || 1);
        if (revDiff !== 0) return revDiff;
        return a.created_at.localeCompare(b.created_at);
      });
      const latest = sorted[sorted.length - 1];
      const subitemIds = new Set<string>();
      for (const item of sorted) {
        if (item.subitem_id) subitemIds.add(item.subitem_id);
      }
      result.push({
        key,
        attempts: sorted,
        latestOutcome: latest.outcome,
        latestCreatedAt: latest.created_at,
        subitemIds,
      });
    }

    result.sort((a, b) =>
      sortOrder === "newest"
        ? b.latestCreatedAt.localeCompare(a.latestCreatedAt)
        : a.latestCreatedAt.localeCompare(b.latestCreatedAt)
    );

    return result;
  }, [attempts, sortOrder]);

  const kpis = useMemo(() => {
    let correct = 0;
    let partial = 0;
    let incorrect = 0;
    for (const g of groups) {
      if (g.latestOutcome === "correct") correct += 1;
      else if (g.latestOutcome === "partial") partial += 1;
      else if (g.latestOutcome === "incorrect") incorrect += 1;
    }
    return {
      total: groups.length,
      correct,
      partial,
      incorrect,
      mistakes: partial + incorrect,
    };
  }, [groups]);

  const filteredGroups = useMemo(() => {
    return groups.filter((g) => {
      if (outcomeFilter === "mistakes") {
        if (g.latestOutcome !== "incorrect" && g.latestOutcome !== "partial") return false;
      } else if (outcomeFilter === "correct") {
        if (g.latestOutcome !== "correct") return false;
      }
      if (subitemFilter) {
        if (!g.subitemIds.has(subitemFilter)) return false;
      }
      return true;
    });
  }, [groups, outcomeFilter, subitemFilter]);

  const handleSelectSubitem = (nextId: string | null) => {
    setSubitemFilter(nextId);
    onFilterSubitemChange?.(nextId);
  };

  const handleReviewMistakes = () => {
    if (!onReviewMistakesInChat) return;
    const mistakeGroups = groups.filter(
      (g) => g.latestOutcome === "incorrect" || g.latestOutcome === "partial"
    );
    const items = mistakeGroups.slice(0, 5).map((g) => {
      const latest = g.attempts[g.attempts.length - 1];
      const title =
        latest.question_title?.trim() ||
        latest.prompt_summary?.trim().split(/\r?\n/)[0]?.slice(0, 72) ||
        latest.task_id ||
        "Exercício";
      return `- ${title} (${latest.outcome === "incorrect" ? "errou" : "parcial"})`;
    });
    const summary =
      items.length > 0
        ? `Quero revisar no chat os meus erros e respostas parciais deste passo:\n${items.join("\n")}`
        : "Quero revisar no chat os meus erros deste passo.";
    onReviewMistakesInChat(summary);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top KPI Strip */}
      <div className="practice-kpi-strip">
        <div
          style={{
            background: "var(--s1, #11141a)",
            border: "1px solid var(--line, #252b35)",
            borderRadius: 10,
            padding: "8px 12px",
          }}
        >
          <div className="eyebrow" style={{ fontFamily: MONO, fontSize: 10 }}>
            Total
          </div>
          <div style={{ fontFamily: MONO, fontSize: 18, fontWeight: 700, color: "var(--tx, #e9ecf0)" }}>
            {kpis.total}
          </div>
        </div>
        <div
          style={{
            background: "var(--s1, #11141a)",
            border: "1px solid var(--line, #252b35)",
            borderRadius: 10,
            padding: "8px 12px",
          }}
        >
          <div className="eyebrow" style={{ fontFamily: MONO, fontSize: 10, color: "var(--ac, #c8f25b)" }}>
            ✓ Acertos
          </div>
          <div style={{ fontFamily: MONO, fontSize: 18, fontWeight: 700, color: "var(--ac, #c8f25b)" }}>
            {kpis.correct}
          </div>
        </div>
        <div
          style={{
            background: "var(--s1, #11141a)",
            border: "1px solid var(--line, #252b35)",
            borderRadius: 10,
            padding: "8px 12px",
          }}
        >
          <div className="eyebrow" style={{ fontFamily: MONO, fontSize: 10, color: "var(--c, #f4be57)" }}>
            ◐ Parciais
          </div>
          <div style={{ fontFamily: MONO, fontSize: 18, fontWeight: 700, color: "var(--c, #f4be57)" }}>
            {kpis.partial}
          </div>
        </div>
        <div
          style={{
            background: "var(--s1, #11141a)",
            border: "1px solid var(--line, #252b35)",
            borderRadius: 10,
            padding: "8px 12px",
          }}
        >
          <div className="eyebrow" style={{ fontFamily: MONO, fontSize: 10, color: "var(--f, #ff8f70)" }}>
            ✕ Erros
          </div>
          <div style={{ fontFamily: MONO, fontSize: 18, fontWeight: 700, color: "var(--f, #ff8f70)" }}>
            {kpis.incorrect}
          </div>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="practice-filters-box">
        <div className="practice-filters">
          <div className="seg" role="group" aria-label="Filtrar por resultado">
            <button
              type="button"
              aria-pressed={outcomeFilter === "all"}
              onClick={() => setOutcomeFilter("all")}
              style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
            >
              Tudo ({kpis.total})
            </button>
            <button
              type="button"
              aria-pressed={outcomeFilter === "mistakes"}
              onClick={() => setOutcomeFilter("mistakes")}
              style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
            >
              Erros / Parciais ({kpis.mistakes})
            </button>
            <button
              type="button"
              aria-pressed={outcomeFilter === "correct"}
              onClick={() => setOutcomeFilter("correct")}
              style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
            >
              Acertos ({kpis.correct})
            </button>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            {kpis.mistakes > 0 && onReviewMistakesInChat && (
              <button
                type="button"
                className="btn btn-primary"
                style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
                onClick={handleReviewMistakes}
              >
                Revisar erros no Chat
              </button>
            )}
            {groups.length > 1 && (
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 24, padding: "0 8px", fontSize: 11, fontFamily: MONO }}
                onClick={() => setSortOrder((prev) => (prev === "newest" ? "oldest" : "newest"))}
              >
                {sortOrder === "newest" ? "↓ Mais recentes" : "↑ Mais antigas"}
              </button>
            )}
          </div>
        </div>

        {subitems && subitems.length > 0 && (
          <div
            role="group"
            aria-label="Filtrar por subtópico"
            style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
          >
            <span className="eyebrow" style={{ fontFamily: MONO, fontSize: 10 }}>
              Subtópico:
            </span>
            <button
              type="button"
              aria-pressed={subitemFilter === null}
              onClick={() => handleSelectSubitem(null)}
              style={{
                fontFamily: MONO,
                fontSize: 11,
                padding: "2px 9px",
                borderRadius: 999,
                cursor: "pointer",
                border: `1px solid ${
                  subitemFilter === null ? "var(--ac, #c8f25b)" : "var(--line, #252b35)"
                }`,
                background:
                  subitemFilter === null ? "rgba(200, 242, 91, 0.14)" : "var(--bg, #0a0c0f)",
                color: subitemFilter === null ? "var(--ac, #c8f25b)" : "var(--mu, #8d96a3)",
              }}
            >
              Todos
            </button>
            {subitems.map((sub) => {
              const active = subitemFilter === sub.id;
              return (
                <button
                  key={sub.id}
                  type="button"
                  title={sub.title}
                  aria-pressed={active}
                  onClick={() => handleSelectSubitem(active ? null : sub.id)}
                  style={{
                    fontFamily: MONO,
                    fontSize: 11,
                    padding: "2px 9px",
                    borderRadius: 999,
                    cursor: "pointer",
                    border: `1px solid ${
                      active ? "var(--ac, #c8f25b)" : "var(--line, #252b35)"
                    }`,
                    background: active ? "rgba(200, 242, 91, 0.14)" : "var(--bg, #0a0c0f)",
                    color: active ? "var(--ac, #c8f25b)" : "var(--mu, #8d96a3)",
                  }}
                >
                  {formatSubitemPill(sub)}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Cards or Empty State */}
      {filteredGroups.length === 0 ? (
        <div
          style={{
            padding: 24,
            borderRadius: 12,
            border: "1px dashed var(--line, #252b35)",
            background: "var(--s1, #11141a)",
            textAlign: "center",
          }}
        >
          <p className="hint" style={{ margin: 0, fontSize: 13 }}>
            Nenhuma prática registrada para este filtro ainda.
          </p>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {filteredGroups.map((group) => (
            <AttemptQaCard key={group.key} attempts={group.attempts} subitems={subitems} />
          ))}
        </div>
      )}
    </div>
  );
}
