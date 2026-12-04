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
            "Priorize modelos mentais de execução, invariantes, casos de borda e trade-offs de engenharia. "
            "Siga a escada de prática produtiva: prever/traçar execução → parsons (ordenar blocos) → "
            "debug_drill (encontrar/corrigir bug) → code_full estilo LeetCode (assinatura, exemplos entrada→saída, restrições e critérios). "
            "NUNCA dê a implementação pronta antes de uma tentativa real do aluno."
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
            "Use Comprehensible Input (i+1), vocabulário e collocations em contexto real e output comunicativo contextual "
            "(blocos :::task com kind: language_output definindo papel, interlocutor e objetivo comunicativo). "
            "Faça correção seletiva de apenas 1-2 alvos prioritários por turno e peça reformulação pelo aluno. "
            "Trate o nível CEFR apenas como referência, nunca certificação formal, e nunca force analogias de programação."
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
            "Construa cada passo lógico a partir de ideias já aceitas até parecer obviamente verdadeiro. "
            "Exija justificativa/derivação antes da fórmula pronta, peça previsão de variação (use :::task kind: feynman_rubric) "
            "e pratique intercalação (interleaving) com tópicos anteriores para testar transferência. "
            "Identifique onde o raciocínio divergiu, não apenas o resultado final."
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
            "Use estudo de caso e dilemas de decisão reais exigindo fonte primária e critérios objetivos explícitos, "
            "além de provocar contra-argumento para testar a solidez da posição do aluno. "
            "Diferencie educação conceitual de recomendação individual e sinalize quando normas dependem de jurisdição ou vigência."
        ),
        mastery_criteria=(
            "O aluno analisa casos com base em fonte e critérios objetivos, antecipa riscos/exceções e sustenta sua decisão "
            "frente a um contra-argumento."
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
            "Explique em passos curtos conectados ao conhecimento prévio do aluno, alternando intuição e verificações ativas. "
            "Use explicação Feynman (use :::task kind: feynman_rubric) pedindo explicação com as próprias palavras, "
            "um exemplo novo criado pelo aluno e a análise de um caso limite."
        ),
        mastery_criteria=(
            "O aluno explica a ideia central com clareza (Feynman), cria um exemplo novo próprio e identifica casos limite."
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
    "llm",
    "transformers",
    "machine learning",
    "deep learning",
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
        DOMAIN_PROFILES["general"],
    ]


def suggest_domain_profile(
    title: str,
    topic_description: str = "",
    kind: str = "free_topic",
) -> tuple[DomainProfileId, str]:
    if kind == "local_repo":
        return "programming", "Estudo vinculado a repositório local sugere perfil de Programação & Engenharia."

    text = f"{title} {topic_description}".lower()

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
