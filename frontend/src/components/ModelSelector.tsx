import { useEffect, useRef, useState, type CSSProperties } from "react";
import type {
  EffortLevel,
  ModelOption,
  ProviderId,
  ProviderStatus,
} from "../types/contracts";

interface ModelSelectorProps {
  providers: ProviderStatus[];
  provider: ProviderId;
  model: string;
  effort: EffortLevel;
  onChange: (next: { provider: ProviderId; model: string; effort: EffortLevel }) => void;
  onOpenConnections?: () => void;
}

const EFFORT_LABELS: Record<EffortLevel, string> = {
  none: "Off",
  minimal: "Mín",
  low: "Baixo",
  medium: "Médio",
  high: "Alto",
  xhigh: "X-Alto",
  max: "Máx",
  ultra: "Ultra",
};

const FALLBACK_EFFORTS: EffortLevel[] = ["low", "medium", "high"];

function getModelEffortLevels(option?: ModelOption): EffortLevel[] {
  if (!option) return FALLBACK_EFFORTS;
  if (!option.supports_effort) return [];
  if (option.effort_levels && option.effort_levels.length > 0) {
    return option.effort_levels;
  }
  return FALLBACK_EFFORTS;
}

function resolveEffortForModel(option: ModelOption, current: EffortLevel): EffortLevel {
  const levels = getModelEffortLevels(option);
  if (levels.length === 0) return option.default_effort;
  if (levels.includes(current)) return current;
  if (levels.includes(option.default_effort)) return option.default_effort;
  return levels[0];
}

