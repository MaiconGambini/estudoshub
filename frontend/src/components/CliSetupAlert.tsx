import type { ProviderId, ProviderStatus } from "../types/contracts";

export interface CliGuide {
  provider: ProviderId;
  label: string;
  installCmd: string;
  loginCmd: string;
  note: string;
}

export const CLI_GUIDES: CliGuide[] = [
  {
    provider: "claude",
    label: "Claude Code",
    installCmd: "npm i -g @anthropic-ai/claude-code",
    loginCmd: "claude",
    note: "Abre o login OAuth da sua conta Anthropic no navegador.",
  },
  {
    provider: "codex",
    label: "OpenAI Codex",
    installCmd: "npm i -g @openai/codex",
    loginCmd: "codex login",
    note: "Autentica com sua conta ChatGPT/OpenAI no navegador.",
  },
  {
    provider: "opencode",
    label: "OpenCode Go / OMP",
    installCmd: "npm i -g opencode-ai",
    loginCmd: "opencode auth login",
    note: "Configura o provedor OpenCode no terminal local.",
  },
  {
    provider: "antigravity",
    label: "Antigravity (agy)",
    installCmd: "agy",
    loginCmd: "agy",
    note: "Use o binário oficial agy autenticado na sua conta Google.",
  },
];

export function getCliGuide(provider?: ProviderId | null): CliGuide | undefined {
  if (!provider) return undefined;
  return CLI_GUIDES.find((g) => g.provider === provider);
}

interface CliSetupAlertProps {
  providers: ProviderStatus[];
  activeProvider?: ProviderId;
  runtimeError?: string | null;
  compact?: boolean;
  checking?: boolean;
  onRecheck?: () => void;
  onDismissError?: () => void;
  onCopy?: (text: string, label: string) => void;
  onOpenConnections?: () => void;
}

