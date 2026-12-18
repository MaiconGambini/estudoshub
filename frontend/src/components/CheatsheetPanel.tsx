import { useEffect, useMemo, useState } from "react";
import type {
  CheatsheetModule,
  CheatsheetSubtopic,
  LearnedCard,
  StudyCheatsheetResponse,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";

export interface CheatsheetPanelProps {
  cheatsheet: StudyCheatsheetResponse | null;
  loading?: boolean;
  activeItemId?: string | null;
  activeSubitemId?: string | null;
  onRefresh?: () => void;
  onJumpToSubtopic?: (itemId: string, subitemId: string) => void;
}

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

function cardMatchesQuery(card: LearnedCard, query: string): boolean {
  const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return true;
  const haystack = [
    card.concept,
    card.one_liner,
    card.gotcha,
    card.example,
    card.mental_model,
    ...(card.tags ?? []),
  ]
    .join("\n")
    .toLowerCase();
  return tokens.every((token) => haystack.includes(token));
}

interface VisibleModule {
  module: CheatsheetModule;
  subtopics: CheatsheetSubtopic[];
}

export function CheatsheetPanel({
  cheatsheet,
  loading = false,
  activeItemId,
  activeSubitemId,
  onRefresh,
  onJumpToSubtopic,
}: CheatsheetPanelProps) {
  const [query, setQuery] = useState("");
  const [moduleOverrides, setModuleOverrides] = useState<Record<string, boolean>>({});
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const [copiedCardId, setCopiedCardId] = useState<string | null>(null);

  const studySlug = cheatsheet?.study_slug ?? "";
  useEffect(() => {
    setModuleOverrides({});
    setExpandedCards({});
    setQuery("");
  }, [studySlug]);

  const trimmedQuery = query.trim();
  const hasActiveQuery = trimmedQuery.length > 0;

  const totalCards = useMemo(() => {
    if (!cheatsheet) return 0;
    if (typeof cheatsheet.total_cards === "number" && cheatsheet.total_cards >= 0) {
      return cheatsheet.total_cards;
    }
    return cheatsheet.modules.reduce(
      (sum, m) =>
        sum + m.subtopics.reduce((acc, s) => acc + (s.cards?.length ?? 0), 0),
      0
    );
  }, [cheatsheet]);

  const hasAnyCards = useMemo(() => {
    if (!cheatsheet) return false;
    return cheatsheet.modules.some((m) =>
      m.subtopics.some((s) => (s.cards?.length ?? 0) > 0)
    );
  }, [cheatsheet]);

  const visibleModules: VisibleModule[] = useMemo(() => {
    if (!cheatsheet) return [];
    const result: VisibleModule[] = [];
    for (const module of cheatsheet.modules) {
      const subtopics: CheatsheetSubtopic[] = [];
      for (const subtopic of module.subtopics ?? []) {
        const cards = (subtopic.cards ?? []).filter((card) =>
          cardMatchesQuery(card, trimmedQuery)
        );
        if (cards.length > 0) {
          subtopics.push({ ...subtopic, cards });
        }
      }
      if (hasActiveQuery && subtopics.length === 0) continue;
      result.push({ module, subtopics });
    }
    return result;
  }, [cheatsheet, trimmedQuery, hasActiveQuery]);

  const handleToggleModule = (module: CheatsheetModule, isOpen: boolean) => {
    setModuleOverrides((prev) => ({ ...prev, [module.step_id]: !isOpen }));
  };

  const handleToggleCard = (cardId: string) => {
    setExpandedCards((prev) => ({ ...prev, [cardId]: !prev[cardId] }));
  };

  const handleCopyExample = (card: LearnedCard) => {
    if (!card.example) return;
    void navigator.clipboard?.writeText(card.example);
    setCopiedCardId(card.id);
    window.setTimeout(() => {
      setCopiedCardId((prev) => (prev === card.id ? null : prev));
    }, 1500);
  };

  const summaryText = cheatsheet
    ? `${cheatsheet.mastered_subtopics}/${cheatsheet.total_subtopics} tópicos dominados · ${totalCards} conceitos na cola`
    : "Cola do estudo";

  const renderCard = (card: LearnedCard, module: CheatsheetModule, subtopic: CheatsheetSubtopic) => {
    const hasExample = Boolean(card.example && card.example.trim());
    const isCode = Boolean(card.example_language && card.example_language.trim());
    const exampleVisible = hasActiveQuery ? true : Boolean(expandedCards[card.id]);

    return (
      <article
        key={card.id}
        className="eh-cheatsheet-card"
        aria-label={card.concept}
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr)",
          minWidth: 0,
          gap: 6,
          padding: "10px 12px",
          borderRadius: 8,
          border: "1px solid var(--line, #252b35)",
          borderLeft: "2px solid var(--ac, #c8f25b)",
          background: "var(--s1, #11141a)",
          overflowWrap: "anywhere",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            flexWrap: "wrap",
            minWidth: 0,
          }}
        >
          <strong style={{ fontSize: 13.5, color: "var(--tx, #e9ecf0)", overflowWrap: "anywhere" }}>
            {card.concept}
          </strong>
          {onJumpToSubtopic && (
            <button
              type="button"
              className="eh-cheatsheet-jump"
              onClick={() => onJumpToSubtopic(module.step_id, subtopic.subitem_id)}
              title={subtopic.title}
              style={{
                fontFamily: MONO,
                fontSize: 11,
                color: "var(--ac, #c8f25b)",
                background: "transparent",
                border: "1px solid rgba(200, 242, 91, 0.3)",
                borderRadius: 999,
                padding: "1px 8px",
                cursor: "pointer",
                maxWidth: "100%",
                minWidth: 0,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {subtopic.title}
            </button>
          )}
        </div>

        <div
          style={{
            fontSize: 13,
            lineHeight: 1.45,
            fontWeight: 600,
            color: "var(--tx, #e9ecf0)",
            overflowWrap: "anywhere",
          }}
        >
          {card.one_liner}
        </div>

        {card.tags && card.tags.length > 0 && (
          <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
            {card.tags.map((tag, idx) => (
              <span
                key={`${tag}-${idx}`}
                style={{
                  fontFamily: MONO,
                  fontSize: 10.5,
                  color: "var(--mu, #8d96a3)",
                  border: "1px solid var(--line, #252b35)",
                  borderRadius: 999,
                  padding: "0 7px",
                }}
              >
                {tag}
              </span>
            ))}
          </div>
        )}

        {hasExample && (
          <div style={{ display: "grid", gap: 6 }}>
            <button
              type="button"
              className="btn btn-ghost eh-cheatsheet-example-toggle"
              aria-expanded={exampleVisible}
              onClick={() => handleToggleCard(card.id)}
              style={{ justifySelf: "start", padding: "2px 8px", fontSize: 12 }}
            >
              {exampleVisible ? "Ocultar exemplo" : "Ver exemplo"}
            </button>
            {exampleVisible && (
              <div
                className="eh-cheatsheet-example"
                style={{
                  borderRadius: 6,
                  border: "1px solid var(--line, #252b35)",
                  background: "var(--bg, #0a0c0f)",
                  overflow: "hidden",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    padding: "4px 8px",
                    borderBottom: "1px solid var(--line, #252b35)",
                  }}
                >
                  <span
                    className="eyebrow"
                    style={{
                      fontFamily: MONO,
                      fontSize: 10.5,
                      letterSpacing: "0.04em",
                      color: "var(--c, #f4be57)",
                    }}
                  >
                    Exemplo{isCode ? ` · ${card.example_language}` : ""}
                  </span>
                  {isCode && (
                    <button
                      type="button"
                      className="btn btn-ghost eh-cheatsheet-copy"
                      style={{ padding: "1px 7px", fontSize: 11 }}
                      onClick={() => handleCopyExample(card)}
                    >
                      {copiedCardId === card.id ? "Copiado" : "Copiar"}
                    </button>
                  )}
                </div>
                {isCode ? (
                  <pre
                    style={{
                      margin: 0,
                      padding: "8px 10px",
                      overflowX: "auto",
                      fontFamily: MONO,
                      fontSize: 12,
                      lineHeight: 1.5,
                      color: "var(--tx, #e9ecf0)",
                    }}
                  >
                    <code>{card.example}</code>
                  </pre>
                ) : (
                  <div style={{ padding: "6px 10px", fontSize: 13 }}>
                    <MarkdownRenderer content={card.example} className="prose-inline" />
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {card.mental_model && (
          <div style={{ fontSize: 12.5, color: "var(--mu, #8d96a3)", lineHeight: 1.4 }}>
            <strong style={{ color: "var(--tx, #e9ecf0)" }}>Modelo mental:</strong>{" "}
            {card.mental_model}
          </div>
        )}

        {card.gotcha && (
          <div
            style={{
              fontSize: 12,
              lineHeight: 1.4,
              color: "var(--f, #ff8f70)",
              background: "rgba(255, 143, 112, 0.08)",
              border: "1px solid rgba(255, 143, 112, 0.28)",
              borderRadius: 6,
              padding: "4px 8px",
            }}
          >
            <strong>Armadilha:</strong> {card.gotcha}
          </div>
        )}
      </article>
    );
  };

  return (
    <aside
      className="eh-cheatsheet-panel"
      aria-label="Cola do estudo"
      style={{
        display: "grid",
        gap: 10,
        alignContent: "start",
      }}
    >
      <div
        className="eh-cheatsheet-top"
        style={{
          display: "grid",
          gap: 8,
          padding: "10px 12px",
          borderRadius: 10,
          border: "1px solid var(--line, #252b35)",
          background: "var(--s1, #11141a)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <strong style={{ fontSize: 13.5, color: "var(--tx, #e9ecf0)" }}>
            Cola · O que aprendi
          </strong>
          <span
            className="eh-cheatsheet-summary"
            style={{
              fontFamily: MONO,
              fontSize: 11,
              color: "var(--ac, #c8f25b)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {summaryText}
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <input
            type="search"
            className="eh-cheatsheet-search"
            aria-label="Buscar na cola"
            placeholder="Buscar conceito, tag, armadilha…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            style={{
              flex: 1,
              minWidth: 0,
              padding: "6px 9px",
              fontSize: 12.5,
              color: "var(--tx, #e9ecf0)",
              background: "var(--bg, #0a0c0f)",
              border: "1px solid var(--line, #252b35)",
              borderRadius: 7,
            }}
          />
          {onRefresh && (
            <button
              type="button"
              className="btn btn-ghost eh-cheatsheet-refresh"
              onClick={onRefresh}
              disabled={loading}
              style={{ padding: "5px 9px", fontSize: 12 }}
            >
              {loading ? "Atualizando…" : "Atualizar"}
            </button>
          )}
        </div>
      </div>

      {loading && !cheatsheet && (
        <div
          className="eh-cheatsheet-empty"
          role="status"
          style={{
            padding: "16px 12px",
            borderRadius: 10,
            border: "1px dashed var(--line, #252b35)",
            color: "var(--mu, #8d96a3)",
            fontSize: 13,
            textAlign: "center",
          }}
        >
          Carregando sua cola…
        </div>
      )}

      {!loading && !cheatsheet && (
        <div
          className="eh-cheatsheet-empty"
          style={{
            padding: "16px 12px",
            borderRadius: 10,
            border: "1px dashed var(--line, #252b35)",
            color: "var(--mu, #8d96a3)",
            fontSize: 13,
            textAlign: "center",
            lineHeight: 1.5,
          }}
        >
          Sua cola ainda não está disponível. Domine um subtópico para desbloquear os
          resumos-chave.
        </div>
      )}

      {cheatsheet && !hasAnyCards && (
        <div
          className="eh-cheatsheet-empty"
          role="status"
          style={{
            padding: "18px 14px",
            borderRadius: 10,
            border: "1px dashed var(--line, #252b35)",
            color: "var(--mu, #8d96a3)",
            fontSize: 13,
            textAlign: "center",
            lineHeight: 1.55,
          }}
        >
          <div style={{ fontWeight: 600, color: "var(--tx, #e9ecf0)", marginBottom: 4 }}>
            Nenhum resumo ainda
          </div>
          Domine um subtópico para preencher sua cola com resumos-chave, exemplos e
          armadilhas.
        </div>
      )}

      {cheatsheet && hasAnyCards && hasActiveQuery && visibleModules.every((vm) => vm.subtopics.length === 0) && (
        <div
          className="eh-cheatsheet-empty"
          role="status"
          style={{
            padding: "16px 12px",
            borderRadius: 10,
            border: "1px dashed var(--line, #252b35)",
            color: "var(--mu, #8d96a3)",
            fontSize: 13,
            textAlign: "center",
          }}
        >
          Nenhum conceito encontrado para “{trimmedQuery}”.
        </div>
      )}

      {cheatsheet && hasAnyCards && (
        <div className="eh-cheatsheet-modules" style={{ display: "grid", gap: 8 }}>
          {visibleModules.map(({ module, subtopics }, idx) => {
            const autoOpen =
              module.step_id === activeItemId ||
              module.subtopics.some((s) => (s.cards?.length ?? 0) > 0);
            const defaultOpen = hasActiveQuery ? true : autoOpen;
            const isOpen = moduleOverrides[module.step_id] ?? defaultOpen;
            const numberLabel = String(idx + 1).padStart(2, "0");

            return (
              <section
                key={module.step_id}
                className={`eh-cheatsheet-module${module.step_id === activeItemId ? " is-active" : ""}`}
                style={{
                  borderRadius: 10,
                  border: "1px solid var(--line, #252b35)",
                  background: "var(--s1, #11141a)",
                  overflow: "hidden",
                }}
              >
                <button
                  type="button"
                  className="eh-cheatsheet-module-head"
                  aria-expanded={isOpen}
                  onClick={() => handleToggleModule(module, isOpen)}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "9px 12px",
                    background: "transparent",
                    border: "none",
                    color: "var(--tx, #e9ecf0)",
                    cursor: "pointer",
                    textAlign: "left",
                  }}
                >
                  <span
                    style={{
                      fontFamily: MONO,
                      fontSize: 11,
                      color: "var(--mu, #8d96a3)",
                      fontVariantNumeric: "tabular-nums",
                    }}
                  >
                    {numberLabel}
                  </span>
                  <span style={{ flex: 1, fontSize: 13.5, fontWeight: 600 }}>
                    {module.title}
                  </span>
                  <span
                    className="badge"
                    style={{
                      fontFamily: MONO,
                      fontSize: 10.5,
                      color: "var(--mu, #8d96a3)",
                      border: "1px solid var(--line, #252b35)",
                      borderRadius: 999,
                      padding: "1px 7px",
                    }}
                  >
                    {module.mastered_count}/{module.total_count}
                  </span>
                  <span style={{ fontSize: 11, color: "var(--mu, #8d96a3)" }}>
                    {isOpen ? "▾" : "▸"}
                  </span>
                </button>

                {isOpen && (
                  <div
                    className="eh-cheatsheet-module-body"
                    style={{
                      display: "grid",
                      gap: 10,
                      padding: "0 10px 10px",
                    }}
                  >
                    {subtopics.length === 0 ? (
                      <div
                        style={{
                          fontSize: 12.5,
                          color: "var(--mu, #8d96a3)",
                          padding: "4px 2px",
                        }}
                      >
                        Nenhum resumo ainda neste módulo.
                      </div>
                    ) : (
                      subtopics.map((subtopic) => (
                        <div
                          key={subtopic.subitem_id}
                          className={`eh-cheatsheet-subtopic${subtopic.subitem_id === activeSubitemId ? " is-active" : ""}`}
                          style={{ display: "grid", gap: 6 }}
                        >
                          <div
                            style={{
                              fontSize: 11.5,
                              fontWeight: 600,
                              color: "var(--mu, #8d96a3)",
                              letterSpacing: "0.02em",
                            }}
                          >
                            {subtopic.title}
                          </div>
                          {subtopic.cards.map((card) =>
                            renderCard(card, module, subtopic)
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </aside>
  );
}
