import { useState } from "react";
import type {
  ProgressionMode,
  RoadmapItem,
  RoadmapStatus,
  RoadmapSubitem,
  StudyDetail,
  SubitemLockState,
} from "../types/contracts";

export interface RoadmapSidebarProps {
  study: StudyDetail;
  activeItem?: RoadmapItem;
  activeFile: string | null;
  collapsed: boolean;
  editingRoadmap: boolean;
  roadmapDraft: string;
  expandedSteps: Record<string, boolean>;
  generatingSubguideFor: string | null;
  isStreaming: boolean;
  onToggleCollapse: () => void;
  onToggleEditRoadmap: () => void;
  onChangeRoadmapDraft: (val: string) => void;
  onSaveRoadmap: () => void;
  onCancelEditRoadmap: () => void;
  onToggleStepExpand: (itemId: string) => void;
  onSelectItem: (item: RoadmapItem) => void;
  onOpenStepNotebook: (item: RoadmapItem) => void;
  onSelectSubitem: (item: RoadmapItem, sub: RoadmapSubitem) => void;
  onOpenReview: (item: RoadmapItem, sub: RoadmapSubitem) => void;
  onLockedClick?: (item: RoadmapItem, sub: RoadmapSubitem, reason?: string) => void;
  onToggleProgressionMode: (mode: ProgressionMode) => void;
  onPlacementPass: (item: RoadmapItem, sub: RoadmapSubitem) => void;
  onPlacementQuiz?: (item: RoadmapItem, sub: RoadmapSubitem) => void;
  onCreateSubguide: (itemId: string) => void;
  onOpenSourceFile: (filePath: string) => void;
  onRequestRoadmapProposal: () => void;
  onOpenChallenge?: (item: RoadmapItem) => void;
  onChallengeLockedClick?: (item: RoadmapItem, reason?: string) => void;
  activeChallengeItemId?: string | null;
}

/**
 * Remove prefixos numéricos duplicados do título (ex.: "01 · Passo" -> "Passo",
 * "1.1 · Conceito" -> "Conceito", "1.1 Conceito" -> "Conceito").
 */
export function stripLeadingIndex(title: string): string {
  const trimmed = title.trim();
  const stripped = trimmed
    .replace(/^\d+\.\d+(?:\.\d+)*\s*(?:[·.\-:]\s*|\s+)/, "")
    .replace(/^\d{1,2}\s*[·.\-:]\s*/, "")
    .trim();
  return stripped || trimmed;
}

/**
 * Calcula o estado de trava progressiva de cada subtópico de forma determinística
 * quando o backend ainda não enviou `lock_state` explícito.
 */
export function computeSubitemLockMap(
  items: RoadmapItem[],
  activeSubitemId: string | null | undefined,
  progressionMode: ProgressionMode
): Record<string, { state: SubitemLockState; reason?: string }> {
  const result: Record<string, { state: SubitemLockState; reason?: string }> = {};

  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const prevItem = i > 0 ? items[i - 1] : null;
    const prevItemSubs = prevItem?.subitems ?? [];
    const prevItemDone =
      !prevItem ||
      prevItem.status === "mastered" ||
      (prevItemSubs.length > 0 && prevItemSubs.every((s) => s.status === "mastered"));

    const moduleUnlocked =
      progressionMode === "free" ||
      i === 0 ||
      prevItemDone ||
      item.status !== "not_seen";

    const subs = item.subitems ?? [];
    for (let j = 0; j < subs.length; j++) {
      const sub = subs[j];
      const prevSub = j > 0 ? subs[j - 1] : null;

      if (sub.status === "mastered") {
        result[sub.id] = { state: "mastered" };
        continue;
      }

      if (progressionMode === "free") {
        const isCurrent =
          sub.id === activeSubitemId ||
          sub.status === "studying" ||
          sub.status === "practicing";
        result[sub.id] = { state: isCurrent ? "in_progress" : "available" };
        continue;
      }

      if (sub.lock_state) {
        const isCurrent = sub.id === activeSubitemId && sub.lock_state !== "locked";
        result[sub.id] = {
          state: isCurrent ? "in_progress" : sub.lock_state,
          reason: sub.lock_reason,
        };
        continue;
      }

      const subUnlocked =
        moduleUnlocked &&
        (j === 0 ||
          prevSub?.status === "mastered" ||
          sub.status !== "not_seen" ||
          sub.id === activeSubitemId);

      if (!subUnlocked) {
        const reason = !moduleUnlocked && prevItem
          ? `Conclua ${stripLeadingIndex(prevItem.title)} para desbloquear`
          : prevSub
          ? `Conclua ${i + 1}.${j} para desbloquear ${i + 1}.${j + 1}`
          : "Conclua o subtópico anterior para desbloquear";
        result[sub.id] = { state: "locked", reason };
        continue;
      }

      const isCurrent =
        sub.id === activeSubitemId ||
        sub.status === "studying" ||
        sub.status === "practicing";
      result[sub.id] = { state: isCurrent ? "in_progress" : "available" };
    }
  }

  return result;
}

