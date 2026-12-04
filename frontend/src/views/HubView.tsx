import { useEffect, useState } from "react";
import { EstudosHubLogo } from "../components/EstudosHubLogo";
import { ModelSelector } from "../components/ModelSelector";
import {
  ApiError,
  createStudy,
  deleteStudy,
  getConfig,
  getDomains,
  getProviders,
  getStudy,
  listStudies,
  saveConfig,
  suggestDomain,
} from "../lib/apiClient";
import type {
  DomainProfile,
  DomainProfileId,
  EffortLevel,
  ProviderId,
  ProviderStatus,
  ResearchMode,
  StudyDetail,
  StudyKind,
  StudySummary,
  TutorConfig,
} from "../types/contracts";

interface HubViewProps {
  onOpenStudy: (slug: string) => void;
  onToast: (msg: string) => void;
}

const EXAMPLE_REPO_PATH = "C:\\projetos\\meu-repositorio";

const STAGE_LABEL: Record<string, string> = {
  probing: "Sondando",
  explaining: "Explicando",
  practicing: "Praticando",
};

function pct(part: number, total: number): string {
  if (!total) return "0%";
  return `${((part / total) * 100).toFixed(1)}%`;
}

type MasteryStatus = "not_seen" | "studying" | "practicing" | "mastered";

const MASTERY_LABEL: Record<MasteryStatus, string> = {
  not_seen: "não visto",
  studying: "estudando",
  practicing: "praticando",
  mastered: "dominado",
};

function masteryStatus(counts: {
  total: number;
  mastered: number;
  practicing: number;
  studying: number;
}): MasteryStatus {
  if (counts.total > 0 && counts.mastered >= counts.total) return "mastered";
  if (counts.practicing > 0) return "practicing";
  if (counts.studying > 0 || counts.mastered > 0) return "studying";
  return "not_seen";
}

function masteryRatio(counts: { total: number; mastered: number }): number {
  if (!counts.total) return 0;
  return Math.min(1, Math.max(0, counts.mastered / counts.total));
}

const RING_RADIUS = 58;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

function formatRoadmapOrigin(origin?: string): string {
  if (!origin || origin === "disk_scan") return "Pastas do repo · sem IA";
  if (origin === "awaiting_plan") return "Aguardando plano no chat";
  if (origin === "template") return "Esqueleto básico · sem IA";
  if (origin.startsWith("ai:")) {
    const [, rest] = origin.split("ai:");
    const model = rest?.split("/").slice(1).join("/") || rest;
    return `Roadmap via ${model}`;
  }
  return origin;
}

const FALLBACK_DOMAINS: Array<{ id: DomainProfileId; label: string; description: string }> = [
  { id: "programming", label: "Programação", description: "Código, arquitetura e debugging" },
  { id: "languages", label: "Idiomas", description: "CEFR, diálogos e vocabulário" },
  { id: "math_science", label: "Exatas / Teoria", description: "Derivações e primeiros princípios" },
  { id: "business_law_finance", label: "Negócios / Direito / Finanças", description: "Casos práticos e fontes" },
  { id: "general", label: "Geral", description: "Didática adaptável a qualquer tema" },
];

function heuristicDomainSuggest(text: string, kind: StudyKind): DomainProfileId {
  if (kind === "local_repo") return "programming";
  const t = text.toLowerCase();
  if (/\b(ingl[eê]s|english|espanhol|spanish|franc[eê]s|alem[aã]o|japon[eê]s|idioma|toefl|ielts|cefr)\b/.test(t)) {
    return "languages";
  }
  if (/\b(c[aá]lculo|[aá]lgebra|f[ií]sica|matem[aá]tica|estat[ií]stica|teorema|probabilidade|qu[ií]mica)\b/.test(t)) {
    return "math_science";
  }
  if (/\b(direito|lei|contrato|finan[cç]as|investimento|contabilidade|neg[oó]cios|tribut[aá]rio|lgpd)\b/.test(t)) {
    return "business_law_finance";
  }
  if (/\b(rust|python|typescript|react|cuda|llm|transformer|c[oó]digo|api|sql|docker|kubernetes)\b/.test(t)) {
    return "programming";
  }
  return "general";
}

