from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, AsyncIterator

import pytest

from app.adapters.base import StreamEvent
from app.schemas import (
    ChallengeGenerateRequest,
    ChallengeTestCase,
    CodeRunRequest,
    CodeTestCase,
    RoadmapItem,
    RoadmapSubitem,
    RunnerCapability,
    StudyCreateRequest,
    StudyDetail,
)
from app.services import code_runner
from app.services import challenge_service
from app.services.challenge_service import (
    _GENERATE_SYSTEM_PROMPT,
    execute_challenge_tests,
    generate_module_challenges,
    run_subitem_micro_drill,
)
from app.services.code_runner import (
    _sanitized_env,
    clear_runner_cache,
    detect_runner_capabilities,
    run_code_sandbox,
)
from app.services.storage import StorageService

_MICRO_DRILL_KEYS = {
    "executed",
    "language",
    "passed_all",
    "passed_count",
    "total_count",
    "stdout",
    "stderr",
    "timed_out",
    "duration_ms",
    "error",
    "test_results",
    "attempt_id",
    "auto_mastered",
    "completed_subitem",
    "unlocked_subitem",
    "unlocked_challenge",
}

_MSVC_SAFE_KEYS = {
    "PATH",
    "LIB",
    "INCLUDE",
    "LIBPATH",
    "WindowsSdkDir",
    "WindowsSDKVersion",
    "UCRTVersion",
    "VCToolsInstallDir",
}


@pytest.fixture(autouse=True)
def _clean_runner_cache() -> AsyncIterator[None]:
    clear_runner_cache()
    yield
    clear_runner_cache()


def _two_module_items() -> list[RoadmapItem]:
    return [
        RoadmapItem(
            id="01-fundamentos",
            title="01 · Fundamentos",
            subitems=[
                RoadmapSubitem(id="01-fundamentos--1-1", title="1.1 · Variáveis e tipos", status="not_seen"),
                RoadmapSubitem(id="01-fundamentos--1-2", title="1.2 · Funções e escopo", status="not_seen"),
            ],
        ),
        RoadmapItem(
            id="02-estruturas",
            title="02 · Estruturas",
            subitems=[
                RoadmapSubitem(id="02-estruturas--2-1", title="2.1 · Listas e dicionários", status="not_seen"),
                RoadmapSubitem(id="02-estruturas--2-2", title="2.2 · Iteradores", status="not_seen"),
            ],
        ),
    ]


def _create_study(
    storage: StorageService, title: str = "Rust Basics", *, domain_profile: str = "programming"
) -> StudyDetail:
    return storage.create_study(
        StudyCreateRequest(
            title=title,
            kind="free_topic",
            domain_profile=domain_profile,  # type: ignore[arg-type]
        ),
        roadmap_items_override=_two_module_items(),
    )


# ── code_runner: sanitized env, MSVC resolution, truthful Rust probe ─────────


