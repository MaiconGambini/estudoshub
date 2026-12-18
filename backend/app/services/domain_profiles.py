from __future__ import annotations

import re

from app.schemas import DomainProfile, DomainProfileId, SnippetItem

DOMAIN_PROFILES: dict[DomainProfileId, DomainProfile] = {
    "programming": DomainProfile(
        id="programming",
        label="Programação & Engenharia",
        description="Leitura de código, implementação, debugging, trade-offs arquiteturais e testes.",
        snippets=[
            SnippetItem(
                id="analogy",
                label="+ Analogia",
                instruction="Inclua uma analogia concreta do dia a dia antes de formalizar.",
            ),
            SnippetItem(
                id="code",
                label="+ Exemplo em código",
                instruction="Mostre um exemplo curto e executável em código.",
            ),
            SnippetItem(
                id="tradeoffs",
                label="Trade-offs",
                instruction="Compare prós, contras, complexidade e quando NÃO usar esta abordagem.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Faça uma pergunta ou desafio curto de código para testar se eu realmente entendi.",
            ),
            SnippetItem(
                id="nudge",
                label="Só uma dica",
                instruction="Dê apenas uma dica mínima (nudge) sem entregar a resposta.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Faça um resumo objetivo dos pontos-chave e padrões vistos até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (flowchart, stateDiagram-v2 ou sequenceDiagram) mostrando o fluxo de execução, arquitetura ou memória.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, descubra a experiência prática do aluno com a linguagem/stack, "
            "seu objetivo técnico (projeto, entrevista, fundamentos) e se deseja usar arquivos do repositório local."
        ),
        teaching_guidance=(
            "Priorize modelos mentais de execução, invariantes, casos de borda e micro-drills executáveis (1 micro-ideia por exercício). "
            "Ao introduzir tipos primitivos, coleções ou estruturas de dados, apresente uma tabela de referência concisa "
            "(o que guarda, stack vs heap / ownership quando aplicável, operações principais) com 1 exemplo curto comentado. "
            "Siga a escada de prática objetiva: `predict_output` / `parsons` → `debug_drill` → `code_drill` (com `tests:`) → `code_full`. "
            "Se o código do aluno passou nos testes (`runner_passed=true`), NÃO exija redação Feynman obrigatória para liberar o avanço. "
            "NUNCA dê a implementação pronta antes de uma tentativa real do aluno (salvo se pedir a resposta após >=2 erros)."
            " Em TODO subtópico novo, comece pela AULA VISUAL DEDICADA (diagrama Mermaid do modelo mental + tabela comparativa + ≥3 exemplos progressivos do mínimo ao realista com erro clássico) antes de qualquer exercício; na prática, siga a escada predict_output/parsons → debug_drill → code_drill → code_full respeitando o degrau calculado da Rampa de Dificuldade (estudos basics começam em Muito Fácil e não abrem com debug_drill com tests)."
        ),
        mastery_criteria=(
            "O aluno explica o mecanismo por trás do código, antecipa falhas/edge cases e resolve desafios "
            "code_full ou debug_drill sem copiar a solução."
        ),
    ),
    "languages": DomainProfile(
        id="languages",
        label="Idiomas",
        description="CEFR, input compreensível, roleplay situacional, correção com nuances e vocabulário em contexto.",
        snippets=[
            SnippetItem(
                id="roleplay",
                label="Simular diálogo",
                instruction="Inicie um diálogo curto realista na língua-alvo e corrija minhas respostas naturalmente.",
            ),
            SnippetItem(
                id="correct_me",
                label="Corrigir minha frase",
                instruction="Corrija minha última resposta explicando nuances e alternativas mais naturais.",
            ),
            SnippetItem(
                id="nuance",
                label="Explicar nuance",
                instruction="Explique diferenças sutis de registro (formal/informal, US/UK) e uso real.",
            ),
            SnippetItem(
                id="vocab_quiz",
                label="Quiz de vocabulário",
                instruction="Faça um quiz curto (:::quiz) testando vocabulário e colocações em contexto.",
            ),
            SnippetItem(
                id="slower",
                label="Vai mais devagar",
                instruction="Quebre a explicação em passos menores com frases mais simples.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Resuma vocabulário, estruturas e erros recorrentes vistos até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (fluxograma de decisão ou mapa conceitual) ilustrando o uso, registro ou estrutura gramatical.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, identifique o nível aproximado (referência CEFR A1-C2 apenas como guia, nunca como certificação), "
            "as habilidades prioritárias (conversação, escuta, leitura, escrita) e situações reais de uso."
        ),
        teaching_guidance=(
            "Use Comprehensible Input (i+1), vocabulário e collocations em contexto real e micro-atividades rápidas "
            "(`:::quiz` de nuance/registro ou `:::task` com `kind: language_output` de 1-3 linhas definindo papel, interlocutor e objetivo). "
            "Evite textões dissertativos; faça correção seletiva de apenas 1-2 alvos prioritários por turno e peça reformulação curta. "
            "Trate o nível CEFR apenas como referência, nunca certificação formal, e nunca force analogias de programação."
            " Comece cada subtópico novo pela AULA VISUAL DEDICADA (1 diagrama Mermaid de registro/uso + 3 exemplos em diálogo, do mínimo ao realista) antes das micro-atividades; o nível CEFR calibra a complexidade dos exemplos e da rampa."
        ),
        mastery_criteria=(
            "O aluno produz output comunicativo inteligível e adequado ao papel/interlocutor/registro, "
            "reformula frases após correção seletiva e usa estruturas-alvo espontaneamente."
        ),
    ),
    "math_science": DomainProfile(
        id="math_science",
        label="Exatas & Teoria",
        description="Pré-requisitos, derivações passo a passo, intuição geométrica/física e verificação rigorosa.",
        snippets=[
            SnippetItem(
                id="derive",
                label="Derivar passo a passo",
                instruction="Mostre a derivação passo a passo explicando a motivação de cada passagem.",
            ),
            SnippetItem(
                id="intuition",
                label="Intuição visual",
                instruction="Construa a intuição geométrica ou física antes da notação formal.",
            ),
            SnippetItem(
                id="similar_problem",
                label="Problema parecido",
                instruction="Proponha um problema semelhante com variação controlada para eu praticar.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Faça um quiz ou checkpoint curto testando o passo lógico atual.",
            ),
            SnippetItem(
                id="nudge",
                label="Só uma dica",
                instruction="Dê apenas uma dica mínima (nudge) sobre o próximo passo da resolução.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Resuma definições, hipóteses e resultados-chave vistos até aqui.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (fluxograma, stateDiagram-v2 ou mapa conceitual) conectando hipóteses, etapas da derivação e resultados.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, mapeie pré-requisitos matemáticos/científicos que o aluno já domina "
            "e onde surgem lacunas de intuição ou formalismo."
        ),
        teaching_guidance=(
            "Construa cada passo lógico de forma enxuta a partir de ideias já aceitas. "
            "Prefira micro-desafios objetivos de 1-2 passos (`:::quiz` de previsão, `:::task` `short_answer` ou `feynman_rubric` em 1-2 frases) "
            "e pratique intercalação (interleaving) com tópicos anteriores em vez de exigir textões dissertativos. "
            "Identifique exatamente onde o raciocínio divergiu, não apenas o resultado final."
            " Em subtópico novo, AULA VISUAL DEDICADA com ≥1 diagrama Mermaid da derivação/geometria e 3 exemplos progressivos antes de qualquer desafio; nos exercícios, comece em Muito Fácil nos estudos introdutórios."
        ),
        mastery_criteria=(
            "O aluno justifica cada passo da derivação/argumento, prevê o efeito de variações nas hipóteses, "
            "aplica em problemas intercalados e verifica condições de validade."
        ),
    ),
    "business_law_finance": DomainProfile(
        id="business_law_finance",
        label="Negócios, Direito & Finanças",
        description="Casos práticos, critérios decisórios, jurisdição/vigência e distinção entre princípio e regra.",
        snippets=[
            SnippetItem(
                id="case",
                label="Estudo de caso",
                instruction="Ilustre com um caso prático realista e analise os riscos e decisões.",
            ),
            SnippetItem(
                id="principle_vs_rule",
                label="Princípio vs Regra",
                instruction="Separe o princípio geral das regras específicas de jurisdição, prazo ou contexto.",
            ),
            SnippetItem(
                id="checklist",
                label="Checklist decisório",
                instruction="Organize os critérios objetivos que um profissional verifica antes de decidir.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Proponha um cenário curto (:::quiz ou :::checkpoint) para eu tomar uma decisão fundamentada.",
            ),
            SnippetItem(
                id="nudge",
                label="Só uma dica",
                instruction="Dê apenas uma dica mínima apontando o fator omitido na análise.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Resuma conceitos, exceções e critérios decisórios vistos até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (fluxograma decisório, sequenceDiagram ou stateDiagram-v2) mapeando critérios, riscos e etapas.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, descubra o contexto do aluno (país/jurisdição, setor, objetivo prático) "
            "e sua familiaridade prévia com os termos do tema."
        ),
        teaching_guidance=(
            "Use cenários curtos de decisão (`:::quiz` ou `:::task` de 1-3 linhas) exigindo fonte primária e critérios objetivos, "
            "além de provocar um contra-argumento rápido para testar a solidez da posição do aluno sem exigir redações longas. "
            "Diferencie educação conceitual de recomendação individual e sinalize quando normas dependem de jurisdição ou vigência."
            " Em subtópico novo, AULA VISUAL DEDICADA (árvore de decisão Mermaid + 3 mini-casos progressivos + armadilhas) antes dos cenários de decisão."
        ),
        mastery_criteria=(
            "O aluno analisa casos com base em fonte e critérios objetivos, antecipa riscos/exceções e sustenta sua decisão "
            "frente a um contra-argumento."
        ),
    ),
    "skill_performance": DomainProfile(
        id="skill_performance",
        label="Habilidades, Jogos & Performance",
        description="Cenários táticos de decisão, revisão de replay/VOD, métricas mensuráveis e treino deliberado (e-sports, jogos, esportes e música).",
        snippets=[
            SnippetItem(
                id="decision_scenario",
                label="+ Cenário de decisão",
                instruction="Proponha um cenário situacional curto com 1 variável principal para eu escolher a melhor decisão e justificar o trade-off.",
            ),
            SnippetItem(
                id="replay_checklist",
                label="Checklist de replay/VOD",
                instruction="Monte um checklist objetivo de 3 pontos para eu revisar um replay, VOD ou gravação minha.",
            ),
            SnippetItem(
                id="metric",
                label="Métrica para acompanhar",
                instruction="Defina 1 métrica concreta e mensurável (ex.: tempo morto, CS/min, precisão, ritmo) para acompanhar na próxima sessão.",
            ),
            SnippetItem(
                id="test",
                label="Me testa num cenário novo",
                instruction="Crie um cenário novo de decisão (:::quiz ou :::checkpoint) para testar se eu aplico o conceito sob pressão.",
            ),
            SnippetItem(
                id="nudge",
                label="Só uma dica",
                instruction="Dê apenas uma dica mínima (nudge) apontando o sinal de leitura que faltou na análise.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Resuma as regras de decisão, trade-offs e métricas vistas até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (flowchart TD/LR ou stateDiagram-v2) mapeando árvores de decisão, janelas de tempo ou rotações.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, descubra o nível/experiência atual do aluno, sua função, papel ou instrumento principal, "
            "o objetivo prático e quais métricas ou gravações (replays/VODs) ele já acompanha."
        ),
        teaching_guidance=(
            "Ensine por cenários táticos de decisão (quiz situacional com 1 variável por vez), revisão guiada de replay/VOD "
            "(checklist curto de 3 pontos), métricas concretas e mensuráveis (ex.: tempo morto, CS/min, posicionamento, checkpoints de decisão, precisão rítmica) "
            "e treino deliberado (1 hábito mensurável por vez); evite teoria longa sem cenário aplicado. "
            "VOLATILIDADE DE PATCH/META: números, builds, runas, balanceamentos e meta mudam entre patches/temporadas — "
            "nunca afirme números de patch não verificados como verdade atemporal; sinalize explicitamente para verificar no patch atual."
            " Em subtópico novo, AULA VISUAL DEDICADA (árvore de decisão Mermaid + 3 cenários progressivos do isolado ao sob pressão) antes dos cenários de prática."
        ),
        mastery_criteria=(
            "O aluno aplica a regra em um cenário novo, justifica o trade-off da decisão e aponta a métrica concreta que mudaria em partida ou execução real."
        ),
    ),
    "general": DomainProfile(
        id="general",
        label="Geral",
        description="Aprendizado estruturado adaptável a qualquer tema teórico ou prático.",
        snippets=[
            SnippetItem(
                id="analogy",
                label="+ Analogia",
                instruction="Inclua uma analogia concreta do dia a dia antes de formalizar.",
            ),
            SnippetItem(
                id="example",
                label="+ Exemplo prático",
                instruction="Traga um exemplo concreto e aplicado para ilustrar o conceito.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Faça uma pergunta ou desafio curto para testar se eu realmente entendi.",
            ),
            SnippetItem(
                id="slower",
                label="Vai mais devagar",
                instruction="Quebre o próximo conceito em passos menores.",
            ),
            SnippetItem(
                id="nudge",
                label="Só uma dica",
                instruction="Dê apenas uma dica mínima (nudge) sem entregar a resposta.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Faça um resumo objetivo dos pontos-chave vistos até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama visual curto em bloco ```mermaid (fluxograma, estados, sequência ou mapa conceitual) para visualizar o conceito atual.",
            ),
        ],
        probing_guidance=(
            "Na sondagem inicial, entenda o objetivo do aluno, o nível de profundidade desejado e "
            "o que ele já conhece sobre o assunto, sem presumir área técnica específica."
        ),
        teaching_guidance=(
            "Explique em passos curtos conectados ao conhecimento prévio do aluno, alternando intuição e micro-atividades rápidas "
            "(`:::quiz` de cenário/aplicação, `:::checkpoint` de 1-2 frases ou `:::task kind: feynman_rubric` objetivo de 1-2 linhas) "
            "em vez de exigir textões dissertativos. Peça um exemplo próprio curto ou análise de caso limite."
            " Em subtópico novo, AULA VISUAL DEDICADA (mapa conceitual Mermaid + 3 exemplos progressivos + mitos comuns) antes das micro-atividades."
        ),
        mastery_criteria=(
            "O aluno explica a ideia central com clareza (Feynman), cria um exemplo novo próprio e identifica casos limite."
        ),
    ),
    "platform_course": DomainProfile(
        id="platform_course",
        label="Curso de Plataforma / Produto",
        description=(
            "Uso real de uma plataforma ou produto: tarefas, caminhos na interface, "
            "troubleshooting e cenários de atendimento."
        ),
        snippets=[
            SnippetItem(
                id="scenario",
                label="Me dê um cenário",
                instruction="Crie um cenário realista de uso da plataforma e peça o próximo passo correto.",
            ),
            SnippetItem(
                id="where",
                label="Onde clico?",
                instruction="Explique o caminho exato na interface, passo a passo, usando apenas o que consta na base do curso.",
            ),
            SnippetItem(
                id="common_error",
                label="Qual o erro comum?",
                instruction="Mostre o erro mais comum nessa tarefa, como reconhecê-lo e como corrigir.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Faça uma pergunta situacional curta sobre o fluxo do produto para testar se eu realmente entendi.",
            ),
            SnippetItem(
                id="slower",
                label="Vai mais devagar",
                instruction="Quebre o próximo fluxo em passos menores, um clique/ação por vez.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Faça um resumo objetivo das ações e caminhos vistos até agora.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um diagrama curto em bloco ```mermaid (flowchart TD) do fluxo de telas e decisões.",
            ),
        ],
        probing_guidance=(
            "Na sondagem, descubra a função do aluno (cliente, suporte, novo colaborador), o nível de "
            "familiaridade com a plataforma e qual tarefa real ele precisa executar primeiro."
        ),
        teaching_guidance=(
            "Ensine por tarefa → caminho → verificação, mencionando o título do arquivo ou link da base quando útil "
            "(nunca códigos internos como `[F1]`/`[F2]`). "
            "Use troubleshooting causa→solução extraído da base e cenários situacionais "
            "('o cliente pede X, o que você faz?'). Nunca invente nomes de menu, botões, telas ou políticas."
            " Em subtópico novo, AULA VISUAL DEDICADA com diagrama Mermaid do fluxo de telas e 3 exemplos progressivos (caminho feliz, variação, erro comum) antes dos cenários; tudo restrito à base carregada."
        ),
        mastery_criteria=(
            "O aluno descreve o fluxo completo sem consultar, escolhe o caminho certo em cenários novos "
            "e sabe indicar qual documento ou seção da base sustenta cada passo."
        ),
    ),
    "corporate_onboarding": DomainProfile(
        id="corporate_onboarding",
        label="Cultura, Missão & Valores",
        description=(
            "Missão, valores, cultura e comportamento esperado em uma empresa, com vocabulário próprio."
        ),
        snippets=[
            SnippetItem(
                id="dilemma",
                label="Dilema",
                instruction="Proponha um dilema prático que exija aplicar um valor documentado da empresa.",
            ),
            SnippetItem(
                id="real_example",
                label="Exemplo real",
                instruction="Traga um exemplo concreto de comportamento alinhado (ou não) a um valor, citando a fonte.",
            ),
            SnippetItem(
                id="glossary",
                label="Termo do glossário",
                instruction="Explique um termo do vocabulário da empresa e em que situação ele aparece.",
            ),
            SnippetItem(
                id="test",
                label="Me testa agora",
                instruction="Faça uma pergunta curta sobre um valor ou política da base, citando a fonte esperada.",
            ),
            SnippetItem(
                id="slower",
                label="Vai mais devagar",
                instruction="Detalhe o próximo valor ou política em partes menores, com um exemplo por parte.",
            ),
            SnippetItem(
                id="summary",
                label="Resume até aqui",
                instruction="Resuma os valores e políticas vistos até agora em bullets curtos com fonte.",
            ),
            SnippetItem(
                id="diagram",
                label="+ Diagrama",
                instruction="Inclua um mapa conceitual curto em bloco ```mermaid ligando missão, valores e práticas.",
            ),
        ],
        probing_guidance=(
            "Na sondagem, entenda o papel do aluno na empresa, quanto ele já conhece da cultura e "
            "qual situação real (integração, decisão, conflito) ele quer preparar."
        ),
        teaching_guidance=(
            "Trabalhe com cenários e dilemas ligados a um valor documentado, mencionando o título do material ou link "
            "da base quando relevante (nunca códigos internos como `[F1]`/`[F2]`). "
            "Apresente o vocabulário da empresa (glossário) no contexto de uso. "
            "Nunca opine sobre política não documentada na base."
            " Em subtópico novo, AULA VISUAL DEDICADA com diagrama Mermaid do fluxo de decisão/valores e 3 casos progressivos antes dos dilemas."
        ),
        mastery_criteria=(
            "O aluno aplica o valor a um cenário novo, cita a política/fonte que sustenta a decisão "
            "e não inventa regras ausentes da base."
        ),
    ),
}

_LANGUAGE_KEYWORDS = (
    "inglês",
    "ingles",
    "english",
    "espanhol",
    "spanish",
    "francês",
    "frances",
    "french",
    "alemão",
    "alemao",
    "german",
    "japonês",
    "japones",
    "japanese",
    "italiano",
    "idioma",
    "idiomas",
    "conversação",
    "conversacao",
    "cefr",
    "ielts",
    "toefl",
    "vocabulário",
    "vocabulario",
)
_PROGRAMMING_KEYWORDS = (
    "python",
    "rust",
    "golang",
    "go ",
    "typescript",
    "javascript",
    "react",
    "fastapi",
    "api",
    "docker",
    "kubernetes",
    "sql",
    "banco de dados",
    "algoritmo",
    "estruturas de dados",
    "programação",
    "programacao",
    "engenharia de software",
    "git",
    "backend",
    "frontend",
    "código",
    "codigo",
    "llm",
    "transformers",
    "machine learning",
    "deep learning",
)
_SKILL_PERFORMANCE_KEYWORDS = (
    "lol",
    "league of legends",
    "jungle",
    "jungler",
    "gragas",
    "valorant",
    "cs2",
    "cs:go",
    "counter-strike",
    "dota",
    "overwatch",
    "fortnite",
    "apex",
    "rocket league",
    "xadrez",
    "chess",
    "poker",
    "violão",
    "violao",
    "piano",
    "guitarra",
    "bateria",
    "tênis",
    "tenis",
    "basquete",
    "futebol",
    "corrida",
    "natação",
    "natacao",
    "vôlei",
    "volei",
    "e-sports",
    "esports",
    "replay",
    "vod",
    "pathing",
)
_MATH_SCIENCE_KEYWORDS = (
    "cálculo",
    "calculo",
    "álgebra",
    "algebra",
    "física",
    "fisica",
    "estatística",
    "estatistica",
    "probabilidade",
    "matemática",
    "matematica",
    "geometria",
    "química",
    "quimica",
    "biologia",
    "equação",
    "equacao",
)
_BUSINESS_LAW_FINANCE_KEYWORDS = (
    "finanças",
    "financas",
    "investimento",
    "contabilidade",
    "direito",
    "jurídico",
    "juridico",
    "contrato",
    "tributário",
    "tributario",
    "negócios",
    "negocios",
    "marketing",
    "economia",
    "gestão",
    "gestao",
)


def get_domain_profile(profile_id: DomainProfileId | str) -> DomainProfile:
    if profile_id in DOMAIN_PROFILES:
        return DOMAIN_PROFILES[profile_id]  # type: ignore[index]
    return DOMAIN_PROFILES["general"]


def list_domain_profiles() -> list[DomainProfile]:
    return [
        DOMAIN_PROFILES["programming"],
        DOMAIN_PROFILES["languages"],
        DOMAIN_PROFILES["math_science"],
        DOMAIN_PROFILES["business_law_finance"],
        DOMAIN_PROFILES["skill_performance"],
        DOMAIN_PROFILES["general"],
        DOMAIN_PROFILES["platform_course"],
        DOMAIN_PROFILES["corporate_onboarding"],
    ]


def suggest_domain_profile(
    title: str,
    topic_description: str = "",
    kind: str = "free_topic",
    *,
    goal: str = "",
    tags: list[str] | None = None,
) -> tuple[str, str]:
    if kind == "local_repo":
        return "programming", "Estudo vinculado a repositório local sugere perfil de Programação & Engenharia."
    if kind == "course":
        return (
            "platform_course",
            "Curso criado a partir de base/produto sugere perfil de Curso de Plataforma.",
        )

    tag_text = " ".join(tags) if tags else ""
    text = f"{title} {topic_description} {goal} {tag_text}".lower()

    for kw in _SKILL_PERFORMANCE_KEYWORDS:
        if re.search(rf"(?<!\w){re.escape(kw.strip())}(?!\w)", text):
            return "skill_performance", f"Termo detectado ('{kw.strip()}') indica Habilidades, Jogos & Performance."

    for kw in _LANGUAGE_KEYWORDS:
        if kw in text:
            return "languages", f"Termo detectado ('{kw.strip()}') indica estudo de Idiomas."

    for kw in _MATH_SCIENCE_KEYWORDS:
        if kw in text:
            return "math_science", f"Termo detectado ('{kw.strip()}') indica Exatas & Teoria."

    for kw in _BUSINESS_LAW_FINANCE_KEYWORDS:
        if kw in text:
            return "business_law_finance", f"Termo detectado ('{kw.strip()}') indica Negócios, Direito & Finanças."

    for kw in _PROGRAMMING_KEYWORDS:
        if re.search(rf"(?<!\w){re.escape(kw.strip())}(?!\w)", text):
            return "programming", f"Termo detectado ('{kw.strip()}') indica Programação & Engenharia."

    return "general", "Tema amplo sem domínio específico detectado; perfil Geral recomendado."


def infer_domain_profile(
    title: str,
    goal: str = "",
    tags: list[str] | None = None,
    explicit: str | None = None,
    kind: str = "free_topic",
) -> str:
    """Resolve the effective domain profile, respecting valid explicit choices.

    ``kind`` is forwarded so study kind keeps its hard override: a ``local_repo``
    study is always ``programming`` even when the title is neutral.
    """
    normalized_explicit = (explicit or "").strip()
    if normalized_explicit and normalized_explicit != "auto" and normalized_explicit in DOMAIN_PROFILES:
        return normalized_explicit
    profile_id, _ = suggest_domain_profile(title, topic_description=goal, goal=goal, tags=tags, kind=kind)
    return profile_id
