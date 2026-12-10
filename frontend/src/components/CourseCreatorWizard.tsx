import { useEffect, useState } from "react";
import {
  buildCourse,
  discoverCoursePages,
  importCourseZip,
  previewCourseOutline,
} from "../lib/apiClient";
import type {
  CourseBuildRequest,
  CourseDiscoverResponse,
  CourseDiscoveredPage,
  CourseDocInput,
  CourseOutlineModule,
  CourseSkippedSource,
  ProviderId,
  ProviderStatus,
  StudyDetail,
} from "../types/contracts";

export interface CourseCreatorWizardProps {
  defaultProvider?: ProviderId | null;
  defaultModel?: string | null;
  providers?: ProviderStatus[];
  onCreated: (study: StudyDetail) => void;
  onToast: (msg: string) => void;
  onClose: () => void;
}

type WizardMode = "build" | "import";
type BuildStep = "sources" | "outline";

interface AttachedDoc extends CourseDocInput {
  id: string;
}

const TEXT_EXTENSIONS = new Set([".md", ".txt", ".csv", ".json", ".yaml", ".yml"]);

function getExtension(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot >= 0 ? filename.slice(dot).toLowerCase() : "";
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

async function readFileAsBase64(file: File): Promise<string> {
  if (typeof file.arrayBuffer === "function") {
    const buf = await file.arrayBuffer();
    return arrayBufferToBase64(buf);
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === "string" ? reader.result : "";
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(new Error(`Falha ao ler ${file.name}`));
    reader.readAsDataURL(file);
  });
}

async function readFileAsText(file: File): Promise<string> {
  if (typeof file.text === "function") {
    return file.text();
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(new Error(`Falha ao ler ${file.name}`));
    reader.readAsText(file);
  });
}

async function fileToDocInput(file: File): Promise<AttachedDoc> {
  const id = `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 8)}`;
  const ext = getExtension(file.name);
  if (TEXT_EXTENSIONS.has(ext)) {
    const content = await readFileAsText(file);
    return { id, filename: file.name, content };
  }
  const content_base64 = await readFileAsBase64(file);
  return { id, filename: file.name, content_base64 };
}

