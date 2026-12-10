<p align="center">
  <img src="docs/assets/banner-estudoshub.svg" alt="EstudosHub — Estudo ativo local-first com multi-IA, cadernos em Markdown e prática verificada" width="100%" />
</p>

# EstudosHub

**EstudosHub** é uma plataforma web local-first de estudo ativo com **multi-IA ban-safe**, cadernos em Markdown, grafo de conhecimento e prática verificada com evidência real — seus dados e cadernos ficam 100% locais na sua máquina (apenas os prompts das sessões são enviados ao provedor de CLI escolhido).

---

## Principais Recursos

- **Multi-IA Ban-Safe (`[CLI]` ou `[API]`):** funcione com **Claude**, **Codex**, **OpenCode Go** ou **Antigravity** via CLIs oficiais instaladas no seu `PATH` — ou, sem nenhuma CLI, com **chaves de API pagas por uso** (Anthropic, OpenAI, Google Gemini, OpenRouter e DeepSeek). Basta **uma** conexão configurada. Não existe fallback de CLI para API: cada modelo escolhido usa exatamente o transporte dele.
- **Criador de Cursos (MVP Base/Plataforma):** cole a URL de um site (ou envie MD/TXT/DOCX/PDF) → descubra páginas, monte um currículo com **Cultura primeiro**, edite a estrutura proposta e gere um curso com cadernos, roadmap e tutor fundamentado nos trechos. Exporte/importe o pacote compartilhável **`.estudoshub.zip`**.
- **Estudo Multi-Domínio:** perfis pedagógicos adaptados para **Programação**, **Idiomas**, **Exatas**, **Negócios** e **Geral** — estude a partir de um repositório local (*read-only*) ou de qualquer tema livre.
- **Fontes & Ingestão:** leitura *read-only* de pastas/repositórios locais, links da web, transcrições de YouTube, PDFs e pesquisa web para montar roadmaps estruturados.
- **Cadernos em Markdown + Mapa/Grafo:** cada passo gera caderno próprio (`steps/*.md`) com conceitos, exemplos de código, acertos, pontos a reforçar e **tentativas expansíveis** (com código enviado + rubrica `✓`/`✕` + filtro de erros), grafo interativo (`knowledge.jsonl`), diagramas **Mermaid**, fórmulas **KaTeX** e **Sync para Obsidian**.
- **Prática Ativa com Evidência Real:**
  - Blocos interativos `:::quiz`, `:::checkpoint`, `:::task` e avaliação formativa `:::eval`.
  - **Editor IDE (CodeMirror 6)** integrado no chat (`</> Código`) e nos desafios, com syntax highlight, lint em tempo real, diagnósticos do compilador (`rustc`, `python`, `node`), modo foco e envio via `Ctrl+Enter`.
  - **Code Runner local** com timeout, limpeza de árvore de processos e cap de saída *(executa código localmente em diretório temporário com os privilégios do usuário atual)*.
  - **Gate de Maestria:** nenhum passo é marcado como `dominado` automaticamente sem evidência real de prática registrada em `attempts.jsonl`.
- **Revisão Espaçada (SM-2) & Memória Observacional:** fila automática de revisões (`review_queue.json`), resumo de sessão com KPIs e memória atômica em `memory.md`.
- **Upload e Colagem de Imagens:** cole prints direto com `Ctrl+V` ou anexe imagens no composer para tirar dúvidas visuais com o tutor.

---

## Stack & Arquitetura

| Camada | Tecnologias |
|---|---|
| **Backend** | Python 3.12+, FastAPI, Pydantic v2, SSE streaming, `uv`, `pytest` |
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS v4, CodeMirror 6, `highlight.js`, Mermaid, KaTeX, DOMPurify, Vitest |
| **Persistência** | Local-first em `data/` (Markdown + JSON/JSONL legíveis fora do app) |
| **Provedores CLI** | `claude`, `codex`, `omp`/`opencode`, `agy` (use qualquer um que já possua) |

---

## Conexões de IA: `[CLI]` (assinatura) vs `[API]` (chave paga por uso)

Cada provedor aparece no seletor com o selo do transporte. A escolha é explícita e **sem fallback**: um `[CLI]` nunca cai para `[API]`, e vice-versa.

| | `[CLI]` | `[API]` |
|---|---|---|
| **Custo** | Usa a assinatura/login local da CLI | Pago por uso (token a token) |
| **Requisito** | `claude`, `codex`, `omp`/`opencode` ou `agy` no `PATH`, autenticado | Nenhuma CLI; só a chave do provedor |
| **Chave/segredo** | Nada salvo pelo app (login é da CLI) | Chave em `%APPDATA%\EstudosHub\secrets.local.json` (texto puro, fora do repo) |
| **Ferramentas e arquivos locais** | Sim: lê seu repositório e anexos | Não: o provedor só recebe o prompt |
| **Provedores** | Claude, Codex, OpenCode Go, Antigravity | Anthropic, OpenAI, Google Gemini, OpenRouter, DeepSeek |

