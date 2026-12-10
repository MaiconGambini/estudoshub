import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getStepNotebook, listAttempts, observeMemory, saveStepNotebook } from "../lib/apiClient";
import type {
  AttemptRecord,
  RoadmapStatus,
  RoadmapSubitem,
  StatusOrigin,
  StepNotebook,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { StepPracticeTimeline } from "./StepPracticeTimeline";

export interface ReviewBannerInfo {
  subitemTitle: string;
  activeSubitemTitle?: string;
  onReturnToActive: () => void;
}

interface StepNotebookPanelProps {
  slug: string;
  itemId: string | null;
  refreshKey?: number;
  onToast: (msg: string) => void;
  subitems?: RoadmapSubitem[];
  filterSubitemId?: string | null;
  onClearFilterSubitem?: () => void;
  reviewBanner?: ReviewBannerInfo | null;
  onReviewMistakesInChat?: (summary: string) => void;
}

type NotebookTab = "practice" | "summary" | "notes";

const STATUS_LABEL: Record<RoadmapStatus, string> = {
  not_seen: "não visto",
  studying: "estudando",
  practicing: "praticando",
  mastered: "dominado",
};

const ORIGIN_LABEL: Record<StatusOrigin, string> = {
  manual: "manual",
  observed: "observado pela IA",
  initial: "inicial",
};

const LEGACY_PRACTICE_HEADING_RE = /^##\s+Prática\s*\((?:Acertos|Erros\s+e\s+Dúvidas)\)\s*$/i;
const EXAMPLES_NOTES_HEADING_RE = /^##\s+(?:Exemplos\s+Salvos|Anotações\s+Pessoais)\b/i;
const RAW_ATTEMPT_LINE_RE = /^-\s+\[(?:correct|partial|incorrect|pending)\]\s+/i;

export function stripLegacyPracticeMarkdown(md: string): string {
  const lines = md.split(/\r?\n/);
  const kept: string[] = [];
  let skippingSection = false;

  for (const line of lines) {
    const trimmed = line.trim();
    if (/^#{1,2}\s+/.test(trimmed)) {
      if (LEGACY_PRACTICE_HEADING_RE.test(trimmed) || EXAMPLES_NOTES_HEADING_RE.test(trimmed)) {
        skippingSection = true;
        continue;
      }
      skippingSection = false;
    }
    if (skippingSection) continue;
    if (RAW_ATTEMPT_LINE_RE.test(trimmed)) continue;
    kept.push(line);
  }

  // Strip empty ## headings that have no non-empty body lines before the next heading or EOF
  const finalLines: string[] = [];
  for (let i = 0; i < kept.length; i++) {
    const trimmed = kept[i].trim();
    if (/^##\s+/.test(trimmed)) {
      let hasBody = false;
      for (let j = i + 1; j < kept.length; j++) {
        const nextTrimmed = kept[j].trim();
        if (/^#{1,2}\s+/.test(nextTrimmed)) break;
        if (nextTrimmed.length > 0) {
          hasBody = true;
          break;
        }
      }
      if (!hasBody) continue;
    }
    finalLines.push(kept[i]);
  }

  return finalLines.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

function extractExamplesAndNotesMarkdown(md: string): string {
  const lines = md.split(/\r?\n/);
  const sections: { heading: string; body: string[] }[] = [];
  let current: { heading: string; body: string[] } | null = null;

  for (const line of lines) {
    const trimmed = line.trim();
    if (/^#{1,2}\s+/.test(trimmed)) {
      if (current && current.body.some((l) => l.trim().length > 0)) {
        sections.push(current);
      }
      if (EXAMPLES_NOTES_HEADING_RE.test(trimmed)) {
        current = { heading: line, body: [] };
      } else {
        current = null;
      }
      continue;
    }
    if (current) {
      current.body.push(line);
    }
  }
  if (current && current.body.some((l) => l.trim().length > 0)) {
    sections.push(current);
  }

  if (sections.length === 0) return "";
  return sections
    .map((s) => `${s.heading}\n${s.body.join("\n").trim()}`)
    .join("\n\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function countGroupedExercises(attempts: AttemptRecord[]): number {
  const keys = new Set<string>();
  for (const att of attempts) {
    keys.add(att.task_id?.trim() ? `task:${att.task_id.trim()}` : `id:${att.id}`);
  }
  return keys.size;
}

export function StepNotebookPanel({
  slug,
  itemId,
  refreshKey = 0,
  onToast,
  subitems,
  filterSubitemId = null,
  onClearFilterSubitem,
  reviewBanner = null,
  onReviewMistakesInChat,
}: StepNotebookPanelProps) {
  const [notebook, setNotebook] = useState<StepNotebook | null>(null);
  const [attempts, setAttempts] = useState<AttemptRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<NotebookTab>("summary");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving">("saved");
  const editingRef = useRef(false);
  const saveStateRef = useRef<"saved" | "dirty" | "saving">("saved");
  const lastItemIdRef = useRef<string | null>(null);
  const userPickedTabRef = useRef(false);

  useEffect(() => {
    editingRef.current = editing;
  }, [editing]);

  useEffect(() => {
    saveStateRef.current = saveState;
  }, [saveState]);

  useEffect(() => {
    if (reviewBanner || filterSubitemId) {
      setActiveTab("practice");
    }
  }, [reviewBanner, filterSubitemId]);

  const loadNotebook = useCallback(
    async (
      targetItemId: string,
      isCancelled?: () => boolean,
      preserveActiveEdit = false
    ) => {
      setLoading(true);
      try {
        const [data, stepAttempts] = await Promise.all([
          getStepNotebook(slug, targetItemId),
          listAttempts(slug, targetItemId).catch(() => [] as AttemptRecord[]),
        ]);
        if (isCancelled?.()) return;
        setNotebook(data);
        setAttempts(stepAttempts);
        if (!userPickedTabRef.current) {
          setActiveTab(
            stepAttempts.length > 0 || Boolean(reviewBanner) || Boolean(filterSubitemId)
              ? "practice"
              : "summary"
          );
        }
        if (!(preserveActiveEdit && (editingRef.current || saveStateRef.current === "dirty"))) {
          setDraft(data.content_md);
          setSaveState("saved");
        }
      } catch (err) {
        if (!isCancelled?.()) {
          onToast(err instanceof Error ? err.message : "Erro ao carregar caderno");
        }
      } finally {
        if (!isCancelled?.()) setLoading(false);
      }
    },
    [slug, onToast, reviewBanner, filterSubitemId]
  );

  useEffect(() => {
    if (!itemId) {
      lastItemIdRef.current = null;
      setNotebook(null);
      setAttempts([]);
      return;
    }
    let cancelled = false;
    const itemChanged = lastItemIdRef.current !== itemId;
    lastItemIdRef.current = itemId;
    if (itemChanged) {
      setEditing(false);
      userPickedTabRef.current = false;
    }
    void loadNotebook(itemId, () => cancelled, !itemChanged);
    return () => {
      cancelled = true;
    };
  }, [slug, itemId, refreshKey, loadNotebook]);

  const handleSyncNow = async () => {
    if (!itemId || syncing) return;
    setSyncing(true);
    try {
      const obs = await observeMemory(slug);
      await loadNotebook(itemId);
      onToast(
        obs.observations_added > 0
          ? `Caderno sincronizado (${obs.observations_added} observações)`
          : "Caderno sincronizado"
      );
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao sincronizar caderno");
    } finally {
      setSyncing(false);
    }
  };

  const handleSave = async () => {
    if (!itemId) return;
    setSaving(true);
    setSaveState("saving");
    try {
      const updated = await saveStepNotebook(slug, itemId, draft);
      setNotebook(updated);
      setDraft(updated.content_md);
      setEditing(false);
      setSaveState("saved");
      onToast("Caderno do passo salvo");
    } catch (err) {
      setSaveState("dirty");
      onToast(err instanceof Error ? err.message : "Erro ao salvar caderno");
    } finally {
      setSaving(false);
    }
  };

  const exerciseCount = useMemo(() => countGroupedExercises(attempts), [attempts]);
  const cleanedSummaryMd = useMemo(
    () => (notebook ? stripLegacyPracticeMarkdown(notebook.content_md) : ""),
    [notebook]
  );
  const examplesNotesMd = useMemo(
    () => (notebook ? extractExamplesAndNotesMarkdown(notebook.content_md) : ""),
    [notebook]
  );

  if (!itemId) {
    return (
      <div className="read">
        <div className="qa" style={{ padding: 24 }}>
          <p style={{ margin: "0 0 6px", fontWeight: 600 }}>Nenhum passo selecionado</p>
          <p className="hint" style={{ margin: 0 }}>
            Selecione um item do roadmap à esquerda para abrir seu caderno em Markdown.
          </p>
        </div>
      </div>
    );
  }

  if (loading && !notebook) {
    return (
      <div className="read">
        <p className="hint">Carregando caderno do passo…</p>
      </div>
    );
  }

  if (!notebook) {
    return (
      <div className="read">
        <p className="hint">Caderno não disponível para este passo.</p>
      </div>
    );
  }

  const handleSelectTab = (tab: NotebookTab) => {
    userPickedTabRef.current = true;
    setEditing(false);
    setActiveTab(tab);
  };

  return (
    <div className="read">
      {reviewBanner && (
        <div
          className="notebook-review-banner"
          role="region"
          aria-label="Modo revisão"
          style={{ marginBottom: 14 }}
        >
          <span style={{ fontSize: 13, fontWeight: 600, color: "var(--tx, #e9ecf0)" }}>
            Modo revisão · {reviewBanner.subitemTitle}
          </span>
          <button
            type="button"
            className="btn btn-primary"
            style={{ minHeight: 28, padding: "0 12px", fontSize: 12 }}
            onClick={reviewBanner.onReturnToActive}
          >
            ← Voltar para {reviewBanner.activeSubitemTitle || "aula ativa"}
          </button>
        </div>
      )}

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: 12,
          flexWrap: "wrap",
          marginBottom: 16,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span className="pill" data-s={notebook.status}>
              {STATUS_LABEL[notebook.status]}
            </span>
            <span className="badge-mono">
              origem: {ORIGIN_LABEL[notebook.status_origin] ?? notebook.status_origin}
            </span>
            <span className="badge-mono">
              {notebook.evidence_count}{" "}
              {notebook.evidence_count === 1 ? "evidência" : "evidências"}
            </span>
            <span
              className="hint mono"
              style={{
                fontSize: 11,
                color:
                  saveState === "dirty"
                    ? "var(--c, #f4be57)"
                    : saveState === "saving"
                    ? "var(--p, #78afff)"
                    : "var(--mu, #8d96a3)",
              }}
            >
              {saveState === "saving"
                ? "Salvando…"
                : saveState === "dirty"
                ? "Não salvo"
                : "Salvo"}
            </span>
          </div>
          <h2 style={{ margin: "10px 0 0", fontSize: 22, fontWeight: 600 }}>
            {notebook.title}
          </h2>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn"
            disabled={syncing}
            onClick={() => void handleSyncNow()}
          >
            {syncing ? "Sincronizando…" : "Sincronizar agora"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setDraft(notebook.content_md);
              setEditing((v) => !v);
            }}
          >
            {editing ? "Visualizar" : "Editar .md"}
          </button>
          {editing && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={saving}
              onClick={() => void handleSave()}
            >
              {saving ? "Salvando…" : "Salvar"}
            </button>
          )}
        </div>
      </div>

      {notebook.file_path && (
        <div className="path-bar" style={{ marginBottom: 14 }}>
          <span title={notebook.file_path}>{notebook.file_path}</span>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
            onClick={() => {
              void navigator.clipboard?.writeText(notebook.file_path);
              onToast("Caminho do caderno copiado");
            }}
          >
            Copiar caminho
          </button>
        </div>
      )}

      {/* 3-Tab Navigation */}
      <div
        className="notebook-tabs"
        role="tablist"
        aria-label="Seções do caderno do passo"
        style={{ marginBottom: 16 }}
      >
        <button
          type="button"
          role="tab"
          className={`notebook-tab${activeTab === "practice" && !editing ? " active" : ""}`}
          aria-selected={activeTab === "practice" && !editing}
          onClick={() => handleSelectTab("practice")}
        >
          Prática &amp; Q&amp;A ({exerciseCount})
        </button>
        <button
          type="button"
          role="tab"
          className={`notebook-tab${activeTab === "summary" && !editing ? " active" : ""}`}
          aria-selected={activeTab === "summary" && !editing}
          onClick={() => handleSelectTab("summary")}
        >
          Resumo &amp; Conceitos
        </button>
        <button
          type="button"
          role="tab"
          className={`notebook-tab${activeTab === "notes" && !editing ? " active" : ""}`}
          aria-selected={activeTab === "notes" && !editing}
          onClick={() => handleSelectTab("notes")}
        >
          Exemplos &amp; Notas
        </button>
      </div>

      {editing ? (
        <textarea
          className="textarea mono"
          rows={20}
          style={{ fontSize: 12.5, minHeight: 420 }}
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value);
            setSaveState("dirty");
          }}
        />
      ) : activeTab === "practice" ? (
        <StepPracticeTimeline
          attempts={attempts}
          subitems={subitems}
          initialSubitemFilter={filterSubitemId}
          onFilterSubitemChange={(id) => {
            if (!id) onClearFilterSubitem?.();
          }}
          onReviewMistakesInChat={onReviewMistakesInChat}
        />
      ) : activeTab === "summary" ? (
        <div
          style={{
            border: "1px solid var(--line, #252b35)",
            borderRadius: 12,
            background: "var(--s1, #11141a)",
            padding: "20px 24px",
          }}
        >
          {notebook.evidence_count === 0 && (
            <p
              className="hint"
              style={{
                margin: "0 0 14px",
                padding: "10px 12px",
                borderRadius: 8,
                border: "1px dashed var(--line-h, #3a4350)",
                background: "var(--bg, #0a0c0f)",
                fontSize: 12.5,
              }}
            >
              Preenchido automaticamente conforme você estuda e pratica neste passo, ou clique em
              Sincronizar agora.
            </p>
          )}
          <MarkdownRenderer content={cleanedSummaryMd} className="prose" />
        </div>
      ) : (
        <div
          style={{
            border: "1px solid var(--line, #252b35)",
            borderRadius: 12,
            background: "var(--s1, #11141a)",
            padding: "20px 24px",
            display: "flex",
            flexDirection: "column",
            gap: 14,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <span className="eyebrow">Exemplos salvos &amp; anotações pessoais</span>
            <button
              type="button"
              className="btn"
              style={{ minHeight: 28, padding: "0 10px", fontSize: 12 }}
              onClick={() => {
                setDraft(notebook.content_md);
                setEditing(true);
              }}
            >
              Editar .md
            </button>
          </div>
          {examplesNotesMd ? (
            <MarkdownRenderer content={examplesNotesMd} className="prose" />
          ) : (
            <p className="hint" style={{ margin: 0, fontSize: 13 }}>
              Nenhum exemplo salvo ou anotação pessoal ainda. Clique em Editar .md para adicionar
              suas notas neste passo.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
