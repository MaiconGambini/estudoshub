import { useCallback, useEffect, useMemo, useState } from "react";
import { getReviewQueue, snoozeReview } from "../lib/apiClient";
import type { AttemptOutcome, ReviewItem, ReviewQueueResponse } from "../types/contracts";

interface ReviewQueuePanelProps {
  slug: string;
  queue?: ReviewQueueResponse | null;
  refreshKey?: number;
  disabled?: boolean;
  onQueueChange?: (next: ReviewQueueResponse) => void;
  onStartReview: (item: ReviewItem) => void;
  onToast: (msg: string) => void;
}

const OUTCOME_LABEL: Record<AttemptOutcome, string> = {
  correct: "Correto",
  partial: "Parcial",
  incorrect: "Ajustar",
  pending: "Pendente",
};

function isItemDue(item: ReviewItem): boolean {
  if (!item.due_at) return true;
  const ts = Date.parse(item.due_at);
  if (Number.isNaN(ts)) return true;
  return ts <= Date.now();
}

function formatDueDate(iso: string): string {
  if (!iso) return "agora";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  return new Date(ts).toLocaleDateString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ReviewQueuePanel({
  slug,
  queue: externalQueue,
  refreshKey = 0,
  disabled = false,
  onQueueChange,
  onStartReview,
  onToast,
}: ReviewQueuePanelProps) {
  const [internalQueue, setInternalQueue] = useState<ReviewQueueResponse | null>(
    externalQueue ?? null
  );
  const [loading, setLoading] = useState(false);
  const [snoozingId, setSnoozingId] = useState<string | null>(null);

  useEffect(() => {
    if (externalQueue !== undefined) {
      setInternalQueue(externalQueue);
    }
  }, [externalQueue]);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getReviewQueue(slug);
      setInternalQueue(res);
      onQueueChange?.(res);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao carregar fila de revisão");
    } finally {
      setLoading(false);
    }
  }, [slug, onQueueChange, onToast]);

  useEffect(() => {
    if (externalQueue === undefined) {
      void loadQueue();
    }
  }, [externalQueue, refreshKey, loadQueue]);

  const activeQueue = externalQueue ?? internalQueue;

  const { dueItems, scheduledItems } = useMemo(() => {
    const items = activeQueue?.items ?? [];
    const due: ReviewItem[] = [];
    const scheduled: ReviewItem[] = [];
    for (const item of items) {
      if (isItemDue(item)) {
        due.push(item);
      } else {
        scheduled.push(item);
      }
    }
    return { dueItems: due, scheduledItems: scheduled };
  }, [activeQueue]);

  const handleSnooze = async (item: ReviewItem, days: number) => {
    if (snoozingId) return;
    setSnoozingId(item.id);
    try {
      const updated = await snoozeReview(slug, item.id, { days });
      setInternalQueue(updated);
      onQueueChange?.(updated);
      onToast(`Revisão "${item.title}" adiada +${days}d`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao adiar revisão");
    } finally {
      setSnoozingId(null);
    }
  };

  const renderCard = (item: ReviewItem, isDue: boolean) => {
    const busy = snoozingId === item.id;
    return (
      <article
        key={item.id}
        className={`review-card ${isDue ? "due" : ""}`}
        aria-label={`Revisão ${item.title}`}
        style={{
          position: "relative",
          overflow: "hidden",
          background: "var(--s1, #11141a)",
          borderColor: "var(--line, #252b35)",
          borderRadius: 12,
          paddingLeft: 16,
          boxShadow: isDue ? "inset 3px 0 0 var(--f, #ff8f70)" : undefined,
        }}
      >
        <div className="review-card-head">
          <strong className="review-card-title">{item.title}</strong>
          <span
            className={`badge-mono ${
              item.last_outcome === "correct"
                ? "is-ok"
                : item.last_outcome === "incorrect"
                ? "is-err"
                : ""
            }`}
          >
            {OUTCOME_LABEL[item.last_outcome] ?? item.last_outcome}
          </span>
        </div>

        {item.reason && <p className="review-card-reason">{item.reason}</p>}

        <div className="review-card-meta" style={{ fontVariantNumeric: "tabular-nums" }}>
          <span className="mono">Intervalo: {item.interval_days}d</span>
          <span
            className="mono"
            style={{ color: isDue ? "var(--f, #ff8f70)" : "var(--mu, #8d96a3)", fontWeight: isDue ? 600 : 400 }}
          >
            {isDue ? "Pronta agora" : `Prevista: ${formatDueDate(item.due_at)}`}
          </span>
        </div>

        <div className="review-card-actions">
          <button
            type="button"
            className="btn btn-primary"
            style={{
              background: "var(--ac, #c8f25b)",
              borderColor: "var(--ac, #c8f25b)",
              color: "var(--on-ac, #0a0c0f)",
            }}
            disabled={disabled || busy}
            onClick={() => onStartReview(item)}
          >
            Praticar revisão
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => void handleSnooze(item, 1)}
          >
            Adiar +1d
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => void handleSnooze(item, 3)}
          >
            +3d
          </button>
        </div>
      </article>
    );
  };

  if (loading && !activeQueue) {
    return (
      <section className="pane" role="tabpanel">
        <p className="hint" style={{ margin: 0 }}>
          Carregando fila de revisão…
        </p>
      </section>
    );
  }

  return (
    <section className="pane" role="tabpanel" aria-label="Fila de revisão espaçada">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <p className="hint" style={{ margin: 0 }}>
          Revisões espaçadas baseadas em tentativas reais.
        </p>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ minHeight: 26, padding: "0 8px", fontSize: 11 }}
          disabled={loading}
          onClick={() => void loadQueue()}
        >
          Atualizar
        </button>
      </div>

      {dueItems.length === 0 && scheduledItems.length === 0 ? (
        <div className="review-empty">
          <p style={{ margin: "0 0 4px", fontWeight: 600 }}>Nenhuma revisão na fila</p>
          <p className="hint" style={{ margin: 0 }}>
            Ao responder quizzes, checkpoints ou desafios, os conceitos entram automaticamente aqui.
          </p>
        </div>
      ) : (
        <>
          <div className="review-section">
            <div className="eyebrow" style={{ color: dueItems.length > 0 ? "var(--f, #ff8f70)" : undefined }}>
              Prontas para revisar ({dueItems.length})
            </div>
            {dueItems.length === 0 ? (
              <p className="hint" style={{ margin: 0 }}>
                Nenhuma revisão pendente para agora.
              </p>
            ) : (
              <div className="review-list">
                {dueItems.map((item) => renderCard(item, true))}
              </div>
            )}
          </div>

          {scheduledItems.length > 0 && (
            <div className="review-section">
              <div className="eyebrow">
                Agendadas ({scheduledItems.length})
              </div>
              <div className="review-list">
                {scheduledItems.map((item) => renderCard(item, false))}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
