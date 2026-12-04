// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { renderSafeMarkdown } from "./sanitizeMarkdown";

describe("renderSafeMarkdown (regressão XSS C1)", () => {
  it("neutraliza <img src=x onerror=alert(1)>", () => {
    const html = renderSafeMarkdown('<img src=x onerror="alert(1)">');
    expect(html.toLowerCase()).not.toContain("onerror");
    expect(html.toLowerCase()).not.toContain("alert(1)");
  });

  it("remove <script>alert(1)</script>", () => {
    const html = renderSafeMarkdown("Texto seguro\n\n<script>alert(1)</script>");
    expect(html.toLowerCase()).not.toContain("<script");
    expect(html.toLowerCase()).not.toContain("alert(1)");
    expect(html).toContain("Texto seguro");
  });

  it("neutraliza links javascript: em Markdown [x](javascript:alert(1))", () => {
    const html = renderSafeMarkdown("[clique aqui](javascript:alert(1))");
    expect(html.toLowerCase()).not.toContain("javascript:");
    expect(html).toContain("clique aqui");
  });

  it("remove <iframe> perigoso", () => {
    const html = renderSafeMarkdown('<iframe src="https://evil.example"></iframe>');
    expect(html.toLowerCase()).not.toContain("<iframe");
  });

  it("preserva Markdown normal, blocos de código e KaTeX", () => {
    const html = renderSafeMarkdown(
      "Olá **mundo** com $x^2$ e:\n\n```python\nprint('$ok')\n```"
    );
    expect(html).toContain("<strong>mundo</strong>");
    expect(html).toContain("katex");
    expect(html).toContain("hljs-string");
    expect(html.replace(/<[^>]+>/g, "")).toContain("print('$ok')");
  });
});