export function CliSetupAlert({
  providers,
  activeProvider,
  runtimeError,
  compact = false,
  checking = false,
  onRecheck,
  onDismissError,
  onCopy,
  onOpenConnections,
}: CliSetupAlertProps) {
  const hasProvidersInfo = providers.length > 0;
  const availableProviders = providers.filter((p) => p.available);
  const noneAvailable = hasProvidersInfo && availableProviders.length === 0;
  const activeStatus = activeProvider
    ? providers.find((p) => p.provider === activeProvider)
    : undefined;
  const activeUnavailable = Boolean(activeStatus && !activeStatus.available);

  if (!noneAvailable && !activeUnavailable && !runtimeError) {
    return null;
  }

  const copyCommand = (cmd: string, label: string) => {
    if (onCopy) {
      onCopy(cmd, label);
      return;
    }
    void navigator.clipboard?.writeText(cmd);
  };

  // Caso 1: Erro em tempo de execução (CLI ou API)
  if (runtimeError && !noneAvailable) {
    const isApiActive = activeStatus?.transport === "api";
    const guide = isApiActive ? undefined : getCliGuide(activeProvider);
    const looksLikeAuth =
      /(auth|login|unauthoriz|token|sign.?in|credent|api.?key|not logged|sess[aã]o|401|403)/i.test(
        runtimeError
      );
    const looksLikeMissing = /(não encontrad|not found|enoent|path)/i.test(runtimeError);

    return (
      <div
        role="alert"
        className="cli-setup-alert"
        style={{
          border: "1px solid rgba(255, 143, 112, 0.42)",
          borderLeft: "3px solid var(--f, #ff8f70)",
          borderRadius: 10,
          background: "var(--s1, #11141a)",
          padding: compact ? "10px 12px" : "14px 16px",
          marginBottom: compact ? 8 : 20,
          display: "flex",
          flexDirection: "column",
          gap: 8,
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
          <strong style={{ color: "var(--f, #ff8f70)", fontSize: 13 }}>
            {isApiActive
              ? looksLikeAuth
                ? `Chave de API ${activeStatus?.label ?? activeProvider ?? "de IA"} inválida ou sem permissão`
                : `Falha ao conectar com ${activeStatus?.label ?? activeProvider ?? "provedor"} (API)`
              : looksLikeMissing
              ? `CLI ${guide?.label ?? activeProvider ?? "de IA"} não encontrada no PATH`
              : looksLikeAuth
              ? `CLI ${guide?.label ?? activeProvider ?? "de IA"} não está autenticada`
              : `Falha ao conectar com a CLI ${guide?.label ?? activeProvider ?? "de IA"}`}
          </strong>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {isApiActive && onOpenConnections && (
              <button
                type="button"
                className="btn btn-primary"
                style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
                onClick={onOpenConnections}
              >
                Configurar API Key
              </button>
            )}
            {onRecheck && (
              <button
                type="button"
                className="btn"
                style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
                disabled={checking}
                onClick={onRecheck}
              >
                {checking ? "Verificando…" : isApiActive ? "Reverificar" : "Reverificar CLIs"}
              </button>
            )}
            {onDismissError && (
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 26, padding: "0 8px", fontSize: 11.5 }}
                onClick={onDismissError}
              >
                Fechar
              </button>
            )}
          </div>
        </div>

        <p style={{ margin: 0, fontSize: 12.5, color: "var(--tx, #e9ecf0)" }}>
          {runtimeError}
        </p>

        {isApiActive && availableProviders.length > 0 && (
          <div style={{ fontSize: 12, color: "var(--mu, #8d96a3)" }}>
            Verifique sua chave em Conexões de IA ou troque para outro provedor conectado (
            {availableProviders.map((p) => p.label).join(", ")}).
          </div>
        )}

        {guide && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
              fontSize: 12,
              color: "var(--mu, #8d96a3)",
            }}
          >
            <span>
              {looksLikeMissing
                ? "Instale e autentique no seu terminal:"
                : "Abra o terminal da sua máquina e faça login com:"}
            </span>
            <code
              className="mono"
              style={{
                background: "var(--bg, #0a0c0f)",
                border: "1px solid var(--line, #252b35)",
                borderRadius: 6,
                padding: "3px 8px",
                color: "var(--ac, #c8f25b)",
                fontSize: 11.5,
              }}
            >
              {looksLikeMissing && guide.installCmd !== guide.loginCmd
                ? `${guide.installCmd} && ${guide.loginCmd}`
                : guide.loginCmd}
            </code>
            <button
              type="button"
              className="btn btn-ghost"
              style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
              onClick={() =>
                copyCommand(
                  looksLikeMissing && guide.installCmd !== guide.loginCmd
                    ? `${guide.installCmd} && ${guide.loginCmd}`
                    : guide.loginCmd,
                  guide.label
                )
              }
            >
              Copiar comando
            </button>
            {availableProviders.length > 0 && (
              <span>
                Ou troque para outro provedor conectado ({availableProviders.map((p) => p.label).join(", ")}).
              </span>
            )}
          </div>
        )}
      </div>
    );
  }

  // Caso 2: Provedor selecionado na sala não está disponível, mas há outros disponíveis
  if (activeUnavailable && !noneAvailable) {
    const isApiActive = activeStatus?.transport === "api";
    const guide = isApiActive ? undefined : getCliGuide(activeProvider);
    return (
      <div
        role="alert"
        className="cli-setup-alert"
        style={{
          border: "1px solid rgba(255, 143, 112, 0.38)",
          borderLeft: "3px solid var(--f, #ff8f70)",
          borderRadius: 10,
          background: "var(--s1, #11141a)",
          padding: "10px 12px",
          marginBottom: 8,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          flexWrap: "wrap",
          fontSize: 12.5,
        }}
      >
        <div>
          <strong style={{ color: "var(--f, #ff8f70)" }}>
            {isApiActive
              ? `API Key de ${activeStatus?.label ?? activeProvider} não configurada.`
              : `CLI ${guide?.label ?? activeProvider} não encontrada no PATH.`}
          </strong>{" "}
          <span style={{ color: "var(--mu, #8d96a3)" }}>
            Troque no seletor de modelo abaixo para{" "}
            <strong style={{ color: "var(--tx, #e9ecf0)" }}>
              {availableProviders.map((p) => p.label).join(", ")}
            </strong>{" "}
            {isApiActive
              ? "ou configure sua chave de API."
              : `ou instale ${guide?.loginCmd ? `e rode "${guide.loginCmd}" no terminal` : "no terminal"}.`}
          </span>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {isApiActive && onOpenConnections && (
            <button
              type="button"
              className="btn btn-primary"
              style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
              onClick={onOpenConnections}
            >
              Configurar API Key
            </button>
          )}
          {onRecheck && (
            <button
              type="button"
              className="btn"
              style={{ minHeight: 26, padding: "0 10px", fontSize: 11.5 }}
              disabled={checking}
              onClick={onRecheck}
            >
              {checking ? "Verificando…" : "Reverificar"}
            </button>
          )}
        </div>
      </div>
    );
  }

  // Caso 3: Nenhum provedor CLI ou API disponível
  return (
    <section
      role="alert"
      aria-label="Nenhuma CLI de IA detectada"
      className="cli-setup-alert"
      style={{
        border: "1px solid rgba(255, 143, 112, 0.42)",
        borderLeft: "3px solid var(--f, #ff8f70)",
        borderRadius: 12,
        background: "var(--s1, #11141a)",
        padding: compact ? "12px 14px" : "18px 20px",
        marginBottom: compact ? 8 : 24,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        <div>
          <div
            className="eyebrow"
            style={{ color: "var(--f, #ff8f70)", marginBottom: 4 }}
          >
            Configuração necessária · nenhum provedor de IA conectado
          </div>
          <h2 style={{ margin: "0 0 4px", fontSize: compact ? 14.5 : 17, color: "var(--tx, #e9ecf0)" }}>
            Nenhuma CLI de IA encontrada no seu terminal
          </h2>
          <p style={{ margin: 0, fontSize: 12.5, color: "var(--mu, #8d96a3)", maxWidth: 740 }}>
            Você pode conectar o EstudosHub de duas formas:{" "}
            <strong style={{ color: "var(--tx, #e9ecf0)" }}>instalar e fazer login em 1 CLI</strong>{" "}
            abaixo no terminal (assinatura),{" "}
            <strong style={{ color: "var(--tx, #e9ecf0)" }}>ou configurar uma API Key</strong>{" "}
            (Anthropic, OpenAI, Google Gemini, OpenRouter, DeepSeek) sem instalar nenhuma CLI.
          </p>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", flex: "none" }}>
          {onOpenConnections && (
            <button
              type="button"
              className="btn btn-primary"
              style={{ minHeight: 32, padding: "0 14px", fontSize: 12.5 }}
              onClick={onOpenConnections}
            >
              Configurar API Key
            </button>
          )}
          {onRecheck && (
            <button
              type="button"
              className={onOpenConnections ? "btn" : "btn btn-primary"}
              style={{ minHeight: 32, padding: "0 14px", fontSize: 12.5 }}
              disabled={checking}
              onClick={onRecheck}
            >
              {checking ? "Verificando…" : "Reverificar CLIs"}
            </button>
          )}
        </div>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: compact
            ? "repeat(auto-fit, minmax(220px, 1fr))"
            : "repeat(auto-fit, minmax(250px, 1fr))",
          gap: 10,
        }}
      >
        {CLI_GUIDES.map((g) => {
          const fullCmd =
            g.installCmd === g.loginCmd
              ? g.loginCmd
              : `${g.installCmd} && ${g.loginCmd}`;
          return (
            <div
              key={g.provider}
              style={{
                border: "1px solid var(--line, #252b35)",
                borderRadius: 10,
                background: "var(--bg, #0a0c0f)",
                padding: "10px 12px",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <strong style={{ fontSize: 13, color: "var(--tx, #e9ecf0)" }}>
                  {g.label}
                </strong>
                <button
                  type="button"
                  className="btn btn-ghost"
                  style={{ minHeight: 22, padding: "0 7px", fontSize: 11 }}
                  onClick={() => copyCommand(fullCmd, g.label)}
                >
                  Copiar
                </button>
              </div>
              <code
                className="mono"
                style={{
                  fontSize: 11,
                  color: "var(--ac, #c8f25b)",
                  wordBreak: "break-word",
                  lineHeight: 1.4,
                }}
              >
                {fullCmd}
              </code>
              {!compact && (
                <span style={{ fontSize: 11.5, color: "var(--mu, #8d96a3)" }}>
                  {g.note}
                </span>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
