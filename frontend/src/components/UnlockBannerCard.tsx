import type {
  CompletedSubitemInfo,
  UnlockedSubitemInfo,
} from "../types/contracts";

export interface UnlockBannerCardProps {
  completed: CompletedSubitemInfo;
  unlocked: UnlockedSubitemInfo | null;
  onAdvance: (unlocked: UnlockedSubitemInfo) => void;
  onReviewInNotebook: (completed: CompletedSubitemInfo) => void;
  onOpenSummary?: () => void;
  onDismiss?: () => void;
}

export function UnlockBannerCard({
  completed,
  unlocked,
  onAdvance,
  onReviewInNotebook,
  onOpenSummary,
  onDismiss,
}: UnlockBannerCardProps) {
  return (
    <section
      className="unlock-banner-card"
      role="status"
      aria-live="polite"
      aria-label="Subtópico dominado"
    >
      <div className="unlock-banner-head">
        <div className="unlock-banner-badge" aria-hidden="true">
          ✓
        </div>
        <div className="unlock-banner-copy">
          <div className="unlock-banner-title">
            Subtópico dominado: {completed.title}
          </div>
          <div className="unlock-banner-sub">
            {unlocked
              ? `Próximo desbloqueado: ${unlocked.title}`
              : "Parabéns! Você concluiu o último subtópico deste estudo."}
          </div>
        </div>
        {onDismiss && (
          <button
            type="button"
            className="btn btn-ghost btn-icon unlock-banner-close"
            aria-label="Fechar aviso"
            onClick={onDismiss}
          >
            ✕
          </button>
        )}
      </div>

      <div className="unlock-banner-actions">
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => onReviewInNotebook(completed)}
        >
          Revisar no Caderno
        </button>

        {unlocked ? (
          <button
            type="button"
            className="btn btn-primary unlock-banner-cta"
            onClick={() => onAdvance(unlocked)}
          >
            Avançar para {unlocked.title} →
          </button>
        ) : (
          onOpenSummary && (
            <button
              type="button"
              className="btn btn-primary unlock-banner-cta"
              onClick={onOpenSummary}
            >
              Ver resumo da sessão
            </button>
          )
        )}
      </div>
    </section>
  );
}