function SubitemStateIcon({
  state,
  status,
}: {
  state: SubitemLockState;
  status: RoadmapStatus;
}) {
  if (state === "mastered") {
    return (
      <span className="hi-sub-icon is-mastered" aria-hidden="true">
        {/* Mesmo ✓ da marca "Erro aparado": 90°, ponta reta, quina viva. */}
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
          <path
            d="M2.9 8.4 6.5 12 13.1 5.4"
            stroke="var(--ac, #c8f25b)"
            strokeWidth="2.4"
            strokeLinecap="butt"
            strokeLinejoin="miter"
          />
        </svg>
      </span>
    );
  }
  if (state === "locked") {
    return (
      <span className="hi-sub-icon is-locked" aria-hidden="true">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <rect x="4" y="11" width="16" height="10" rx="2" />
          <path d="M8 11V7a4 4 0 0 1 8 0v4" />
        </svg>
      </span>
    );
  }
  if (state === "in_progress") {
    const dotColor =
      status === "practicing" ? "var(--c, #f4be57)" : "var(--p, #78afff)";
    return (
      <span className="hi-sub-icon is-active" aria-hidden="true">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
          <circle cx="8" cy="8" r="6" stroke={dotColor} strokeWidth="1.6" />
          <circle cx="8" cy="8" r="3" fill={dotColor} />
        </svg>
      </span>
    );
  }
  return (
    <span className="hi-sub-icon is-available" aria-hidden="true">
      <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
        <circle cx="8" cy="8" r="5.5" stroke="var(--mu, #8d96a3)" strokeWidth="1.5" />
      </svg>
    </span>
  );
}

