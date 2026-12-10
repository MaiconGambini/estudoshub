// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ProviderStatus } from "../types/contracts";
import { ModelSelector } from "./ModelSelector";

const SAMPLE_PROVIDERS: ProviderStatus[] = [
  {
    provider: "antigravity",
    label: "Antigravity",
    available: true,
    executable: "agy.exe",
    transport: "cli",
    models: [
      {
        id: "gemini-4-neon",
        label: "Gemini 4 Neon",
        provider: "antigravity",
        default_effort: "medium",
        supports_effort: true,
        effort_levels: ["low", "medium", "high", "xhigh"],
      },
      {
        id: "gemini-4-carbon",
        label: "Gemini 4 Carbon",
        provider: "antigravity",
        default_effort: "medium",
        supports_effort: true,
        effort_levels: ["low", "medium", "high"],
      },
    ],
  },
  {
    provider: "opencode",
    label: "OpenCode Go",
    available: true,
    executable: "omp.exe",
    transport: "cli",
    models: [
      {
        id: "opencode-go/deepseek-v4.1-flash",
        label: "DeepSeek 4.1 Flash",
        provider: "opencode",
        default_effort: "high",
        supports_effort: true,
        effort_levels: ["low", "high", "max"],
      },
    ],
  },
  {
    provider: "openai_api",
    label: "OpenAI API",
    available: true,
    executable: null,
    transport: "api",
    models: [
      {
        id: "gpt-6-luna",
        label: "GPT-6 Luna",
        provider: "openai_api",
        default_effort: "medium",
        supports_effort: false,
        effort_levels: [],
      },
    ],
  },
];

describe("ModelSelector", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => {
      root.unmount();
    });
    container.remove();
  });

  it("renderiza somente os níveis de esforço suportados pelo modelo selecionado", () => {
    const onChange = vi.fn();
    act(() => {
      root.render(
        <ModelSelector
          providers={SAMPLE_PROVIDERS}
          provider="antigravity"
          model="gemini-4-neon"
          effort="medium"
          onChange={onChange}
        />
      );
    });

    const trigger = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Modelo e esforço"]'
    );
    expect(trigger).not.toBeNull();
    act(() => {
      trigger?.click();
    });

    const group = container.querySelector('[role="group"][aria-label="Nível de esforço"]');
    expect(group).not.toBeNull();
    const labels = Array.from(group?.querySelectorAll("button") ?? []).map(
      (b) => b.textContent
    );
    expect(labels).toEqual(["Baixo", "Médio", "Alto", "X-Alto"]);
    expect(labels).not.toContain("Máx");
  });

  it("faz snap automático para default_effort ao trocar para modelo sem o esforço atual", () => {
    const onChange = vi.fn();
    act(() => {
      root.render(
        <ModelSelector
          providers={SAMPLE_PROVIDERS}
          provider="antigravity"
          model="gemini-4-neon"
          effort="xhigh"
          onChange={onChange}
        />
      );
    });

    const trigger = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Modelo e esforço"]'
    );
    act(() => {
      trigger?.click();
    });

    const deepseekOpt = Array.from(
      container.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]')
    ).find((btn) => btn.textContent?.includes("DeepSeek 4.1 Flash"));
    expect(deepseekOpt).toBeDefined();

    act(() => {
      deepseekOpt?.click();
    });

    expect(onChange).toHaveBeenCalledWith({
      provider: "opencode",
      model: "opencode-go/deepseek-v4.1-flash",
      effort: "high",
    });
  });

  it("oculta o seletor de esforço quando o modelo tem supports_effort=false", () => {
    const onChange = vi.fn();
    act(() => {
      root.render(
        <ModelSelector
          providers={SAMPLE_PROVIDERS}
          provider="openai_api"
          model="gpt-6-luna"
          effort="medium"
          onChange={onChange}
        />
      );
    });

    const trigger = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Modelo e esforço"]'
    );
    act(() => {
      trigger?.click();
    });

    const group = container.querySelector('[role="group"][aria-label="Nível de esforço"]');
    expect(group).toBeNull();
  });
});