def test_sanitized_env_never_forwards_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-openai")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-secret-anthropic")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test-secret-gemini")
    monkeypatch.setenv("SECRET_TOKEN", "secret-token-value")

    py_env = _sanitized_env("python")
    assert py_env.keys() <= {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT"}
    for value in py_env.values():
        assert "secret" not in value.lower()

    if os.name == "nt":
        rust_env = _sanitized_env("rust")
        assert rust_env.keys() <= (
            {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT"} | _MSVC_SAFE_KEYS
        )
        for key, value in rust_env.items():
            assert "KEY" not in key.upper()
            assert "TOKEN" not in key.upper()
            assert "secret" not in value.lower()


def test_windows_msvc_env_exposes_only_safe_build_vars() -> None:
    if os.name != "nt":
        pytest.skip("Windows-only MSVC toolchain resolution")
    clear_runner_cache()
    msvc_env = code_runner._resolve_windows_msvc_env()
    if not msvc_env:
        pytest.skip("Visual Studio C++ Build Tools not installed on this machine")
    assert set(msvc_env) <= _MSVC_SAFE_KEYS
    assert "PATH" in msvc_env
    assert msvc_env.get("LIB")
    assert msvc_env.get("INCLUDE")


def test_capabilities_report_unavailable_when_rust_liveness_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.name != "nt":
        pytest.skip("Windows MSVC hint path")
    probe_calls = {"count": 0}

    def _fake_probe(executable: str) -> str | None:
        probe_calls["count"] += 1
        return "rustc 1.100.0" if executable else None

    monkeypatch.setattr(
        code_runner,
        "_resolve_runtime",
        lambda lang: {
            "python": sys.executable,
            "javascript": None,
            "rust": r"C:\fake\rustc.exe",
        }.get(lang),
    )
    monkeypatch.setattr(code_runner, "_probe_version", _fake_probe)
    monkeypatch.setattr(code_runner, "_rust_liveness_ok", lambda exe: False)
    monkeypatch.setattr(code_runner, "_resolve_windows_msvc_env", lambda: {})

    caps = detect_runner_capabilities()
    rust_cap = next(c for c in caps.capabilities if c.language == "rust")
    assert rust_cap.available is False
    assert rust_cap.executable == r"C:\fake\rustc.exe"
    assert rust_cap.version is not None
    assert "linker MSVC ausente" in rust_cap.version
    assert rust_cap.version.startswith("rustc 1.100.0")

    # Second call is served from cache: no extra version probe.
    calls_after_first = probe_calls["count"]
    again = detect_runner_capabilities()
    assert probe_calls["count"] == calls_after_first
    assert again is not caps
    assert next(c for c in again.capabilities if c.language == "rust").available is False


def test_real_rust_compile_and_run_uses_msvc_linker_on_windows() -> None:
    if os.name != "nt":
        pytest.skip("Windows MSVC toolchain test")
    rustc = shutil.which("rustc")
    if not rustc:
        pytest.skip("rustc not installed on this machine")
    clear_runner_cache()
    caps = detect_runner_capabilities()
    rust_cap: RunnerCapability | None = next(
        (c for c in caps.capabilities if c.language == "rust"), None
    )
    assert rust_cap is not None
    if not rust_cap.available:
        pytest.skip(f"rustc present but MSVC linker unavailable locally: {rust_cap.version}")

    code = (
        "use std::io::{self, Read};\n"
        "fn main() {\n"
        "    let mut input = String::new();\n"
        "    io::stdin().read_to_string(&mut input).unwrap();\n"
        "    let n: i32 = input.trim().parse().unwrap_or(0);\n"
        "    println!(\"{}\", n * 2);\n"
        "}\n"
    )
    result = run_code_sandbox(
        CodeRunRequest(
            language="rust",
            code=code,
            tests=[
                CodeTestCase(name="positivo", stdin="21\n", expected_stdout="42"),
                CodeTestCase(name="negativo", stdin="-5\n", expected_stdout="-10"),
            ],
        )
    )
    assert result.executed is True
    assert result.error is None
    assert result.passed_all is True
    assert len(result.test_results) == 2
    assert all(t.passed for t in result.test_results)


# ── Shared engine in challenge_service ───────────────────────────────────────


def test_execute_challenge_tests_masks_hidden_outputs_and_strips_paths() -> None:
    visible = ChallengeTestCase(
        id="v1",
        name="Visível",
        input_display="",
        expected_display="nope",
        stdin="",
        expected_stdout="nope",
        hidden=False,
    )
    (
        run_res,
        masked_results,
        hidden_failed,
        first_visible_fail,
        safe_stdout,
        safe_stderr,
    ) = execute_challenge_tests(
        "python", "import os\nprint(os.getcwd())\n", [visible]
    )
    assert run_res.executed is True
    assert hidden_failed == 0
    assert first_visible_fail is not None
    assert len(masked_results) == 1
    assert masked_results[0].passed is False
    assert "extudos_run_" not in masked_results[0].stdout
    assert "extudos_run_" not in safe_stdout
    assert safe_stderr == ""

    hidden = ChallengeTestCase(
        id="h1",
        name="Caso oculto",
        input_display="segredo",
        expected_display="resultado-diferente",
        stdin="segredo-42",
        expected_stdout="resultado-diferente",
        hidden=True,
    )
    (
        _run_res2,
        masked2,
        hidden_failed2,
        first_visible_fail2,
        safe_stdout2,
        safe_stderr2,
    ) = execute_challenge_tests("python", "import sys\nprint(sys.stdin.read())\n", [hidden])
    assert hidden_failed2 == 1
    assert first_visible_fail2 is None
    assert len(masked2) == 1
    assert masked2[0].name == "Caso oculto #1"
    assert masked2[0].stdout == ""
    assert masked2[0].stderr == ""
    assert masked2[0].expected_stdout == ""
    assert safe_stdout2 == ""
    assert safe_stderr2 == ""


async def test_run_subitem_micro_drill_passes_masters_and_unlocks(
    tmp_path: Path,
) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage)
    double_code = "import sys\nprint(int(sys.stdin.read().strip()) * 2)\n"
    tests = [CodeTestCase(name="dobro", stdin="21\n", expected_stdout="42")]

    first = await run_subitem_micro_drill(
        storage,
        study.slug,
        "01-fundamentos--1-1",
        "python",
        double_code,
        tests,
    )
    assert set(first) == _MICRO_DRILL_KEYS
    assert first["executed"] is True
    assert first["language"] == "python"
    assert first["passed_all"] is True
    assert first["passed_count"] == 1
    assert first["total_count"] == 1
    assert first["stdout"].strip() == "42"
    assert first["stderr"] == ""
    assert first["timed_out"] is False
    assert first["error"] == ""
    assert len(first["test_results"]) == 1
    assert first["test_results"][0]["passed"] is True
    assert first["attempt_id"]
    assert first["auto_mastered"] is True
    assert first["completed_subitem"] == {
        "id": "01-fundamentos--1-1",
        "title": "1.1 · Variáveis e tipos",
        "item_id": "01-fundamentos",
    }
    assert first["unlocked_subitem"] is not None
    assert first["unlocked_subitem"]["id"] == "01-fundamentos--1-2"
    assert first["unlocked_subitem"]["item_id"] == "01-fundamentos"
    assert first["unlocked_challenge"] is None

    after_first = storage.get_study(study.slug)
    first_sub = after_first.roadmap_items[0].subitems[0]
    assert first_sub.status == "mastered"
    attempts = storage.list_attempts(study.slug)
    assert len(attempts) == 1
    rec = attempts[0]
    assert rec.id == first["attempt_id"]
    assert rec.item_id == "01-fundamentos"
    assert rec.subitem_id == "01-fundamentos--1-1"
    assert rec.task_id == "micro-drill"
    assert rec.task_kind == "code_drill"
    assert rec.runner_passed is True
    assert rec.outcome == "correct"

    second = await run_subitem_micro_drill(
        storage,
        study.slug,
        "01-fundamentos--1-2",
        "python",
        double_code,
        tests,
    )
    assert second["passed_all"] is True
    assert second["auto_mastered"] is True
    assert second["completed_subitem"] is not None
    assert second["completed_subitem"]["id"] == "01-fundamentos--1-2"
    # Module 02 stays behind the module-01 Arena challenge gate.
    assert second["unlocked_subitem"] is None
    assert second["unlocked_challenge"] == {
        "item_id": "01-fundamentos",
        "item_title": "01 · Fundamentos",
    }
    refreshed = storage.get_study(study.slug)
    assert refreshed.roadmap_items[0].challenge_summary is not None
    assert refreshed.roadmap_items[0].challenge_summary.status == "available"
    assert refreshed.roadmap_items[1].subitems[0].lock_state == "locked"


async def test_run_subitem_micro_drill_partial_failure_records_attempt_without_mastery(
    tmp_path: Path,
) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage)
    code = (
        "import sys\n"
        "x = int(sys.stdin.read().strip())\n"
        "print(x if x > 0 else 0)\n"
    )
    tests = [
        CodeTestCase(name="positivo", stdin="5\n", expected_stdout="5"),
        CodeTestCase(name="negativo", stdin="-3\n", expected_stdout="-3"),
    ]
    result = await run_subitem_micro_drill(
        storage,
        study.slug,
        "01-fundamentos--1-1",
        "python",
        code,
        tests,
        task_id="drill-1-1",
        title="Dobro condicional",
        kind="debug_drill",
    )
    assert set(result) == _MICRO_DRILL_KEYS
    assert result["executed"] is True
    assert result["passed_all"] is False
    assert result["passed_count"] == 1
    assert result["total_count"] == 2
    assert result["auto_mastered"] is False
    assert result["completed_subitem"] is None
    assert result["unlocked_subitem"] is None
    assert result["unlocked_challenge"] is None

    after = storage.get_study(study.slug)
    assert after.roadmap_items[0].subitems[0].status != "mastered"
    attempts = storage.list_attempts(study.slug)
    assert len(attempts) == 1
    rec = attempts[0]
    assert rec.id == result["attempt_id"]
    assert rec.task_kind == "debug_drill"
    assert rec.task_id == "drill-1-1"
    assert rec.runner_passed is False
    assert rec.outcome == "partial"
    assert rec.question_title == "Dobro condicional"


