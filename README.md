<p align="center">
  <img src="docs/assets/banner-estudoshub.svg" alt="EstudosHub — Estudo ativo local-first com multi-IA, cadernos em Markdown e prática verificada" width="100%" />
</p>

# EstudosHub

**EstudosHub** é uma plataforma web local-first de estudo ativo com **multi-IA ban-safe**, cadernos em Markdown, grafo de conhecimento e prática verificada com evidência real — seus dados e cadernos ficam 100% locais na sua máquina (apenas os prompts das sessões são enviados ao provedor de CLI escolhido).

---

## Principais Recursos

- **Multi-IA Ban-Safe (basta ter 1 CLI instalada):** funciona com **Claude**, **Codex**, **OpenCode Go** ou **Antigravity** via CLIs oficiais instaladas no seu `PATH`. Você não precisa ter todas — basta ter **pelo menos uma** autenticada na sua máquina.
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

## Pré-requisitos

- **Python 3.12+** e [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** e `npm`
- **Pelo menos 1 CLI oficial autenticada no `PATH`** (as outras aparecem como opcionais na UI):
  - **Claude Code:** `claude`
  - **OpenAI Codex:** `codex`
  - **OpenCode Go:** `omp` / `opencode`
  - **Antigravity:** `agy`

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