**Garantias ban-safe:** as CLIs rodam com um ambiente limpo — `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`/`OPENAI_BASE_URL`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI`, `OPENROUTER_API_KEY` e `DEEPSEEK_API_KEY` são removidas do subprocesso, então uma variável exportada no seu shell jamais transforma a assinatura em cobrança por token. Chaves também nunca aparecem em SSE, logs ou sessões (redação central) e um `secrets.local.json` corrompido não derruba `/api/providers` (o provedor só fica "não configurado").

**Modelos da API:** a lista curada é o *fallback offline*; quando há chave, o app consulta `GET /models` do provedor (cache de 1 h) e mostra os IDs vigentes.

---

## Criador de Cursos (MVP Base / Plataforma)

Fluxo: **descobrir → revisar estrutura → criar curso → estudar → exportar**.

1. **Descoberta de páginas:** resolve *apex → www*, inclui a home como primeira página, lê `sitemap.xml`/`<sitemapindex>` e `robots.txt`, prioriza o menu da home antes das URLs do sitemap e mantém o hero do `<header>` e páginas WebForms (`<form>`). Duplicatas por barra final são normalizadas; `comissão` não vira "cultura".
2. **Currículo:** módulo **01 Cultura, Missão e Valores** antes do uso da plataforma; títulos vêm de cabeçalhos reais (nunca dos 90 primeiros caracteres de um parágrafo) e passam por sanitização anti-injeção. O currículo pode ser gerado por IA (JSON validado contra os `chunk_id` reais) ou determinístico, e o preview é editável.
3. **Estudo:** recuperação BM25 com stopwords PT, filtro por categoria do módulo e o trecho da lição sempre fixado como `[F1]`.
4. **Pacote `.estudoshub.zip`:** allowlist de arquivos, SHA-256 por arquivo, zip-slip/zip-bomb bloqueados na importação. Na exportação, os cadernos são **regenerados a partir do manifesto** (nunca copiam as notas pessoais do aluno) e `includes_source_text` diz a verdade: o pacote padrão contém o texto das fontes; a opção "só estrutura" exporta sem `chunks.jsonl`. Na importação, todo status volta para `[ ]` e diretivas `:::quiz|eval|task|checkpoint|roadmap` são removidas.

---

## Pré-requisitos

- **Python 3.12+** e [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** e `npm`
- **Pelo menos 1 CLI oficial autenticada no `PATH`** *(ou uma chave de API de um dos 5 provedores)* — cada pessoa autentica no próprio terminal com a assinatura que já utiliza; nenhum token fica salvo no repositório:

| Provedor | Instalação e Login no terminal |
|---|---|
| **Claude Code** | `npm i -g @anthropic-ai/claude-code` → rodar `claude` (login OAuth no navegador) |
| **OpenAI Codex** | `npm i -g @openai/codex` → rodar `codex login` (conta ChatGPT/OpenAI) |
| **OpenCode Go / OMP** | `npm i -g opencode-ai` → rodar `opencode auth login` |
| **Antigravity** | Instalar `agy` → rodar `agy` para autenticar na conta Google |

> Se nenhuma CLI estiver instalada ou autenticada quando você abrir o app, o **EstudosHub** exibe um guia interativo com os comandos prontos para copiar e o botão **Reverificar CLIs**.

---

## Como Executar

### Windows (atalho único em PowerShell)

```powershell
.\dev.ps1
```

Sobe o backend em `http://127.0.0.1:8000` e o frontend em `http://localhost:5173`.

### Execução Manual (Windows, macOS ou Linux)

```bash
# Terminal 1 — Backend
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend
cd frontend
npm install
npm run dev
```

Depois abra **`http://localhost:5173`** no navegador.

---

## Persistência Local (`data/`)

Todos os seus estudos ficam na pasta local `data/` (ignorada pelo `.gitignore`):

```text
data/
├── tutor.config.json                  # Perfil do tutor, provedores e prompt snippets
└── studies/<slug>/
    ├── study.json                     # Metadados, domínio, estágio atual e fontes
    ├── roadmap.md                     # Passos e status (not_seen / studying / practicing / mastered)
    ├── steps/<step-id>.md             # Caderno dedicado por passo
    ├── knowledge.jsonl                # Grafo hierárquico de conceitos e conexões
    ├── attempts.jsonl                 # Histórico verificável de prática, código e rubricas
    ├── review_queue.json              # Fila SM-2 de revisão espaçada
    ├── memory.md                      # Memória observacional atômica
    ├── notes.md                       # Anotações livres
    ├── attachments/                   # Imagens enviadas no chat
    └── sessions/<id>.json             # Histórico do chat principal e side-chat
```

---

## Testes e Verificação

> Os testes E2E do backend utilizam `git` no `PATH` para validar o modo read-only em repositórios temporários. Você também pode customizar a pasta de dados via variável de ambiente `EXTUDOS_DATA_DIR`.

```bash
# Backend (pytest)
cd backend
uv run pytest -q

# Frontend (Vitest + TypeScript strict + build de produção)
cd frontend
npm test
npx tsc -b --noEmit
npm run build
```

---

## Protótipos de Identidade Visual

A biblioteca visual **EstudosHub** (Precision Dark, 3 conceitos de logo SVG + specimen interativo de componentes) está disponível em `prototype/brand-estudoshub/`:

- `prototype/brand-estudoshub/index.html`
- `prototype/brand-estudoshub/01-logos-e-marca.html`
- `prototype/brand-estudoshub/02-componentes-estudoshub.html`

---

## Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais detalhes.
