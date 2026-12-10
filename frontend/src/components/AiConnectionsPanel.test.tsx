// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../lib/apiClient";
import type { ProviderStatus } from "../types/contracts";
import { AiConnectionsPanel } from "./AiConnectionsPanel";

vi.mock("../lib/apiClient", async () => {
  const actual = await vi.importActual<typeof import("../lib/apiClient")>("../lib/apiClient");
  return {
    ...actual,
    saveProviderApiKey: vi.fn(),
    deleteProviderApiKey: vi.fn(),
    testProviderConnection: vi.fn(),
  };
});

function setNativeInputValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value"
  )?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

const SAMPLE_PROVIDERS: ProviderStatus[] = [
  {
    provider: "claude",
    label: "Claude",
    available: true,
    executable: "claude.exe",
    transport: "cli",
    models: [],
  },
  {
    provider: "codex",
    label: "Codex",
    available: false,
    executable: null,
    reason: "Não encontrada no PATH",
    transport: "cli",
    models: [],
  },
  {
    provider: "anthropic_api",
    label: "Anthropic API",
    available: false,
    executable: null,
    transport: "api",
    configured: false,
    key_hint: null,
    models: [],
  },
  {
    provider: "openai_api",
    label: "OpenAI API",
    available: true,
    executable: null,
    transport: "api",
    configured: true,
    key_hint: "sk-proj…9a2f",
    models: [],
  },
];

describe("AiConnectionsPanel", () => {
  let container: HTMLDivElement | null = null;

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    container?.remove();
    container = null;
  });

  it("renderiza as secoes Assinatura (CLI) e API Keys (pago por uso) com aviso de zero fallback silencioso", async () => {
    const onRefreshProviders = vi.fn();
    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <AiConnectionsPanel
          providers={SAMPLE_PROVIDERS}
          onRefreshProviders={onRefreshProviders}
        />
      );
    });

    expect(container.textContent).toContain("Como o EstudosHub se conecta à IA");
    expect(container.textContent).toContain("Assinatura (CLI)");
    expect(container.textContent).toContain("API Keys (pago por uso)");
    expect(container.textContent).toContain(
      "Sem fallback silencioso: modelos [CLI] nunca gastam créditos de [API]."
    );
    expect(container.textContent).toContain("Claude");
    expect(container.textContent).toContain("Disponível");
    expect(container.textContent).toContain("Codex");
    expect(container.textContent).toContain("Não encontrada");
    expect(container.textContent).toContain("Anthropic API");
    expect(container.textContent).toContain("Não configurada");
    expect(container.textContent).toContain("OpenAI API");
    expect(container.textContent).toContain("sk-proj…9a2f");

    await act(async () => {
      root.unmount();
    });
  });

  it("salva chave de API, limpa o input e chama onRefreshProviders", async () => {
    const onRefreshProviders = vi.fn().mockResolvedValue(undefined);
    vi.mocked(apiClient.saveProviderApiKey).mockResolvedValue({
      provider: "anthropic_api",
      configured: true,
      key_hint: "sk-ant…1234",
    });

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <AiConnectionsPanel
          providers={SAMPLE_PROVIDERS}
          onRefreshProviders={onRefreshProviders}
        />
      );
    });

    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Chave de API para Anthropic API"]'
    );
    expect(input).not.toBeNull();
    expect(input?.type).toBe("password");

    await act(async () => {
      setNativeInputValue(input!, "sk-ant-test-secret-1234");
    });

    const saveBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Salvar chave") && !b.disabled
    );
    expect(saveBtn).toBeDefined();

    await act(async () => {
      saveBtn?.click();
    });

    expect(apiClient.saveProviderApiKey).toHaveBeenCalledWith(
      "anthropic_api",
      "sk-ant-test-secret-1234"
    );
    expect(onRefreshProviders).toHaveBeenCalledTimes(1);
    expect(input?.value).toBe("");

    await act(async () => {
      root.unmount();
    });
  });

  it("testa conexao e exibe latencia em sucesso e mensagem em erro", async () => {
    const onRefreshProviders = vi.fn();
    vi.mocked(apiClient.testProviderConnection)
      .mockResolvedValueOnce({
        ok: true,
        provider: "openai_api",
        latency_ms: 142,
        message: "Conexão OK",
      })
      .mockResolvedValueOnce({
        ok: false,
        provider: "openai_api",
        latency_ms: 0,
        message: "Chave inválida ou sem permissão.",
      });

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <AiConnectionsPanel
          providers={SAMPLE_PROVIDERS}
          onRefreshProviders={onRefreshProviders}
        />
      );
    });

    const testBtns = Array.from(container.querySelectorAll("button")).filter((b) =>
      b.textContent?.includes("Testar conexão")
    );
    const openAiTestBtn = testBtns[1];
    expect(openAiTestBtn).toBeDefined();
    expect(openAiTestBtn?.disabled).toBe(false);

    await act(async () => {
      openAiTestBtn?.click();
    });

    expect(apiClient.testProviderConnection).toHaveBeenCalledWith("openai_api", undefined);
    expect(container.textContent).toContain("Conexão OK (142 ms)");

    await act(async () => {
      openAiTestBtn?.click();
    });

    expect(container.textContent).toContain("Chave inválida ou sem permissão.");

    await act(async () => {
      root.unmount();
    });
  });

  it("remove chave configurada chamando deleteProviderApiKey e onRefreshProviders", async () => {
    const onRefreshProviders = vi.fn().mockResolvedValue(undefined);
    vi.mocked(apiClient.deleteProviderApiKey).mockResolvedValue({
      provider: "openai_api",
      configured: false,
      key_hint: null,
    });

    container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <AiConnectionsPanel
          providers={SAMPLE_PROVIDERS}
          onRefreshProviders={onRefreshProviders}
        />
      );
    });

    const removeBtn = Array.from(container.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Remover")
    );
    expect(removeBtn).toBeDefined();

    await act(async () => {
      removeBtn?.click();
    });

    expect(apiClient.deleteProviderApiKey).toHaveBeenCalledWith("openai_api");
    expect(onRefreshProviders).toHaveBeenCalledTimes(1);

    await act(async () => {
      root.unmount();
    });
  });
});
