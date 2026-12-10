from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.adapters import antigravity_adapter, claude_adapter, codex_adapter, opencode_adapter  # noqa: E402
from app.adapters.base import CliExecutionError  # noqa: E402


async def _fake_lines(lines: list[str]) -> AsyncIterator[str]:
    for line in lines:
        yield line


@pytest.mark.asyncio
async def test_claude_adapter_command_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = claude_adapter.ClaudeAdapter()
    args, stdin_prompt = adapter.build_command(
        system_prompt="Seja didático",
        user_prompt="Explique atenção",
        model="claude-opus-5-5",
        effort="high",
    )
    assert args[:5] == ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages"]
    assert "--model" in args and "claude-opus-5-5" in args
    assert "--effort" in args and "high" in args
    assert "--append-system-prompt" in args
    assert stdin_prompt == "Explique atenção"

    ndjson = [
        json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Olá "}}}),
        json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "mundo!\n:::quiz\nquestion: Ok?\n:::"}}}),
        json.dumps({"type": "result", "result": "Olá mundo!"}),
    ]

    monkeypatch.setattr(adapter, "_find_executable", lambda: "C:\\fake\\claude.exe")
    monkeypatch.setattr(claude_adapter, "run_cli_lines", lambda *a, **kw: _fake_lines(ndjson))

    events = [ev async for ev in adapter.stream_turn(system_prompt="s", user_prompt="u", model="claude-opus-5-5")]
    tokens = [e.text for e in events if e.type == "token"]
    assert "".join(tokens) == "Olá mundo!\n:::quiz\nquestion: Ok?\n:::"
    assert any(e.type == "stage" and e.stage == "practicing" for e in events)
    assert events[-1].type == "done" and events[-1].stage == "practicing"


@pytest.mark.asyncio
async def test_codex_adapter_command_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = codex_adapter.CodexAdapter()
    args, stdin_prompt = adapter.build_command(
        system_prompt="Seja direto",
        user_prompt="Explique embeddings",
        model="gpt-6-luna",
        effort="low",
        cwd="C:\\repo",
    )
    assert args[:3] == ["exec", "--skip-git-repo-check", "--json"]
    assert "-m" in args and "gpt-6-luna" in args
    assert 'model_reasoning_effort="low"' in args
    assert "-s" in args and "read-only" in args
    assert args[-1] == "-"
    assert "<system>" in stdin_prompt and "Explique embeddings" in stdin_prompt

    jsonl = [
        json.dumps({"type": "thread.started", "thread_id": "t1"}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Vetores densos."}}),
    ]

    monkeypatch.setattr(adapter, "_find_executable", lambda: "C:\\fake\\codex.exe")
    monkeypatch.setattr(codex_adapter, "run_cli_lines", lambda *a, **kw: _fake_lines(jsonl))

    events = [ev async for ev in adapter.stream_turn(system_prompt="s", user_prompt="u", model="gpt-6-luna")]
    assert [e.text for e in events if e.type == "token"] == ["Vetores densos."]
    assert events[-1].type == "done" and events[-1].text == "Vetores densos."


@pytest.mark.asyncio
async def test_opencode_adapter_omp_and_opencode_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = opencode_adapter.OpenCodeAdapter()

    omp_args, omp_stdin = adapter.build_command(
        executable="C:\\Users\\me\\.bun\\bin\\omp.exe",
        system_prompt="Tutor",
        user_prompt="O que é softmax?",
        model="opencode-go/deepseek-v4.1-flash",
        effort="medium",
    )
    assert "-p" in omp_args and "--mode=json" in omp_args
    assert "--model=opencode-go/deepseek-v4.1-flash" in omp_args
    assert "--thinking=medium" in omp_args
    assert omp_stdin == "O que é softmax?"

    oc_args, oc_stdin = adapter.build_command(
        executable="C:\\Users\\me\\AppData\\Roaming\\npm\\opencode.cmd",
        system_prompt="Tutor",
        user_prompt="O que é softmax?",
        model="opencode-go/qwen3-coder",
        effort="high",
    )
    assert oc_args == ["run", "--format", "json", "--model", "opencode-go/qwen3-coder"]
    assert "<system>" in oc_stdin

    omp_events = [
        json.dumps({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "Softmax normaliza logits."}}),
    ]
    monkeypatch.setattr(adapter, "_find_executable", lambda: "C:\\fake\\omp.exe")
    monkeypatch.setattr(opencode_adapter, "run_cli_lines", lambda *a, **kw: _fake_lines(omp_events))

    events = [
        ev
        async for ev in adapter.stream_turn(
            system_prompt="s",
            user_prompt="u",
            model="opencode-go/deepseek-v4.1-flash",
        )
    ]
    assert [e.text for e in events if e.type == "token"] == ["Softmax normaliza logits."]
    assert events[-1].type == "done"


