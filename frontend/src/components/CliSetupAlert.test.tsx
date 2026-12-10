// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProviderStatus } from "../types/contracts";
import { CliSetupAlert } from "./CliSetupAlert";

function makeProvider(
  provider: ProviderStatus["provider"],
  label: string,
  available: boolean
): ProviderStatus {
  return {
    provider,
    label,
    available,
    executable: available ? `${provider}.exe` : null,
    reason: available ? null : "Não encontrado no PATH",
    models: [],
  };
}

describe("CliSetupAlert", () => {
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    container?.remove();
    container = null;
  });

  it("mostra onboarding com comandos e botao Reverificar quando nenhuma das 4 CLIs esta disponivel", async () => {
    const onRecheck = vi.fn();
    const providers: ProviderStatus[] = [
      makeProvider("claude", "Claude", false),
      makeProvider("codex", "Codex", false),
      makeProvider("opencode", "OpenCode Go", false),
      makeProvider("antigravity", "Antigravity", false),
    ];

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(<CliSetupAlert providers={providers} onRecheck={onRecheck} />);
    });

    expect(container.textContent).toContain("Nenhuma CLI de IA encontrada no seu terminal");
    expect(container.textContent).toContain("npm i -g @anthropic-ai/claude-code && claude");
    expect(container.textContent).toContain("codex login");
    expect(container.textContent).toContain("opencode auth login");

    const recheckBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Reverificar CLIs")
    );
    expect(recheckBtn).toBeDefined();
    await act(async () => {
      recheckBtn?.click();
    });
    expect(onRecheck).toHaveBeenCalledTimes(1);

    await act(async () => {
      root.unmount();
    });
  });

  it("mostra instrucao de login quando CLI instalada retorna erro de autenticacao", async () => {
    const providers: ProviderStatus[] = [
      makeProvider("claude", "Claude", true),
      makeProvider("codex", "Codex", false),
    ];

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CliSetupAlert
          providers={providers}
          activeProvider="claude"
          runtimeError="Authentication failed: please sign in"
          compact
        />
      );
    });

    expect(container.textContent).toContain("CLI Claude Code não está autenticada");
    expect(container.textContent).toContain("claude");

    await act(async () => {
      root.unmount();
    });
  });

  it("nao renderiza nada quando ha CLI ativa disponivel e sem erro", async () => {
    const providers: ProviderStatus[] = [
      makeProvider("claude", "Claude", true),
      makeProvider("codex", "Codex", false),
    ];

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(<CliSetupAlert providers={providers} activeProvider="claude" />);
    });

    expect(container.innerHTML).toBe("");

    await act(async () => {
      root.unmount();
    });
  });

  it("exibe botao Configurar API Key quando nenhum provedor esta disponivel e dispara onOpenConnections", async () => {
    const onOpenConnections = vi.fn();
    const providers: ProviderStatus[] = [
      makeProvider("claude", "Claude", false),
      makeProvider("codex", "Codex", false),
      {
        provider: "anthropic_api",
        label: "Anthropic API",
        available: false,
        executable: null,
        transport: "api",
        configured: false,
        reason: "Chave não configurada",
        models: [],
      },
    ];

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <CliSetupAlert
          providers={providers}
          onOpenConnections={onOpenConnections}
        />
      );
    });

    expect(container.textContent).toContain("ou configurar uma API Key");
    const apiBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Configurar API Key")
    );
    expect(apiBtn).toBeDefined();

    await act(async () => {
      apiBtn?.click();
    });
    expect(onOpenConnections).toHaveBeenCalledTimes(1);

    await act(async () => {
      root.unmount();
    });
  });
});
