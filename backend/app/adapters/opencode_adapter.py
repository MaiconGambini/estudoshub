"""
OpenCode Go CLI adapter (`omp.exe` primario, `opencode.cmd` fallback).

Flags observadas no ambiente Windows 11:
1) `omp --help` (omp v18.22.2, binario nativo .exe):
   -p, --print                         Modo nao-interativo
   --mode=json                         Saida em stream JSON
   --model=<provider/model>            Ex: opencode-go/deepseek-v4.1-flash
   --thinking=<level>                  off | minimal | low | medium | high | xhigh | max | auto
   --system-prompt=<prompt>            System prompt customizado
2) `opencode run --help` (fallback via opencode.cmd):
   --format json                       Saida JSON
   --model, -m <provider/model>        Modelo no formato provider/model

REGRA BAN-SAFE (HARD RULE):
  Este adapter aceita EXCLUSIVAMENTE modelos OpenCode Go e rejeita com ValueError
  qualquer modelo contendo 'antigravity' ou 'google-antigravity'.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

from .base import (
    MAX_INLINE_FLAG_CHARS,
    CliExecutionError,
    EffortLevel,
    ModelOption,
    ProviderId,
    ProviderStatus,
    StreamEvent,
    build_cli_env,
    build_combined_prompt,
    detect_ai_stage,
    normalize_effort_levels,
    parse_json_line,
    pick_default_effort,
    resolve_executable,
    run_cli_lines,
    validate_model_id,
)

OPENCODE_MODELS: list[ModelOption] = [
    ModelOption(
        id="opencode-go/deepseek-v4.1-flash",
        label="DeepSeek 4.1 Flash",
        provider="opencode",
        default_effort="high",
        supports_effort=True,
        effort_levels=("low", "high", "max"),
    ),
    ModelOption(
        id="opencode-go/deepseek-v4-pro",
        label="DeepSeek V4 Pro",
        provider="opencode",
        default_effort="high",
        supports_effort=True,
        effort_levels=("low", "high", "max"),
    ),
    ModelOption(
        id="opencode-go/qwen4-max",
        label="Qwen4 Max",
        provider="opencode",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("minimal", "low", "medium", "high"),
    ),
    ModelOption(
        id="opencode-go/glm-5.3",
        label="GLM-5.3",
        provider="opencode",
        default_effort="high",
        supports_effort=True,
        effort_levels=("low", "high", "max"),
    ),
]

_OMP_PREFERRED_IDS: tuple[str, ...] = (
    "opencode-go/deepseek-v4.1-flash",
    "opencode-go/deepseek-v4-pro",
    "opencode-go/qwen4-max",
    "opencode-go/qwen3.8-flash",
    "opencode-go/glm-5.3",
    "opencode-go/kimi-k2.5",
)
_OMP_MODELS_CACHE_TTL = 3600.0
_OMP_MODELS_CACHE: dict[str, tuple[float, list[ModelOption]]] = {}
_OMP_MODELS_LOCK = threading.Lock()


def parse_omp_models_json(raw_json: str) -> list[ModelOption]:
    """Parse `omp models opencode-go --json` keeping ban-safe models with exact thinking levels."""
    try:
        payload = json.loads(raw_json or "{}")
    except json.JSONDecodeError:
        return []
    entries = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return []

    by_selector: dict[str, ModelOption] = {}
    fallback_order: list[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        selector = str(item.get("selector") or "").strip()
        if not selector and item.get("provider") and item.get("id"):
            selector = f"{item['provider']}/{item['id']}"
        if not selector:
            continue
        lower = selector.lower()
        if (
            "antigravity" in lower
            or "gemini-4-" in lower
            or "-free" in lower
            or "-contributor" in lower
            or "-preview" in lower
            or "-exp" in lower
        ):
            continue
        try:
            _assert_ban_safe_model(selector)
        except ValueError:
            continue
        raw_thinking = item.get("thinking") or []
        levels = normalize_effort_levels(raw_thinking if isinstance(raw_thinking, list) else [])
        supports = bool(levels)
        label = str(item.get("name") or item.get("id") or selector).strip()
        by_selector[selector] = ModelOption(
            id=selector,
            label=label,
            provider="opencode",
            default_effort=pick_default_effort(levels, "medium"),
            supports_effort=supports,
            effort_levels=levels,
        )
        fallback_order.append(selector)

    selected = [by_selector[s] for s in _OMP_PREFERRED_IDS if s in by_selector]
    if not selected:
        selected = [by_selector[s] for s in fallback_order[:6]]
    return selected


def discover_opencode_models(executable: str | None) -> list[ModelOption]:
    """Query `omp models opencode-go --json` (cached 1h) with curated fallback."""
    if not executable or not _is_omp_executable(executable) or not Path(executable).is_file():
        return list(OPENCODE_MODELS)
    now = time.monotonic()
    with _OMP_MODELS_LOCK:
        cached = _OMP_MODELS_CACHE.get(executable)
    if cached and now - cached[0] < _OMP_MODELS_CACHE_TTL:
        return list(cached[1])
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [executable, "models", "opencode-go", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=build_cli_env(),
            timeout=6.0,
            creationflags=creationflags,
            check=False,
        )
        parsed = parse_omp_models_json(proc.stdout) if proc.returncode == 0 else []
    except Exception:
        parsed = []
    models = parsed if parsed else list(OPENCODE_MODELS)
    with _OMP_MODELS_LOCK:
        _OMP_MODELS_CACHE[executable] = (now, models)
    return list(models)


def _is_windows_shim(executable: str | None) -> bool:
    """True for .cmd/.bat shims whose argv is re-parsed by cmd.exe."""
    if not executable:
        return False
    return Path(executable).suffix.lower() in {".cmd", ".bat"}


def _assert_ban_safe_model(model: str) -> str:
    safe_model = validate_model_id(model)
    lower = safe_model.lower()
    if (
        "antigravity" in lower
        or lower.startswith("google-antigravity")
        or "gemini-4-" in lower
    ):
        raise ValueError(
            f"Proibido rodar modelo Antigravity ('{model}') via OpenCode/OMP. "
            "Use o adapter oficial 'antigravity' (agy.exe)."
        )
    return safe_model


def _is_omp_executable(executable: str) -> bool:
    return Path(executable).stem.lower() == "omp"


def _extract_opencode_text(event: dict, *, saw_deltas: bool = False) -> tuple[str | None, str | None, bool]:
    """Extract (text_piece, error_text, is_delta) from omp --mode=json or opencode run --format json."""
    etype = event.get("type")

    # omp --mode=json events
    if etype == "message_update":
        ame = event.get("assistantMessageEvent") or {}
        if ame.get("type") == "text_delta" and isinstance(ame.get("delta"), str):
            return ame["delta"], None, True
        return None, None, False

    if etype in {"message_start", "message_end"} and not saw_deltas:
        msg = event.get("message") or {}
        if msg.get("role") == "assistant":
            parts = [
                block.get("text", "")
                for block in (msg.get("content") or [])
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            joined = "".join(parts)
            if joined:
                return joined, None, True
        return None, None, False

    if etype == "text_delta" and isinstance(event.get("delta"), str):
        return event["delta"], None, True

    # opencode run --format json events
    if etype == "text":
        part = event.get("part") or {}
        text = part.get("text") if isinstance(part, dict) else event.get("text")
        if isinstance(text, str) and text:
            return text, None, True
        return None, None, False

    if etype == "error":
        err = event.get("error") or event.get("message")
        msg = err.get("message") if isinstance(err, dict) else str(err or "OpenCode CLI error")
        return None, msg, False

    return None, None, False


class OpenCodeAdapter:
    provider_id: ProviderId = "opencode"
    label: str = "OpenCode Go"

    def _find_executable(self) -> str | None:
        return resolve_executable(["omp.exe", "omp", "opencode.cmd", "opencode"])

    def status(self) -> ProviderStatus:
        exe = self._find_executable()
        return ProviderStatus(
            provider=self.provider_id,
            label=self.label,
            available=exe is not None,
            executable=exe,
            reason=None if exe else "omp.exe / opencode não encontrados no PATH.",
            models=discover_opencode_models(exe) if exe else list(OPENCODE_MODELS),
        )

    def build_command(
        self,
        *,
        executable: str,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
    ) -> tuple[list[str], str]:
        safe_model = _assert_ban_safe_model(model)

        if _is_omp_executable(executable):
            shim = _is_windows_shim(executable)
            args = [
                "-p",
                "--mode=json",
                f"--model={safe_model}",
                f"--thinking={effort}",
            ]
            if cwd and not shim:
                args.append(f"--cwd={cwd}")
            sys_clean = system_prompt.strip()
            # cmd.exe re-parses argv for .cmd/.bat shims: keep prompts on stdin.
            if not shim and sys_clean and len(sys_clean) <= MAX_INLINE_FLAG_CHARS:
                args.append(f"--system-prompt={sys_clean}")
                stdin_prompt = user_prompt
            else:
                stdin_prompt = build_combined_prompt(system_prompt, user_prompt)
            return args, stdin_prompt

        args = ["run", "--format", "json", "--model", safe_model]
        stdin_prompt = build_combined_prompt(system_prompt, user_prompt)
        return args, stdin_prompt

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 180.0,
    ) -> AsyncIterator[StreamEvent]:
        _assert_ban_safe_model(model)

        exe = self._find_executable()
        if not exe:
            yield StreamEvent(type="error", text="omp.exe / opencode não encontrados no PATH.")
            return

        args, stdin_prompt = self.build_command(
            executable=exe,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            cwd=cwd,
        )

        chunks: list[str] = []
        saw_deltas = False
        try:
            async for line in run_cli_lines(
                exe,
                args,
                stdin_text=stdin_prompt,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
            ):
                event = parse_json_line(line)
                if event is None:
                    if line.strip():
                        chunks.append(line + "\n")
                        yield StreamEvent(type="token", text=line + "\n")
                    continue

                text_piece, err_text, is_delta = _extract_opencode_text(event, saw_deltas=saw_deltas)
                if err_text:
                    yield StreamEvent(type="error", text=err_text)
                    return
                if text_piece:
                    if is_delta:
                        saw_deltas = True
                    chunks.append(text_piece)
                    yield StreamEvent(type="token", text=text_piece)
        except (CliExecutionError, asyncio.TimeoutError, OSError) as exc:
            yield StreamEvent(type="error", text=str(exc))
            return

        full_text = "".join(chunks)
        stage = detect_ai_stage(full_text)
        if stage:
            yield StreamEvent(type="stage", stage=stage)
        yield StreamEvent(type="done", text=full_text, stage=stage)
