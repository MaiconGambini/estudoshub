import { useEffect, useState } from "react";
import {
  addSource,
  deleteSource,
  listSources,
  researchStudy,
} from "../lib/apiClient";
import type {
  ResearchMode,
  SourceKind,
  SourceRecord,
} from "../types/contracts";

interface SourcesPanelProps {
  slug: string;
  activeItemId: string | null;
  onSourcesChanged?: (count: number) => void;
  onToast: (msg: string) => void;
}

const KIND_LABEL: Record<SourceKind, string> = {
  youtube: "YouTube",
  url: "URL",
  web_search: "Web",
  local_file: "Arquivo",
  pdf: "PDF",
};

export function SourcesPanel({
  slug,
  activeItemId,
  onSourcesChanged,
  onToast,
}: SourcesPanelProps) {
  const [sources, setSources] = useState<SourceRecord[]>([]);
  const [researchMode, setResearchMode] = useState<ResearchMode>("model_only");
  const [loading, setLoading] = useState(true);

  const [addKind, setAddKind] = useState<"youtube" | "url" | "local_file">("youtube");
  const [addValue, setAddValue] = useState("");
  const [adding, setAdding] = useState(false);

  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await listSources(slug);
      setSources(res.sources);
      setResearchMode(res.research_mode);
      onSourcesChanged?.(res.sources.length);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao carregar fontes");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    const val = addValue.trim();
    if (!val) return;
    setAdding(true);
    try {
      const res = await addSource(slug, {
        kind: addKind,
        url: addKind === "local_file" ? "" : val,
        local_path: addKind === "local_file" ? val : "",
        step_id: activeItemId,
      });
      const next = [res.source, ...sources];
      setSources(next);
      onSourcesChanged?.(next.length);
      setAddValue("");
      onToast(`Fonte "${res.source.title}" adicionada`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao adicionar fonte");
    } finally {
      setAdding(false);
    }
  };

  const handleResearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    try {
      const res = await researchStudy(slug, {
        query: q,
        step_id: activeItemId,
        max_results: 4,
      });
      if (!res.ok) {
        onToast(res.error || "Pesquisa web falhou");
        return;
      }
      const next = [...res.sources, ...sources];
      setSources(next);
      onSourcesChanged?.(next.length);
      setQuery("");
      onToast(`${res.sources.length} fontes web adicionadas`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro na pesquisa web");
    } finally {
      setSearching(false);
    }
  };

  const handleDelete = async (sourceId: string) => {
    try {
      await deleteSource(slug, sourceId);
      const next = sources.filter((s) => s.id !== sourceId);
      setSources(next);
      onSourcesChanged?.(next.length);
      onToast("Fonte removida");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Erro ao remover fonte");
    }
  };

  return (
    <section className="pane" role="tabpanel">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span className="eyebrow">Fontes do estudo</span>
        <span className="badge-mono">
          {researchMode === "web_research" ? "pesquisa web ativa" : "só modelo"}
        </span>
      </div>

      {/* Adicionar fonte manual (YouTube / URL / Arquivo local) */}
      <form
        onSubmit={(e) => void handleAdd(e)}
        style={{ display: "flex", flexDirection: "column", gap: 8 }}
      >
        <div className="seg" role="group" aria-label="Tipo de fonte">
          <button
            type="button"
            aria-pressed={addKind === "youtube"}
            onClick={() => setAddKind("youtube")}
          >
            YouTube
          </button>
          <button
            type="button"
            aria-pressed={addKind === "url"}
            onClick={() => setAddKind("url")}
          >
            URL
          </button>
          <button
            type="button"
            aria-pressed={addKind === "local_file"}
            onClick={() => setAddKind("local_file")}
          >
            PDF / Arquivo
          </button>
        </div>

        <div style={{ display: "flex", gap: 6 }}>
          <input
            className="input mono"
            style={{ fontSize: 12, minHeight: 34 }}
            value={addValue}
            onChange={(e) => setAddValue(e.target.value)}
            placeholder={
              addKind === "youtube"
                ? "https://www.youtube.com/watch?v=..."
                : addKind === "url"
                ? "https://..."
                : "C:\\caminho\\arquivo.pdf"
            }
          />
          <button
            className="btn btn-primary"
            type="submit"
            style={{ minHeight: 34, padding: "0 12px" }}
            disabled={adding || !addValue.trim()}
          >
            {adding ? "…" : "Adicionar"}
          </button>
        </div>
      </form>

      {/* Pesquisa web sob demanda */}
      <form
        onSubmit={(e) => void handleResearch(e)}
        style={{
          display: "flex",
          gap: 6,
          paddingTop: 8,
          borderTop: "1px solid var(--line, #252b35)",
        }}
      >
        <input
          className="input"
          style={{ fontSize: 12.5, minHeight: 34 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Pesquisar na web agora…"
        />
        <button
          className="btn"
          type="submit"
          style={{ minHeight: 34, padding: "0 10px" }}
          disabled={searching || !query.trim()}
        >
          {searching ? "Buscando…" : "Buscar"}
        </button>
      </form>

      {loading && <p className="hint">Carregando fontes…</p>}

      {!loading && sources.length === 0 && (
        <p className="hint" style={{ margin: 0 }}>
          Nenhuma fonte adicionada ainda. Cole um vídeo do YouTube, URL ou PDF para a IA citar nas aulas.
        </p>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {sources.map((src) => (
          <div key={src.id} className="source-card">
            <div className="source-card-head">
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <span className="badge-mono">{KIND_LABEL[src.kind] ?? src.kind}</span>
                <span className="hint mono" style={{ fontSize: 10.5, fontVariantNumeric: "tabular-nums" }}>
                  {src.char_count.toLocaleString("pt-BR")} chars
                </span>
              </div>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ minHeight: 24, padding: "0 6px", fontSize: 11 }}
                onClick={() => void handleDelete(src.id)}
              >
                Remover
              </button>
            </div>

            <div style={{ fontSize: 13, fontWeight: 600, color: "var(--tx, #e9ecf0)" }}>
              {src.url ? (
                <a href={src.url} target="_blank" rel="noreferrer">
                  {src.title}
                </a>
              ) : (
                src.title
              )}
            </div>

            {src.excerpt && (
              <p
                style={{
                  margin: 0,
                  fontSize: 12,
                  color: "var(--mu, #8d96a3)",
                  lineHeight: 1.45,
                }}
              >
                {src.excerpt.slice(0, 180)}
                {src.excerpt.length > 180 ? "…" : ""}
              </p>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
