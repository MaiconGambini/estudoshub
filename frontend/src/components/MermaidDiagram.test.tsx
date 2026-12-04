// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import mermaid from "mermaid";
import { MermaidDiagram } from "./MermaidDiagram";

vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn(),
  },
}));

describe("MermaidDiagram", () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    vi.clearAllMocks();
  });

  afterEach(() => {
    container.remove();
  });

  it("renderiza SVG sanitizado quando mermaid.render tem sucesso", async () => {
    const renderMock = vi.mocked(mermaid.render);
    renderMock.mockResolvedValueOnce({
      svg: '<svg viewBox="0 0 100 50"><rect width="100" height="50" /><script>alert(1)</script></svg>',
      diagramType: "flowchart",
    });

    const root = createRoot(container);
    await act(async () => {
      root.render(<MermaidDiagram code={"flowchart TD\n  A-->B"} />);
    });

    // Aguarda a promise do mermaid.render resolver
    await act(async () => {
      await Promise.resolve();
    });

    expect(renderMock).toHaveBeenCalledTimes(1);
    const canvas = container.querySelector(".mermaid-canvas");
    expect(canvas).not.toBeNull();
    expect(canvas?.innerHTML).toContain("<svg");
    expect(canvas?.innerHTML).not.toContain("<script");
    expect(container.textContent).toContain("Diagrama");
    expect(container.textContent).toContain("Expandir");

    await act(async () => {
      root.unmount();
    });
  });

  it("exibe fallback seguro com código fonte quando mermaid.render falha", async () => {
    const renderMock = vi.mocked(mermaid.render);
    renderMock.mockRejectedValueOnce(new Error("Syntax error in graph"));

    const root = createRoot(container);
    await act(async () => {
      root.render(<MermaidDiagram code={"flowchart INVALID\n  A---"} />);
    });

    await act(async () => {
      await Promise.resolve();
    });

    const warn = container.querySelector(".mermaid-warn");
    expect(warn?.textContent).toContain(
      "Não foi possível renderizar o diagrama — exibindo fonte Mermaid"
    );
    const preCode = container.querySelector("pre code");
    expect(preCode?.textContent).toContain("flowchart INVALID");
    expect(container.querySelector(".mermaid-canvas")).toBeNull();

    await act(async () => {
      root.unmount();
    });
  });
});