export function ModelSelector({
  providers,
  provider,
  model,
  effort,
  onChange,
  onOpenConnections,
}: ModelSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const currentModelOption = providers
    .flatMap((p) => p.models)
    .find((m) => m.provider === provider && m.id === model);

  const currentProvider = providers.find((p) => p.provider === provider);
  const currentProviderAvailable = currentProvider?.available ?? true;
  const isCurrentApi = currentProvider?.transport === "api";
  const displayLabel = currentModelOption?.label ?? model;
  const availableEfforts = getModelEffortLevels(currentModelOption);
  const supportsEffort = availableEfforts.length > 0;
  const effectiveEffort =
    currentModelOption && supportsEffort
      ? resolveEffortForModel(currentModelOption, effort)
      : effort;

  useEffect(() => {
    if (
      currentModelOption &&
      availableEfforts.length > 0 &&
      !availableEfforts.includes(effort)
    ) {
      onChange({
        provider,
        model,
        effort: resolveEffortForModel(currentModelOption, effort),
      });
    }
  }, [availableEfforts, currentModelOption, effort, model, onChange, provider]);

  const transportBadgeStyle = (isApi: boolean): CSSProperties => ({
    fontFamily: "var(--f-mono, monospace)",
    fontSize: 10,
    lineHeight: 1,
    padding: "2px 5px",
    borderRadius: 4,
    border: isApi
      ? "1px solid rgba(200, 242, 91, 0.35)"
      : "1px solid var(--line-strong, #333b48)",
    color: isApi ? "var(--ac, #c8f25b)" : "var(--mu, #8d96a3)",
    letterSpacing: "0.02em",
    flexShrink: 0,
  });

  return (
    <div className="model-sel" ref={rootRef}>
      <button
        className="model-btn"
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Modelo e esforço"
        onClick={() => setOpen((prev) => !prev)}
      >
        <i
          className={`eh-prov-dot ${currentProviderAvailable ? "is-ok" : "is-warn"}`}
          aria-hidden="true"
        />
        <span>{displayLabel}</span>
        <span
          style={transportBadgeStyle(isCurrentApi)}
          title={isCurrentApi ? "API Key (pago por uso)" : "Assinatura (CLI)"}
        >
          {isCurrentApi ? "API" : "CLI"}
        </span>
        {supportsEffort && (
          <span className="eff">{EFFORT_LABELS[effectiveEffort] ?? effectiveEffort}</span>
        )}
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>

      {open && (
        <div className="model-pop" role="menu" aria-label="Selecionar modelo e esforço">
          {providers.map((prov) => {
            const isApi = prov.transport === "api";
            return (
              <div key={prov.provider}>
                <div className="grp">
                  <span>
                    <i
                      className={`eh-prov-dot ${prov.available ? "is-ok" : "is-warn"}`}
                      aria-hidden="true"
                    />
                    <span>{prov.label}</span>
                    <span style={transportBadgeStyle(isApi)}>
                      {isApi ? "API" : "CLI"}
                    </span>
                  </span>
                  {!prov.available && (
                    isApi && onOpenConnections ? (
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{
                          minHeight: 20,
                          padding: "0 6px",
                          fontSize: 10.5,
                          color: "var(--ac, #c8f25b)",
                        }}
                        onClick={() => {
                          setOpen(false);
                          onOpenConnections();
                        }}
                      >
                        Configurar chave →
                      </button>
                    ) : (
                      <span
                        className="unavail-badge"
                        title={
                          prov.reason ??
                          (isApi ? "Chave de API não configurada" : "CLI indisponível")
                        }
                      >
                        {isApi ? "sem chave" : "indisponível"}
                      </span>
                    )
                  )}
                </div>
              {prov.models.map((opt) => {
                const checked = opt.provider === provider && opt.id === model;
                const isUnconfiguredApi = isApi && !prov.available;
                return (
                  <button
                    key={`${opt.provider}:${opt.id}`}
                    type="button"
                    className="opt-m"
                    role="menuitemradio"
                    aria-checked={checked}
                    aria-disabled={isUnconfiguredApi || undefined}
                    disabled={isUnconfiguredApi && !onOpenConnections}
                    style={
                      isUnconfiguredApi
                        ? { opacity: 0.5, cursor: onOpenConnections ? "pointer" : "not-allowed" }
                        : undefined
                    }
                    title={
                      isUnconfiguredApi
                        ? "Configure a chave de API em Conexões de IA antes de selecionar"
                        : undefined
                    }
                    onClick={() => {
                      if (isUnconfiguredApi) {
                        if (onOpenConnections) {
                          setOpen(false);
                          onOpenConnections();
                        }
                        return;
                      }
                      onChange({
                        provider: opt.provider,
                        model: opt.id,
                        effort: resolveEffortForModel(opt, effort),
                      });
                      setOpen(false);
                    }}
                  >
                    <span>{opt.label}</span>
                    {isUnconfiguredApi ? (
                      <span style={{ fontSize: 10.5, color: "var(--mu, #8d96a3)" }}>
                        {onOpenConnections ? "Configurar chave →" : "sem chave"}
                      </span>
                    ) : (
                      <span className="chk" aria-hidden="true">
                        ✓
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )})}

          {supportsEffort && (
            <div className="effort">
              <span className="eyebrow" style={{ paddingLeft: 4 }}>
                Esforço
              </span>
              <div className="seg" role="group" aria-label="Nível de esforço">
                {availableEfforts.map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    aria-pressed={effectiveEffort === lvl}
                    style={
                      availableEfforts.length >= 4
                        ? { padding: "0 6px", fontSize: 11.5 }
                        : undefined
                    }
                    onClick={() => {
                      onChange({ provider, model, effort: lvl });
                      setOpen(false);
                    }}
                  >
                    {EFFORT_LABELS[lvl] ?? lvl}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div
            style={{
              marginTop: 6,
              padding: "6px 8px 2px",
              borderTop: "1px solid var(--line, #252b35)",
              fontSize: 10.5,
              color: "var(--mu, #8d96a3)",
              lineHeight: 1.35,
            }}
          >
            {isCurrentApi
              ? "API · pago por uso (não acessa arquivos locais)"
              : "CLI · usa assinatura/login local"}
          </div>
        </div>
      )}
    </div>
  );
}
