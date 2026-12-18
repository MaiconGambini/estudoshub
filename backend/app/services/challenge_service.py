from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from app.schemas import (
    AttemptRecord,
    ChallengeAttemptFeedback,
    ChallengeDifficulty,
    ChallengeExample,
    ChallengeGenerateRequest,
    ChallengeHintResponse,
    ChallengeProblem,
    ChallengeProblemStatus,
    ChallengeRunRequest,
    ChallengeRunResponse,
    ChallengeTestCase,
    CodeRunRequest,
    CodeRunResponse,
    CodeTestCase,
    CodeTestResult,
    ModuleChallengeSet,
    ModuleChallengeStatus,
    ModuleChallengeSummary,
    RoadmapItem,
    RunnerLanguage,
    StudyDetail,
)
from app.services.code_runner import run_code_sandbox
from app.services.curriculum_validator import can_access_subitem, find_next_subitem

_SAFE_CHALLENGE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_RUST_HINT_RE = re.compile(r"\b(rust|cargo)\b", re.IGNORECASE)
_JS_HINT_RE = re.compile(r"\b(javascript|typescript|node\.?js|node|react)\b", re.IGNORECASE)

_DIFFICULTIES: tuple[ChallengeDifficulty, ...] = ("easy", "medium", "hard")

_GENERATE_SYSTEM_PROMPT = """Você é um engenheiro de software sênior criando uma Arena de Desafios de Código estilo LeetCode.
Responda EXCLUSIVAMENTE com um objeto JSON válido (sem texto fora do JSON) seguindo este esquema exato:
{
  "problems": [
    {
      "difficulty": "easy" | "medium" | "hard",
      "title": "Título curto do problema",
      "statement": "Enunciado claro com formato de entrada (stdin) e saída (stdout).",
      "examples": [{"input": "...", "output": "...", "explanation": "..."}],
      "constraints": ["..."],
      "hints": ["Dica 1", "Dica 2", "Dica 3"],
      "starter_code": "Código inicial completo na linguagem pedida lendo de stdin e imprimindo em stdout",
      "test_harness": "",
      "test_cases": [
        {"id": "tc1", "name": "Caso 1", "input_display": "...", "expected_display": "...", "stdin": "...", "expected_stdout": "...", "hidden": false},
        {"id": "tc2", "name": "Caso 2", "input_display": "...", "expected_display": "...", "stdin": "...", "expected_stdout": "...", "hidden": false},
        {"id": "tc3", "name": "Caso 3", "input_display": "...", "expected_display": "...", "stdin": "...", "expected_stdout": "...", "hidden": false},
        {"id": "tc4", "name": "Caso oculto 1", "input_display": "...", "expected_display": "...", "stdin": "...", "expected_stdout": "...", "hidden": true},
        {"id": "tc5", "name": "Caso oculto 2", "input_display": "...", "expected_display": "...", "stdin": "...", "expected_stdout": "...", "hidden": true}
      ]
    }
  ]
}
Regras obrigatórias:
- Exatamente 3 problemas: 1 "easy", 1 "medium", 1 "hard", conectados ao módulo e aos pontos fracos do aluno.
- Enunciados objetivos e concisos (no máximo 3 parágrafos curtos, ~120 palavras): descreva a tarefa, o formato exato de stdin e stdout; sem introduções longas, motivação extensa ou "wall of text".
- Todos os casos de teste devem ser 100% executáveis via stdin/stdout na linguagem alvo.
- Cada problema deve ter 3 casos visíveis (hidden=false) e 2 casos ocultos de borda (hidden=true).
- Cada problema deve ter 3 dicas progressivas (da conceitual até a estrutura da solução).
"""

_ATTEMPT_TASK_KINDS = frozenset(
    {
        "quiz",
        "checkpoint",
        "code_full",
        "code_drill",
        "debug_drill",
        "predict_output",
        "parsons",
        "feynman_rubric",
        "language_output",
        "short_answer",
    }
)

