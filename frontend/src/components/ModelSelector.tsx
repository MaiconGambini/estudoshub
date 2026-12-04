import { useEffect, useRef, useState } from "react";
import type { EffortLevel, ProviderId, ProviderStatus } from "../types/contracts";

interface ModelSelectorProps {
  providers: ProviderStatus[];
  provider: ProviderId;
  model: string;
  effort: EffortLevel;
  onChange: (next: { provider: ProviderId; model: string; effort: EffortLevel }) => void;
}

const EFFORT_LABELS: Record<EffortLevel, string> = {
  low: "Baixo",
  medium: "Médio",
  high: "Alto",
};

export function ModelSelector({
  providers,
  provider,
  model,
  effort,
  onChange,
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

  const currentProviderAvailable =
    providers.find((p) => p.provider === provider)?.available ?? true;
  const displayLabel = currentModelOption?.label ?? model;
  const supportsEffort = currentModelOption?.supports_effort ?? true;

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
        {supportsEffort && <span className="eff">{EFFORT_LABELS[effort]}</span>}
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>

      {open && (
        <div className="model-pop" role="menu" aria-label="Selecionar modelo e esforço">
          {providers.map((prov) => (
            <div key={prov.provider}>
              <div className="grp">
                <span>
                  <i
                    className={`eh-prov-dot ${prov.available ? "is-ok" : "is-warn"}`}
                    aria-hidden="true"
                  />
                  {prov.label}
                </span>
                {!prov.available && (
                  <span className="unavail-badge" title={prov.reason ?? "CLI indisponível"}>
                    indisponível
                  </span>
                )}
              </div>
              {prov.models.map((opt) => {
                const checked = opt.provider === provider && opt.id === model;
                return (
                  <button
                    key={`${opt.provider}:${opt.id}`}
                    type="button"
                    className="opt-m"
                    role="menuitemradio"
                    aria-checked={checked}
                    onClick={() => {
                      onChange({
                        provider: opt.provider,
                        model: opt.id,
                        effort: opt.supports_effort ? effort : opt.default_effort,
                      });
                      setOpen(false);
                    }}
                  >
                    <span>{opt.label}</span>
                    <span className="chk" aria-hidden="true">
                      ✓
                    </span>
                  </button>
                );
              })}
            </div>
          ))}

          {supportsEffort && (
            <div className="effort">
              <span className="eyebrow" style={{ paddingLeft: 4 }}>
                Esforço
              </span>
              <div className="seg" role="group" aria-label="Nível de esforço">
                {(["low", "medium", "high"] as EffortLevel[]).map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    aria-pressed={effort === lvl}
                    onClick={() => {
                      onChange({ provider, model, effort: lvl });
                      setOpen(false);
                    }}
                  >
                    {EFFORT_LABELS[lvl]}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
