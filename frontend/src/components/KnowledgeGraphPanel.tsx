import { useEffect, useMemo, useState } from "react";
import { getKnowledgeGraph, getStudyCheatsheet } from "../lib/apiClient";
import type {
  CheatsheetModule,
  KnowledgeGraph,
  KnowledgeNode,
  LearnedCard,
  RoadmapStatus,
  StudyCheatsheetResponse,
} from "../types/contracts";

interface KnowledgeGraphPanelProps {
  slug: string;
  activeItemId: string | null;
  activeSubitemId?: string | null;
  refreshKey?: number;
  cheatsheet?: StudyCheatsheetResponse | null;
  onSelectStep: (stepId: string) => void;
  onSelectSubitem?: (stepId: string, subitemId: string) => void;
  onToast: (msg: string) => void;
}

type ViewMode = "grid" | "svg" | "list";

interface InspectorCardItem {
  id: string;
  concept: string;
  one_liner?: string;
  mental_model?: string;
  example?: string;
  example_language?: string;
  gotcha?: string;
  tags?: string[];
}

interface InspectorSelection {
  id: string;
  title: string;
  stepId: string;
  subitemId?: string;
  moduleTitle: string;
  status: RoadmapStatus;
  tags: string[];
  cards: InspectorCardItem[];
}

interface ModuleCardData {
  stepNode: KnowledgeNode;
  subtopics: Array<{
    node: KnowledgeNode;
    subitemId: string;
    cards: LearnedCard[];
  }>;
  concepts: Array<{
    id: string;
    label: string;
    status: RoadmapStatus;
    subitemId?: string;
    card: InspectorCardItem;
  }>;
  masteredCount: number;
  totalCount: number;
}

const MONO = "var(--mono, var(--f-mono, 'JetBrains Mono', ui-monospace, monospace))";

const STATUS_LABEL: Record<RoadmapStatus, string> = {
  not_seen: "não visto",
  studying: "estudando",
  practicing: "praticando",
  mastered: "dominado",
};

function normalizeStatus(status: string | undefined): RoadmapStatus {
  if (
    status === "mastered" ||
    status === "practicing" ||
    status === "studying" ||
    status === "not_seen"
  ) {
    return status;
  }
  return "not_seen";
}

function nodeStroke(status: RoadmapStatus): string {
  // Precision Dark: dominado lime · praticando âmbar · estudando azul · não visto cinza
  if (status === "mastered") return "#c8f25b";
  if (status === "practicing") return "#f4be57";
  if (status === "studying") return "#78afff";
  return "#3a4350";
}

function nodeFill(status: RoadmapStatus): string {
  if (status === "mastered") return "rgba(200, 242, 91, 0.08)";
  if (status === "practicing") return "rgba(244, 190, 87, 0.07)";
  if (status === "studying") return "rgba(120, 175, 255, 0.07)";
  return "#11141a";
}

function resolveSubitemId(node: KnowledgeNode): string {
  const prefix = `sub:${node.step_id}:`;
  if (node.id.startsWith(prefix)) {
    return node.id.slice(prefix.length);
  }
  return node.id;
}

function isSubitemActive(node: KnowledgeNode, activeSubitemId?: string | null): boolean {
  if (node.kind !== "subitem" || !activeSubitemId) return false;
  return node.id === activeSubitemId || resolveSubitemId(node) === activeSubitemId;
}

function truncateLabel(text: string, max = 30): string {
  if (text.length <= max) return text;
  return `${text.slice(0, max - 1)}…`;
}

function matchesSearchTokens(
  tokens: string[],
  fields: Array<string | string[] | undefined | null>
): boolean {
  if (tokens.length === 0) return true;
  const haystack = fields
    .flatMap((f) => (Array.isArray(f) ? f : f ? [f] : []))
    .join("\n")
    .toLowerCase();
  return tokens.every((token) => haystack.includes(token));
}

function cardToInspectorItem(card: LearnedCard): InspectorCardItem {
  return {
    id: card.id,
    concept: card.concept,
    one_liner: card.one_liner,
    mental_model: card.mental_model,
    example: card.example,
    example_language: card.example_language,
    gotcha: card.gotcha,
    tags: card.tags,
  };
}

function nodeToInspectorItem(node: KnowledgeNode): InspectorCardItem | null {
  if (
    !node.one_liner &&
    !node.mental_model &&
    !node.example &&
    !node.gotcha
  ) {
    return null;
  }
  return {
    id: node.id,
    concept: node.label,
    one_liner: node.one_liner,
    mental_model: node.mental_model,
    example: node.example,
    example_language: node.example_language,
    gotcha: node.gotcha,
    tags: node.tags,
  };
}

