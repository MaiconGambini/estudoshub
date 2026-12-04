import { useCallback, useEffect, useRef, useState } from "react";
import { getStepNotebook, listAttempts, observeMemory, saveStepNotebook } from "../lib/apiClient";
import type {
  AttemptOutcome,
  AttemptRecord,
  RoadmapStatus,
  StatusOrigin,
  StepNotebook,
  TaskKind,
} from "../types/contracts";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface StepNotebookPanelProps {
  slug: string;
  itemId: string | null;
  refreshKey?: number;
  onToast: (msg: string) => void;
}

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

const OUTCOME_LABEL: Record<AttemptOutcome, string> = {
  correct: "correto",
  partial: "parcial",
  incorrect: "incorreto",
  pending: "pendente",
};

const KIND_LABEL: Record<TaskKind, string> = {
  quiz: "Quiz",
  checkpoint: "Checkpoint",
  code_full: "Código",
  debug_drill: "Debug",
  parsons: "Parsons",
  feynman_rubric: "Feynman",
  language_output: "Idioma",
  short_answer: "Prática",
};

export function StepNotebookPanel({
  slug,
  itemId,
  refreshKey = 0,
  onToast,
}: StepNotebookPanelProps) {
  const [notebook, setNotebook] = useState<StepNotebook | null>(null);
  const [attempts, setAttempts] = useState<AttemptRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [attemptFilter, setAttemptFilter] = useState<"all" | "mistakes">("all");
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving">("saved");
  const editingRef = useRef(false);
  const saveStateRef = useRef<"saved" | "dirty" | "saving">("saved");
  const lastItemIdRef = useRef<string | null>(null);

  useEffect(() => {
    editingRef.current = editing;
  }, [editing]);

  useEffect(() => {
    saveStateRef.current = saveState;
  }, [saveState]);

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
    [slug, onToast]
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

  return (
    <div className="read">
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
        <div className="path-bar" style={{ marginBottom: 16 }}>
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

      {attempts.length > 0 && (() => {
        const mistakeCount = attempts.filter(
          (a) => a.outcome === "incorrect" || a.outcome === "partial"
        ).length;
        // list_attempts retorna mais recente primeiro; preservar ordem e pegar as 12 mais recentes
        const visibleAttempts = (
          attemptFilter === "mistakes"
            ? attempts.filter((a) => a.outcome === "incorrect" || a.outcome === "partial")
            : attempts
        ).slice(0, 12);

        return (
          <section
            className="attempts-strip"
            aria-label="Tentativas registradas neste passo"
          >
            <div
              className="attempts-strip-head"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <span className="eyebrow">
                Tentativas registradas neste passo ({attempts.length})
              </span>
              {mistakeCount > 0 && (
                <div className="seg" role="group" aria-label="Filtrar tentativas">
                  <button
                    type="button"
                    aria-pressed={attemptFilter === "all"}
                    onClick={() => setAttemptFilter("all")}
                    style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                  >
                    Todas ({attempts.length})
                  </button>
                  <button
                    type="button"
                    aria-pressed={attemptFilter === "mistakes"}
                    onClick={() => setAttemptFilter("mistakes")}
                    style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                  >
                    Erros / parciais ({mistakeCount})
                  </button>
                </div>
              )}
            </div>
            <div className="attempts-list">
              {visibleAttempts.map((att) => {
                const hasDetails =
                  Boolean(att.response_text?.trim()) ||
                  Boolean(att.thinking_draft?.trim()) ||
                  (att.rubric_results && att.rubric_results.length > 0);

                return (
                  <details
                    key={att.id}
                    className="attempt-details"
                    style={{
                      border: "1px solid var(--line, #252b35)",
                      borderRadius: 8,
                      background: "var(--bg, #0a0c0f)",
                      padding: "6px 10px",
                    }}
                  >
                    <summary
                      className="attempt-row"
                      style={{
                        cursor: hasDetails ? "pointer" : "default",
                        listStyle: "none",
                        border: 0,
                        padding: 0,
                        background: "transparent",
                      }}
                    >
                      <span className="badge-mono">
                        {KIND_LABEL[att.task_kind] ?? att.task_kind}
                      </span>
                      <span
                        className={`badge-mono ${
                          att.outcome === "correct"
                            ? "is-ok"
                            : att.outcome === "incorrect"
                            ? "is-err"
                            : ""
                        }`}
                      >
                        {OUTCOME_LABEL[att.outcome] ?? att.outcome}
                      </span>
                      <span className="mono attempt-meta">v{att.revision_number}</span>
                      <span className="mono attempt-meta">
                        dicas: {att.hints_used}
                      </span>
                      {att.runner_passed !== null && att.runner_passed !== undefined && (
                        <span
                          className={`badge-mono ${att.runner_passed ? "is-ok" : "is-err"}`}
                        >
                          runner: {att.runner_passed ? "ok" : "falhou"}
                        </span>
                      )}
                      {att.prompt_summary && (
                        <span className="attempt-summary" title={att.prompt_summary}>
                          {att.prompt_summary}
                        </span>
                      )}
                      {hasDetails && (
                        <span
                          className="mono"
                          style={{
                            marginLeft: "auto",
                            fontSize: 11,
                            color: "var(--mu, #8d96a3)",
                            flex: "none",
                          }}
                        >
                          ver detalhes ▾
                        </span>
                      )}
                    </summary>

                    {hasDetails && (
                      <div
                        style={{
                          marginTop: 10,
                          paddingTop: 10,
                          borderTop: "1px solid var(--line, #252b35)",
                          display: "flex",
                          flexDirection: "column",
                          gap: 10,
                        }}
                      >
                        {att.rubric_results && att.rubric_results.length > 0 && (
                          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <span className="eyebrow">Avaliação (acertos e ajustes)</span>
                            {att.rubric_results.map((r, rIdx) => (
                              <div
                                key={`${att.id}-r-${rIdx}`}
                                style={{
                                  fontSize: 12.5,
                                  lineHeight: 1.45,
                                  color: r.met
                                    ? "var(--ac, #c8f25b)"
                                    : "var(--f, #ff8f70)",
                                }}
                              >
                                <strong>{r.met ? "✓" : "✕"}</strong> {r.criterion}
                                {r.note ? (
                                  <span style={{ color: "var(--mu, #8d96a3)" }}>
                                    {" "}
                                    — {r.note}
                                  </span>
                                ) : null}
                              </div>
                            ))}
                          </div>
                        )}

                        {att.thinking_draft?.trim() && (
                          <div style={{ fontSize: 12, color: "var(--mu, #8d96a3)" }}>
                            <strong style={{ color: "var(--tx, #e9ecf0)" }}>
                              Seu raciocínio:
                            </strong>{" "}
                            {att.thinking_draft}
                          </div>
                        )}

                        {att.response_text?.trim() && (
                          <div>
                            <span className="eyebrow" style={{ display: "block", marginBottom: 4 }}>
                              Sua resposta / código enviado
                            </span>
                            <pre
                              className="mono"
                              style={{
                                margin: 0,
                                padding: "10px 12px",
                                borderRadius: 8,
                                background: "var(--s1, #11141a)",
                                border: "1px solid var(--line, #252b35)",
                                fontSize: 12,
                                lineHeight: 1.5,
                                color: "var(--tx, #e9ecf0)",
                                overflowX: "auto",
                                whiteSpace: "pre-wrap",
                              }}
                            >
                              {att.response_text}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                  </details>
                );
              })}
            </div>
          </section>
        );
      })()}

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
      ) : (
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
          <MarkdownRenderer content={notebook.content_md} className="prose" />
        </div>
      )}
    </div>
  );
}
