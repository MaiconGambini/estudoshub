// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it } from "vitest";
import { EstudosHubLogo } from "./EstudosHubLogo";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

async function mount(element: ReactElement) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(element);
  });
  return {
    container,
    unmount: async () => {
      await act(async () => {
        root.unmount();
      });
      container.remove();
    },
  };
}

describe("EstudosHubLogo (Erro aparado V2)", () => {
  it("desenha o ✓ lime e as pernas cortadas do ✕ com as cores do tema", async () => {
    const { container, unmount } = await mount(<EstudosHubLogo size="md" />);
    const svg = container.querySelector("svg.eh-brand-mark");
    expect(svg?.getAttribute("viewBox")).toBe("0 0 64 64");
    expect(svg?.getAttribute("width")).toBe("24");

    const [legs, check] = Array.from(svg?.querySelectorAll("path") ?? []);
    expect(legs.getAttribute("d")).toBe("M31.4 41.4 L41.5 51.5 M20.6 41.4 L10.5 51.5");
    expect(legs.getAttribute("style")).toContain("var(--mu, #8d96a3)");
    expect(check.getAttribute("d")).toBe("M11.5 21.5 L26 36 L52.5 9.5");
    expect(check.getAttribute("style")).toContain("var(--ac, #c8f25b)");
    expect(check.getAttribute("stroke-linejoin")).toBe("miter");
    await unmount();
  });

  it("wordmark tem uma cor só, sem split bicolor", async () => {
    const { container, unmount } = await mount(<EstudosHubLogo size="sm" />);
    const wordmark = container.querySelector(".eh-wordmark");
    expect(wordmark?.textContent).toBe("EstudosHub");
    expect(wordmark?.children.length).toBe(0);
    expect(container.querySelector("svg.eh-brand-mark")?.getAttribute("width")).toBe("20");
    await unmount();
  });

  it("sem wordmark vira imagem com nome acessível", async () => {
    const { container, unmount } = await mount(<EstudosHubLogo showWordmark={false} />);
    const lockup = container.querySelector(".eh-brand-lockup");
    expect(lockup?.getAttribute("role")).toBe("img");
    expect(lockup?.getAttribute("aria-label")).toBe("EstudosHub");
    expect(container.querySelector(".eh-wordmark")).toBeNull();
    await unmount();
  });
});
