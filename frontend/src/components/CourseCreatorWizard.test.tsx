// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../lib/apiClient";
import type { CourseOutlineModule, StudyDetail } from "../types/contracts";
import { CourseCreatorWizard } from "./CourseCreatorWizard";

vi.mock("../lib/apiClient", async () => {
  const actual = await vi.importActual<typeof import("../lib/apiClient")>("../lib/apiClient");
  return {
    ...actual,
    discoverCoursePages: vi.fn(),
    previewCourseOutline: vi.fn(),
    buildCourse: vi.fn(),
    importCourseZip: vi.fn(),
  };
});

function setNativeInputValue(
  el: HTMLInputElement | HTMLTextAreaElement,
  value: string
) {
  const proto =
    el instanceof HTMLTextAreaElement
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
  setter?.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

function makeStudy(overrides: Partial<StudyDetail> = {}): StudyDetail {
  return {
    slug: "onboarding-neotriad",
    title: "Onboarding NeoTriad",
    kind: "course",
    source_path: "",
    ai_stage: "probing",
    active_item_id: null,
    roadmap_items: [],
    roadmap_md: "",
    memory_md: "",
    notes_md: "",
    sessions: [],
    domain_profile: "platform_course",
    ...overrides,
  };
}

let container: HTMLDivElement | null = null;
let root: ReturnType<typeof createRoot> | null = null;

beforeEach(() => {
  vi.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  if (root) {
    act(() => {
      root?.unmount();
    });
  }
  container?.remove();
  container = null;
  root = null;
});

describe("CourseCreatorWizard", () => {
  it("descobre páginas, recategoriza Produto ⇄ Cultura e permite seleção", async () => {
    vi.mocked(apiClient.discoverCoursePages).mockResolvedValue({
      root_url: "https://neotriad.com",
      pages: [
        {
          url: "https://neotriad.com/ajuda/inicio",
          title_hint: "Primeiros passos",
          category_hint: "product",
        },
        {
          url: "https://neotriad.com/sobre",
          title_hint: "Nossa Missão e Valores",
          category_hint: "culture",
        },
      ],
      diagnostics: {
        apex_redirect: true,
        sitemap_urls: 12,
      },
    });

    const onCreated = vi.fn();
    const onToast = vi.fn();
    const onClose = vi.fn();

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          onCreated={onCreated}
          onToast={onToast}
          onClose={onClose}
        />
      );
    });

    const urlInput = container!.querySelector<HTMLInputElement>("#courseRootUrlInput")!;
    await act(async () => {
      setNativeInputValue(urlInput, "https://neotriad.com");
    });

    const discoverBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Descobrir páginas")
    )!;
    await act(async () => {
      discoverBtn.click();
    });

    expect(apiClient.discoverCoursePages).toHaveBeenCalledWith("https://neotriad.com");
    expect(container!.textContent).toContain("Redirecionamento apex → www detectado");
    expect(container!.textContent).toContain("12 URL(s) via sitemap");
    expect(container!.textContent).toContain("Produto / Manual");
    expect(container!.textContent).toContain("Cultura / Missão / Valores");
    expect(container!.textContent).toContain("2 de 2 página(s) selecionada(s)");

    // Recategoriza a página de Produto para Cultura
    const recatBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("⇄ Cultura")
    )!;
    await act(async () => {
      recatBtn.click();
    });
    const eyebrows = Array.from(container!.querySelectorAll(".eyebrow")).map(
      (el) => el.textContent
    );
    expect(eyebrows).not.toContain("Produto / Manual");
    expect(eyebrows).toContain("Cultura / Missão / Valores");

    const checkboxes = Array.from(
      container!.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')
    );
    expect(checkboxes).toHaveLength(2);
    expect(checkboxes.every((c) => c.checked)).toBe(true);

    // Desmarca a primeira página
    await act(async () => {
      checkboxes[0].click();
    });
    expect(container!.textContent).toContain("1 de 2 página(s) selecionada(s)");

    // Limpar tudo e depois Marcar todas
    const clearBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Limpar"
    )!;
    await act(async () => {
      clearBtn.click();
    });
    expect(container!.textContent).toContain("0 de 2 página(s) selecionada(s)");

    const selectAllBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Marcar todas"
    )!;
    await act(async () => {
      selectAllBtn.click();
    });
    expect(container!.textContent).toContain("2 de 2 página(s) selecionada(s)");
  });

  it("pré-visualiza estrutura, edita título do módulo e envia outline_override no Confirmar e Criar Curso", async () => {
    const proposedModules: CourseOutlineModule[] = [
      {
        id: "m01",
        title: "Cultura & Propósito",
        objective: "Alinhar valores da empresa",
        category: "culture",
        profile: "corporate_onboarding",
        subtopics: [{ title: "Nossa Missão", chunk_id: "chk_0001" }],
      },
      {
        id: "m02",
        title: "Primeiros Passos",
        objective: "Usar a plataforma",
        category: "product",
        profile: "platform_course",
        subtopics: [{ title: "Criar Tarefa", chunk_id: "chk_0002" }],
      },
    ];

    vi.mocked(apiClient.previewCourseOutline).mockResolvedValue({
      title: "Onboarding NeoTriad",
      modules: proposedModules,
      skipped: [{ url: "https://neotriad.com/404", reason: "HTTP 404" }],
      chunks_count: 10,
      mode: "ai_curated",
    });

    const study = makeStudy();
    vi.mocked(apiClient.buildCourse).mockResolvedValue({
      study,
      evidence_report: {
        verified_count: 6,
        rejected_count: 0,
        coverage_ratio: 1,
      },
      chunks_count: 10,
    });

    const onCreated = vi.fn();
    const onToast = vi.fn();
    const onClose = vi.fn();

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          onCreated={onCreated}
          onToast={onToast}
          onClose={onClose}
        />
      );
    });

    const titleInput = container!.querySelector<HTMLInputElement>("#courseTitleInput")!;
    const productPaste = container!.querySelector<HTMLTextAreaElement>("#productPasteInput")!;
    await act(async () => {
      setNativeInputValue(titleInput, "Onboarding NeoTriad");
      setNativeInputValue(productPaste, "Para criar uma tarefa, clique em Nova Demanda.");
    });

    const previewBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Pré-visualizar estrutura")
    )!;
    await act(async () => {
      previewBtn.click();
    });

    expect(apiClient.previewCourseOutline).toHaveBeenCalledTimes(1);
    expect(container!.textContent).toContain("Estrutura proposta (2 módulo(s))");
    expect(container!.textContent).toContain("1 fonte(s) ignorada(s)");
    expect(container!.textContent).toContain("https://neotriad.com/404");

    const mod1Input = container!.querySelector<HTMLInputElement>(
      'input[aria-label="Título do módulo 1"]'
    )!;
    await act(async () => {
      setNativeInputValue(mod1Input, "Cultura NeoTriad — Essência");
    });

    const confirmBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Confirmar e Criar Curso")
    )!;
    await act(async () => {
      confirmBtn.click();
    });

    expect(apiClient.buildCourse).toHaveBeenCalledTimes(1);
    const payload = vi.mocked(apiClient.buildCourse).mock.calls[0][0];
    expect(payload.outline_override).toHaveLength(2);
    expect(payload.outline_override?.[0].title).toBe("Cultura NeoTriad — Essência");
    expect(onCreated).toHaveBeenCalledWith(study);
  });

  it("gera curso direto enviando blocos de produto e cultura e chama onCreated", async () => {
    const study = makeStudy();
    vi.mocked(apiClient.buildCourse).mockResolvedValue({
      study,
      evidence_report: {
        verified_count: 8,
        rejected_count: 1,
        coverage_ratio: 0.89,
      },
      chunks_count: 12,
    });

    const onCreated = vi.fn();
    const onToast = vi.fn();
    const onClose = vi.fn();

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          onCreated={onCreated}
          onToast={onToast}
          onClose={onClose}
        />
      );
    });

    const titleInput = container!.querySelector<HTMLInputElement>("#courseTitleInput")!;
    const audienceInput = container!.querySelector<HTMLInputElement>("#courseAudienceInput")!;
    const productPaste = container!.querySelector<HTMLTextAreaElement>("#productPasteInput")!;
    const culturePaste = container!.querySelector<HTMLTextAreaElement>("#culturePasteInput")!;

    await act(async () => {
      setNativeInputValue(titleInput, "Onboarding NeoTriad");
      setNativeInputValue(audienceInput, "Novos colaboradores");
      setNativeInputValue(productPaste, "Para criar uma tarefa, clique em Nova Demanda.");
      setNativeInputValue(culturePaste, "Nossa missão é transformar gestão em clareza.");
    });

    const buildBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Gerar curso direto")
    )!;
    await act(async () => {
      buildBtn.click();
    });

    expect(apiClient.buildCourse).toHaveBeenCalledTimes(1);
    const payload = vi.mocked(apiClient.buildCourse).mock.calls[0][0];
    expect(payload.title).toBe("Onboarding NeoTriad");
    expect(payload.audience).toBe("Novos colaboradores");
    expect(payload.product_docs).toEqual([
      {
        filename: "manual-produto.md",
        content: "Para criar uma tarefa, clique em Nova Demanda.",
      },
    ]);
    expect(payload.culture_docs).toEqual([
      {
        filename: "cultura-missao-valores.md",
        content: "Nossa missão é transformar gestão em clareza.",
      },
    ]);
    expect(onCreated).toHaveBeenCalledWith(study);
    expect(onToast).toHaveBeenCalledWith(expect.stringContaining("89%"));
  });

  it("alterna para aba Importar .estudoshub.zip e importa arquivo chamando onCreated", async () => {
    const importedStudy = makeStudy({
      slug: "curso-importado",
      title: "Curso Importado",
    });
    vi.mocked(apiClient.importCourseZip).mockResolvedValue({
      study: importedStudy,
      imported_files: 5,
    });

    const onCreated = vi.fn();
    const onToast = vi.fn();
    const onClose = vi.fn();

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          onCreated={onCreated}
          onToast={onToast}
          onClose={onClose}
        />
      );
    });

    const importTab = Array.from(container!.querySelectorAll('[role="tab"]')).find(
      (b) => b.textContent?.includes("Importar .estudoshub.zip")
    ) as HTMLButtonElement;
    await act(async () => {
      importTab.click();
    });

    const fileInput = container!.querySelector<HTMLInputElement>("#importZipInput")!;
    const bytes = new TextEncoder().encode("PK-mock-zip");
    const zipFile = new File([bytes], "neotriad.estudoshub.zip", {
      type: "application/zip",
    });

    Object.defineProperty(fileInput, "files", {
      value: [zipFile],
      configurable: true,
    });

    await act(async () => {
      fileInput.dispatchEvent(new Event("change", { bubbles: true }));
    });

    const importBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Importar curso (.zip)")
    )!;
    await act(async () => {
      importBtn.click();
    });

    expect(apiClient.importCourseZip).toHaveBeenCalledTimes(1);
    expect(vi.mocked(apiClient.importCourseZip).mock.calls[0][0]).toBe(
      "neotriad.estudoshub.zip"
    );
    expect(typeof vi.mocked(apiClient.importCourseZip).mock.calls[0][1]).toBe(
      "string"
    );
    expect(onCreated).toHaveBeenCalledWith(importedStudy);
    expect(onToast).toHaveBeenCalledWith(expect.stringContaining("5 arquivo(s)"));
  });

  it("ativa AI outline por padrão quando defaultProvider e defaultModel são passados e envia nos requests", async () => {
    vi.mocked(apiClient.previewCourseOutline).mockResolvedValue({
      title: "Onboarding NeoTriad",
      modules: [
        {
          id: "m01",
          title: "Visão Geral",
          category: "product",
          profile: "platform_course",
          subtopics: [{ title: "Dashboard", chunk_id: "chk_1" }],
        },
      ],
      skipped: [],
      chunks_count: 5,
      mode: "ai_assisted",
    });

    const study = makeStudy();
    vi.mocked(apiClient.buildCourse).mockResolvedValue({
      study,
      evidence_report: {
        verified_count: 4,
        rejected_count: 0,
        coverage_ratio: 1,
      },
      chunks_count: 5,
    });

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          defaultProvider="antigravity"
          defaultModel="gemini-4-hydrogen"
          onCreated={vi.fn()}
          onToast={vi.fn()}
          onClose={vi.fn()}
        />
      );
    });

    const toggle = container!.querySelector<HTMLButtonElement>(
      '[role="switch"][aria-label="Estruturar módulos com IA (recomendado)"]'
    )!;
    expect(toggle).toBeTruthy();
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    expect(container!.textContent).toContain("Estruturar módulos com IA (recomendado)");
    expect(container!.textContent).toContain("gemini-4-hydrogen");

    const titleInput = container!.querySelector<HTMLInputElement>("#courseTitleInput")!;
    const productPaste = container!.querySelector<HTMLTextAreaElement>("#productPasteInput")!;
    await act(async () => {
      setNativeInputValue(titleInput, "Onboarding NeoTriad");
      setNativeInputValue(productPaste, "Conteúdo do manual.");
    });

    const previewBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Pré-visualizar estrutura")
    )!;
    await act(async () => {
      previewBtn.click();
    });

    expect(apiClient.previewCourseOutline).toHaveBeenCalledWith(
      expect.objectContaining({
        use_ai_outline: true,
        provider: "antigravity",
        model: "gemini-4-hydrogen",
      })
    );
    expect(container!.textContent).toContain("IA (curado)");

    const confirmBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Confirmar e Criar Curso")
    )!;
    await act(async () => {
      confirmBtn.click();
    });

    expect(apiClient.buildCourse).toHaveBeenCalledWith(
      expect.objectContaining({
        use_ai_outline: true,
        provider: "antigravity",
        model: "gemini-4-hydrogen",
      })
    );
  });

  it("exibe banner de auth-wall e contador de ruído filtrado quando diagnostics indica bloqueio de login", async () => {
    vi.mocked(apiClient.discoverCoursePages).mockResolvedValue({
      root_url: "https://app.neotriad.com",
      pages: [],
      diagnostics: {
        auth_wall_detected: true,
        filtered_noise_count: 3,
      },
    });

    await act(async () => {
      root!.render(
        <CourseCreatorWizard
          onCreated={vi.fn()}
          onToast={vi.fn()}
          onClose={vi.fn()}
        />
      );
    });

    const urlInput = container!.querySelector<HTMLInputElement>("#courseRootUrlInput")!;
    await act(async () => {
      setNativeInputValue(urlInput, "https://app.neotriad.com");
    });

    const discoverBtn = Array.from(container!.querySelectorAll("button")).find(
      (b) => b.textContent?.includes("Descobrir páginas")
    )!;
    await act(async () => {
      discoverBtn.click();
    });

    expect(container!.textContent).toContain("exige login");
    expect(container!.textContent).toContain("3 página(s) de login/políticas filtrada(s)");
  });
});
