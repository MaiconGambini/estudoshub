import { useEffect, useState } from "react";
import { getSessionSummary } from "../lib/apiClient";
import type { SessionSummaryResponse } from "../types/contracts";

interface SessionSummaryModalProps {
  slug: string;
  open: boolean;
  onClose: () => void;
  onStartReviewNow?: () => void;
}

const KPI_STYLE: React.CSSProperties = {
  background: "var(--s1, #11141a)",
  border: 0,
  borderRadius: 0,
};

function formatDateTime(iso?: string | null): string {
  if (!iso) return "Nenhuma agendada";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  return new Date(ts).toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function SessionSummaryModal({
  slug,
  open,
  onClose,
  onStartReviewNow,
}: SessionSummaryModalProps) {
  const [summary, setSummary] = useState<SessionSummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    void getSessionSummary(slug)
      .then((res) => {
        if (!cancelled) setSummary(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Erro ao carregar resumo da sessão");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [slug, open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const accuracy =
    summary && summary.total_attempts > 0
      ? Math.round((summary.independent_correct / summary.total_attempts) * 100)
      : 0;

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div
        className="modal wide"
        role="dialog"
        aria-modal="true"
        aria-labelledby="session-summary-title"
      >
        <div className="modal-head">
          <h2 id="session-summary-title">Resumo da Sessão</h2>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            aria-label="Fechar"
            onClick={onClose}
          >
            ✕
          </button>
        </div>

        <div className="modal-body" style={{ display: "grid", gap: 16 }}>
          {loading && !summary && (
            <p className="hint" style={{ margin: 0 }}>
              Calculando evidências da sessão…
            </p>
          )}

          {error && (
            <div className="reveal bad" style={{ margin: 0 }}>
              {error}
            </div>
          )}

          {summary && (
            <>
              <div
                className="summary-grid"
                style={{
                  gap: 1,
                  background: "var(--line, #252b35)",
                  border: "1px solid var(--line, #252b35)",
                  borderRadius: 14,
                  overflow: "hidden",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                <div className="summary-kpi" style={KPI_STYLE}>
                  <span className="summary-kpi-val is-ok" style={{ color: "var(--ac, #c8f25b)" }}>
                    {summary.independent_correct}
                  </span>
                  <span className="summary-kpi-lbl">Acertos independentes</span>
                  <span className="hint" style={{ margin: 0 }}>sem dica</span>
                </div>
                <div className="summary-kpi" style={KPI_STYLE}>
                  <span className="summary-kpi-val">
                    {summary.assisted_or_partial}
                  </span>
                  <span className="summary-kpi-lbl">Com ajuda / parciais</span>
                  <span className="hint" style={{ margin: 0 }}>com pista ou revisão</span>
                </div>
                <div className="summary-kpi" style={KPI_STYLE}>
                  <span className="summary-kpi-val is-err" style={{ color: "var(--f, #ff8f70)" }}>
                    {summary.incorrect_count}
                  </span>
                  <span className="summary-kpi-lbl">Erros / travamentos</span>
                  <span className="hint" style={{ margin: 0 }}>para reforço</span>
                </div>
                <div className="summary-kpi" style={KPI_STYLE}>
                  <span
                    className="summary-kpi-val"
                    style={{ color: summary.due_reviews > 0 ? "var(--f, #ff8f70)" : undefined }}
                  >
                    {summary.due_reviews}
                  </span>
                  <span className="summary-kpi-lbl">Revisões prontas</span>
                  <span className="hint" style={{ margin: 0 }}>
                    {summary.total_attempts} tentativas totais
                  </span>
                </div>
              </div>

              {summary.total_attempts > 0 && (
                <div
                  role="img"
                  aria-label={`Acurácia independente ${accuracy}%`}
                  style={{ display: "flex", alignItems: "center", gap: 12 }}
                >
                  <span className="eyebrow" style={{ whiteSpace: "nowrap" }}>
                    Acurácia independente
                  </span>
                  <div
                    style={{
                      flex: 1,
                      height: 6,
                      borderRadius: 4,
                      background: "var(--line, #252b35)",
                      overflow: "hidden",
                    }}
                  >
                    <i
                      style={{
                        display: "block",
                        height: "100%",
                        width: `${accuracy}%`,
                        borderRadius: 4,
                        background: "var(--ac, #c8f25b)",
                      }}
                    />
                  </div>
                  <span
                    className="mono"
                    style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}
                  >
                    {accuracy}%
                  </span>
                </div>
              )}

              <div className="summary-topics-grid">
                <div className="summary-box">
                  <div className="eyebrow" style={{ marginBottom: 8 }}>
                    Pontos firmes
                  </div>
                  {summary.strong_topics.length === 0 ? (
                    <p className="hint" style={{ margin: 0 }}>
                      Ainda sem tópicos consolidados sem ajuda.
                    </p>
                  ) : (
                    <ul className="summary-list">
                      {summary.strong_topics.map((t, idx) => (
                        <li key={idx}>
                          <span className="summary-dot is-ok" aria-hidden="true" />
                          <span>{t}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="summary-box">
                  <div className="eyebrow" style={{ marginBottom: 8 }}>
                    Pontos para reforçar
                  </div>
                  {summary.weak_topics.length === 0 ? (
                    <p className="hint" style={{ margin: 0 }}>
                      Nenhum ponto crítico pendente no momento.
                    </p>
                  ) : (
                    <ul className="summary-list">
                      {summary.weak_topics.map((t, idx) => (
                        <li key={idx}>
                          <span className="summary-dot is-err" aria-hidden="true" />
                          <span>{t}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div className="summary-box">
                <div className="eyebrow" style={{ marginBottom: 6 }}>
                  Próxima ação recomendada
                </div>
                <p style={{ margin: "0 0 8px", fontWeight: 500 }}>
                  {summary.recommended_next_action ||
                    "Continue praticando o passo ativo com tentativas independentes."}
                </p>
                <div className="hint mono" style={{ margin: 0, fontSize: 12 }}>
                  Próxima revisão agendada: {formatDateTime(summary.next_review_at)}
                </div>
              </div>
            </>
          )}
        </div>

        <div className="modal-foot">
          {summary && summary.due_reviews > 0 && onStartReviewNow && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                onClose();
                onStartReviewNow();
              }}
            >
              Iniciar revisão agora ({summary.due_reviews})
            </button>
          )}
          <button type="button" className="btn" onClick={onClose}>
            Fechar
          </button>
        </div>
      </div>
    </>
  );
}