@pytest.mark.asyncio
async def test_antigravity_adapter_command_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = antigravity_adapter.AntigravityAdapter()
    args, stdin_prompt = adapter.build_command(
        system_prompt="Tutor",
        user_prompt="Explique KV cache",
        model="gemini-4-neon",
        effort="medium",
    )
    assert args[:2] == ["--output-format", "stream-json"]
    assert "--model" in args and "gemini-4-neon" in args
    assert "--effort" in args and "medium" in args
    assert "--disable-slash-commands" in args
    print_arg = [a for a in args if a.startswith("--print=")]
    assert len(print_arg) == 1
    assert "<system>" in print_arg[0] and "Explique KV cache" in print_arg[0]
    assert stdin_prompt is None

    agy_events = [
        json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "KV cache "}}),
        json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "armazena chaves e valores."}}),
        json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "KV cache armazena chaves e valores."}}),
    ]
    monkeypatch.setattr(adapter, "_find_executable", lambda: "C:\\fake\\agy.exe")
    monkeypatch.setattr(antigravity_adapter, "run_cli_lines", lambda *a, **kw: _fake_lines(agy_events))

    events = [ev async for ev in adapter.stream_turn(system_prompt="s", user_prompt="u", model="gemini-4-neon")]
    assert "".join(e.text for e in events if e.type == "token") == "KV cache armazena chaves e valores."
    assert events[-1].type == "done"


@pytest.mark.asyncio
async def test_adapters_emit_error_event_when_missing_or_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = claude_adapter.ClaudeAdapter()
    monkeypatch.setattr(adapter, "_find_executable", lambda: None)
    events = [ev async for ev in adapter.stream_turn(system_prompt="s", user_prompt="u", model="claude-opus-5-5")]
    assert len(events) == 1 and events[0].type == "error"

    async def _failing_lines(*a, **kw):
        raise CliExecutionError(1, "auth expired")
        yield ""  # pragma: no cover

    monkeypatch.setattr(adapter, "_find_executable", lambda: "C:\\fake\\claude.exe")
    monkeypatch.setattr(claude_adapter, "run_cli_lines", _failing_lines)
    events2 = [ev async for ev in adapter.stream_turn(system_prompt="s", user_prompt="u", model="claude-opus-5-5")]
    assert len(events2) == 1 and events2[0].type == "error" and "auth expired" in events2[0].text


def test_dynamic_effort_levels_parsers_per_cli() -> None:
    agy_tsv = (
        "gemini-4-neon-high\tGemini 4 Neon (High)\n"
        "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
        "gemini-4-neon-low\tGemini 4 Neon (Low)\n"
        "gemini-4-carbon-medium\tGemini 4 Carbon (Medium)\n"
        "gemini-4-carbon-high\tGemini 4 Carbon (High)\n"
        "gemini-pro-orchestrator-neon\tOrchestrator (Neon)\n"
    )
    agy_models = {m.id: m for m in antigravity_adapter.parse_agy_models_output(agy_tsv)}
    assert agy_models["gemini-4-neon"].effort_levels == ("low", "high", "xhigh")
    assert agy_models["gemini-4-carbon"].effort_levels == ("medium", "high")
    assert "gemini-pro-orchestrator-neon" not in agy_models

    codex_cache = {
        "models": [
            {
                "slug": "gpt-6-luna",
                "display_name": "GPT-6-Luna",
                "visibility": "list",
                "default_reasoning_level": "medium",
                "supported_reasoning_levels": [
                    {"effort": "low"},
                    {"effort": "medium"},
                    {"effort": "high"},
                    {"effort": "xhigh"},
                    {"effort": "max"},
                ],
            },
            {
                "slug": "codex-auto-review",
                "visibility": "hide",
                "supported_reasoning_levels": [{"effort": "high"}],
            },
        ]
    }
    codex_models = {m.id: m for m in codex_adapter.parse_codex_models_cache(codex_cache)}
    assert list(codex_models.keys()) == ["gpt-6-luna"]
    assert codex_models["gpt-6-luna"].effort_levels == ("low", "medium", "high", "xhigh", "max")

    omp_json = json.dumps(
        {
            "models": [
                {
                    "provider": "opencode-go",
                    "id": "deepseek-v4.1-flash",
                    "selector": "opencode-go/deepseek-v4.1-flash",
                    "name": "DeepSeek V4.1 Flash",
                    "thinking": ["low", "high", "max"],
                },
                {
                    "provider": "opencode-go",
                    "id": "qwen4-max",
                    "selector": "opencode-go/qwen4-max",
                    "name": "Qwen4 Max",
                    "thinking": ["minimal", "low", "medium", "high"],
                },
                {
                    "provider": "opencode-go",
                    "id": "gemini-4-argon",
                    "selector": "opencode-go/gemini-4-argon",
                    "name": "Gemini 4 Argon",
                    "thinking": ["low", "medium", "high"],
                },
            ]
        }
    )
    omp_models = {m.id: m for m in opencode_adapter.parse_omp_models_json(omp_json)}
    assert omp_models["opencode-go/deepseek-v4.1-flash"].effort_levels == ("low", "high", "max")
    assert omp_models["opencode-go/deepseek-v4.1-flash"].default_effort == "high"
    assert omp_models["opencode-go/qwen4-max"].effort_levels == ("minimal", "low", "medium", "high")
    assert "opencode-go/gemini-4-argon" not in omp_models