export function KnowledgeGraphPanel({
  slug,
  activeItemId,
  activeSubitemId = null,
  refreshKey = 0,
  cheatsheet,
  onSelectStep,
  onSelectSubitem,
  onToast,
}: KnowledgeGraphPanelProps) {
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [fetchedCheatsheet, setFetchedCheatsheet] =
    useState<StudyCheatsheetResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [statusFilter, setStatusFilter] = useState<RoadmapStatus | "all">("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedInspector, setSelectedInspector] =
    useState<InspectorSelection | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const shouldFetchCheatsheet = cheatsheet === undefined;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const graphPromise = getKnowledgeGraph(slug);
    const cheatsheetPromise = shouldFetchCheatsheet
      ? getStudyCheatsheet(slug).catch(() => null)
      : Promise.resolve(null);

    Promise.all([graphPromise, cheatsheetPromise])
      .then(([graphData, cheatsheetData]) => {
        if (cancelled) return;
        setGraph(graphData);
        if (shouldFetchCheatsheet) {
          setFetchedCheatsheet(cheatsheetData);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          onToast(err instanceof Error ? err.message : "Erro ao carregar grafo");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [slug, refreshKey, shouldFetchCheatsheet, onToast]);

  useEffect(() => {
    setSelectedInspector(null);
  }, [slug]);

  const effectiveCheatsheet =
    cheatsheet !== undefined ? cheatsheet : fetchedCheatsheet;

  const searchTokens = useMemo(
    () => searchQuery.trim().toLowerCase().split(/\s+/).filter(Boolean),
    [searchQuery]
  );

  const handleNodeClick = (node: KnowledgeNode) => {
    if (node.kind === "subitem" && onSelectSubitem) {
      onSelectSubitem(node.step_id, resolveSubitemId(node));
      return;
    }
    onSelectStep(node.step_id);
  };

  const handleCopyExample = (key: string, text: string) => {
    void navigator.clipboard?.writeText(text);
    setCopiedKey(key);
    onToast("Exemplo copiado");
    window.setTimeout(() => {
      setCopiedKey((prev) => (prev === key ? null : prev));
    }, 1500);
  };

  const cheatsheetByStep = useMemo(() => {
    const map = new Map<string, CheatsheetModule>();
    for (const mod of effectiveCheatsheet?.modules ?? []) {
      map.set(mod.step_id, mod);
    }
    return map;
  }, [effectiveCheatsheet]);

  const cardsBySubitem = useMemo(() => {
    const map = new Map<string, LearnedCard[]>();
    for (const mod of effectiveCheatsheet?.modules ?? []) {
      for (const sub of mod.subtopics) {
        if (sub.cards && sub.cards.length > 0) {
          map.set(sub.subitem_id, sub.cards);
        }
      }
    }
    return map;
  }, [effectiveCheatsheet]);

  const filteredNodes = useMemo(() => {
    if (!graph) return [];
    return graph.nodes.filter((n) => {
      if (statusFilter !== "all" && n.status !== statusFilter) return false;
      if (searchTokens.length === 0) return true;
      return matchesSearchTokens(searchTokens, [
        n.label,
        n.one_liner,
        n.mental_model,
        n.example,
        n.gotcha,
        n.tags,
      ]);
    });
  }, [graph, statusFilter, searchTokens]);

  const masteryStats = useMemo(() => {
    const allNodes = graph?.nodes ?? [];
    const subNodes = allNodes.filter((n) => n.kind === "subitem");
    const stepNodes = allNodes.filter((n) => n.kind === "step");
    const conceptNodes = allNodes.filter((n) => n.kind === "concept");

    const totalSubtopics =
      effectiveCheatsheet && effectiveCheatsheet.total_subtopics > 0
        ? effectiveCheatsheet.total_subtopics
        : subNodes.length > 0
        ? subNodes.length
        : stepNodes.length;

    const masteredSubtopics =
      effectiveCheatsheet && effectiveCheatsheet.total_subtopics > 0
        ? effectiveCheatsheet.mastered_subtopics
        : subNodes.length > 0
        ? subNodes.filter((n) => n.status === "mastered").length
        : stepNodes.filter((n) => n.status === "mastered").length;

    const pct =
      totalSubtopics > 0
        ? Math.round((masteredSubtopics / totalSubtopics) * 100)
        : 0;

    const totalCardsFromSheet =
      effectiveCheatsheet?.total_cards ??
      (effectiveCheatsheet?.modules ?? []).reduce(
        (sum, m) =>
          sum + m.subtopics.reduce((acc, s) => acc + (s.cards?.length ?? 0), 0),
        0
      );

    const consolidatedConcepts =
      totalCardsFromSheet > 0
        ? totalCardsFromSheet
        : conceptNodes.filter(
            (n) => n.status === "mastered" || Boolean(n.one_liner)
          ).length;

    return {
      masteredSubtopics,
      totalSubtopics,
      pct,
      consolidatedConcepts,
    };
  }, [graph, effectiveCheatsheet]);

  const moduleCards = useMemo<ModuleCardData[]>(() => {
    if (!graph) return [];
    const allSteps = graph.nodes.filter((n) => n.kind === "step");
    const subitemsByStep = new Map<string, KnowledgeNode[]>();
    const conceptsByStep = new Map<string, KnowledgeNode[]>();

    for (const node of graph.nodes) {
      if (node.kind === "subitem") {
        const list = subitemsByStep.get(node.step_id) ?? [];
        list.push(node);
        subitemsByStep.set(node.step_id, list);
      } else if (node.kind === "concept") {
        const list = conceptsByStep.get(node.step_id) ?? [];
        list.push(node);
        conceptsByStep.set(node.step_id, list);
      }
    }

    const result: ModuleCardData[] = [];

    for (const stepNode of allSteps) {
      const sheetMod = cheatsheetByStep.get(stepNode.step_id);
      const rawSubs = subitemsByStep.get(stepNode.step_id) ?? [];
      const rawConceptNodes = conceptsByStep.get(stepNode.step_id) ?? [];

      const totalCount =
        sheetMod && sheetMod.total_count > 0
          ? sheetMod.total_count
          : rawSubs.length > 0
          ? rawSubs.length
          : 1;
      const masteredCount =
        sheetMod && sheetMod.total_count > 0
          ? sheetMod.mastered_count
          : rawSubs.length > 0
          ? rawSubs.filter((s) => s.status === "mastered").length
          : stepNode.status === "mastered"
          ? 1
          : 0;

      const subtopics = rawSubs
        .map((subNode) => {
          const subitemId = resolveSubitemId(subNode);
          const cards = cardsBySubitem.get(subitemId) ?? [];
          return { node: subNode, subitemId, cards };
        })
        .filter(({ node, cards }) => {
          if (statusFilter !== "all" && node.status !== statusFilter) {
            return false;
          }
          if (searchTokens.length === 0) return true;
          const matchesNode = matchesSearchTokens(searchTokens, [
            node.label,
            node.one_liner,
            node.mental_model,
            node.example,
            node.gotcha,
            node.tags,
          ]);
          const matchesCards = cards.some((c) =>
            matchesSearchTokens(searchTokens, [
              c.concept,
              c.one_liner,
              c.mental_model,
              c.example,
              c.gotcha,
              c.tags,
            ])
          );
          return matchesNode || matchesCards;
        });

      const subStatusMap = new Map<string, RoadmapStatus>();
      for (const s of rawSubs) {
        subStatusMap.set(resolveSubitemId(s), s.status);
      }

      const sheetConcepts: ModuleCardData["concepts"] = [];
      const seenLabels = new Set<string>();

      if (sheetMod) {
        for (const sub of sheetMod.subtopics) {
          const subStatus = normalizeStatus(
            subStatusMap.get(sub.subitem_id) ?? sub.status
          );
          for (const card of sub.cards ?? []) {
            seenLabels.add(card.concept.trim().toLowerCase());
            sheetConcepts.push({
              id: card.id,
              label: card.concept,
              status: subStatus,
              subitemId: sub.subitem_id,
              card: cardToInspectorItem(card),
            });
          }
        }
      }

      for (const cNode of rawConceptNodes) {
        const normLabel = cNode.label.trim().toLowerCase();
        if (seenLabels.has(normLabel)) continue;
        seenLabels.add(normLabel);
        const item = nodeToInspectorItem(cNode) ?? {
          id: cNode.id,
          concept: cNode.label,
          tags: cNode.tags,
        };
        const parentSub = rawSubs.find(
          (s) => s.id === cNode.parent_id || resolveSubitemId(s) === cNode.parent_id
        );
        sheetConcepts.push({
          id: cNode.id,
          label: cNode.label,
          status: cNode.status,
          subitemId: parentSub ? resolveSubitemId(parentSub) : undefined,
          card: item,
        });
      }

      const filteredConcepts = sheetConcepts.filter((c) => {
        if (statusFilter !== "all" && c.status !== statusFilter) return false;
        if (searchTokens.length === 0) return true;
        return matchesSearchTokens(searchTokens, [
          c.label,
          c.card.one_liner,
          c.card.mental_model,
          c.card.example,
          c.card.gotcha,
          c.card.tags,
        ]);
      });

      const moduleMatchesSelf =
        (statusFilter === "all" || stepNode.status === statusFilter) &&
        matchesSearchTokens(searchTokens, [stepNode.label, stepNode.tags]);

      if (
        !moduleMatchesSelf &&
        subtopics.length === 0 &&
        filteredConcepts.length === 0
      ) {
        continue;
      }

      result.push({
        stepNode,
        subtopics,
        concepts: filteredConcepts,
        masteredCount,
        totalCount,
      });
    }

    return result;
  }, [graph, cheatsheetByStep, cardsBySubitem, statusFilter, searchTokens]);

  const layout = useMemo(() => {
    const allSteps = (graph?.nodes ?? []).filter((n) => n.kind === "step");
    const subitemsByStep = new Map<string, KnowledgeNode[]>();
    const conceptsByStep = new Map<string, KnowledgeNode[]>();
    let hasAnySubitems = false;
    let hasAnyConcepts = false;

    for (const node of filteredNodes) {
      if (node.kind === "subitem") {
        hasAnySubitems = true;
        const key = node.parent_id || node.step_id;
        const list = subitemsByStep.get(key) ?? [];
        list.push(node);
        subitemsByStep.set(key, list);
      } else if (node.kind === "concept") {
        hasAnyConcepts = true;
        const list = conceptsByStep.get(node.step_id) ?? [];
        list.push(node);
        conceptsByStep.set(node.step_id, list);
      }
    }

    const filteredStepIds = new Set(
      filteredNodes.filter((n) => n.kind === "step").map((n) => n.id)
    );
    const stepNodes =
      statusFilter === "all" && searchTokens.length === 0
        ? allSteps
        : allSteps.filter(
            (s) =>
              filteredStepIds.has(s.id) ||
              (subitemsByStep.get(s.id)?.length ?? 0) > 0 ||
              (subitemsByStep.get(s.step_id)?.length ?? 0) > 0 ||
              (conceptsByStep.get(s.step_id)?.length ?? 0) > 0
          );

    const positions = new Map<
      string,
      { x: number; y: number; w: number; h: number }
    >();
    let yCursor = 24;
    const stepX = 24;
    const stepW = 264;
    const stepH = 46;
    const subX = 336;
    const subW = 252;
    const subH = 34;
    const conceptX = hasAnySubitems ? 632 : 336;
    const conceptW = 228;
    const conceptH = 32;

    for (const sNode of stepNodes) {
      const subs =
        subitemsByStep.get(sNode.id) ?? subitemsByStep.get(sNode.step_id) ?? [];
      const concepts = conceptsByStep.get(sNode.step_id) ?? [];
      const subColH = subs.length * (subH + 8);
      const conceptColH = concepts.length * (conceptH + 8);
      const rowHeight = Math.max(stepH + 14, subColH, conceptColH);
      const stepY = yCursor + Math.max(0, (rowHeight - stepH) / 2 - 4);
      positions.set(sNode.id, { x: stepX, y: stepY, w: stepW, h: stepH });

      subs.forEach((subNode, idx) => {
        positions.set(subNode.id, {
          x: subX,
          y: yCursor + idx * (subH + 8),
          w: subW,
          h: subH,
        });
      });

      concepts.forEach((cNode, idx) => {
        positions.set(cNode.id, {
          x: conceptX,
          y: yCursor + idx * (conceptH + 8),
          w: conceptW,
          h: conceptH,
        });
      });

      yCursor += rowHeight + 22;
    }

    let width = stepX + stepW + 32;
    if (hasAnyConcepts) {
      width = conceptX + conceptW + 28;
    } else if (hasAnySubitems) {
      width = subX + subW + 28;
    }
    const height = Math.max(220, yCursor + 12);

    return { positions, width, height, stepNodes };
  }, [filteredNodes, graph, statusFilter, searchTokens]);

  if (loading) {
    return (
      <div className="read">
        <p className="hint">Carregando mapa de conhecimento…</p>
      </div>
    );
  }

  if (!graph || graph.nodes.length === 0) {
    return (
      <div className="read">
        <div className="qa" style={{ padding: 24 }}>
          <p style={{ margin: "0 0 6px", fontWeight: 600 }}>Mapa ainda vazio</p>
          <p className="hint" style={{ margin: 0 }}>
            Crie ou aprove um roadmap para visualizar os passos e conceitos conectados.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="read">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          marginBottom: 14,
        }}
      >
        <div className="legend">
          <span>
            <i style={{ background: "var(--ac, #c8f25b)" }} />
            Dominado (evidenciado/manual)
          </span>
          <span>
            <i style={{ background: "var(--c, #f4be57)" }} />
            Praticando
          </span>
          <span>
            <i style={{ background: "var(--p, #78afff)" }} />
            Estudando
          </span>
          <span>
            <i style={{ background: "var(--line-h, #3a4350)" }} />
            Não visto
          </span>
        </div>

        <div
          style={{
            display: "flex",
            gap: 8,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          <input
            type="search"
            aria-label="Filtrar conceitos ou subtópicos"
            placeholder="Filtrar conceitos ou subtópicos…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{
              minHeight: 30,
              padding: "4px 10px",
              fontSize: 12,
              borderRadius: 8,
              border: "1px solid var(--line, #252b35)",
              background: "var(--s1, #11141a)",
              color: "var(--tx, #e9ecf0)",
              minWidth: 200,
              outline: "none",
            }}
          />

          <select
            className="select"
            aria-label="Filtrar por status"
            style={{ minHeight: 30, padding: "4px 8px", fontSize: 12, width: "auto" }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as RoadmapStatus | "all")}
          >
            <option value="all">Todos os status</option>
            <option value="not_seen">Não visto</option>
            <option value="studying">Estudando</option>
            <option value="practicing">Praticando</option>
            <option value="mastered">Dominado</option>
          </select>

          <div className="seg" role="group" aria-label="Modo de visualização do mapa">
            <button
              type="button"
              aria-pressed={viewMode === "grid"}
              onClick={() => setViewMode("grid")}
            >
              Grade Visual
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "svg"}
              onClick={() => setViewMode("svg")}
            >
              Grafo SVG
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "list"}
              onClick={() => setViewMode("list")}
            >
              Lista
            </button>
          </div>
        </div>
      </div>

      {viewMode === "grid" && (
        <>
          <div
            data-testid="mastery-banner"
            style={{
              background: "var(--s1, #11141a)",
              border: "1px solid var(--line, #252b35)",
              borderRadius: 10,
              padding: "12px 14px",
              marginBottom: 14,
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 12,
                flexWrap: "wrap",
                marginBottom: 8,
              }}
            >
              <span
                style={{
                  color: "var(--tx, #e9ecf0)",
                  fontSize: 13,
                  fontWeight: 600,
                }}
              >
                {masteryStats.masteredSubtopics}/{masteryStats.totalSubtopics} subtópicos
                dominados ({masteryStats.pct}%)
              </span>
              <span
                style={{
                  color: "var(--ac, #c8f25b)",
                  fontFamily: MONO,
                  fontSize: 12,
                }}
              >
                {masteryStats.consolidatedConcepts} conceitos consolidados
              </span>
            </div>
            <div
              role="progressbar"
              aria-valuenow={masteryStats.pct}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Progresso de domínio do estudo"
              style={{
                height: 6,
                borderRadius: 999,
                background: "#1b2029",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${masteryStats.pct}%`,
                  height: "100%",
                  background: "var(--ac, #c8f25b)",
                  borderRadius: 999,
                  transition: "width 200ms ease",
                }}
              />
            </div>
          </div>

          {selectedInspector && (
            <div
              data-testid="concept-inspector"
              style={{
                background: "var(--s1, #11141a)",
                border: "1px solid var(--ac, #c8f25b)",
                borderRadius: 12,
                padding: 16,
                marginBottom: 16,
              }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  gap: 12,
                  marginBottom: 10,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div
                    style={{
                      fontSize: 11.5,
                      color: "var(--mu, #8d96a3)",
                      fontFamily: MONO,
                      marginBottom: 4,
                    }}
                  >
                    {selectedInspector.moduleTitle}
                  </div>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      flexWrap: "wrap",
                    }}
                  >
                    <h4
                      style={{
                        margin: 0,
                        fontSize: 15,
                        fontWeight: 600,
                        color: "var(--tx, #e9ecf0)",
                      }}
                    >
                      {selectedInspector.title}
                    </h4>
                    <span className="pill" data-s={selectedInspector.status}>
                      {STATUS_LABEL[selectedInspector.status]}
                    </span>
                  </div>
                </div>

                <button
                  type="button"
                  aria-label="Fechar inspetor"
                  onClick={() => setSelectedInspector(null)}
                  style={{
                    border: "1px solid var(--line, #252b35)",
                    background: "transparent",
                    color: "var(--mu, #8d96a3)",
                    borderRadius: 6,
                    width: 26,
                    height: 26,
                    cursor: "pointer",
                    fontSize: 15,
                    lineHeight: 1,
                    flex: "none",
                  }}
                >
                  ×
                </button>
              </div>

              {selectedInspector.tags.length > 0 && (
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    gap: 6,
                    marginBottom: 12,
                  }}
                >
                  {selectedInspector.tags.map((tag) => (
                    <span
                      key={tag}
                      style={{
                        fontFamily: MONO,
                        fontSize: 11,
                        padding: "2px 7px",
                        borderRadius: 999,
                        border: "1px solid var(--line, #252b35)",
                        color: "var(--mu, #8d96a3)",
                        background: "rgba(255, 255, 255, 0.02)",
                      }}
                    >
                      #{tag}
                    </span>
                  ))}
                </div>
              )}

              {selectedInspector.cards.length > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  {selectedInspector.cards.map((card) => {
                    const copyId = `${selectedInspector.id}:${card.id}`;
                    const isCode = Boolean(card.example_language?.trim());
                    return (
                      <div
                        key={card.id}
                        style={{
                          border: "1px solid var(--line, #252b35)",
                          borderRadius: 10,
                          padding: 12,
                          background: "rgba(255, 255, 255, 0.015)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                        }}
                      >
                        {selectedInspector.cards.length > 1 && (
                          <div
                            style={{
                              fontSize: 12.5,
                              fontWeight: 600,
                              color: "var(--ac, #c8f25b)",
                            }}
                          >
                            {card.concept}
                          </div>
                        )}

                        {card.one_liner && (
                          <div style={{ fontSize: 13.5, color: "var(--tx, #e9ecf0)" }}>
                            <strong style={{ color: "var(--ac, #c8f25b)" }}>
                              Regra-chave:{" "}
                            </strong>
                            <strong>{card.one_liner}</strong>
                          </div>
                        )}

                        {card.mental_model && (
                          <div style={{ fontSize: 12.5, color: "var(--mu, #8d96a3)" }}>
                            <strong style={{ color: "var(--tx, #e9ecf0)" }}>
                              Modelo mental:{" "}
                            </strong>
                            {card.mental_model}
                          </div>
                        )}

                        {card.example && (
                          <div
                            style={{
                              border: "1px solid var(--line, #252b35)",
                              borderRadius: 8,
                              background: "#0b0e13",
                              overflow: "hidden",
                            }}
                          >
                            <div
                              style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                padding: "5px 10px",
                                borderBottom: "1px solid var(--line, #252b35)",
                                fontSize: 11,
                                fontFamily: MONO,
                                color: "var(--mu, #8d96a3)",
                              }}
                            >
                              <span>
                                {isCode
                                  ? card.example_language
                                  : "Exemplo / Aplicação"}
                              </span>
                              <button
                                type="button"
                                className="btn btn-ghost"
                                style={{
                                  minHeight: 22,
                                  padding: "0 8px",
                                  fontSize: 11,
                                }}
                                onClick={() =>
                                  handleCopyExample(copyId, card.example ?? "")
                                }
                              >
                                {copiedKey === copyId ? "Copiado" : "Copiar"}
                              </button>
                            </div>
                            {isCode ? (
                              <pre
                                style={{
                                  margin: 0,
                                  padding: "10px 12px",
                                  overflowX: "auto",
                                  fontFamily: MONO,
                                  fontSize: 12,
                                  color: "var(--tx, #e9ecf0)",
                                }}
                              >
                                <code>{card.example}</code>
                              </pre>
                            ) : (
                              <div
                                style={{
                                  padding: "10px 12px",
                                  fontSize: 12.5,
                                  lineHeight: 1.5,
                                  color: "var(--tx, #e9ecf0)",
                                  whiteSpace: "pre-wrap",
                                }}
                              >
                                {card.example}
                              </div>
                            )}
                          </div>
                        )}

                        {card.gotcha && (
                          <div
                            style={{
                              borderLeft: "2px solid #f4be57",
                              background: "rgba(244, 190, 87, 0.08)",
                              padding: "7px 10px",
                              borderRadius: "0 6px 6px 0",
                              fontSize: 12,
                              color: "#f4be57",
                            }}
                          >
                            <strong>Armadilha: </strong>
                            <span style={{ color: "var(--tx, #e9ecf0)" }}>
                              {card.gotcha}
                            </span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p
                  className="hint"
                  style={{
                    margin: "4px 0 0",
                    fontSize: 12.5,
                    color: "var(--mu, #8d96a3)",
                  }}
                >
                  Ainda não consolidado — abra a aula para praticar e gerar seu card de
                  domínio.
                </p>
              )}

              <div
                style={{
                  display: "flex",
                  justifyContent: "flex-end",
                  marginTop: 12,
                }}
              >
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ minHeight: 30, padding: "0 12px", fontSize: 12.5 }}
                  onClick={() => {
                    if (selectedInspector.subitemId && onSelectSubitem) {
                      onSelectSubitem(
                        selectedInspector.stepId,
                        selectedInspector.subitemId
                      );
                    } else {
                      onSelectStep(selectedInspector.stepId);
                    }
                  }}
                >
                  Abrir aula →
                </button>
              </div>
            </div>
          )}

          {moduleCards.length === 0 ? (
            <div className="qa" style={{ padding: 20 }}>
              <p className="hint" style={{ margin: 0 }}>
                Nenhum módulo, subtópico ou conceito corresponde ao filtro atual.
              </p>
            </div>
          ) : (
            <div
              data-testid="skill-grid"
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))",
                gap: 14,
              }}
            >
              {moduleCards.map((mod) => {
                const modPct =
                  mod.totalCount > 0
                    ? Math.round((mod.masteredCount / mod.totalCount) * 100)
                    : 0;
                const isActiveMod = mod.stepNode.step_id === activeItemId;
                return (
                  <div
                    key={mod.stepNode.id}
                    style={{
                      background: "var(--s1, #11141a)",
                      border: `1px solid ${
                        isActiveMod
                          ? "var(--ac, #c8f25b)"
                          : "var(--line, #252b35)"
                      }`,
                      borderRadius: 12,
                      padding: 14,
                      display: "flex",
                      flexDirection: "column",
                      gap: 10,
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: 8,
                      }}
                    >
                      <button
                        type="button"
                        onClick={() => onSelectStep(mod.stepNode.step_id)}
                        style={{
                          background: "none",
                          border: "none",
                          padding: 0,
                          textAlign: "left",
                          cursor: "pointer",
                          color: "var(--tx, #e9ecf0)",
                          fontSize: 14,
                          fontWeight: 600,
                          lineHeight: 1.3,
                        }}
                      >
                        {mod.stepNode.label}
                      </button>
                      <span className="pill" data-s={mod.stepNode.status}>
                        {STATUS_LABEL[mod.stepNode.status]}
                      </span>
                    </div>

                    <div>
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          fontSize: 11.5,
                          fontFamily: MONO,
                          color: "var(--mu, #8d96a3)",
                          marginBottom: 5,
                        }}
                      >
                        <span>
                          {mod.masteredCount}/{mod.totalCount} dominados
                        </span>
                        <span>{modPct}%</span>
                      </div>
                      <div
                        style={{
                          height: 4,
                          borderRadius: 999,
                          background: "#1b2029",
                          overflow: "hidden",
                        }}
                      >
                        <div
                          style={{
                            width: `${modPct}%`,
                            height: "100%",
                            background: "var(--ac, #c8f25b)",
                            borderRadius: 999,
                          }}
                        />
                      </div>
                    </div>

                    {mod.subtopics.length > 0 && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                        {mod.subtopics.map(({ node, subitemId, cards }) => {
                          const stroke = nodeStroke(node.status);
                          const isSelected =
                            selectedInspector?.id === node.id ||
                            isSubitemActive(node, activeSubitemId);
                          return (
                            <button
                              key={node.id}
                              type="button"
                              onClick={() => {
                                const tags = Array.from(
                                  new Set(
                                    cards.flatMap((c) => c.tags ?? [])
                                  )
                                );
                                setSelectedInspector({
                                  id: node.id,
                                  title: node.label,
                                  stepId: node.step_id,
                                  subitemId,
                                  moduleTitle: mod.stepNode.label,
                                  status: node.status,
                                  tags,
                                  cards: cards.map(cardToInspectorItem),
                                });
                              }}
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 6,
                                padding: "5px 9px",
                                borderRadius: 8,
                                border: `1px solid ${
                                  isSelected ? "#e9ecf0" : stroke
                                }`,
                                background: nodeFill(node.status),
                                color: "var(--tx, #e9ecf0)",
                                fontSize: 12,
                                cursor: "pointer",
                                textAlign: "left",
                              }}
                            >
                              {node.status === "mastered" ? (
                                <span
                                  aria-hidden="true"
                                  style={{ color: "#c8f25b", fontWeight: 700 }}
                                >
                                  ✓
                                </span>
                              ) : (
                                <span
                                  aria-hidden="true"
                                  style={{
                                    width: 6,
                                    height: 6,
                                    borderRadius: "50%",
                                    background: stroke,
                                  }}
                                />
                              )}
                              <span>{node.label}</span>
                              {cards.length > 0 && (
                                <span
                                  style={{
                                    fontFamily: MONO,
                                    fontSize: 10.5,
                                    padding: "1px 5px",
                                    borderRadius: 999,
                                    background: "rgba(200, 242, 91, 0.14)",
                                    color: "var(--ac, #c8f25b)",
                                  }}
                                >
                                  {cards.length}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {mod.concepts.length > 0 && (
                      <div
                        style={{
                          borderTop: "1px solid var(--line, #252b35)",
                          paddingTop: 8,
                          display: "flex",
                          flexWrap: "wrap",
                          gap: 6,
                        }}
                      >
                        {mod.concepts.map((concept) => {
                          const stroke = nodeStroke(concept.status);
                          const isSelected =
                            selectedInspector?.id === concept.id;
                          return (
                            <button
                              key={concept.id}
                              type="button"
                              onClick={() =>
                                setSelectedInspector({
                                  id: concept.id,
                                  title: concept.label,
                                  stepId: mod.stepNode.step_id,
                                  subitemId: concept.subitemId,
                                  moduleTitle: mod.stepNode.label,
                                  status: concept.status,
                                  tags: concept.card.tags ?? [],
                                  cards: [concept.card],
                                })
                              }
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 5,
                                padding: "3px 8px",
                                borderRadius: 999,
                                border: `1px dashed ${
                                  isSelected ? "#e9ecf0" : stroke
                                }`,
                                background: "transparent",
                                color: "var(--mu, #8d96a3)",
                                fontSize: 11.5,
                                fontFamily: MONO,
                                cursor: "pointer",
                              }}
                            >
                              <span>◆</span>
                              <span style={{ color: "var(--tx, #e9ecf0)" }}>
                                {concept.label}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}

      {viewMode !== "grid" && graph.file_path && (
        <div className="path-bar" style={{ marginBottom: 16 }}>
          <span title={graph.file_path}>{graph.file_path}</span>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
            onClick={() => {
              void navigator.clipboard?.writeText(graph.file_path);
              onToast("Caminho do grafo copiado");
            }}
          >
            Copiar caminho
          </button>
        </div>
      )}

      {viewMode === "svg" && (
        <div className="graph-canvas-wrap">
          <svg
            width={layout.width}
            height={layout.height}
            viewBox={`0 0 ${layout.width} ${layout.height}`}
            role="img"
            aria-label="Fluxograma hierárquico de conhecimento do estudo"
          >
            <defs>
              <marker
                id="kg-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#8d96a3" />
              </marker>
            </defs>

            {graph.edges.map((edge, idx) => {
              const fromPos = layout.positions.get(edge.from_id);
              const toPos = layout.positions.get(edge.to_id);
              if (!fromPos || !toPos) return null;

              const isStepSequence = edge.relation === "sequência";
              const isSubSequence = edge.relation === "next_subitem";

              if (isStepSequence || isSubSequence) {
                const x1 = fromPos.x + fromPos.w / 2;
                const y1 = fromPos.y + fromPos.h;
                const x2 = toPos.x + toPos.w / 2;
                const y2 = toPos.y - 2;
                return (
                  <line
                    key={`${edge.from_id}-${edge.to_id}-${idx}`}
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y2}
                    stroke={isStepSequence ? "#3a4350" : "#252b35"}
                    strokeWidth={1.5}
                    markerEnd="url(#kg-arrow)"
                  />
                );
              }

              // Ramificação ortogonal estilo UML do passo para subtópico ou conceito
              const x1 = fromPos.x + fromPos.w;
              const y1 = fromPos.y + fromPos.h / 2;
              const x2 = toPos.x;
              const y2 = toPos.y + toPos.h / 2;
              const midX = x1 + (x2 - x1) / 2;
              const d = `M ${x1} ${y1} L ${midX} ${y1} L ${midX} ${y2} L ${x2} ${y2}`;

              return (
                <path
                  key={`${edge.from_id}-${edge.to_id}-${idx}`}
                  d={d}
                  fill="none"
                  stroke="#252b35"
                  strokeWidth={1.25}
                  strokeDasharray={edge.relation === "contains" ? undefined : "4 3"}
                />
              );
            })}

            {filteredNodes.map((node) => {
              const pos = layout.positions.get(node.id);
              if (!pos) return null;
              const isSub = node.kind === "subitem";
              const isStep = node.kind === "step";
              const isSelected = isSub
                ? isSubitemActive(node, activeSubitemId)
                : isStep && node.step_id === activeItemId;
              const maxChars = isStep ? 30 : isSub ? 28 : 25;

              return (
                <g
                  key={node.id}
                  style={{ cursor: "pointer" }}
                  onClick={() => handleNodeClick(node)}
                >
                  <rect
                    x={pos.x}
                    y={pos.y}
                    width={pos.w}
                    height={pos.h}
                    rx={isStep ? 8 : 6}
                    fill={nodeFill(node.status)}
                    stroke={isSelected ? "#e9ecf0" : nodeStroke(node.status)}
                    strokeWidth={isSelected ? 2 : 1.25}
                  />
                  <circle
                    cx={pos.x + 12}
                    cy={pos.y + pos.h / 2}
                    r={3.5}
                    fill={nodeStroke(node.status)}
                  />
                  <text
                    x={pos.x + 22}
                    y={pos.y + pos.h / 2 + 4}
                    fill="#e9ecf0"
                    fontSize={isStep ? 12.5 : 11.5}
                    fontFamily="Hanken Grotesk, system-ui, sans-serif"
                    fontWeight={isStep ? 600 : isSub ? 500 : 400}
                  >
                    {truncateLabel(node.label, maxChars)}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}

      {viewMode === "list" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {filteredNodes.map((node) => (
            <button
              key={node.id}
              type="button"
              className="file-manifest-row"
              style={{ cursor: "pointer", textAlign: "left", width: "100%" }}
              onClick={() => handleNodeClick(node)}
            >
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 2,
                  minWidth: 0,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                  <span className="badge-mono">
                    {node.kind === "step"
                      ? "passo"
                      : node.kind === "subitem"
                      ? "subtópico"
                      : "conceito"}
                  </span>
                  <span
                    style={{
                      color: "var(--paper)",
                      fontSize: 13.5,
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {node.label}
                  </span>
                </div>
                {node.one_liner && (
                  <span
                    className="hint"
                    style={{
                      fontSize: 12,
                      color: "var(--mu, #8d96a3)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {node.one_liner}
                  </span>
                )}
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flex: "none" }}>
                <span className="hint mono" style={{ fontSize: 11 }}>
                  {node.status_origin} · {node.evidence_count} ev.
                </span>
                <span className="pill" data-s={node.status}>
                  {STATUS_LABEL[node.status]}
                </span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
