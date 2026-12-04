import { useEffect, useMemo, useState } from "react";
import { getKnowledgeGraph } from "../lib/apiClient";
import type {
  KnowledgeGraph,
  KnowledgeNode,
  RoadmapStatus,
} from "../types/contracts";

interface KnowledgeGraphPanelProps {
  slug: string;
  activeItemId: string | null;
  activeSubitemId?: string | null;
  refreshKey?: number;
  onSelectStep: (stepId: string) => void;
  onSelectSubitem?: (stepId: string, subitemId: string) => void;
  onToast: (msg: string) => void;
}

const STATUS_LABEL: Record<RoadmapStatus, string> = {
  not_seen: "não visto",
  studying: "estudando",
  practicing: "praticando",
  mastered: "dominado",
};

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

export function KnowledgeGraphPanel({
  slug,
  activeItemId,
  activeSubitemId = null,
  refreshKey = 0,
  onSelectStep,
  onSelectSubitem,
  onToast,
}: KnowledgeGraphPanelProps) {
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<"svg" | "list">("svg");
  const [statusFilter, setStatusFilter] = useState<RoadmapStatus | "all">("all");

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getKnowledgeGraph(slug)
      .then((data) => {
        if (!cancelled) setGraph(data);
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
  }, [slug, refreshKey, onToast]);

  const handleNodeClick = (node: KnowledgeNode) => {
    if (node.kind === "subitem" && onSelectSubitem) {
      onSelectSubitem(node.step_id, resolveSubitemId(node));
      return;
    }
    onSelectStep(node.step_id);
  };

  const filteredNodes = useMemo(() => {
    if (!graph) return [];
    if (statusFilter === "all") return graph.nodes;
    return graph.nodes.filter((n) => n.status === statusFilter);
  }, [graph, statusFilter]);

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
      statusFilter === "all"
        ? allSteps
        : allSteps.filter(
            (s) =>
              filteredStepIds.has(s.id) ||
              (subitemsByStep.get(s.id)?.length ?? 0) > 0 ||
              (subitemsByStep.get(s.step_id)?.length ?? 0) > 0 ||
              (conceptsByStep.get(s.step_id)?.length ?? 0) > 0
          );

    const positions = new Map<string, { x: number; y: number; w: number; h: number }>();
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
      const subs = subitemsByStep.get(sNode.id) ?? subitemsByStep.get(sNode.step_id) ?? [];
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
  }, [filteredNodes, graph, statusFilter]);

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

        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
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

      {graph.file_path && (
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

      {viewMode === "svg" ? (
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
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {filteredNodes.map((node) => (
            <button
              key={node.id}
              type="button"
              className="file-manifest-row"
              style={{ cursor: "pointer", textAlign: "left", width: "100%" }}
              onClick={() => handleNodeClick(node)}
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