async def test_run_subitem_micro_drill_strips_sandbox_paths(
    tmp_path: Path,
) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage)
    code = (
        "import pathlib\n"
        "print(pathlib.Path.cwd())\n"
        "print(pathlib.Path.cwd() / 'arquivo.txt')\n"
    )
    result = await run_subitem_micro_drill(
        storage,
        study.slug,
        "01-fundamentos--1-1",
        "python",
        code,
        [CodeTestCase(name="saida", stdin="", expected_stdout="arquivo.txt")],
    )
    assert result["executed"] is True
    assert result["passed_all"] is False
    assert result["auto_mastered"] is False
    assert "extudos_run_" not in result["stdout"]
    assert "extudos_run_" not in result["test_results"][0]["stdout"]
    assert result["stdout"].strip() == "arquivo.txt"


async def test_run_subitem_micro_drill_missing_and_locked(tmp_path: Path) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage)
    tests = [CodeTestCase(name="t", stdin="", expected_stdout="ok")]

    with pytest.raises(FileNotFoundError):
        await run_subitem_micro_drill(
            storage, "slug-inexistente", "01-fundamentos--1-1", "python", "print('ok')", tests
        )
    with pytest.raises(FileNotFoundError):
        await run_subitem_micro_drill(
            storage, study.slug, "01-fundamentos--nao-existe", "python", "print('ok')", tests
        )
    with pytest.raises(PermissionError):
        await run_subitem_micro_drill(
            storage, study.slug, "02-estruturas--2-1", "python", "print('ok')", tests
        )


