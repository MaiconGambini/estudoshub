from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.adapters import antigravity_adapter, opencode_adapter  # noqa: E402


def test_antigravity_never_resolves_omp_or_opencode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mesmo se agy.exe não existir e omp/opencode existirem, AntigravityAdapter retorna indisponível."""
    looked_up: list[str] = []

    def fake_resolve(candidates):
        looked_up.extend(candidates)
        for name in candidates:
            if "omp" in name.lower() or "opencode" in name.lower():
                return f"C:\\fake\\{name}"
        return None

    monkeypatch.setattr(antigravity_adapter, "resolve_executable", fake_resolve)

    adapter = antigravity_adapter.AntigravityAdapter()
    status = adapter.status()
    assert status.available is False
    assert status.executable is None
    assert all("omp" not in c.lower() and "opencode" not in c.lower() for c in looked_up)


@pytest.mark.asyncio
async def test_antigravity_stream_turn_never_invokes_omp_or_opencode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invoked_executables: list[str] = []

    async def fake_run_cli_lines(exe: str, *args, **kwargs):
        invoked_executables.append(exe)
        yield '{"type": "text_delta", "delta": "ok"}'

    monkeypatch.setattr(antigravity_adapter, "resolve_executable", lambda _: "C:\\Program Files\\agy\\agy.exe")
    monkeypatch.setattr(antigravity_adapter, "run_cli_lines", fake_run_cli_lines)

    adapter = antigravity_adapter.AntigravityAdapter()
    events = [
        ev
        async for ev in adapter.stream_turn(
            system_prompt="s",
            user_prompt="u",
            model="gemini-4-hydrogen",
        )
    ]
    assert invoked_executables == ["C:\\Program Files\\agy\\agy.exe"]
    assert all("omp" not in exe.lower() and "opencode" not in exe.lower() for exe in invoked_executables)
    assert events[-1].type == "done"


@pytest.mark.parametrize(
    "forbidden_model",
    [
        "google-antigravity/gemini-4-neon",
        "google-antigravity/gemini-4-hydrogen",
        "antigravity/gemini-4-neon",
        "ANTIGRAVITY",
        "gemini-4-hydrogen",
    ],
)
@pytest.mark.asyncio
async def test_opencode_adapter_rejects_antigravity_models(forbidden_model: str) -> None:
    adapter = opencode_adapter.OpenCodeAdapter()

    with pytest.raises(ValueError, match="Antigravity"):
        adapter.build_command(
            executable="C:\\fake\\omp.exe",
            system_prompt="s",
            user_prompt="u",
            model=forbidden_model,
        )

    with pytest.raises(ValueError, match="Antigravity"):
        async for _ in adapter.stream_turn(
            system_prompt="s",
            user_prompt="u",
            model=forbidden_model,
        ):
            pass


def test_adapters_reject_shell_injection_in_model_and_claude_uses_readonly_flags() -> None:
    from app.adapters import claude_adapter, codex_adapter

    bad_model = 'x" & calc &'
    with pytest.raises(ValueError):
        claude_adapter.ClaudeAdapter().build_command(system_prompt="s", user_prompt="u", model=bad_model)
    with pytest.raises(ValueError):
        codex_adapter.CodexAdapter().build_command(system_prompt="s", user_prompt="u", model=bad_model)
    with pytest.raises(ValueError):
        opencode_adapter.OpenCodeAdapter().build_command(
            executable="C:\\fake\\opencode.cmd", system_prompt="s", user_prompt="u", model=bad_model
        )
    with pytest.raises(ValueError):
        antigravity_adapter.AntigravityAdapter().build_command(system_prompt="s", user_prompt="u", model=bad_model)

    args, _ = claude_adapter.ClaudeAdapter().build_command(
        system_prompt="s", user_prompt="u", model="claude-sonnet-5-5"
    )
    assert "--permission-mode" in args and "plan" in args
    assert "--disallowedTools" in args