function parseLines(raw: string): string[] {
  return raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function formatDiagnostics(diagnostics?: CourseDiscoverResponse["diagnostics"]): string[] {
  if (!diagnostics) return [];
  const pills: string[] = [];
  if (diagnostics.apex_redirect) {
    pills.push("Redirecionamento apex → www detectado");
  }
  if (typeof diagnostics.sitemap_urls === "number" && diagnostics.sitemap_urls > 0) {
    pills.push(`${diagnostics.sitemap_urls} URL(s) via sitemap`);
  }
  if (diagnostics.js_rendered_suspect) {
    pills.push("Site com renderização JS suspeita (use colar texto se faltar conteúdo)");
  }
  if (
    typeof diagnostics.filtered_noise_count === "number" &&
    diagnostics.filtered_noise_count > 0
  ) {
    pills.push(
      `${diagnostics.filtered_noise_count} página(s) de login/políticas filtrada(s)`
    );
  }
  return pills;
}

export function CourseCreatorWizard({
  defaultProvider = null,
  defaultModel = null,
  providers,
  onCreated,
  onToast,
  onClose,
}: CourseCreatorWizardProps) {
  const firstAvailableProvider = providers?.find((p) => p.available) ?? null;
  const resolvedProvider: ProviderId | null =
    defaultProvider ?? firstAvailableProvider?.provider ?? null;
  const resolvedProviderEntry = resolvedProvider
    ? providers?.find((p) => p.provider === resolvedProvider) ?? null
    : null;
  const resolvedModel: string | null =
    defaultModel ??
    resolvedProviderEntry?.models[0]?.id ??
    firstAvailableProvider?.models[0]?.id ??
    null;
  const hasAiOutlineProvider = Boolean(resolvedProvider && resolvedModel);

  const [mode, setMode] = useState<WizardMode>("build");
  const [buildStep, setBuildStep] = useState<BuildStep>("sources");
  const [useAiOutline, setUseAiOutline] = useState<boolean>(() => hasAiOutlineProvider);
  const [aiToggleTouched, setAiToggleTouched] = useState(false);

  useEffect(() => {
    if (!aiToggleTouched) {
      setUseAiOutline(hasAiOutlineProvider);
    }
  }, [aiToggleTouched, hasAiOutlineProvider]);

  const effectiveUseAiOutline = useAiOutline && hasAiOutlineProvider;

  // Passo 1: Fontes & Descoberta
  const [title, setTitle] = useState("");
  const [audience, setAudience] = useState("");
  const [rootUrl, setRootUrl] = useState("");
  const [discovering, setDiscovering] = useState(false);
  const [discoveredPages, setDiscoveredPages] = useState<CourseDiscoveredPage[]>([]);
  const [discoverDiagnostics, setDiscoverDiagnostics] =
    useState<CourseDiscoverResponse["diagnostics"]>(undefined);
  const [selectedUrls, setSelectedUrls] = useState<Record<string, boolean>>({});

  // Bloco 1: Produto / Manual
  const [productUrlsText, setProductUrlsText] = useState("");
  const [productPasteText, setProductPasteText] = useState("");
  const [productFiles, setProductFiles] = useState<AttachedDoc[]>([]);

  // Bloco 2: Cultura, Missão & Valores
  const [cultureUrlsText, setCultureUrlsText] = useState("");
  const [culturePasteText, setCulturePasteText] = useState("");
  const [cultureFiles, setCultureFiles] = useState<AttachedDoc[]>([]);

  // Passo 2: Revisar Estrutura
  const [previewing, setPreviewing] = useState(false);
  const [outlineModules, setOutlineModules] = useState<CourseOutlineModule[]>([]);
  const [skippedSources, setSkippedSources] = useState<CourseSkippedSource[]>([]);
  const [outlineMeta, setOutlineMeta] = useState<{
    chunks: number;
    mode: string;
    requestedAi: boolean;
  } | null>(null);

  const [building, setBuilding] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Tab 2: Importar .estudoshub.zip
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);

  const productDiscovered = discoveredPages.filter(
    (p) => p.category_hint === "product"
  );
  const cultureDiscovered = discoveredPages.filter(
    (p) => p.category_hint === "culture"
  );
  const selectedCount = discoveredPages.filter((p) => selectedUrls[p.url]).length;
  const diagnosticPills = formatDiagnostics(discoverDiagnostics);

  const handleDiscover = async () => {
    const cleanUrl = rootUrl.trim();
    if (!cleanUrl) {
      setErrorMsg("Informe a URL raiz do site para descobrir páginas.");
      return;
    }
    setErrorMsg(null);
    setDiscoveredPages([]);
    setDiscoverDiagnostics(undefined);
    setSelectedUrls({});
    setDiscovering(true);
    try {
      const res = await discoverCoursePages(cleanUrl);
      setDiscoveredPages(res.pages);
      setDiscoverDiagnostics(res.diagnostics);
      const nextSelected: Record<string, boolean> = {};
      for (const page of res.pages) {
        nextSelected[page.url] = true;
      }
      setSelectedUrls(nextSelected);
      if (res.diagnostics?.auth_wall_detected) {
        onToast(
          "URL exige login — suba manuais internos abaixo ou informe a URL institucional pública."
        );
      } else {
        onToast(`${res.pages.length} página(s) descoberta(s) para curadoria`);
      }
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Erro ao descobrir páginas do site";
      setErrorMsg(msg);
      onToast(msg);
    } finally {
      setDiscovering(false);
    }
  };

  const toggleAllDiscovered = (checked: boolean) => {
    const next: Record<string, boolean> = {};
    for (const page of discoveredPages) {
      next[page.url] = checked;
    }
    setSelectedUrls(next);
  };

  const togglePageCategory = (url: string) => {
    setDiscoveredPages((prev) =>
      prev.map((page) =>
        page.url === url
          ? {
              ...page,
              category_hint: page.category_hint === "product" ? "culture" : "product",
            }
          : page
      )
    );
  };

  const handleAttachFiles = async (
    files: FileList | null,
    target: "product" | "culture"
  ) => {
    if (!files || files.length === 0) return;
    try {
      const loaded = await Promise.all(Array.from(files).map(fileToDocInput));
      if (target === "product") {
        setProductFiles((prev) => [...prev, ...loaded]);
      } else {
        setCultureFiles((prev) => [...prev, ...loaded]);
      }
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao ler arquivo");
    }
  };

  const buildPayloadFromSources = (): CourseBuildRequest | null => {
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      const msg = "Informe o título do curso.";
      setErrorMsg(msg);
      onToast(msg);
      return null;
    }

    const selectedProductUrls = productDiscovered
      .filter((p) => selectedUrls[p.url])
      .map((p) => p.url);
    const selectedCultureUrls = cultureDiscovered
      .filter((p) => selectedUrls[p.url])
      .map((p) => p.url);

    const productUrls = Array.from(
      new Set([...selectedProductUrls, ...parseLines(productUrlsText)])
    );
    const cultureUrls = Array.from(
      new Set([...selectedCultureUrls, ...parseLines(cultureUrlsText)])
    );

    const productDocs: CourseDocInput[] = productFiles.map(
      ({ filename, content, content_base64 }) => ({
        filename,
        ...(content !== undefined ? { content } : {}),
        ...(content_base64 !== undefined ? { content_base64 } : {}),
      })
    );
    if (productPasteText.trim()) {
      productDocs.push({
        filename: "manual-produto.md",
        content: productPasteText.trim(),
      });
    }

    const cultureDocs: CourseDocInput[] = cultureFiles.map(
      ({ filename, content, content_base64 }) => ({
        filename,
        ...(content !== undefined ? { content } : {}),
        ...(content_base64 !== undefined ? { content_base64 } : {}),
      })
    );
    if (culturePasteText.trim()) {
      cultureDocs.push({
        filename: "cultura-missao-valores.md",
        content: culturePasteText.trim(),
      });
    }

    const totalSources =
      productUrls.length +
      cultureUrls.length +
      productDocs.length +
      cultureDocs.length;

    if (totalSources === 0) {
      const msg =
        "Adicione pelo menos 1 fonte (URL, texto colado ou arquivo) antes de gerar o curso.";
      setErrorMsg(msg);
      onToast(msg);
      return null;
    }

    return {
      title: cleanTitle,
      audience: audience.trim() || undefined,
      product_urls: productUrls,
      culture_urls: cultureUrls,
      product_docs: productDocs,
      culture_docs: cultureDocs,
      use_ai_outline: effectiveUseAiOutline,
      provider: effectiveUseAiOutline ? resolvedProvider ?? undefined : undefined,
      model: effectiveUseAiOutline ? resolvedModel ?? undefined : undefined,
    };
  };

  const handlePreviewOutline = async () => {
    const payload = buildPayloadFromSources();
    if (!payload) return;

    setErrorMsg(null);
    setPreviewing(true);
    try {
      const res = await previewCourseOutline(payload);
      setOutlineModules(res.modules);
      setSkippedSources(res.skipped ?? []);
      setOutlineMeta({
        chunks: res.chunks_count,
        mode: res.mode,
        requestedAi: Boolean(payload.use_ai_outline),
      });
      setBuildStep("outline");
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Erro ao pré-visualizar estrutura do curso";
      setErrorMsg(msg);
      onToast(msg);
    } finally {
      setPreviewing(false);
    }
  };

  const handleBuildCourse = async (outlineOverride?: CourseOutlineModule[]) => {
    const payload = buildPayloadFromSources();
    if (!payload) return;

    if (outlineOverride && outlineOverride.length === 0) {
      const msg = "Mantenha pelo menos 1 módulo para criar o curso.";
      setErrorMsg(msg);
      onToast(msg);
      return;
    }

    setErrorMsg(null);
    setBuilding(true);
    try {
      const res = await buildCourse({
        ...payload,
        ...(outlineOverride ? { outline_override: outlineOverride } : {}),
      });
      const coveragePct = Math.round(res.evidence_report.coverage_ratio * 100);
      onToast(
        `Curso "${res.study.title}" criado — ${res.evidence_report.verified_count} evidência(s) verificada(s) (${coveragePct}% de cobertura)`
      );
      onCreated(res.study);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Erro ao gerar curso";
      setErrorMsg(msg);
      onToast(msg);
    } finally {
      setBuilding(false);
    }
  };

  const updateModuleTitle = (index: number, nextTitle: string) => {
    setOutlineModules((prev) =>
      prev.map((mod, idx) => (idx === index ? { ...mod, title: nextTitle } : mod))
    );
  };

  const moveOutlineModule = (index: number, delta: -1 | 1) => {
    setOutlineModules((prev) => {
      const target = index + delta;
      if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(target, 0, item);
      return copy;
    });
  };

  const removeOutlineModule = (index: number) => {
    setOutlineModules((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleImportZip = async () => {
    if (!zipFile) {
      const msg = "Selecione um arquivo .estudoshub.zip para importar.";
      setErrorMsg(msg);
      onToast(msg);
      return;
    }
    setErrorMsg(null);
    setImporting(true);
    try {
      const base64 = await readFileAsBase64(zipFile);
      const res = await importCourseZip(zipFile.name, base64);
      onToast(
        `Curso "${res.study.title}" importado (${res.imported_files} arquivo(s))`
      );
      onCreated(res.study);
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Erro ao importar pacote .zip";
      setErrorMsg(msg);
      onToast(msg);
    } finally {
      setImporting(false);
    }
  };

  const renderDiscoveredGroup = (
    label: string,
    pages: CourseDiscoveredPage[],
    nextCategoryLabel: string
  ) => {
    if (pages.length === 0) return null;
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <span className="eyebrow">{label}</span>
        {pages.map((page) => (
          <div
            key={page.url}
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              fontSize: 12,
            }}
          >
            <label
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                cursor: "pointer",
                flex: 1,
                minWidth: 0,
              }}
            >
              <input
                type="checkbox"
                checked={Boolean(selectedUrls[page.url])}
                onChange={(e) =>
                  setSelectedUrls((prev) => ({
                    ...prev,
                    [page.url]: e.target.checked,
                  }))
                }
              />
              <span style={{ minWidth: 0 }}>
                <b style={{ color: "var(--paper)" }}>
                  {page.title_hint || page.url}
                </b>{" "}
                <span className="mono hint" style={{ fontSize: 11 }}>
                  {page.url}
                </span>
              </span>
            </label>
            <button
              type="button"
              className="btn btn-ghost"
              style={{
                minHeight: 22,
                padding: "0 8px",
                fontSize: 10.5,
                flexShrink: 0,
              }}
              title={`Mover para ${nextCategoryLabel}`}
              onClick={() => togglePageCategory(page.url)}
            >
              ⇄ {nextCategoryLabel}
            </button>
          </div>
        ))}
      </div>
    );
  };

  return (
    <div className="course-wizard">
      <div className="course-wizard-tabs">
        <div className="seg" role="tablist" aria-label="Modo de criação de curso">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "build"}
            onClick={() => {
              setMode("build");
              setErrorMsg(null);
            }}
          >
            Criar de Site / Base
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "import"}
            onClick={() => {
              setMode("import");
              setErrorMsg(null);
            }}
          >
            Importar .estudoshub.zip
          </button>
        </div>

        {mode === "build" && (
          <span className="hint mono" style={{ fontSize: 11 }}>
            {buildStep === "sources"
              ? "Passo 1 de 2 · Fontes & Descoberta"
              : "Passo 2 de 2 · Revisar Estrutura"}
          </span>
        )}
      </div>

      {errorMsg && (
        <div
          role="alert"
          style={{
            padding: "8px 12px",
            borderRadius: "var(--r-1)",
            border: "1px solid var(--err)",
            color: "var(--err)",
            fontSize: 12,
          }}
        >
          {errorMsg}
        </div>
      )}

      {mode === "build" && buildStep === "sources" ? (
        <>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: 12,
            }}
          >
            <div className="field">
              <label htmlFor="courseTitleInput">Título do curso</label>
              <input
                id="courseTitleInput"
                className="input"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Ex: Onboarding NeoTriad"
              />
            </div>

            <div className="field">
              <label htmlFor="courseAudienceInput">Público / Objetivo</label>
              <input
                id="courseAudienceInput"
                className="input"
                value={audience}
                onChange={(e) => setAudience(e.target.value)}
                placeholder="Ex: Novos colaboradores"
              />
            </div>
          </div>

          {/* Descoberta de Site */}
          <div
            className="field"
            style={{
              padding: "12px 14px",
              border: "1px solid var(--line)",
              borderRadius: "var(--r-2)",
              background: "var(--ink-0)",
              gap: 10,
            }}
          >
            <label htmlFor="courseRootUrlInput">
              Descoberta de Site (opcional)
            </label>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <input
                id="courseRootUrlInput"
                className="input mono"
                style={{ flex: 1, minWidth: 200, fontSize: 12 }}
                value={rootUrl}
                onChange={(e) => setRootUrl(e.target.value)}
                placeholder="https://neotriad.com"
              />
              <button
                type="button"
                className="btn"
                disabled={discovering}
                onClick={() => void handleDiscover()}
              >
                {discovering ? "Descobrindo…" : "Descobrir páginas"}
              </button>
            </div>

            {discoverDiagnostics?.auth_wall_detected && (
              <div
                role="alert"
                style={{
                  padding: "10px 12px",
                  borderRadius: "var(--r-1)",
                  border: "1px solid rgba(255, 196, 87, 0.5)",
                  background: "rgba(255, 196, 87, 0.1)",
                  fontSize: 12,
                  color: "var(--paper)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                }}
              >
                <strong>Esta URL exige login/autenticação</strong>
                <span className="hint" style={{ color: "var(--paper)" }}>
                  O crawler público não acessa telas internas de apps logados (como{" "}
                  <span className="mono">app.neotriad.com</span>). Suba os manuais internos (
                  <span className="mono">.pdf</span>, <span className="mono">.docx</span>,{" "}
                  <span className="mono">.md</span>) nos blocos abaixo ou informe a URL da
                  central de ajuda / site público.
                </span>
              </div>
            )}

            {diagnosticPills.length > 0 && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {diagnosticPills.map((pill) => (
                  <span key={pill} className="tag" style={{ fontSize: 11 }}>
                    {pill}
                  </span>
                ))}
              </div>
            )}

            {discoveredPages.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    flexWrap: "wrap",
                    fontSize: 12,
                  }}
                >
                  <span className="hint">
                    {selectedCount} de {discoveredPages.length} página(s) selecionada(s)
                  </span>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                      onClick={() => toggleAllDiscovered(true)}
                    >
                      Marcar todas
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                      onClick={() => toggleAllDiscovered(false)}
                    >
                      Limpar
                    </button>
                  </div>
                </div>

                {renderDiscoveredGroup("Produto / Manual", productDiscovered, "Cultura")}
                {renderDiscoveredGroup(
                  "Cultura / Missão / Valores",
                  cultureDiscovered,
                  "Produto"
                )}
              </div>
            )}
          </div>

          <div className="course-blocks-grid">
            {/* Bloco 1: Produto / Manual da Plataforma */}
            <div
              className="field"
              style={{
                padding: "12px 14px",
                border: "1px solid var(--line)",
                borderRadius: "var(--r-2)",
                background: "var(--ink-0)",
                gap: 10,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="tag">Produto</span>
                <strong style={{ fontSize: 13 }}>
                  Produto / Manual da Plataforma
                </strong>
              </div>

              <div className="field">
                <label htmlFor="productUrlsInput">URLs extras (1 por linha)</label>
                <textarea
                  id="productUrlsInput"
                  className="textarea mono"
                  rows={2}
                  style={{ minHeight: 52, fontSize: 12 }}
                  value={productUrlsText}
                  onChange={(e) => setProductUrlsText(e.target.value)}
                  placeholder={"https://ajuda.neotriad.com/primeiros-passos"}
                />
              </div>

              <div className="field">
                <label htmlFor="productPasteInput">
                  Colar texto do manual / documentação
                </label>
                <textarea
                  id="productPasteInput"
                  className="textarea"
                  rows={3}
                  style={{ minHeight: 68, fontSize: 12 }}
                  value={productPasteText}
                  onChange={(e) => setProductPasteText(e.target.value)}
                  placeholder="Cole aqui trechos do manual, guias de funcionalidades ou FAQ..."
                />
              </div>

              <div className="field">
                <label htmlFor="productFilesInput">
                  Enviar arquivos (.md, .txt, .docx, .pdf, .yaml)
                </label>
                <input
                  id="productFilesInput"
                  type="file"
                  accept=".md,.txt,.docx,.pdf,.yaml,.yml"
                  multiple
                  onChange={(e) => void handleAttachFiles(e.target.files, "product")}
                />
                {productFiles.length > 0 && (
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {productFiles.map((f) => (
                      <span key={f.id} className="tag">
                        {f.filename}
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ minHeight: 18, padding: "0 4px", fontSize: 11 }}
                          aria-label={`Remover ${f.filename}`}
                          onClick={() =>
                            setProductFiles((prev) => prev.filter((x) => x.id !== f.id))
                          }
                        >
                          ✕
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Bloco 2: Cultura, Missão & Valores */}
            <div
              className="field"
              style={{
                padding: "12px 14px",
                border: "1px solid var(--line)",
                borderRadius: "var(--r-2)",
                background: "var(--ink-0)",
                gap: 10,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="tag">Cultura</span>
                <strong style={{ fontSize: 13 }}>Cultura, Missão & Valores</strong>
              </div>

              <div className="field">
                <label htmlFor="cultureUrlsInput">URLs extras (1 por linha)</label>
                <textarea
                  id="cultureUrlsInput"
                  className="textarea mono"
                  rows={2}
                  style={{ minHeight: 52, fontSize: 12 }}
                  value={cultureUrlsText}
                  onChange={(e) => setCultureUrlsText(e.target.value)}
                  placeholder={"https://neotriad.com/sobre\nhttps://neotriad.com/cultura"}
                />
              </div>

              <div className="field">
                <label htmlFor="culturePasteInput">
                  Colar texto de missão, visão e valores
                </label>
                <textarea
                  id="culturePasteInput"
                  className="textarea"
                  rows={3}
                  style={{ minHeight: 68, fontSize: 12 }}
                  value={culturePasteText}
                  onChange={(e) => setCulturePasteText(e.target.value)}
                  placeholder="Cole aqui a missão, valores, princípios culturais e políticas de onboarding..."
                />
              </div>

              <div className="field">
                <label htmlFor="cultureFilesInput">
                  Enviar documentos (.md, .txt, .docx, .pdf, .yaml)
                </label>
                <input
                  id="cultureFilesInput"
                  type="file"
                  accept=".md,.txt,.docx,.pdf,.yaml,.yml"
                  multiple
                  onChange={(e) => void handleAttachFiles(e.target.files, "culture")}
                />
                {cultureFiles.length > 0 && (
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {cultureFiles.map((f) => (
                      <span key={f.id} className="tag">
                        {f.filename}
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ minHeight: 18, padding: "0 4px", fontSize: 11 }}
                          aria-label={`Remover ${f.filename}`}
                          onClick={() =>
                            setCultureFiles((prev) => prev.filter((x) => x.id !== f.id))
                          }
                        >
                          ✕
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 10,
              flexWrap: "wrap",
              padding: "10px 12px",
              border: "1px solid var(--line)",
              borderRadius: "var(--r-2)",
              background: "var(--ink-0)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <button
                type="button"
                role="switch"
                aria-checked={effectiveUseAiOutline}
                aria-label="Estruturar módulos com IA (recomendado)"
                disabled={!hasAiOutlineProvider}
                onClick={() => {
                  setAiToggleTouched(true);
                  setUseAiOutline((prev) => !prev);
                }}
                style={{
                  position: "relative",
                  width: 36,
                  height: 20,
                  borderRadius: 999,
                  border: "1px solid var(--line)",
                  background: effectiveUseAiOutline ? "var(--accent)" : "var(--ink-1)",
                  cursor: hasAiOutlineProvider ? "pointer" : "not-allowed",
                  opacity: hasAiOutlineProvider ? 1 : 0.55,
                  padding: 0,
                  flexShrink: 0,
                }}
              >
                <span
                  style={{
                    position: "absolute",
                    top: 2,
                    left: effectiveUseAiOutline ? 18 : 2,
                    width: 14,
                    height: 14,
                    borderRadius: "50%",
                    background: "var(--paper)",
                    transition: "left 120ms ease",
                  }}
                />
              </button>
              <span style={{ fontSize: 12.5, fontWeight: 500 }}>
                Estruturar módulos com IA (recomendado)
              </span>
              {hasAiOutlineProvider && resolvedModel && (
                <span className="tag mono" style={{ fontSize: 11 }}>
                  {resolvedModel}
                </span>
              )}
            </div>
            {!hasAiOutlineProvider && (
              <span className="hint" style={{ fontSize: 11.5 }}>
                Configure uma CLI ou API Key para usar IA no outline; modo determinístico ativo
              </span>
            )}
          </div>

          <div
            className="modal-foot"
            style={{ padding: "12px 0 0", borderTop: "1px solid var(--line)" }}
          >
            <button className="btn btn-ghost" type="button" onClick={onClose}>
              Cancelar
            </button>
            <button
              className="btn"
              type="button"
              disabled={building || previewing}
              onClick={() => void handleBuildCourse()}
            >
              {building ? "Gerando…" : "Gerar curso direto"}
            </button>
            <button
              className="btn btn-primary"
              type="button"
              disabled={building || previewing}
              onClick={() => void handlePreviewOutline()}
            >
              {previewing ? "Analisando fontes…" : "Pré-visualizar estrutura →"}
            </button>
          </div>
        </>
      ) : mode === "build" ? (
        <>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <strong style={{ fontSize: 13.5 }}>
                Estrutura proposta ({outlineModules.length} módulo(s))
              </strong>
              {outlineMeta && (
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span className="tag" style={{ fontSize: 11 }}>
                    {outlineMeta.mode === "ai_assisted"
                      ? "IA (curado)"
                      : outlineMeta.requestedAi
                        ? "IA indisponível · Determinístico"
                        : "Determinístico"}
                  </span>
                  <span className="hint mono" style={{ fontSize: 11 }}>
                    {outlineMeta.chunks} trecho(s) indexado(s) · {outlineMeta.mode}
                  </span>
                </div>
              )}
            </div>

            {skippedSources.length > 0 && (
              <div
                role="status"
                style={{
                  padding: "8px 12px",
                  borderRadius: "var(--r-1)",
                  border: "1px solid rgba(255, 196, 87, 0.45)",
                  background: "rgba(255, 196, 87, 0.08)",
                  fontSize: 12,
                  color: "var(--paper)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                }}
              >
                <strong>
                  {skippedSources.length} fonte(s) ignorada(s) durante a leitura:
                </strong>
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {skippedSources.map((s, idx) => (
                    <li key={`${s.url || s.filename || "src"}-${idx}`}>
                      <span className="mono">{s.url || s.filename || "Fonte"}</span> —{" "}
                      {s.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="course-outline-list">
              {outlineModules.map((mod, idx) => (
                <div key={mod.id} className="course-outline-mod">
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flex: 1, minWidth: 200 }}>
                      <span className="tag">
                        {mod.category === "culture" ? "Cultura" : "Produto"}
                      </span>
                      <input
                        className="input"
                        style={{ flex: 1, minHeight: 30, fontSize: 13 }}
                        aria-label={`Título do módulo ${idx + 1}`}
                        value={mod.title}
                        onChange={(e) => updateModuleTitle(idx, e.target.value)}
                      />
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ minHeight: 26, padding: "0 8px", fontSize: 12 }}
                        aria-label={`Mover módulo ${idx + 1} para cima`}
                        disabled={idx === 0}
                        onClick={() => moveOutlineModule(idx, -1)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ minHeight: 26, padding: "0 8px", fontSize: 12 }}
                        aria-label={`Mover módulo ${idx + 1} para baixo`}
                        disabled={idx === outlineModules.length - 1}
                        onClick={() => moveOutlineModule(idx, 1)}
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{
                          minHeight: 26,
                          padding: "0 8px",
                          fontSize: 11,
                          color: "var(--err)",
                        }}
                        aria-label={`Remover módulo ${mod.title}`}
                        onClick={() => removeOutlineModule(idx)}
                      >
                        Remover
                      </button>
                    </div>
                  </div>

                  {mod.objective && (
                    <span className="hint" style={{ fontSize: 11.5 }}>
                      {mod.objective}
                    </span>
                  )}

                  {mod.subtopics.length > 0 && (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--mu)" }}>
                      {mod.subtopics.map((sub, subIdx) => (
                        <li key={`${mod.id}-sub-${subIdx}`}>{sub.title}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div
            className="modal-foot"
            style={{ padding: "12px 0 0", borderTop: "1px solid var(--line)" }}
          >
            <button
              className="btn btn-ghost"
              type="button"
              disabled={building}
              onClick={() => setBuildStep("sources")}
            >
              ← Voltar às fontes
            </button>
            <button
              className="btn btn-primary"
              type="button"
              disabled={building || outlineModules.length === 0}
              onClick={() => void handleBuildCourse(outlineModules)}
            >
              {building ? "Criando curso…" : "Confirmar e Criar Curso"}
            </button>
          </div>
        </>
      ) : (
        <>
          <div
            className="field"
            style={{
              padding: "16px 14px",
              border: "1px solid var(--line)",
              borderRadius: "var(--r-2)",
              background: "var(--ink-0)",
              gap: 10,
            }}
          >
            <label htmlFor="importZipInput">
              Selecionar pacote .estudoshub.zip
            </label>
            <input
              id="importZipInput"
              type="file"
              accept=".zip,.estudoshub.zip"
              onChange={(e) => {
                setZipFile(e.target.files?.[0] ?? null);
                setErrorMsg(null);
              }}
            />
            {zipFile && (
              <span className="hint mono" style={{ fontSize: 12 }}>
                Arquivo selecionado: {zipFile.name}
              </span>
            )}
            <span className="hint">
              Importa um curso exportado com roadmap, fontes e lições aterradas.
            </span>
          </div>

          <div
            className="modal-foot"
            style={{ padding: "12px 0 0", borderTop: "1px solid var(--line)" }}
          >
            <button className="btn btn-ghost" type="button" onClick={onClose}>
              Cancelar
            </button>
            <button
              className="btn btn-primary"
              type="button"
              disabled={importing || !zipFile}
              onClick={() => void handleImportZip()}
            >
              {importing ? "Importando…" : "Importar curso (.zip)"}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