class _CapturingAdapter:
    def __init__(self) -> None:
        self.kwargs: list[dict[str, Any]] = []

    async def stream_turn(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.kwargs.append(kwargs)
        yield StreamEvent(type="done", text="ok")


class _CapturingRegistry:
    def __init__(self, adapter: _CapturingAdapter) -> None:
        self.adapter = adapter

    def get(self, provider: str) -> _CapturingAdapter:
        return self.adapter


async def test_generate_module_challenges_focus_mode_tightens_prompt(
    tmp_path: Path,
) -> None:
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage, "Arena Focus")
    storage.set_progression_mode(study.slug, "free")
    adapter = _CapturingAdapter()
    registry = _CapturingRegistry(adapter)

    cset = await generate_module_challenges(
        storage,
        registry,
        study.slug,
        "01-fundamentos",
        ChallengeGenerateRequest(
            provider="claude",
            model="claude-opus-5-5",
            force_regenerate=True,
        ),
        focus_mode=True,
    )
    assert len(cset.problems) == 3
    assert [p.difficulty for p in cset.problems] == ["easy", "medium", "hard"]
    assert "wall of text" in _GENERATE_SYSTEM_PROMPT
    assert len(adapter.kwargs) == 1
    assert "Modo foco" in adapter.kwargs[0]["user_prompt"]

    adapter.kwargs.clear()
    await generate_module_challenges(
        storage,
        registry,
        study.slug,
        "01-fundamentos",
        ChallengeGenerateRequest(
            provider="claude",
            model="claude-opus-5-5",
            force_regenerate=True,
        ),
    )
    assert len(adapter.kwargs) == 1
    assert "Modo foco" not in adapter.kwargs[0]["user_prompt"]
    assert "wall of text" in adapter.kwargs[0]["system_prompt"]


def test_coerce_attempt_task_kind_maps_unknown_kinds_safely() -> None:
    assert challenge_service._coerce_attempt_task_kind("code_drill") == "code_drill"
    assert challenge_service._coerce_attempt_task_kind("predict_output") == "predict_output"
    assert challenge_service._coerce_attempt_task_kind("debug_drill") == "debug_drill"
    assert challenge_service._coerce_attempt_task_kind("quiz") == "quiz"
    assert challenge_service._coerce_attempt_task_kind("step_debug_extra") == "debug_drill"
    assert challenge_service._coerce_attempt_task_kind("unknown_kind") == "code_full"
    assert challenge_service._coerce_attempt_task_kind("") == "code_full"


def test_http_subitem_drill_run_validates_response_on_compile_or_runtime_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from app import main as app_main

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService(data_dir=tmp_path)
    study = _create_study(storage)
    client = TestClient(app_main.app)

    resp = client.post(
        f"/api/studies/{study.slug}/subitems/01-fundamentos--1-1/drill/run",
        json={
            "task_id": "drill-err",
            "title": "Falha controlada",
            "kind": "debug_drill",
            "language": "python",
            "code": "def broken(:\n",
            "tests": [{"name": "caso 1", "stdin": "", "expected_stdout": "ok"}],
            "auto_advance": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["passed_all"] is False
    assert body["error"] == ""
    assert body["auto_mastered"] is False
    assert body["stderr"] != ""
