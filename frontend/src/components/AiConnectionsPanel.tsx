import { useState } from "react";
import {
  deleteProviderApiKey,
  saveProviderApiKey,
  testProviderConnection,
} from "../lib/apiClient";
import type { ProviderId, ProviderStatus, ProviderTestResponse } from "../types/contracts";

interface AiConnectionsPanelProps {
  providers: ProviderStatus[];
  checkingProviders?: boolean;
  onRefreshProviders: () => Promise<void> | void;
  onToast?: (msg: string) => void;
}

export function AiConnectionsPanel({
  providers,
  checkingProviders = false,
  onRefreshProviders,
  onToast,
}: AiConnectionsPanelProps) {
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [busyProvider, setBusyProvider] = useState<ProviderId | null>(null);
  const [testingProvider, setTestingProvider] = useState<ProviderId | null>(null);
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResponse>>({});
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({});

  const cliProviders = providers.filter((p) => p.transport !== "api");
  const apiProviders = providers.filter((p) => p.transport === "api");

  const handleSaveKey = async (provider: ProviderStatus) => {
    const rawKey = (keyDrafts[provider.provider] ?? "").trim();
    if (!rawKey) {
      setActionErrors((prev) => ({
        ...prev,
        [provider.provider]: "Cole uma chave de API antes de salvar.",
      }));
      return;
    }

    setBusyProvider(provider.provider);
    setActionErrors((prev) => {
      const next = { ...prev };
      delete next[provider.provider];
      return next;
    });

    try {
      await saveProviderApiKey(provider.provider, rawKey);
      setKeyDrafts((prev) => ({ ...prev, [provider.provider]: "" }));
      setTestResults((prev) => {
        const next = { ...prev };
        delete next[provider.provider];
        return next;
      });
      await onRefreshProviders();
      onToast?.(`Chave de ${provider.label} salva localmente.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Erro ao salvar chave.";
      setActionErrors((prev) => ({ ...prev, [provider.provider]: msg }));
    } finally {
      setBusyProvider(null);
    }
  };

  const handleDeleteKey = async (provider: ProviderStatus) => {
    setBusyProvider(provider.provider);
    setActionErrors((prev) => {
      const next = { ...prev };
      delete next[provider.provider];
      return next;
    });

    try {
      await deleteProviderApiKey(provider.provider);
      setTestResults((prev) => {
        const next = { ...prev };
        delete next[provider.provider];
        return next;
      });
      await onRefreshProviders();
      onToast?.(`Chave de ${provider.label} removida.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Erro ao remover chave.";
      setActionErrors((prev) => ({ ...prev, [provider.provider]: msg }));
    } finally {
      setBusyProvider(null);
    }
  };

  const handleTestConnection = async (provider: ProviderStatus) => {
    const draft = (keyDrafts[provider.provider] ?? "").trim();
    setTestingProvider(provider.provider);
    setActionErrors((prev) => {
      const next = { ...prev };
      delete next[provider.provider];
      return next;
    });

    try {
      const res = await testProviderConnection(
        provider.provider,
        draft || undefined
      );
      setTestResults((prev) => ({ ...prev, [provider.provider]: res }));
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Falha ao testar conexão.";
      setTestResults((prev) => ({
        ...prev,
        [provider.provider]: {
          ok: false,
          provider: provider.provider,
          latency_ms: 0,
          message: msg,
        },
      }));
    } finally {
      setTestingProvider(null);
    }
  };

  return (
    <div
      className="ai-connections-panel"
      style={{ display: "flex", flexDirection: "column", gap: 18 }}
    >
      {/* Banner explicativo */}
      <section
        style={{
          border: "1px solid var(--line, #252b35)",
          borderRadius: 10,
          background: "var(--ink-0, #0a0c0f)",
          padding: "14px 16px",
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div
          style={{
            fontSize: 13.5,
            fontWeight: 600,
            color: "var(--tx, #e9ecf0)",
          }}
        >
          Como o EstudosHub se conecta à IA
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
            gap: 10,
            fontSize: 12,
            color: "var(--mu, #8d96a3)",
          }}
        >
          <div
            style={{
              border: "1px solid var(--line, #252b35)",
              borderRadius: 8,
              padding: "10px 12px",
              background: "var(--s1, #11141a)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                marginBottom: 4,
                color: "var(--tx, #e9ecf0)",
                fontWeight: 600,
              }}
            >
              <span>Assinatura (CLI)</span>
              <span
                className="mono"
                style={{
                  fontSize: 10,
                  padding: "1px 6px",
                  borderRadius: 4,
                  border: "1px solid var(--line-strong, #333b48)",
                  color: "var(--mu, #8d96a3)",
                }}
              >
                [CLI]
              </span>
            </div>
            <span>
              Usa a CLI oficial instalada e logada no seu terminal (sem cobrança por token).
            </span>
          </div>

          <div
            style={{
              border: "1px solid var(--line, #252b35)",
              borderRadius: 8,
              padding: "10px 12px",
              background: "var(--s1, #11141a)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                marginBottom: 4,
                color: "var(--tx, #e9ecf0)",
                fontWeight: 600,
              }}
            >
              <span>API Key (pago por uso)</span>
              <span
                className="mono"
                style={{
                  fontSize: 10,
                  padding: "1px 6px",
                  borderRadius: 4,
                  border: "1px solid rgba(200, 242, 91, 0.35)",
                  color: "var(--ac, #c8f25b)",
                }}
              >
                [API]
              </span>
            </div>
            <span>
              Cole uma chave de API (Anthropic, OpenAI, Google Gemini, OpenRouter, DeepSeek) — não
              precisa instalar nenhuma CLI; salva em arquivo local puro fora do repositório em{" "}
              <code className="mono" style={{ fontSize: 11 }}>
                %APPDATA%\EstudosHub\secrets.local.json
              </code>{" "}
              (nunca versionado no Git nem incluído em .zip).
            </span>
          </div>
        </div>

        <div
          style={{
            fontSize: 11.5,
            color: "var(--ac, #c8f25b)",
            paddingTop: 2,
          }}
        >
          Sem fallback silencioso: modelos [CLI] nunca gastam créditos de [API].
        </div>
      </section>

      {/* Seção 1 — Assinatura (CLI) */}
      <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
          }}
        >
          <div>
            <div style={{ fontSize: 13, fontWeight: 600, color: "var(--tx, #e9ecf0)" }}>
              Assinatura (CLI)
            </div>
            <div style={{ fontSize: 11.5, color: "var(--mu, #8d96a3)" }}>
              Ferramentas detectadas no PATH do seu terminal
            </div>
          </div>
          <button
            type="button"
            className="btn"
            style={{ minHeight: 28, padding: "0 10px", fontSize: 12 }}
            disabled={checkingProviders}
            onClick={() => void onRefreshProviders()}
          >
            {checkingProviders ? "Verificando…" : "Reverificar"}
          </button>
        </div>

        <div className="subs">
          {cliProviders.map((p) => (
            <div key={p.provider} className="sub" style={{ overflow: "hidden", gap: 10 }}>
              <div style={{ minWidth: 0, flex: 1 }}>
                <b>
                  <i className={`prov-dot ${p.available ? "ok" : ""}`} />
                  <span>{p.label}</span>
                  <span
                    className="mono"
                    style={{
                      fontSize: 10,
                      fontWeight: 500,
                      padding: "1px 5px",
                      borderRadius: 4,
                      border: "1px solid var(--line, #252b35)",
                      color: "var(--mu, #8d96a3)",
                    }}
                  >
                    CLI
                  </span>
                </b>
                <small
                  title={p.available ? p.executable ?? "" : p.reason ?? ""}
                  style={{ display: "block", overflowWrap: "anywhere", wordBreak: "break-word" }}
                >
                  {p.available
                    ? p.executable ?? "Disponível no PATH"
                    : p.reason ?? "Não encontrada no PATH"}
                </small>
              </div>
              <span
                className="eyebrow"
                style={{
                  flexShrink: 0,
                  color: p.available ? "var(--ac, #c8f25b)" : "var(--dim, #6e7785)",
                }}
              >
                {p.available ? "Disponível" : "Não encontrada"}
              </span>
            </div>
          ))}
        </div>
      </section>

      {/* Seção 2 — API Keys (pago por uso) */}
      <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: "var(--tx, #e9ecf0)" }}>
            API Keys (pago por uso)
          </div>
          <div style={{ fontSize: 11.5, color: "var(--mu, #8d96a3)" }}>
            Conecte provedores diretamente por chave de API, sem instalar CLI
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {apiProviders.map((p) => {
            const draft = keyDrafts[p.provider] ?? "";
            const isBusy = busyProvider === p.provider;
            const isTesting = testingProvider === p.provider;
            const testResult = testResults[p.provider];
            const actionError = actionErrors[p.provider];
            const isConfigured = Boolean(p.configured || p.available);

            return (
              <div
                key={p.provider}
                style={{
                  border: "1px solid var(--line, #252b35)",
                  borderRadius: 10,
                  background: "var(--ink-0, #0a0c0f)",
                  padding: "12px 14px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 10,
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <i className={`eh-prov-dot ${isConfigured ? "is-ok" : ""}`} aria-hidden="true" />
                    <strong style={{ fontSize: 13, color: "var(--tx, #e9ecf0)" }}>
                      {p.label}
                    </strong>
                    <span
                      className="mono"
                      style={{
                        fontSize: 10,
                        padding: "1px 5px",
                        borderRadius: 4,
                        border: "1px solid rgba(200, 242, 91, 0.35)",
                        color: "var(--ac, #c8f25b)",
                      }}
                    >
                      API
                    </span>
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    {isConfigured ? (
                      <span
                        className="mono"
                        style={{
                          fontSize: 11,
                          padding: "2px 8px",
                          borderRadius: 999,
                          background: "rgba(200, 242, 91, 0.12)",
                          color: "var(--ac, #c8f25b)",
                          border: "1px solid rgba(200, 242, 91, 0.28)",
                        }}
                      >
                        Configurada{p.key_hint ? ` · ${p.key_hint}` : ""}
                      </span>
                    ) : (
                      <span
                        className="mono"
                        style={{
                          fontSize: 11,
                          color: "var(--mu, #8d96a3)",
                        }}
                      >
                        Não configurada
                      </span>
                    )}
                  </div>
                </div>

                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                  }}
                >
                  <input
                    type="password"
                    autoComplete="off"
                    className="input mono"
                    style={{ flex: "1 1 200px", fontSize: 12, minHeight: 32 }}
                    aria-label={`Chave de API para ${p.label}`}
                    placeholder={
                      isConfigured
                        ? "Cole uma nova chave para substituir…"
                        : "Cole sua chave de API aqui…"
                    }
                    value={draft}
                    disabled={isBusy}
                    onChange={(e) =>
                      setKeyDrafts((prev) => ({
                        ...prev,
                        [p.provider]: e.target.value,
                      }))
                    }
                  />
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ minHeight: 32, padding: "0 12px", fontSize: 12 }}
                    disabled={isBusy || !draft.trim()}
                    onClick={() => void handleSaveKey(p)}
                  >
                    {isBusy ? "Salvando…" : "Salvar chave"}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    style={{ minHeight: 32, padding: "0 10px", fontSize: 12 }}
                    disabled={isTesting || (!isConfigured && !draft.trim())}
                    onClick={() => void handleTestConnection(p)}
                  >
                    {isTesting ? "Testando…" : "Testar conexão"}
                  </button>
                  {isConfigured && (
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{
                        minHeight: 32,
                        padding: "0 10px",
                        fontSize: 12,
                        color: "var(--err, #ff6b6b)",
                      }}
                      disabled={isBusy}
                      onClick={() => void handleDeleteKey(p)}
                    >
                      Remover
                    </button>
                  )}
                </div>

                {actionError && (
                  <div style={{ fontSize: 12, color: "var(--err, #ff6b6b)" }}>
                    {actionError}
                  </div>
                )}

                {testResult && (
                  <div
                    className="mono"
                    style={{
                      fontSize: 11.5,
                      color: testResult.ok
                        ? "var(--ac, #c8f25b)"
                        : "var(--err, #ff6b6b)",
                    }}
                  >
                    {testResult.ok
                      ? `✓ ${testResult.message} (${testResult.latency_ms} ms)`
                      : `✕ ${testResult.message}`}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