export function RoadmapSidebar({
  study,
  activeItem,
  activeFile,
  collapsed,
  editingRoadmap,
  roadmapDraft,
  expandedSteps,
  generatingSubguideFor,
  isStreaming,
  onToggleCollapse,
  onToggleEditRoadmap,
  onChangeRoadmapDraft,
  onSaveRoadmap,
  onCancelEditRoadmap,
  onToggleStepExpand,
  onSelectItem,
  onOpenStepNotebook,
  onSelectSubitem,
  onOpenReview,
  onLockedClick,
  onToggleProgressionMode,
  onPlacementPass,
  onPlacementQuiz,
  onCreateSubguide,
  onOpenSourceFile,
  onRequestRoadmapProposal,
  onOpenChallenge,
  onChallengeLockedClick,
  activeChallengeItemId,
}: RoadmapSidebarProps) {
  const [confirmingPlacementSubId, setConfirmingPlacementSubId] = useState<string | null>(null);
  const progressionMode: ProgressionMode = study.progression_mode ?? "linear_strict";
  const lockMap = computeSubitemLockMap(
    study.roadmap_items,
    study.active_subitem_id,
    progressionMode
  );

  // Progresso global do estudo
  const totalSubs = study.roadmap_items.reduce(
    (acc, it) => acc + (it.subitems?.length || 1),
    0
  );
  const masteredSubs = study.roadmap_items.reduce((acc, it) => {
    if (it.subitems && it.subitems.length > 0) {
      return acc + it.subitems.filter((s) => s.status === "mastered").length;
    }
    return acc + (it.status === "mastered" ? 1 : 0);
  }, 0);
  const globalPct = totalSubs > 0 ? Math.round((masteredSubs / totalSubs) * 100) : 0;

  return (
    <aside className="col col-left roadmap-sidebar" aria-label="Roadmap e fontes">
      <div className="col-head">
        <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
          <span className="eyebrow">Roadmap &amp; Fontes</span>
          {!collapsed && (
            <span
              className="hint mono"
              style={{
                fontSize: 10,
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {!study.roadmap_origin || study.roadmap_origin === "disk_scan"
                ? "Pastas do repo · sem IA"
                : study.roadmap_origin === "awaiting_plan"
                ? "Aguardando aprovação no chat"
                : study.roadmap_origin === "approved"
                ? "Roadmap aprovado"
                : study.roadmap_origin === "template"
                ? "Esqueleto · sem IA"
                : study.roadmap_origin.startsWith("ai:")
                ? `Via ${study.roadmap_origin.slice(3)}`
                : study.roadmap_origin}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: 4 }}>
          {!collapsed && (
            <button
              className="btn btn-ghost"
              type="button"
              style={{ minHeight: 28, padding: "0 8px", fontSize: 11 }}
              onClick={onToggleEditRoadmap}
            >
              {editingRoadmap ? "Lista" : "Editar .md"}
            </button>
          )}
          <button
            className="btn btn-ghost btn-icon flip"
            type="button"
            aria-label={collapsed ? "Expandir roadmap" : "Recolher roadmap"}
            aria-expanded={!collapsed}
            onClick={onToggleCollapse}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="m15 6-6 6 6 6" />
            </svg>
          </button>
        </div>
      </div>

      <span className="rail-hint">Roadmap</span>

      <div className="col-body">
        {editingRoadmap ? (
          <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
            <textarea
              className="textarea mono"
              rows={16}
              style={{ fontSize: 12 }}
              value={roadmapDraft}
              onChange={(e) => onChangeRoadmapDraft(e.target.value)}
            />
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button
                className="btn btn-ghost"
                type="button"
                onClick={onCancelEditRoadmap}
              >
                Cancelar
              </button>
              <button
                className="btn btn-primary"
                type="button"
                onClick={onSaveRoadmap}
              >
                Salvar roadmap.md
              </button>
            </div>
          </div>
        ) : (
          <>
            {study.roadmap_items.length > 0 && (
              <div className="hi-mode-strip">
                <div className="hi-global-prog">
                  <span className="mono">
                    {masteredSubs}/{totalSubs} tópicos · {globalPct}%
                  </span>
                  <div className="hi-progress-track" aria-hidden="true">
                    <div
                      className="hi-progress-fill"
                      style={{ width: `${globalPct}%` }}
                    />
                  </div>
                </div>
                <div
                  className="hi-mode-seg"
                  role="group"
                  aria-label="Modo de progressão"
                >
                  <button
                    type="button"
                    className={`hi-mode-btn ${
                      progressionMode === "linear_strict" ? "active" : ""
                    }`}
                    aria-pressed={progressionMode === "linear_strict"}
                    onClick={() => onToggleProgressionMode("linear_strict")}
                  >
                    Trava progressiva
                  </button>
                  <button
                    type="button"
                    className={`hi-mode-btn ${
                      progressionMode === "free" ? "active" : ""
                    }`}
                    aria-pressed={progressionMode === "free"}
                    onClick={() => onToggleProgressionMode("free")}
                  >
                    Modo livre
                  </button>
                </div>
              </div>
            )}

            {study.roadmap_items.length === 0 ? (
              <div
                style={{
                  padding: "16px 12px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <p
                  className="hint"
                  style={{ margin: 0, fontSize: 12, lineHeight: 1.55 }}
                >
                  Nenhum passo fixado ainda. A IA vai te sondar no chat e propor o guia
                  para você aprovar ou ajustar.
                </p>
                {!isStreaming && (
                  <button
                    type="button"
                    className="btn"
                    style={{ fontSize: 12, minHeight: 32 }}
                    onClick={onRequestRoadmapProposal}
                  >
                    Pedir proposta de guia agora
                  </button>
                )}
              </div>
            ) : (
              <div>
                {study.roadmap_items.map((item, idx) => {
                  const isActive = item.id === activeItem?.id;
                  const isExpanded = expandedSteps[item.id] ?? isActive;
                  const subitems = item.subitems ?? [];
                  const masteredCount = subitems.filter(
                    (s) => s.status === "mastered"
                  ).length;
                  const modTotal = subitems.length > 0 ? subitems.length : 1;
                  const modMastered =
                    subitems.length > 0
                      ? masteredCount
                      : item.status === "mastered"
                      ? 1
                      : 0;
                  const modPct = Math.round((modMastered / modTotal) * 100);
                  const cleanItemTitle = stripLeadingIndex(item.title);
                  const stepNum = String(idx + 1).padStart(2, "0");
                  const challenge = item.challenge_summary ?? null;
                  const challengeLocked = challenge?.status === "locked";
                  const challengeAllSolved =
                    Boolean(challenge) &&
                    (challenge?.total_count ?? 0) > 0 &&
                    (challenge?.solved_count ?? 0) >= (challenge?.total_count ?? 0);
                  const challengeBadge = !challenge
                    ? ""
                    : challenge.skipped
                    ? "Pulado"
                    : challengeAllSolved
                    ? `${challenge.solved_count}/${challenge.total_count} ✓`
                    : `${challenge.solved_count}/${challenge.total_count}`;

                  return (
                    <div
                      key={item.id}
                      className={`phase hi-module ${isActive ? "open" : ""}`}
                    >
                      <div className="hi-module-head">
                        <div className="ph-row-v2 hi-module-row">
                          <button
                            type="button"
                            className="ph-chev"
                            aria-label={
                              isExpanded ? "Recolher subtópicos" : "Expandir subtópicos"
                            }
                            aria-expanded={isExpanded}
                            onClick={() => onToggleStepExpand(item.id)}
                          >
                            {isExpanded ? "▾" : "▸"}
                          </button>
                          <span
                            className="n"
                            style={{
                              fontVariantNumeric: "tabular-nums",
                              color: isActive ? "var(--ac, #c8f25b)" : undefined,
                            }}
                          >
                            {stepNum}
                          </span>
                          <button
                            type="button"
                            className="ph-name hi-module-title"
                            title={item.title}
                            onClick={() => onSelectItem(item)}
                          >
                            {cleanItemTitle}
                          </button>
                          <span
                            className="mono hi-module-counter"
                            title={`${modMastered} de ${modTotal} dominados`}
                          >
                            {modMastered}/{modTotal}
                          </span>
                          <button
                            type="button"
                            className="nb-icon-btn hi-nb-btn"
                            title={`Abrir Caderno do Passo ${stepNum}`}
                            aria-label={`Abrir Caderno de ${item.title}`}
                            onClick={() => onOpenStepNotebook(item)}
                          >
                            <svg
                              width="13"
                              height="13"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2"
                              aria-hidden="true"
                            >
                              <path d="M4 19V5a2 2 0 0 1 2-2h12v16H6a2 2 0 0 0-2 2Z" />
                              <path d="M8 7h6M8 11h6" />
                            </svg>
                          </button>
                        </div>
                        <div className="hi-progress-track hi-module-progress" aria-hidden="true">
                          <div
                            className="hi-progress-fill"
                            style={{ width: `${modPct}%` }}
                          />
                        </div>
                      </div>

                      {isExpanded && (
                        <div className="subitems-tree">
                          {subitems.length > 0 ? (
                            subitems.map((sub, subIdx) => {
                              const lockInfo = lockMap[sub.id] ?? { state: "available" };
                              const state = lockInfo.state;
                              const isSubActive = sub.id === study.active_subitem_id;
                              const isLocked = state === "locked";
                              const isMastered = state === "mastered";
                              const cleanSubTitle = stripLeadingIndex(sub.title);
                              const subIndexLabel = `${idx + 1}.${subIdx + 1}`;
                              const lockTooltip =
                                lockInfo.reason ||
                                sub.lock_reason ||
                                "Conclua o subtópico anterior para desbloquear";

                              const rowClass = [
                                "subitem-row",
                                isLocked
                                  ? "subitem-locked"
                                  : isMastered
                                  ? "subitem-mastered"
                                  : isSubActive || state === "in_progress"
                                  ? "subitem-active active"
                                  : "subitem-available",
                              ]
                                .filter(Boolean)
                                .join(" ");

                              return (
                                <div key={sub.id} className="hi-sub-wrap">
                                  <div
                                    className={rowClass}
                                    title={isLocked ? lockTooltip : sub.title}
                                  >
                                    <SubitemStateIcon state={state} status={sub.status} />
                                    <span
                                      className="mono hi-sub-idx"
                                      aria-hidden="true"
                                    >
                                      {subIndexLabel}
                                    </span>
                                    <button
                                      type="button"
                                      className="subitem-title"
                                      aria-disabled={isLocked ? "true" : undefined}
                                      title={isLocked ? lockTooltip : sub.title}
                                      onClick={() => {
                                        if (isLocked) {
                                          onLockedClick?.(item, sub, lockTooltip);
                                          return;
                                        }
                                        onSelectSubitem(item, sub);
                                      }}
                                    >
                                      {cleanSubTitle}
                                    </button>
                                    {isMastered && (
                                      <button
                                        type="button"
                                        className="hi-sub-chat-btn"
                                        title={`Abrir no Caderno do Passo: ${cleanSubTitle}`}
                                        aria-label={`Abrir Caderno de ${cleanSubTitle}`}
                                        onClick={() => onOpenReview(item, sub)}
                                      >
                                        <svg
                                          width="12"
                                          height="12"
                                          viewBox="0 0 24 24"
                                          fill="none"
                                          stroke="currentColor"
                                          strokeWidth="2"
                                          aria-hidden="true"
                                        >
                                          <path d="M4 19V5a2 2 0 0 1 2-2h12v16H6a2 2 0 0 0-2 2Z" />
                                          <path d="M8 7h6M8 11h6" />
                                        </svg>
                                      </button>
                                    )}
                                  </div>
                                  {isSubActive && !isMastered && !isLocked && (
                                    <div className="hi-placement-row">
                                      {confirmingPlacementSubId === sub.id ? (
                                        <div
                                          className="hi-placement-confirm"
                                          role="group"
                                          aria-label="Confirmar domínio do subtópico"
                                        >
                                          {onPlacementQuiz && (
                                            <button
                                              type="button"
                                              className="hi-placement-btn is-quiz"
                                              onClick={() => {
                                                setConfirmingPlacementSubId(null);
                                                onPlacementQuiz(item, sub);
                                              }}
                                            >
                                              Testar em 1 pergunta
                                            </button>
                                          )}
                                          <button
                                            type="button"
                                            className="hi-placement-btn is-confirm"
                                            onClick={() => {
                                              setConfirmingPlacementSubId(null);
                                              onPlacementPass(item, sub);
                                            }}
                                          >
                                            Confirmar domínio
                                          </button>
                                          <button
                                            type="button"
                                            className="hi-placement-btn is-cancel"
                                            onClick={() => setConfirmingPlacementSubId(null)}
                                          >
                                            Cancelar
                                          </button>
                                        </div>
                                      ) : (
                                        <button
                                          type="button"
                                          className="hi-placement-btn"
                                          onClick={() => setConfirmingPlacementSubId(sub.id)}
                                        >
                                          Já domino isso
                                        </button>
                                      )}
                                    </div>
                                  )}
                                </div>
                              );
                            })
                          ) : isActive ? (
                            <button
                              type="button"
                              className="subguide-create-btn"
                              disabled={generatingSubguideFor === item.id}
                              onClick={() => onCreateSubguide(item.id)}
                            >
                              {generatingSubguideFor === item.id
                                ? "Gerando guia…"
                                : "+ Criar guia de subtópicos"}
                            </button>
                          ) : null}

                          {challenge && challenge.eligible && (
                            <button
                              type="button"
                              className={[
                                "hi-challenge-row",
                                challengeLocked ? "is-locked" : "",
                                item.id === activeChallengeItemId ? "is-active" : "",
                              ]
                                .filter(Boolean)
                                .join(" ")}
                              aria-disabled={challengeLocked ? "true" : undefined}
                              title={
                                challengeLocked
                                  ? "Conclua todos os subtópicos do módulo para liberar o Desafio"
                                  : `Desafio do Módulo · ${challengeBadge}`
                              }
                              onClick={() => {
                                if (challengeLocked) {
                                  onChallengeLockedClick?.(
                                    item,
                                    "Conclua todos os subtópicos do módulo para liberar o Desafio"
                                  );
                                  return;
                                }
                                onOpenChallenge?.(item);
                              }}
                            >
                              <span className="hi-challenge-icon" aria-hidden="true">
                                {challengeLocked ? (
                                  <svg
                                    width="15"
                                    height="15"
                                    viewBox="0 0 24 24"
                                    fill="none"
                                    stroke="currentColor"
                                    strokeWidth="2"
                                  >
                                    <rect x="4" y="11" width="16" height="10" rx="2" />
                                    <path d="M8 11V7a4 4 0 0 1 8 0v4" />
                                  </svg>
                                ) : challengeAllSolved ? (
                                  <svg
                                    width="15"
                                    height="15"
                                    viewBox="0 0 24 24"
                                    fill="none"
                                    stroke="currentColor"
                                    strokeWidth="2"
                                    strokeLinecap="round"
                                    strokeLinejoin="round"
                                  >
                                    <path d="M8 4h8v4a4 4 0 0 1-8 0V4Z" />
                                    <path d="M8 5H5v2a3 3 0 0 0 3 3M16 5h3v2a3 3 0 0 1-3 3" />
                                    <path d="M12 12v4M9 20h6M10 16h4" />
                                  </svg>
                                ) : (
                                  <svg
                                    width="15"
                                    height="15"
                                    viewBox="0 0 24 24"
                                    fill="none"
                                    stroke="currentColor"
                                    strokeWidth="2"
                                    strokeLinecap="round"
                                    strokeLinejoin="round"
                                  >
                                    <path d="m8 6-5 6 5 6M16 6l5 6-5 6" />
                                  </svg>
                                )}
                              </span>
                              <span className="hi-challenge-label">Desafio do Módulo</span>
                              <span className="mono hi-challenge-badge">
                                {challengeBadge}
                              </span>
                              <span className="hi-challenge-dots" aria-hidden="true">
                                {challenge.problems_status
                                  .slice(0, 3)
                                  .map((problemStatus, dotIdx) => (
                                    <span
                                      key={dotIdx}
                                      className={`hi-challenge-dot is-${problemStatus}`}
                                    >
                                      {"EMH"[dotIdx] ?? ""}
                                    </span>
                                  ))}
                              </span>
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {activeItem && activeItem.files.length > 0 && (
              <div className="files">
                <div className="eyebrow">Arquivos da fase · read-only</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {activeItem.files.map((fp) => (
                    <button
                      key={fp}
                      type="button"
                      className={`file ${activeFile === fp ? "in-ctx" : ""}`}
                      onClick={() => onOpenSourceFile(fp)}
                    >
                      <svg
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        aria-hidden="true"
                      >
                        <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z" />
                        <path d="M14 3v6h6" />
                      </svg>
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                        {fp}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