_COACH_SYSTEM_PROMPT = """Você é um tutor técnico objetivo avaliando uma submissão de desafio de código.
Explique em 2 a 4 frases em português do Brasil POR QUE a tentativa falhou (com base no stderr ou na divergência de saída) e dê 1 pista acionável sem entregar a solução completa."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_safe_challenge_id(item_id: str, label: str = "item_id") -> str:
    if (
        not item_id
        or item_id in {".", ".."}
        or item_id.startswith(".")
        or item_id.endswith(".")
        or "/" in item_id
        or "\\" in item_id
        or ".." in item_id
        or ":" in item_id
        or "\x00" in item_id
        or not _SAFE_CHALLENGE_ID_RE.match(item_id)
    ):
        raise ValueError(f"Invalid {label}: {item_id}")
    return item_id


def is_challenge_eligible(study: StudyDetail) -> bool:
    return study.domain_profile == "programming" or study.kind == "local_repo"


def infer_challenge_language(study: StudyDetail) -> RunnerLanguage:
    haystack = "\n".join(
        [
            study.slug or "",
            study.title or "",
            study.topic_description or "",
            study.roadmap_md or "",
        ]
    )
    if _RUST_HINT_RE.search(haystack):
        return "rust"
    if _JS_HINT_RE.search(haystack):
        return "javascript"
    return "python"


def _challenges_dir(storage: Any, slug: str) -> Path:
    return storage._study_dir(slug) / "challenges"


def _challenge_file_path(storage: Any, slug: str, item_id: str) -> Path:
    safe_id = _validate_safe_challenge_id(item_id, "item_id")
    cdir = _challenges_dir(storage, slug).resolve()
    target = (cdir / f"{safe_id}.json").resolve()
    if not target.is_relative_to(cdir):
        raise ValueError(f"Invalid challenge path for item_id: {item_id}")
    return target


_TMP_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\[^\s:\"\']*?extudos_run_[^\s:\\/\"\']*[\\/]?|/[^\s:\"\']*?extudos_run_[^\s:/\"\']*/?)"
)


def _strip_sandbox_paths(text: str) -> str:
    return _TMP_PATH_RE.sub("", text or "")


def load_challenge_set(storage: Any, slug: str, item_id: str) -> ModuleChallengeSet | None:
    path = _challenge_file_path(storage, slug, item_id)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return ModuleChallengeSet.model_validate(raw)
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def save_challenge_set(
    storage: Any, slug: str, item_id: str, cset: ModuleChallengeSet
) -> None:
    path = _challenge_file_path(storage, slug, item_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(cset.model_dump(mode="json"), ensure_ascii=False, indent=2)
    tmp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, path)


def _is_module_unlocked_for_challenge(study: StudyDetail, item: RoadmapItem) -> bool:
    mode = getattr(study, "progression_mode", "linear_strict") or "linear_strict"
    if mode == "free":
        return True
    if item.subitems:
        return all(sub.status == "mastered" for sub in item.subitems)
    return item.status == "mastered"


def _sync_problem_statuses(
    problems: list[ChallengeProblem],
    *,
    progression_mode: str,
    module_unlocked: bool,
) -> list[ChallengeProblemStatus]:
    if not problems:
        return ["locked", "locked", "locked"]

    if progression_mode == "free":
        for problem in problems:
            if problem.status != "solved":
                problem.status = "available"
        return [p.status for p in problems]

    if not module_unlocked:
        for problem in problems:
            if problem.status != "solved":
                problem.status = "locked"
        return [p.status for p in problems]

    prev_solved = True
    for problem in problems:
        if problem.status == "solved":
            prev_solved = True
        elif prev_solved:
            problem.status = "available"
            prev_solved = False
        else:
            problem.status = "locked"
            prev_solved = False
    return [p.status for p in problems]


def compute_module_challenge_summary(
    storage: Any, study: StudyDetail, item: RoadmapItem
) -> ModuleChallengeSummary | None:
    if not is_challenge_eligible(study):
        return None

    mode = getattr(study, "progression_mode", "linear_strict") or "linear_strict"
    module_unlocked = _is_module_unlocked_for_challenge(study, item)
    cset = load_challenge_set(storage, study.slug, item.id)

    if cset is None:
        return ModuleChallengeSummary(
            item_id=item.id,
            eligible=True,
            status="available" if module_unlocked else "locked",
            solved_count=0,
            total_count=3,
            problems_status=["locked", "locked", "locked"],
            skipped=False,
            generated=False,
        )

    problems_status = _sync_problem_statuses(
        cset.problems,
        progression_mode=mode,
        module_unlocked=module_unlocked,
    )
    solved_count = sum(1 for st in problems_status if st == "solved")
    total_count = len(cset.problems) or 3

    status: ModuleChallengeStatus
    if cset.skipped or cset.status == "skipped":
        status = "skipped"
    elif cset.problems and solved_count >= len(cset.problems):
        status = "completed"
    elif not module_unlocked:
        status = "locked"
    elif solved_count > 0 or any(p.attempts or p.user_code.strip() for p in cset.problems):
        status = "in_progress"
    else:
        status = "available"

    return ModuleChallengeSummary(
        item_id=item.id,
        eligible=True,
        status=status,
        solved_count=solved_count,
        total_count=total_count,
        problems_status=problems_status,
        skipped=bool(cset.skipped or cset.status == "skipped"),
        generated=bool(cset.problems),
    )


def sanitize_challenge_set_for_client(cset: ModuleChallengeSet) -> ModuleChallengeSet:
    sanitized = cset.model_copy(deep=True)
    for problem in sanitized.problems:
        problem.test_harness = ""
        for tc in problem.test_cases:
            if tc.hidden:
                tc.stdin = ""
                tc.expected_stdout = ""
                tc.input_display = "Caso oculto"
                tc.expected_display = "Oculto"
    return sanitized


def _extract_json_object(text: str) -> dict[str, Any] | None:
    start = (text or "").find("{")
    if start == -1:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _starter_template(language: RunnerLanguage, problem_kind: ChallengeDifficulty) -> str:
    if language == "rust":
        if problem_kind == "easy":
            return (
                "use std::io::{self, Read};\n\n"
                "fn main() {\n"
                "    let mut input = String::new();\n"
                "    io::stdin().read_to_string(&mut input).unwrap();\n"
                "    // Leia os inteiros de `input` e imprima a soma\n"
                "}\n"
            )
        if problem_kind == "medium":
            return (
                "use std::io::{self, Read};\n\n"
                "fn main() {\n"
                "    let mut input = String::new();\n"
                "    io::stdin().read_to_string(&mut input).unwrap();\n"
                "    // Imprima o segundo maior inteiro único ou NONE\n"
                "}\n"
            )
        return (
            "use std::io::{self, Read};\n\n"
            "fn main() {\n"
            "    let mut input = String::new();\n"
            "    io::stdin().read_to_string(&mut input).unwrap();\n"
            "    // Linha 1: target; Linha 2: inteiros. Imprima YES ou NO\n"
            "}\n"
        )
    if language == "javascript":
        if problem_kind == "easy":
            return (
                "const fs = require('fs');\n"
                "const tokens = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).filter(Boolean).map(Number);\n"
                "// Calcule e imprima a soma dos elementos\n"
            )
        if problem_kind == "medium":
            return (
                "const fs = require('fs');\n"
                "const tokens = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).filter(Boolean).map(Number);\n"
                "// Imprima o segundo maior valor único ou NONE\n"
            )
        return (
            "const fs = require('fs');\n"
            "const lines = fs.readFileSync(0, 'utf8').trim().split(/\\r?\\n/);\n"
            "// Linha 1: target; Linha 2: números. Imprima YES ou NO\n"
        )
    # python
    if problem_kind == "easy":
        return (
            "import sys\n\n"
            "def solve() -> None:\n"
            "    nums = [int(x) for x in sys.stdin.read().split()]\n"
            "    # Calcule e imprima a soma dos elementos\n\n"
            "if __name__ == '__main__':\n"
            "    solve()\n"
        )
    if problem_kind == "medium":
        return (
            "import sys\n\n"
            "def solve() -> None:\n"
            "    nums = [int(x) for x in sys.stdin.read().split()]\n"
            "    # Imprima o segundo maior valor único ou NONE\n\n"
            "if __name__ == '__main__':\n"
            "    solve()\n"
        )
    return (
        "import sys\n\n"
        "def solve() -> None:\n"
        "    lines = sys.stdin.read().splitlines()\n"
        "    # Linha 1: target; Linha 2: números separados por espaço. Imprima YES ou NO\n\n"
        "if __name__ == '__main__':\n"
        "    solve()\n"
    )


def _deterministic_challenge_problems(
    language: RunnerLanguage,
    item_title: str,
    subitem_titles: list[str],
) -> list[ChallengeProblem]:
    context_label = item_title.strip() or "Módulo"
    focus_note = (
        f" (Foco: {', '.join(subitem_titles[:3])})" if subitem_titles else ""
    )

    return [
        ChallengeProblem(
            id="p_easy",
            difficulty="easy",
            title=f"Soma dos Elementos — {context_label}",
            statement=(
                f"Desafio prático de aquecimento para **{context_label}**{focus_note}.\n\n"
                "Leia uma lista de números inteiros separados por espaço da entrada padrão (`stdin`) "
                "e imprima a soma total na saída padrão (`stdout`)."
            ),
            examples=[
                ChallengeExample(
                    input="1 2 3 4",
                    output="10",
                    explanation="1 + 2 + 3 + 4 = 10",
                ),
                ChallengeExample(
                    input="10 -3 5",
                    output="12",
                    explanation="10 - 3 + 5 = 12",
                ),
            ],
            constraints=[
                "1 <= quantidade de números <= 10^4",
                "Valores inteiros entre -10^6 e 10^6",
            ],
            hints=[
                "Leia toda a entrada e faça split por espaços em branco.",
                "Converta cada token para inteiro antes de somar.",
                "Imprima apenas o resultado numérico final, sem texto extra.",
            ],
            language=language,
            starter_code=_starter_template(language, "easy"),
            test_cases=[
                ChallengeTestCase(
                    id="tc1",
                    name="Caso 1 (positivos)",
                    input_display="1 2 3 4",
                    expected_display="10",
                    stdin="1 2 3 4\n",
                    expected_stdout="10",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc2",
                    name="Caso 2 (com negativos)",
                    input_display="10 -3 5",
                    expected_display="12",
                    stdin="10 -3 5\n",
                    expected_stdout="12",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc3",
                    name="Caso 3 (elemento único)",
                    input_display="42",
                    expected_display="42",
                    stdin="42\n",
                    expected_stdout="42",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc4",
                    name="Caso oculto 1",
                    input_display="0 0 0 0",
                    expected_display="0",
                    stdin="0 0 0 0\n",
                    expected_stdout="0",
                    hidden=True,
                ),
                ChallengeTestCase(
                    id="tc5",
                    name="Caso oculto 2",
                    input_display="-10 -20 30 100",
                    expected_display="100",
                    stdin="-10 -20 30 100\n",
                    expected_stdout="100",
                    hidden=True,
                ),
            ],
            status="available",
        ),
        ChallengeProblem(
            id="p_medium",
            difficulty="medium",
            title=f"Segundo Maior Único — {context_label}",
            statement=(
                f"Desafio intermediário para **{context_label}**{focus_note}.\n\n"
                "Leia uma sequência de números inteiros separados por espaço de `stdin`. "
                "Imprima o **segundo maior valor distinto**. Se não houver pelo menos dois valores distintos, imprima `NONE`."
            ),
            examples=[
                ChallengeExample(
                    input="10 20 30 40",
                    output="30",
                    explanation="O maior é 40; o segundo maior distinto é 30.",
                ),
                ChallengeExample(
                    input="5 5 5",
                    output="NONE",
                    explanation="Há apenas um valor distinto (5).",
                ),
            ],
            constraints=[
                "1 <= quantidade de números <= 10^4",
                "Considere duplicatas: 100 99 100 -> segundo maior único é 99.",
            ],
            hints=[
                "Remova duplicatas usando um conjunto (set) ou ordenação + deduplicação.",
                "Se o total de valores distintos for menor que 2, imprima NONE.",
                "Ordene os valores únicos em ordem decrescente e pegue o índice 1.",
            ],
            language=language,
            starter_code=_starter_template(language, "medium"),
            test_cases=[
                ChallengeTestCase(
                    id="tc1",
                    name="Caso 1 (ordem crescente)",
                    input_display="10 20 30 40",
                    expected_display="30",
                    stdin="10 20 30 40\n",
                    expected_stdout="30",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc2",
                    name="Caso 2 (todos iguais)",
                    input_display="5 5 5",
                    expected_display="NONE",
                    stdin="5 5 5\n",
                    expected_stdout="NONE",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc3",
                    name="Caso 3 (negativos com duplicata)",
                    input_display="-5 -1 -10 -1",
                    expected_display="-5",
                    stdin="-5 -1 -10 -1\n",
                    expected_stdout="-5",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc4",
                    name="Caso oculto 1",
                    input_display="100 99 100 98",
                    expected_display="99",
                    stdin="100 99 100 98\n",
                    expected_stdout="99",
                    hidden=True,
                ),
                ChallengeTestCase(
                    id="tc5",
                    name="Caso oculto 2",
                    input_display="7",
                    expected_display="NONE",
                    stdin="7\n",
                    expected_stdout="NONE",
                    hidden=True,
                ),
            ],
            status="locked",
        ),
        ChallengeProblem(
            id="p_hard",
            difficulty="hard",
            title=f"Par com Soma Alvo — {context_label}",
            statement=(
                f"Desafio avançado para **{context_label}**{focus_note}.\n\n"
                "A primeira linha de `stdin` contém um inteiro `target`. "
                "A segunda linha contém inteiros separados por espaço. "
                "Imprima `YES` se existirem dois índices distintos cuja soma seja igual a `target`, ou `NO` caso contrário."
            ),
            examples=[
                ChallengeExample(
                    input="9\n2 7 11 15",
                    output="YES",
                    explanation="2 + 7 = 9.",
                ),
                ChallengeExample(
                    input="10\n1 2 3 4",
                    output="NO",
                    explanation="Nenhum par soma 10.",
                ),
            ],
            constraints=[
                "1 <= quantidade de números <= 10^5",
                "Busque complexidade O(n) usando tabela hash / conjunto de vistos.",
            ],
            hints=[
                "Mantenha um conjunto com os números já visitados.",
                "Para cada número x, verifique se (target - x) já está no conjunto antes de inserir x.",
                "Se a segunda linha tiver menos de 2 números, a resposta é sempre NO.",
            ],
            language=language,
            starter_code=_starter_template(language, "hard"),
            test_cases=[
                ChallengeTestCase(
                    id="tc1",
                    name="Caso 1 (par existente)",
                    input_display="9 | [2, 7, 11, 15]",
                    expected_display="YES",
                    stdin="9\n2 7 11 15\n",
                    expected_stdout="YES",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc2",
                    name="Caso 2 (sem par)",
                    input_display="10 | [1, 2, 3, 4]",
                    expected_display="NO",
                    stdin="10\n1 2 3 4\n",
                    expected_stdout="NO",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc3",
                    name="Caso 3 (duplicata válida)",
                    input_display="6 | [3, 3]",
                    expected_display="YES",
                    stdin="6\n3 3\n",
                    expected_stdout="YES",
                    hidden=False,
                ),
                ChallengeTestCase(
                    id="tc4",
                    name="Caso oculto 1",
                    input_display="0 | [-4, 1, 4, 9]",
                    expected_display="YES",
                    stdin="0\n-4 1 4 9\n",
                    expected_stdout="YES",
                    hidden=True,
                ),
                ChallengeTestCase(
                    id="tc5",
                    name="Caso oculto 2",
                    input_display="6 | [3]",
                    expected_display="NO",
                    stdin="6\n3\n",
                    expected_stdout="NO",
                    hidden=True,
                ),
            ],
            status="locked",
        ),
    ]


def _parse_ai_problems(
    payload: dict[str, Any], language: RunnerLanguage
) -> list[ChallengeProblem] | None:
    raw_problems = payload.get("problems")
    if not isinstance(raw_problems, list) or len(raw_problems) < 3:
        return None

    by_diff: dict[ChallengeDifficulty, ChallengeProblem] = {}
    for idx, raw in enumerate(raw_problems):
        if not isinstance(raw, dict):
            continue
        diff_raw = str(raw.get("difficulty") or "").strip().lower()
        if diff_raw not in _DIFFICULTIES:
            diff_raw = _DIFFICULTIES[min(idx, 2)]
        diff: ChallengeDifficulty = diff_raw  # type: ignore[assignment]
        if diff in by_diff:
            continue

        title = str(raw.get("title") or "").strip()
        statement = str(raw.get("statement") or "").strip()
        starter_code = str(raw.get("starter_code") or "").strip()
        if not title or not statement or not starter_code:
            continue

        raw_tcs = raw.get("test_cases")
        if not isinstance(raw_tcs, list) or len(raw_tcs) < 2:
            continue

        test_cases: list[ChallengeTestCase] = []
        for tc_idx, raw_tc in enumerate(raw_tcs[:10], start=1):
            if not isinstance(raw_tc, dict):
                continue
            test_cases.append(
                ChallengeTestCase(
                    id=str(raw_tc.get("id") or f"tc{tc_idx}"),
                    name=str(raw_tc.get("name") or f"Caso {tc_idx}"),
                    input_display=str(raw_tc.get("input_display") or raw_tc.get("stdin") or ""),
                    expected_display=str(
                        raw_tc.get("expected_display") or raw_tc.get("expected_stdout") or ""
                    ),
                    stdin=str(raw_tc.get("stdin") or ""),
                    expected_stdout=str(raw_tc.get("expected_stdout") or ""),
                    hidden=bool(raw_tc.get("hidden", False)),
                )
            )
        if len(test_cases) < 2:
            continue

        examples: list[ChallengeExample] = []
        for raw_ex in raw.get("examples") or []:
            if isinstance(raw_ex, dict):
                examples.append(
                    ChallengeExample(
                        input=str(raw_ex.get("input") or ""),
                        output=str(raw_ex.get("output") or ""),
                        explanation=str(raw_ex.get("explanation") or ""),
                    )
                )

        constraints = [str(c) for c in (raw.get("constraints") or []) if str(c).strip()]
        hints = [str(h) for h in (raw.get("hints") or []) if str(h).strip()]

        by_diff[diff] = ChallengeProblem(
            id=f"p_{diff}",
            difficulty=diff,
            title=title,
            statement=statement,
            examples=examples,
            constraints=constraints,
            hints=hints,
            language=language,
            starter_code=starter_code,
            test_cases=test_cases,
            test_harness=str(raw.get("test_harness") or ""),
            status="available" if diff == "easy" else "locked",
        )

    if len(by_diff) != 3:
        return None
    return [by_diff[d] for d in _DIFFICULTIES]


async def generate_module_challenges(
    storage: Any,
    registry: Any,
    slug: str,
    item_id: str,
    req: ChallengeGenerateRequest,
    focus_mode: bool = False,
) -> ModuleChallengeSet:
    study = storage.get_study(slug)
    if not is_challenge_eligible(study):
        raise ValueError("Estudo não é elegível para desafios de código.")

    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None:
        raise FileNotFoundError(f"Roadmap item not found: {item_id}")

    mode = getattr(study, "progression_mode", "linear_strict") or "linear_strict"
    module_unlocked = _is_module_unlocked_for_challenge(study, item)
    if mode != "free" and not module_unlocked:
        raise PermissionError("Conclua os subtópicos do módulo para desbloquear o desafio.")

    if not req.force_regenerate:
        existing = load_challenge_set(storage, slug, item_id)
        if existing is not None and existing.problems:
            _sync_problem_statuses(
                existing.problems,
                progression_mode=mode,
                module_unlocked=module_unlocked,
            )
            return sanitize_challenge_set_for_client(existing)

    language: RunnerLanguage = req.language or infer_challenge_language(study)
    subitem_titles = [sub.title for sub in item.subitems]

    provider = req.provider or study.preferred_provider
    model = req.model or study.preferred_model
    problems: list[ChallengeProblem] | None = None
    generated_by = "deterministic_bank"

    if provider and model and registry is not None:
        try:
            adapter = registry.get(provider)
            sub_block = "\n".join(f"- {t}" for t in subitem_titles) or "(módulo sem subtópicos)"
            memory_excerpt = (study.memory_md or "").strip()[:1200]
            concise_focus = bool(focus_mode or getattr(req, "focus_mode", False))
            focus_instruction = (
                "\nModo foco: enunciados ainda mais curtos (no máximo 2 parágrafos) "
                "e casos de teste estritamente objetivos."
                if concise_focus
                else ""
            )
            user_prompt = (
                f"Estudo: {study.title}\n"
                f"Módulo: {item.title}\n"
                f"Linguagem alvo: {language}\n"
                f"Subtópicos do módulo:\n{sub_block}\n\n"
                f"Memória / pontos fracos do aluno:\n{memory_excerpt or '(sem registros anteriores)'}\n\n"
                "Gere 3 desafios de programação (easy, medium, hard) no formato JSON especificado."
                f"{focus_instruction}"
            )
            collected: list[str] = []
            had_error = False
            async for ev in adapter.stream_turn(
                system_prompt=_GENERATE_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                model=model,
                effort=req.effort,
                cwd=study.source_path or None,
            ):
                if ev.type == "token":
                    collected.append(ev.text)
                elif ev.type == "error":
                    had_error = True
                    break
            if not had_error and collected:
                payload = _extract_json_object("".join(collected))
                if payload is not None:
                    parsed = _parse_ai_problems(payload, language)
                    if parsed is not None:
                        problems = parsed
                        generated_by = f"{provider}:{model}"
        except Exception:
            problems = None

    if problems is None:
        problems = _deterministic_challenge_problems(language, item.title, subitem_titles)
        generated_by = "deterministic_bank"

    _sync_problem_statuses(
        problems,
        progression_mode=mode,
        module_unlocked=module_unlocked,
    )

    now = _utc_now_iso()
    cset = ModuleChallengeSet(
        study_slug=slug,
        item_id=item.id,
        item_title=item.title,
        language=language,
        status="available",
        skipped=False,
        generated_by=generated_by,
        created_at=now,
        updated_at=now,
        problems=problems,
    )
    save_challenge_set(storage, slug, item_id, cset)
    return sanitize_challenge_set_for_client(cset)


def _deterministic_failure_feedback(
    *,
    executed: bool,
    error: str | None,
    stderr: str,
    timed_out: bool,
    hidden_failed: int,
    first_visible_fail: CodeTestResult | None,
) -> str:
    if not executed:
        return error or "Runtime da linguagem indisponível localmente para executar o código."
    if timed_out:
        return "Tempo limite excedido: revise laços infinitos ou complexidade do algoritmo."
    if stderr.strip():
        first_line = stderr.strip().splitlines()[0][:220]
        return f"Erro de execução/compilação: `{first_line}`. Corrija a sintaxe ou tratamento de entrada e tente novamente."
    if first_visible_fail is not None:
        return (
            f"Falha no teste '{first_visible_fail.name}': esperado `{first_visible_fail.expected_stdout.strip()}`, "
            f"mas obteve `{first_visible_fail.stdout.strip()}`. Verifique a lógica e formatação da saída."
        )
    if hidden_failed > 0:
        return (
            f"Os casos visíveis passaram, mas {hidden_failed} caso(s) oculto(s) falharam. "
            "Revise casos de borda (números negativos, duplicatas, entrada mínima ou vazia)."
        )
    return "Alguns testes falharam. Revise sua lógica e tente novamente."


async def _generate_ai_coaching_feedback(
    *,
    registry: Any,
    provider: Any,
    model: str | None,
    effort: Any,
    cwd: str | None,
    problem: ChallengeProblem,
    code: str,
    stderr: str,
    first_visible_fail: CodeTestResult | None,
    hidden_failed: int,
    fallback: str,
) -> str:
    if not provider or not model or registry is None:
        return fallback
    try:
        adapter = registry.get(provider)
        fail_desc = ""
        if first_visible_fail is not None:
            fail_desc = (
                f"Teste visível falhou ({first_visible_fail.name}): "
                f"esperado={first_visible_fail.expected_stdout.strip()!r}, "
                f"obtido={first_visible_fail.stdout.strip()!r}"
            )
        elif hidden_failed > 0:
            fail_desc = f"{hidden_failed} caso(s) oculto(s) de borda falharam."
        user_prompt = (
            f"Problema ({problem.difficulty}): {problem.title}\n"
            f"Enunciado: {problem.statement[:600]}\n"
            f"Código do aluno:\n```{problem.language}\n{code[:2000]}\n```\n"
            f"Stderr: {stderr[:600]}\n"
            f"Resultado: {fail_desc}\n"
        )
        chunks: list[str] = []
        async for ev in adapter.stream_turn(
            system_prompt=_COACH_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            cwd=cwd,
        ):
            if ev.type == "token":
                chunks.append(ev.text)
            elif ev.type == "error":
                return fallback
        text = "".join(chunks).strip()
        return text or fallback
    except Exception:
        return fallback


def execute_challenge_tests(
    language: RunnerLanguage,
    code: str,
    tests: Sequence[Any],
    test_harness: str = "",
) -> tuple[
    CodeRunResponse,
    list[CodeTestResult],
    int,
    CodeTestResult | None,
    str,
    str,
]:
    """Run ``code`` against ``tests`` in the sandbox with hidden-test masking.

    Returns ``(run_res, masked_results, hidden_failed, first_visible_fail,
    safe_stdout, safe_stderr)``. Sandbox temp paths are stripped from every
    visible output; hidden test output/expectations are never returned.
    """
    full_code = f"{code}\n\n{test_harness}" if test_harness.strip() else code
    run_req = CodeRunRequest(
        language=language,
        code=full_code,
        tests=[
            CodeTestCase(
                name=getattr(tc, "name", "") or f"Caso {idx}",
                stdin=tc.stdin,
                expected_stdout=tc.expected_stdout,
            )
            for idx, tc in enumerate(tests, start=1)
        ],
    )
    run_res = run_code_sandbox(run_req)

    masked_results: list[CodeTestResult] = []
    hidden_idx = 0
    hidden_failed = 0
    first_visible_fail: CodeTestResult | None = None
    first_fail_is_hidden: bool | None = None

    for tc, res in zip(tests, run_res.test_results):
        if getattr(tc, "hidden", False):
            hidden_idx += 1
            if not res.passed:
                hidden_failed += 1
                if first_fail_is_hidden is None:
                    first_fail_is_hidden = True
            masked_results.append(
                CodeTestResult(
                    name=f"Caso oculto #{hidden_idx}",
                    passed=res.passed,
                    stdout="",
                    stderr="",
                    expected_stdout="",
                    timed_out=res.timed_out,
                )
            )
        else:
            clean_res = CodeTestResult(
                name=res.name,
                passed=res.passed,
                stdout=_strip_sandbox_paths(res.stdout),
                stderr=_strip_sandbox_paths(res.stderr),
                expected_stdout=res.expected_stdout,
                timed_out=res.timed_out,
            )
            if not clean_res.passed:
                if first_fail_is_hidden is None:
                    first_fail_is_hidden = False
                if first_visible_fail is None:
                    first_visible_fail = clean_res
            masked_results.append(clean_res)

    # Never leak hidden test case stdout/stderr back to the client or AI prompt.
    if first_fail_is_hidden:
        safe_stdout = ""
        safe_stderr = ""
    elif first_visible_fail is not None:
        safe_stdout = first_visible_fail.stdout
        safe_stderr = first_visible_fail.stderr
    elif not run_res.test_results:
        safe_stdout = _strip_sandbox_paths(run_res.stdout)
        safe_stderr = _strip_sandbox_paths(run_res.stderr)
    else:
        first_vis = next(
            (r for r in masked_results if not r.name.startswith("Caso oculto #")), None
        )
        safe_stdout = first_vis.stdout if first_vis else ""
        safe_stderr = first_vis.stderr if first_vis else ""

    return (
        run_res,
        masked_results,
        hidden_failed,
        first_visible_fail,
        safe_stdout,
        safe_stderr,
    )


def _coerce_attempt_task_kind(kind: str) -> str:
    candidate = (kind or "").strip().lower()
    if candidate in _ATTEMPT_TASK_KINDS:
        return candidate
    if "debug" in candidate:
        return "debug_drill"
    return "code_full"


async def run_subitem_micro_drill(
    storage: Any,
    slug: str,
    subitem_id: str,
    language: RunnerLanguage,
    code: str,
    tests: list[CodeTestCase],
    task_id: str = "micro-drill",
    title: str = "",
    kind: str = "code_drill",
    auto_advance: bool = True,
) -> dict[str, Any]:
    """Execute a subtopic micro-drill through the shared sandbox/masking engine."""
    study = storage.get_study(slug)
    item: RoadmapItem | None = None
    sub: Any = None
    for roadmap_item in study.roadmap_items:
        for subitem in roadmap_item.subitems:
            if subitem.id == subitem_id:
                item, sub = roadmap_item, subitem
                break
        if sub is not None:
            break
    if item is None or sub is None:
        raise FileNotFoundError(f"Roadmap subitem not found: {subitem_id}")

    allowed, reason = can_access_subitem(study, subitem_id)
    if not allowed:
        raise PermissionError(reason or "Subtópico bloqueado")

    (
        run_res,
        masked_results,
        hidden_failed,
        first_visible_fail,
        safe_stdout,
        safe_stderr,
    ) = await asyncio.to_thread(
        execute_challenge_tests, language, code, list(tests)
    )

    passed_count = sum(1 for r in masked_results if r.passed)
    total_count = len(masked_results)
    passed_all = bool(run_res.executed and run_res.passed_all)
    if passed_all:
        outcome = "correct"
    elif passed_count > 0:
        outcome = "partial"
    else:
        outcome = "incorrect"

    attempt = AttemptRecord(
        id=f"att_{uuid.uuid4().hex[:12]}",
        study_slug=slug,
        item_id=item.id,
        subitem_id=subitem_id,
        task_id=task_id,
        task_kind=_coerce_attempt_task_kind(kind),  # type: ignore[arg-type]
        prompt_summary=title or f"Micro-drill: {sub.title}",
        response_text=code,
        outcome=outcome,  # type: ignore[arg-type]
        runner_passed=passed_all,
        question_title=title or sub.title,
        question_language=language,
        tutor_feedback=(
            "Excelente! Todos os testes passaram."
            if passed_all
            else _deterministic_failure_feedback(
                executed=run_res.executed,
                error=run_res.error,
                stderr=safe_stderr,
                timed_out=run_res.timed_out,
                hidden_failed=hidden_failed,
                first_visible_fail=first_visible_fail,
            )
        ),
        created_at=_utc_now_iso(),
    )
    storage.append_attempt(slug, attempt)

    auto_mastered = False
    completed_subitem: dict[str, Any] | None = None
    unlocked_subitem: dict[str, Any] | None = None
    unlocked_challenge: dict[str, Any] | None = None

    if passed_all and auto_advance:
        storage.patch_roadmap_subitem(
            slug,
            item.id,
            subitem_id,
            status="mastered",
            status_origin="observed",
        )
        storage.advance_frontier(slug, completed_unit_id=subitem_id)
        auto_mastered = True

        after_study = storage.get_study(slug)
        completed_item: RoadmapItem | None = None
        completed_sub: Any = None
        for roadmap_item in after_study.roadmap_items:
            for subitem in roadmap_item.subitems:
                if subitem.id == subitem_id:
                    completed_item, completed_sub = roadmap_item, subitem
                    break
            if completed_sub is not None:
                break

        if (
            completed_item is not None
            and completed_sub is not None
            and completed_sub.status == "mastered"
        ):
            completed_subitem = {
                "id": completed_sub.id,
                "title": completed_sub.title,
                "item_id": completed_item.id,
            }
            next_item, next_sub = find_next_subitem(after_study, subitem_id)
            if (
                next_item is not None
                and next_sub is not None
                and next_sub.lock_state != "locked"
            ):
                unlocked_subitem = {
                    "id": next_sub.id,
                    "title": next_sub.title,
                    "item_id": next_item.id,
                    "session_id": next_sub.session_id,
                }
            if (
                completed_item.challenge_summary is not None
                and completed_item.challenge_summary.status
                not in ("locked", "completed", "skipped")
                and all(s.status == "mastered" for s in completed_item.subitems)
            ):
                unlocked_challenge = {
                    "item_id": completed_item.id,
                    "item_title": completed_item.title,
                }

    return {
        "executed": run_res.executed,
        "language": language,
        "passed_all": passed_all,
        "passed_count": passed_count,
        "total_count": total_count,
        "stdout": safe_stdout,
        "stderr": safe_stderr,
        "timed_out": run_res.timed_out,
        "duration_ms": run_res.duration_ms,
        "error": run_res.error or "",
        "test_results": [r.model_dump(mode="json") for r in masked_results],
        "attempt_id": attempt.id,
        "auto_mastered": auto_mastered,
        "completed_subitem": completed_subitem,
        "unlocked_subitem": unlocked_subitem,
        "unlocked_challenge": unlocked_challenge,
    }


async def run_or_submit_challenge_problem(
    storage: Any,
    registry: Any,
    slug: str,
    item_id: str,
    problem_id: str,
    req: ChallengeRunRequest,
) -> ChallengeRunResponse:
    study = storage.get_study(slug)
    cset = load_challenge_set(storage, slug, item_id)
    if cset is None:
        raise FileNotFoundError(f"Challenge set not found for item: {item_id}")

    problem_idx = next(
        (idx for idx, p in enumerate(cset.problems) if p.id == problem_id), None
    )
    if problem_idx is None:
        raise FileNotFoundError(f"Challenge problem not found: {problem_id}")

    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None:
        raise FileNotFoundError(f"Roadmap item not found: {item_id}")

    problem = cset.problems[problem_idx]
    mode = getattr(study, "progression_mode", "linear_strict") or "linear_strict"
    module_unlocked = _is_module_unlocked_for_challenge(study, item)
    _sync_problem_statuses(
        cset.problems,
        progression_mode=mode,
        module_unlocked=module_unlocked,
    )
    if mode != "free" and problem.status == "locked":
        raise PermissionError("Resolva o desafio anterior para desbloquear este nível.")

    lang: RunnerLanguage = req.language or problem.language or cset.language
    if req.mode == "run":
        selected = [tc for tc in problem.test_cases if not tc.hidden]
        if not selected:
            selected = list(problem.test_cases[:2])
    else:
        selected = list(problem.test_cases)

    (
        run_res,
        masked_results,
        hidden_failed,
        first_visible_fail,
        safe_stdout,
        safe_stderr,
    ) = await asyncio.to_thread(
        execute_challenge_tests, lang, req.code, selected, problem.test_harness
    )

    passed_count = sum(1 for r in masked_results if r.passed)
    total_count = len(masked_results)
    passed_all = bool(run_res.executed and run_res.passed_all)

    problem.user_code = req.code
    ai_feedback = ""
    unlocked_next_difficulty: ChallengeDifficulty | None = None
    unlocked_next_module: dict[str, Any] | None = None
    was_already_done = cset.status in ("completed", "skipped")

    if req.mode == "submit":
        if not passed_all:
            fallback_fb = _deterministic_failure_feedback(
                executed=run_res.executed,
                error=run_res.error,
                stderr=safe_stderr,
                timed_out=run_res.timed_out,
                hidden_failed=hidden_failed,
                first_visible_fail=first_visible_fail,
            )
            ai_feedback = await _generate_ai_coaching_feedback(
                registry=registry,
                provider=req.provider or study.preferred_provider,
                model=req.model or study.preferred_model,
                effort=req.effort,
                cwd=study.source_path or None,
                problem=problem,
                code=req.code,
                stderr=safe_stderr,
                first_visible_fail=first_visible_fail,
                hidden_failed=hidden_failed,
                fallback=fallback_fb,
            )
            if cset.status == "available":
                cset.status = "in_progress"
        else:
            problem.status = "solved"
            ai_feedback = "Excelente! Todos os testes visíveis e ocultos passaram."
            if problem_idx + 1 < len(cset.problems):
                next_problem = cset.problems[problem_idx + 1]
                if next_problem.status == "locked":
                    next_problem.status = "available"
                    unlocked_next_difficulty = next_problem.difficulty
            if all(p.status == "solved" for p in cset.problems):
                cset.skipped = False
                cset.status = "completed"
                if not was_already_done:
                    unlocked_next_module = storage.unlock_next_module_after_challenge(
                        slug, item_id
                    )
            elif cset.status in ("locked", "available"):
                cset.status = "in_progress"

        problem.attempts.append(
            ChallengeAttemptFeedback(
                attempt_number=len(problem.attempts) + 1,
                submitted_at=_utc_now_iso(),
                code=req.code,
                passed_all=passed_all,
                passed_count=passed_count,
                total_count=total_count,
                stdout=safe_stdout,
                stderr=safe_stderr,
                ai_feedback=ai_feedback,
                test_results=masked_results,
            )
        )
    else:
        if cset.status == "available":
            cset.status = "in_progress"

    cset.updated_at = _utc_now_iso()
    save_challenge_set(storage, slug, item_id, cset)

    return ChallengeRunResponse(
        mode=req.mode,
        executed=run_res.executed,
        passed_all=passed_all,
        passed_count=passed_count,
        total_count=total_count,
        hidden_failed=hidden_failed,
        stdout=safe_stdout,
        stderr=safe_stderr,
        timed_out=run_res.timed_out,
        duration_ms=run_res.duration_ms,
        test_results=masked_results,
        ai_feedback=ai_feedback,
        problem_status=problem.status,
        challenge_status=cset.status,
        unlocked_next_difficulty=unlocked_next_difficulty,
        unlocked_next_module=unlocked_next_module,
        challenge_set=sanitize_challenge_set_for_client(cset),
    )


def reveal_next_hint(
    storage: Any, slug: str, item_id: str, problem_id: str
) -> ChallengeHintResponse:
    cset = load_challenge_set(storage, slug, item_id)
    if cset is None:
        raise FileNotFoundError(f"Challenge set not found for item: {item_id}")
    problem = next((p for p in cset.problems if p.id == problem_id), None)
    if problem is None:
        raise FileNotFoundError(f"Challenge problem not found: {problem_id}")

    if problem.hints_revealed < len(problem.hints):
        problem.hints_revealed += 1
        cset.updated_at = _utc_now_iso()
        save_challenge_set(storage, slug, item_id, cset)

    hint_text = (
        problem.hints[problem.hints_revealed - 1]
        if problem.hints and problem.hints_revealed > 0
        else "Nenhuma dica disponível."
    )
    return ChallengeHintResponse(
        problem_id=problem.id,
        hints_revealed=problem.hints_revealed,
        hint_text=hint_text,
        total_hints=len(problem.hints),
    )


def save_problem_draft(
    storage: Any, slug: str, item_id: str, problem_id: str, code: str
) -> ModuleChallengeSet:
    cset = load_challenge_set(storage, slug, item_id)
    if cset is None:
        raise FileNotFoundError(f"Challenge set not found for item: {item_id}")
    problem = next((p for p in cset.problems if p.id == problem_id), None)
    if problem is None:
        raise FileNotFoundError(f"Challenge problem not found: {problem_id}")

    problem.user_code = code
    if cset.status == "available" and code.strip():
        cset.status = "in_progress"
    cset.updated_at = _utc_now_iso()
    save_challenge_set(storage, slug, item_id, cset)
    return sanitize_challenge_set_for_client(cset)


def skip_module_challenge(
    storage: Any, slug: str, item_id: str
) -> tuple[ModuleChallengeSet, dict[str, Any] | None]:
    study = storage.get_study(slug)
    if not is_challenge_eligible(study):
        raise PermissionError("Desafios de módulo estão disponíveis apenas em estudos de programação.")
    item = next((it for it in study.roadmap_items if it.id == item_id), None)
    if item is None:
        raise FileNotFoundError(f"Roadmap item not found: {item_id}")
    if not _is_module_unlocked_for_challenge(study, item):
        raise PermissionError("Conclua os subtópicos do módulo antes de pular o desafio.")

    now = _utc_now_iso()
    cset = load_challenge_set(storage, slug, item_id)
    if cset is None:
        cset = ModuleChallengeSet(
            study_slug=slug,
            item_id=item_id,
            item_title=item.title,
            language=infer_challenge_language(study),
            status="skipped",
            skipped=True,
            generated_by="",
            created_at=now,
            updated_at=now,
            problems=[],
        )
    else:
        cset.skipped = True
        cset.status = "skipped"
        cset.updated_at = now

    save_challenge_set(storage, slug, item_id, cset)
    unlocked_next_module = storage.unlock_next_module_after_challenge(slug, item_id)
    return sanitize_challenge_set_for_client(cset), unlocked_next_module