export function HubView({ onOpenStudy, onToast }: HubViewProps) {
  const [studies, setStudies] = useState<StudySummary[]>([]);
  const [heroDetail, setHeroDetail] = useState<StudyDetail | null>(null);
  const [providers, setProviders] = useState<ProviderStatus[]>([]);
  const [config, setConfig] = useState<TutorConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [newOpen, setNewOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Form Novo Estudo
  const [studyKind, setStudyKind] = useState<StudyKind>("local_repo");
  const [repoPath, setRepoPath] = useState("");
  const [topicDesc, setTopicDesc] = useState("");
  const [studyTitle, setStudyTitle] = useState("");
  const [generateWithAi, setGenerateWithAi] = useState(false);
  const [rmProvider, setRmProvider] = useState<ProviderId>("claude");
  const [rmModel, setRmModel] = useState("claude-opus-5-5");
  const [rmEffort, setRmEffort] = useState<EffortLevel>("medium");
  const [domains, setDomains] = useState<DomainProfile[]>([]);
  const [domainProfile, setDomainProfile] = useState<DomainProfileId>("programming");
  const [domainManuallyPicked, setDomainManuallyPicked] = useState(false);
  const [researchMode, setResearchMode] = useState<ResearchMode>("model_only");
  const [initialUrlsText, setInitialUrlsText] = useState("");
  const [creating, setCreating] = useState(false);

  // Form Configurações
  const [cfgDraft, setCfgDraft] = useState<TutorConfig | null>(null);
  const [savingCfg, setSavingCfg] = useState(false);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [sRes, pRes, cRes, dRes] = await Promise.all([
        listStudies(),
        getProviders(),
        getConfig(),
        getDomains().catch(() => ({ domains: [] as DomainProfile[] })),
      ]);
      setStudies(sRes.studies);
      setProviders(pRes.providers);
      setConfig(cRes);
      setCfgDraft(cRes);
      setDomains(dRes.domains);
      setRmProvider(cRes.primary_provider);
      setRmModel(cRes.primary_model);
      setRmEffort(cRes.primary_effort);

      if (sRes.studies.length > 0) {
        const hero =
          sRes.studies.find((s) => s.kind === "local_repo") ?? sRes.studies[0];
        try {
          const detail = await getStudy(hero.slug);
          setHeroDetail(detail);
        } catch {
          setHeroDetail(null);
        }
      } else {
        setHeroDetail(null);
      }
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Não foi possível conectar ao backend em http://127.0.0.1:8000.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setNewOpen(false);
        setSettingsOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!newOpen || domainManuallyPicked) return;
    const text = `${studyTitle} ${topicDesc}`.trim();
    if (!text) return;

    const localGuess = heuristicDomainSuggest(text, studyKind);
    setDomainProfile(localGuess);

    const timer = window.setTimeout(() => {
      void suggestDomain({
        title: studyTitle.trim(),
        topic_description: topicDesc.trim(),
        kind: studyKind,
      })
        .then((res) => {
          if (!domainManuallyPicked) setDomainProfile(res.suggested);
        })
        .catch(() => {
          // mantém sugestão heurística local
        });
    }, 350);

    return () => window.clearTimeout(timer);
  }, [newOpen, studyTitle, topicDesc, studyKind, domainManuallyPicked]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanTitle =
      studyTitle.trim() ||
      (studyKind === "local_repo" ? "Estudo de Repositório" : "Tema Livre");
    const initialSourceUrls = initialUrlsText
      .split(/\r?\n/)
      .map((u) => u.trim())
      .filter(Boolean);
    setCreating(true);
    try {
      const created = await createStudy({
        title: cleanTitle,
        kind: studyKind,
        source_path: studyKind === "local_repo" ? repoPath.trim() : "",
        topic_description: topicDesc.trim(),
        domain_profile: domainProfile,
        research_mode: researchMode,
        initial_source_urls: initialSourceUrls,
        // Em Tema Livre, a IA abre o chat sondando e propondo o roadmap para aprovação interativa!
        // Em Repo Local, só chama geração prévia se o usuário ligar o toggle explicitamente.
        generate_roadmap_with_ai: studyKind === "local_repo" ? generateWithAi : false,
        provider: rmProvider,
        model: rmModel,
        effort: rmEffort,
      });
      setNewOpen(false);
      onToast(
        studyKind === "free_topic"
          ? `Estudo "${created.title}" criado — ${rmModel} vai propor o guia no chat`
          : `Estudo "${created.title}" criado (${formatRoadmapOrigin(created.roadmap_origin)})`
      );
      onOpenStudy(created.slug);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao criar estudo");
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (slug: string, title: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!window.confirm(`Remover o estudo "${title}"?`)) return;
    try {
      await deleteStudy(slug);
      onToast(`Estudo "${title}" removido`);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao remover estudo");
    }
  };

  const handleSaveConfig = async () => {
    if (!cfgDraft) return;
    setSavingCfg(true);
    try {
      const saved = await saveConfig(cfgDraft);
      setConfig(saved);
      setCfgDraft(saved);
      setSettingsOpen(false);
      onToast("Configurações salvas");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao salvar configurações");
    } finally {
      setSavingCfg(false);
    }
  };

  const heroStudy =
    studies.find((s) => s.kind === "local_repo") ?? studies[0] ?? null;
  const otherStudies = heroStudy
    ? studies.filter((s) => s.slug !== heroStudy.slug)
    : [];

  return (
    <div>
      <header className="app-top">
        <div className="brand">
          <EstudosHubLogo size="md" />
        </div>

        <div className="top-right">
          <div className="prov-strip" aria-label="Provedores detectados">
            {providers.map((p) => (
              <span
                key={p.provider}
                title={p.available ? p.executable ?? "Disponível" : p.reason ?? "Indisponível"}
              >
                <i className={`prov-dot ${p.available ? "ok" : ""}`} />
                {p.label}
              </span>
            ))}
          </div>

          <button
            className="btn"
            type="button"
            onClick={() => {
              setCfgDraft(config);
              setSettingsOpen(true);
            }}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" />
            </svg>
            Configurações
          </button>

          <button
            className="btn btn-primary"
            type="button"
            onClick={() => setNewOpen(true)}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M12 5v14M5 12h14" />
            </svg>
            Novo Estudo
          </button>
        </div>
      </header>

      <main className="hub-main">
        <div className="greet">
          <div>
            <div className="eyebrow">Sessão local · arquivos transparentes</div>
            <h1>Seus estudos</h1>
          </div>
        </div>

        {error && (
          <div className="qa" style={{ padding: 20, marginBottom: 24 }}>
            <p style={{ margin: "0 0 12px", color: "var(--err)" }}>{error}</p>
            <button className="btn" type="button" onClick={() => void loadAll()}>
              Tentar novamente
            </button>
          </div>
        )}

        {loading && !error && (
          <p className="hint" style={{ padding: "32px 0" }}>
            Carregando estudos e provedores…
          </p>
        )}

        {!loading && !error && studies.length === 0 && (
          <div className="qa" style={{ padding: 32, textAlign: "center" }}>
            <h2 style={{ margin: "0 0 8px", fontSize: 18 }}>Nenhum estudo criado ainda</h2>
            <p className="hint" style={{ margin: "0 0 20px" }}>
              Aponte uma pasta local em modo somente leitura ou comece um tema livre do zero.
            </p>
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => setNewOpen(true)}
            >
              Criar primeiro estudo
            </button>
          </div>
        )}

        {!loading && heroStudy && (
          <article className="hero-card">
            <div className="hc-main">
              <div className="hc-head">
                <span className="tag">
                  {heroStudy.kind === "local_repo" ? "Repo local" : "Tema livre"}
                </span>
                {heroStudy.kind === "local_repo" && (
                  <span className="tag">read-only</span>
                )}
                <span className="tag">
                  <i className="prov-dot" />
                  IA · {STAGE_LABEL[heroStudy.ai_stage] ?? heroStudy.ai_stage}
                </span>
                <span className="tag">{formatRoadmapOrigin(heroStudy.roadmap_origin)}</span>
                {(heroStudy.attempts_count ?? 0) > 0 && (
                  <span className="tag">
                    {heroStudy.attempts_count}{" "}
                    {heroStudy.attempts_count === 1 ? "tentativa" : "tentativas"}
                  </span>
                )}
              </div>

              <div className="eh-hero-top">
                <div
                  className="eh-ring"
                  role="img"
                  aria-label={`Progresso ${Math.round(masteryRatio(heroStudy.counts) * 100)} por cento`}
                >
                  <svg viewBox="0 0 132 132" aria-hidden="true">
                    <circle className="eh-ring-trk" cx="66" cy="66" r={RING_RADIUS} />
                    <circle
                      className="eh-ring-val"
                      cx="66"
                      cy="66"
                      r={RING_RADIUS}
                      strokeDasharray={RING_CIRCUMFERENCE}
                      strokeDashoffset={RING_CIRCUMFERENCE * (1 - masteryRatio(heroStudy.counts))}
                    />
                  </svg>
                  <div className="eh-ring-label">
                    <b>{Math.round(masteryRatio(heroStudy.counts) * 100)}%</b>
                    <small>
                      {heroStudy.counts.mastered} de {heroStudy.counts.total}
                    </small>
                  </div>
                </div>

                <div className="eh-hero-info">
                  <div className="eh-hero-title">
                    <h2>{heroStudy.title}</h2>
                    <span className="pill" data-s={masteryStatus(heroStudy.counts)}>
                      {MASTERY_LABEL[masteryStatus(heroStudy.counts)]}
                    </span>
                  </div>
                  {(heroStudy.due_reviews_count ?? 0) > 0 && (
                    <div>
                      <span className="badge-review pill">
                        {heroStudy.due_reviews_count}{" "}
                        {heroStudy.due_reviews_count === 1 ? "revisão pendente" : "revisões pendentes"}
                      </span>
                    </div>
                  )}
                </div>
              </div>

              {(heroStudy.source_path || heroStudy.data_dir) && (
                <div
                  className="eh-paths"
                  style={
                    heroStudy.source_path && heroStudy.data_dir
                      ? undefined
                      : { gridTemplateColumns: "1fr" }
                  }
                >
                  {heroStudy.source_path && (
                    <div className="eh-path ro">
                      <span className="eh-path-label">
                        <svg
                          viewBox="0 0 16 16"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.5"
                          aria-hidden="true"
                        >
                          <rect x="3.5" y="7" width="9" height="6.5" rx="1.5" />
                          <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
                        </svg>
                        Repo-fonte (read-only)
                      </span>
                      <code className="eh-path-val hc-path" style={{ margin: 0 }}>
                        {heroStudy.source_path}
                      </code>
                    </div>
                  )}
                  {heroStudy.data_dir && (
                    <div className="eh-path">
                      <div className="eh-path-row">
                        <span className="eh-path-label">
                          <svg
                            viewBox="0 0 16 16"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.5"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.5 1.5h4.5A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5Z" />
                          </svg>
                          Pasta do Estudo (EstudosHub)
                        </span>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          style={{ minHeight: 24, padding: "0 8px", fontSize: 11 }}
                          onClick={() => {
                            void navigator.clipboard?.writeText(heroStudy.data_dir ?? "");
                            onToast("Caminho do estudo copiado");
                          }}
                        >
                          Copiar caminho
                        </button>
                      </div>
                      <code className="eh-path-val" title={heroStudy.data_dir}>
                        {heroStudy.data_dir}
                      </code>
                    </div>
                  )}
                </div>
              )}

              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div className="mastery" role="img" aria-label="Progresso do roadmap">
                  <span
                    style={{
                      width: pct(heroStudy.counts.mastered, heroStudy.counts.total),
                      background: "var(--st-mastered)",
                    }}
                  />
                  <span
                    style={{
                      width: pct(heroStudy.counts.practicing, heroStudy.counts.total),
                      background: "var(--st-practice)",
                    }}
                  />
                  <span
                    style={{
                      width: pct(heroStudy.counts.studying, heroStudy.counts.total),
                      background: "var(--st-study)",
                    }}
                  />
                </div>
                <div className="legend">
                  <span>
                    <i style={{ background: "var(--st-mastered)" }} />
                    {heroStudy.counts.mastered} dominadas
                  </span>
                  <span>
                    <i style={{ background: "var(--st-practice)" }} />
                    {heroStudy.counts.practicing} praticando
                  </span>
                  <span>
                    <i style={{ background: "var(--st-study)" }} />
                    {heroStudy.counts.studying} estudando
                  </span>
                  <span>
                    <i style={{ background: "var(--st-none)" }} />
                    {heroStudy.counts.not_seen} pendentes
                  </span>
                </div>
              </div>

              <div className="stats">
                <div>
                  <b>{heroStudy.counts.total}</b>tópicos
                </div>
                <div>
                  <b>{heroStudy.counts.mastered}</b>dominados
                </div>
              </div>

              <div className="next">
                <div>
                  <small className="eyebrow">Item ativo</small>
                  <b>
                    {heroDetail?.roadmap_items.find(
                      (i) => i.id === heroStudy.active_item_id
                    )?.title ??
                      heroDetail?.roadmap_items[0]?.title ??
                      "Abrir sala de estudo"}
                  </b>
                  <small>
                    Etapa atual conduzida pela IA: {STAGE_LABEL[heroStudy.ai_stage] ?? heroStudy.ai_stage}
                  </small>
                </div>
                <button
                  className="btn btn-primary"
                  type="button"
                  onClick={() => onOpenStudy(heroStudy.slug)}
                >
                  Continuar estudo
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M5 12h14M13 6l6 6-6 6" />
                  </svg>
                </button>
              </div>
            </div>

            <aside className="hc-phases" aria-label="Roadmap do estudo">
              <div className="eyebrow">
                Roadmap · {heroDetail?.roadmap_items.length ?? heroStudy.counts.total} itens
              </div>
              <div>
                {(heroDetail?.roadmap_items ?? []).map((item, idx) => {
                  const dotColor =
                    item.status === "mastered"
                      ? "var(--st-mastered)"
                      : item.status === "practicing"
                      ? "var(--st-practice)"
                      : item.status === "studying"
                      ? "var(--st-study)"
                      : "var(--st-none)";
                  return (
                    <div
                      key={item.id}
                      className={`phase-row ${
                        item.id === heroStudy.active_item_id ? "cur" : ""
                      }`}
                    >
                      <span className="n">{String(idx + 1).padStart(2, "0")}</span>
                      <span className="t">{item.title}</span>
                      <span className="dot" style={{ background: dotColor }} />
                    </div>
                  );
                })}
              </div>
            </aside>
          </article>
        )}

        {!loading && studies.length > 0 && (
          <>
            <div className="section-head">
              <h3>Outros estudos</h3>
              <span className="hint">Clique para abrir a sala de estudo.</span>
            </div>

            <div className="hub-grid">
              {otherStudies.map((s) => (
                <div
                  key={s.slug}
                  className="study-card"
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenStudy(s.slug)}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenStudy(s.slug);
                    }
                  }}
                >
                  <div className="eh-card-top">
                    <span>
                      {(domains.length > 0 ? domains : FALLBACK_DOMAINS).find(
                        (d) => d.id === s.domain_profile
                      )?.label ?? (s.kind === "local_repo" ? "Repo local" : "Tema livre")}
                    </span>
                    <span className="pill" data-s={masteryStatus(s.counts)}>
                      {MASTERY_LABEL[masteryStatus(s.counts)]}
                    </span>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <span className="tag">
                      {s.kind === "local_repo" ? "Repo local" : "Tema livre"}
                    </span>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ minHeight: 26, padding: "0 8px", fontSize: 11 }}
                      onClick={(e) => void handleDelete(s.slug, s.title, e)}
                    >
                      Remover
                    </button>
                  </div>
                  <h4>{s.title}</h4>
                  <p>{s.source_path || "Tema livre com roadmap em Markdown."}</p>
                  <div
                    className="eh-progress"
                    role="img"
                    aria-label={`Progresso ${Math.round(masteryRatio(s.counts) * 100)} por cento`}
                  >
                    <i style={{ width: pct(s.counts.mastered, s.counts.total) }} />
                  </div>
                  <div className="eh-card-meta">
                    <span>
                      {s.counts.mastered}/{s.counts.total} tópicos
                    </span>
                    <span className="num">{Math.round(masteryRatio(s.counts) * 100)}%</span>
                  </div>
                  <div className="meta">
                    <span>{STAGE_LABEL[s.ai_stage] ?? s.ai_stage}</span>
                  </div>
                  {((s.due_reviews_count ?? 0) > 0 || (s.attempts_count ?? 0) > 0) && (
                    <div className="meta-badges">
                      {(s.due_reviews_count ?? 0) > 0 && (
                        <span className="tag review-badge-tag">
                          {s.due_reviews_count}{" "}
                          {s.due_reviews_count === 1 ? "revisão pronta" : "revisões prontas"}
                        </span>
                      )}
                      {(s.attempts_count ?? 0) > 0 && (
                        <span className="tag">
                          {s.attempts_count}{" "}
                          {s.attempts_count === 1 ? "tentativa" : "tentativas"}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              ))}

              <button
                className="study-card card-new"
                type="button"
                onClick={() => setNewOpen(true)}
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M12 5v14M5 12h14" />
                </svg>
                <span style={{ fontWeight: 600 }}>Novo Estudo</span>
                <span className="hint">Pasta local ou tema livre</span>
              </button>
            </div>
          </>
        )}
      </main>

      {/* Modal Novo Estudo */}
      {newOpen && (
        <>
          <div className="scrim" onClick={() => setNewOpen(false)} />
          <div
            className="modal modal-new-study"
            role="dialog"
            aria-modal="true"
            aria-labelledby="m-new-t"
          >
            <div className="modal-head">
              <h2 id="m-new-t">Novo Estudo</h2>
              <button
                className="btn btn-ghost btn-icon"
                type="button"
                aria-label="Fechar"
                onClick={() => setNewOpen(false)}
              >
                ✕
              </button>
            </div>
            <form
              className="modal-form"
              onSubmit={(e) => void handleCreate(e)}
            >
              <div className="modal-body">
                <div className="choice">
                  <label className={studyKind === "local_repo" ? "checked" : undefined}>
                    <input
                      type="radio"
                      name="kind"
                      checked={studyKind === "local_repo"}
                      onChange={() => {
                        setStudyKind("local_repo");
                        setGenerateWithAi(false);
                      }}
                    />
                    <span>
                      <b>Pasta / Repo local</b>
                      <small>Lido em modo read-only. Pastas viram o roadmap (sem IA por padrão).</small>
                    </span>
                  </label>
                  <label className={studyKind === "free_topic" ? "checked" : undefined}>
                    <input
                      type="radio"
                      name="kind"
                      checked={studyKind === "free_topic"}
                      onChange={() => {
                        setStudyKind("free_topic");
                        setGenerateWithAi(true);
                      }}
                    />
                    <span>
                      <b>Tema livre</b>
                      <small>Você descreve o objetivo e escolhe a IA que monta o roadmap.</small>
                    </span>
                  </label>
                </div>

                {studyKind === "local_repo" ? (
                  <div className="field">
                    <label htmlFor="repoPathInput">Caminho da pasta</label>
                    <input
                      id="repoPathInput"
                      className="input mono"
                      style={{ fontSize: 12 }}
                      value={repoPath}
                      onChange={(e) => setRepoPath(e.target.value)}
                      placeholder={EXAMPLE_REPO_PATH}
                    />
                    <span className="ro-note">
                      Somente leitura. Nenhum arquivo do repositório é alterado.
                    </span>
                  </div>
                ) : (
                  <div className="field">
                    <label htmlFor="topicInput">Sobre o que você quer estudar?</label>
                    <textarea
                      id="topicInput"
                      className="textarea"
                      value={topicDesc}
                      onChange={(e) => setTopicDesc(e.target.value)}
                      placeholder="Ex.: Entender CUDA kernels o suficiente para ler FlashAttention"
                    />
                  </div>
                )}

                <div className="field">
                  <label htmlFor="studyTitleInput">Nome do estudo</label>
                  <input
                    id="studyTitleInput"
                    className="input"
                    value={studyTitle}
                    onChange={(e) => setStudyTitle(e.target.value)}
                    placeholder="Ex.: Rust async com Tokio"
                  />
                </div>

                <div className="field">
                  <label>Área / Domínio pedagógico</label>
                  <div className="chips">
                    {(domains.length > 0 ? domains : FALLBACK_DOMAINS).map((dom) => (
                      <button
                        key={dom.id}
                        type="button"
                        aria-pressed={domainProfile === dom.id}
                        title={dom.description}
                        onClick={() => {
                          setDomainProfile(dom.id);
                          setDomainManuallyPicked(true);
                        }}
                      >
                        {dom.label}
                      </button>
                    ))}
                  </div>
                  <span className="hint">
                    Ajusta estilo de sondagem, snippets do composer e critérios de domínio.
                  </span>
                </div>

                <div className="field">
                  <label>Modo de conhecimento / pesquisa</label>
                  <div className="choice">
                    <label className={researchMode === "model_only" ? "checked" : undefined}>
                      <input
                        type="radio"
                        name="researchMode"
                        checked={researchMode === "model_only"}
                        onChange={() => setResearchMode("model_only")}
                      />
                      <span>
                        <b>Só conhecimento do modelo (rápido)</b>
                        <small>Usa apenas o conhecimento prévio do modelo selecionado.</small>
                      </span>
                    </label>
                    <label className={researchMode === "web_research" ? "checked" : undefined}>
                      <input
                        type="radio"
                        name="researchMode"
                        checked={researchMode === "web_research"}
                        onChange={() => setResearchMode("web_research")}
                      />
                      <span>
                        <b>Pesquisar na web antes</b>
                        <small>Coleta fontes atualizadas e exibe referências reais.</small>
                      </span>
                    </label>
                  </div>
                </div>

                <div className="field">
                  <label htmlFor="initialUrlsInput">Fontes iniciais (opcional)</label>
                  <textarea
                    id="initialUrlsInput"
                    className="textarea mono"
                    rows={2}
                    style={{ minHeight: 56, fontSize: 12 }}
                    value={initialUrlsText}
                    onChange={(e) => setInitialUrlsText(e.target.value)}
                    placeholder={"https://www.youtube.com/watch?v=...\nhttps://artigo-ou-doc.com"}
                  />
                  <span className="hint">Cole 1 link por linha (YouTube com legenda ou artigos).</span>
                </div>

                <div
                  className="field"
                  style={{
                    padding: "12px 14px",
                    border: "1px solid var(--line)",
                    borderRadius: "var(--r-2)",
                    background: "var(--ink-0)",
                    gap: 12,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 12,
                      flexWrap: "wrap",
                    }}
                  >
                    {studyKind === "local_repo" ? (
                      <label
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          cursor: "pointer",
                          margin: 0,
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={generateWithAi}
                          onChange={(e) => setGenerateWithAi(e.target.checked)}
                        />
                        <span>Adaptar roadmap do repo com IA</span>
                      </label>
                    ) : (
                      <span style={{ fontSize: 13, fontWeight: 500, color: "var(--paper)" }}>
                        IA que vai sondar e propor o guia
                      </span>
                    )}

                    <ModelSelector
                      providers={providers}
                      provider={rmProvider}
                      model={rmModel}
                      effort={rmEffort}
                      onChange={(next) => {
                        setRmProvider(next.provider);
                        setRmModel(next.model);
                        setRmEffort(next.effort);
                      }}
                    />
                  </div>

                  {studyKind === "free_topic" ? (
                    <span className="hint" style={{ fontSize: 12 }}>
                      Ao criar, <b style={{ color: "var(--paper)" }}>{rmModel}</b> abre o chat
                      fazendo perguntas rápidas de sondagem e propõe o roadmap pra você aprovar
                      ou ajustar antes de começar.
                    </span>
                  ) : !generateWithAi ? (
                    <span className="hint" style={{ fontSize: 12 }}>
                      Escaneado direto das pastas do repo · sem IA (instantâneo). A IA selecionada
                      acima fica pronta na sala.
                    </span>
                  ) : (
                    <>
                      <span className="hint" style={{ fontSize: 12 }}>
                        O roadmap do repo será adaptado usando{" "}
                        <b style={{ color: "var(--paper)" }}>{rmModel}</b> ({rmProvider}).
                      </span>
                      <input
                        className="input"
                        value={topicDesc}
                        onChange={(e) => setTopicDesc(e.target.value)}
                        placeholder="Foco opcional (ex.: focar em Transformers e Agents, pular básico)"
                      />
                    </>
                  )}
                </div>
              </div>
              <div className="modal-foot">
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => setNewOpen(false)}
                >
                  Cancelar
                </button>
                <button className="btn btn-primary" type="submit" disabled={creating}>
                  {creating
                    ? generateWithAi
                      ? `Montando roadmap com ${rmModel}…`
                      : "Criando…"
                    : "Criar estudo"}
                </button>
              </div>
            </form>
          </div>
        </>
      )}

      {/* Modal Configurações */}
      {settingsOpen && cfgDraft && (
        <>
          <div className="scrim" onClick={() => setSettingsOpen(false)} />
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="m-set-t">
            <div className="modal-head">
              <h2 id="m-set-t">Configurações</h2>
              <button
                className="btn btn-ghost btn-icon"
                type="button"
                aria-label="Fechar"
                onClick={() => setSettingsOpen(false)}
              >
                ✕
              </button>
            </div>
            <div className="modal-body">
              <div className="field">
                <label>Assinaturas e CLIs detectadas</label>
                <div className="subs">
                  {providers.map((p) => (
                    <div key={p.provider} className="sub">
                      <div>
                        <b>
                          <i className={`prov-dot ${p.available ? "ok" : ""}`} />
                          {p.label}
                        </b>
                        <small>
                          {p.available
                            ? p.executable ?? "disponível"
                            : p.reason ?? "não detectado"}
                        </small>
                      </div>
                      <span className="eyebrow">
                        {p.available ? "ativo" : "ausente"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="two">
                <div className="field">
                  <label htmlFor="mainModelSelect">Modelo principal</label>
                  <select
                    id="mainModelSelect"
                    className="select"
                    value={`${cfgDraft.primary_provider}:${cfgDraft.primary_model}`}
                    onChange={(e) => {
                      const [prov, ...rest] = e.target.value.split(":");
                      setCfgDraft({
                        ...cfgDraft,
                        primary_provider: prov as ProviderId,
                        primary_model: rest.join(":"),
                      });
                    }}
                  >
                    {providers.map((p) => (
                      <optgroup key={p.provider} label={p.label}>
                        {p.models.map((m) => (
                          <option
                            key={`${m.provider}:${m.id}`}
                            value={`${m.provider}:${m.id}`}
                          >
                            {m.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="fastModelSelect">Modelo rápido (side-chat e memória)</label>
                  <select
                    id="fastModelSelect"
                    className="select"
                    value={
                      cfgDraft.fast_provider && cfgDraft.fast_model
                        ? `${cfgDraft.fast_provider}:${cfgDraft.fast_model}`
                        : ""
                    }
                    onChange={(e) => {
                      const val = e.target.value;
                      if (!val) {
                        setCfgDraft({
                          ...cfgDraft,
                          fast_provider: null,
                          fast_model: null,
                        });
                      } else {
                        const [prov, ...rest] = val.split(":");
                        setCfgDraft({
                          ...cfgDraft,
                          fast_provider: prov as ProviderId,
                          fast_model: rest.join(":"),
                        });
                      }
                    }}
                  >
                    <option value="">Usar o modelo principal</option>
                    {providers.map((p) => (
                      <optgroup key={p.provider} label={p.label}>
                        {p.models.map((m) => (
                          <option
                            key={`fast:${m.provider}:${m.id}`}
                            value={`${m.provider}:${m.id}`}
                          >
                            {m.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                </div>
              </div>

              <div className="field">
                <label htmlFor="vaultPathInput">Vault Obsidian (opcional)</label>
                <input
                  id="vaultPathInput"
                  className="input mono"
                  style={{ fontSize: 12 }}
                  value={cfgDraft.obsidian_vault_path}
                  onChange={(e) =>
                    setCfgDraft({ ...cfgDraft, obsidian_vault_path: e.target.value })
                  }
                  placeholder="C:\Users\...\Documents\Obsidian\Estudos"
                />
                <span className="hint">
                  Vazio = sem sync. Exporta roadmap.md, notes.md e memory.md.
                </span>
              </div>
            </div>

            <div className="modal-foot">
              <button
                className="btn btn-ghost"
                type="button"
                onClick={() => setSettingsOpen(false)}
              >
                Cancelar
              </button>
              <button
                className="btn btn-primary"
                type="button"
                disabled={savingCfg}
                onClick={() => void handleSaveConfig()}
              >
                {savingCfg ? "Salvando…" : "Salvar"}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
