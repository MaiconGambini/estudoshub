"""
Antigravity CLI adapter (EXCLUSIVAMENTE `agy.exe` oficial).

Flags observadas em `agy --help` (Windows 11):
  -p, --print                         Executa um unico prompt nao-interativamente
  --output-format <format>            text | json | stream-json
  --model <model>                     Modelo da sessao (ex: gemini-4-neon, gemini-4-hydrogen)
  --effort <level>                    low | medium | high | xhigh | max
  --disable-slash-commands            Desabilita expansao de slash commands/skills no modo print
  --sandbox                           Executa em sandbox com restricoes de terminal

REGRA BAN-SAFE (HARD RULE):
  Este adapter invoca EXCLUSIVAMENTE o binario oficial `agy.exe`.
  JAMAIS cai em `omp`, `opencode` ou proxies nao oficiais.
"""

from __future__ import annotations

import asyncio
import re
import subprocess
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

from .base import (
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


def _is_windows_shim(executable: str | None) -> bool:
    """True for .cmd/.bat shims whose argv is re-parsed by cmd.exe."""
    if not executable:
        return False
    return Path(executable).suffix.lower() in {".cmd", ".bat"}


ANTIGRAVITY_MODELS: list[ModelOption] = [
    ModelOption(
        id="gemini-4-neon",
        label="Gemini 4 Neon",
        provider="antigravity",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh"),
    ),
    ModelOption(
        id="gemini-4-hydrogen",
        label="Gemini 4 Hydrogen",
        provider="antigravity",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh"),
    ),
    ModelOption(
        id="gemini-4-carbon",
        label="Gemini 4 Carbon",
        provider="antigravity",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high"),
    ),
]

_AGY_EFFORT_SUFFIX_RE = re.compile(r"^(?P<base>.+)-(?P<effort>none|minimal|low|medium|high|xhigh|max|ultra)$")
_AGY_LABEL_SUFFIX_RE = re.compile(r"\s*\((?:none|minimal|low|medium|high|xhigh|max|ultra)\)\s*$", re.IGNORECASE)
_AGY_MODELS_CACHE_TTL = 3600.0
_AGY_MODELS_CACHE: dict[str, tuple[float, list[ModelOption]]] = {}
_AGY_MODELS_LOCK = threading.Lock()


def parse_agy_models_output(output: str) -> list[ModelOption]:
    """Parse `agy models` TSV lines into grouped ModelOption entries with exact effort_levels."""
    grouped_levels: dict[str, list[str]] = {}
    grouped_labels: dict[str, str] = {}
    order: list[str] = []

    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line or "\t" not in line:
            continue
        model_id, raw_label = [part.strip() for part in line.split("\t", 1)]
        if not model_id or "orchestrator" in model_id.lower():
            continue
        match = _AGY_EFFORT_SUFFIX_RE.match(model_id)
        if match:
            base_id = match.group("base")
            effort = match.group("effort").lower()
            clean_label = _AGY_LABEL_SUFFIX_RE.sub("", raw_label).strip() or base_id
            if base_id not in grouped_levels:
                grouped_levels[base_id] = []
                grouped_labels[base_id] = clean_label
                order.append(base_id)
            grouped_levels[base_id].append(effort)
        else:
            if model_id not in grouped_levels:
                grouped_levels[model_id] = []
                grouped_labels[model_id] = raw_label or model_id
                order.append(model_id)

    curated_order = [m.id for m in ANTIGRAVITY_MODELS]
    sorted_ids = [mid for mid in curated_order if mid in grouped_levels] + [
        mid for mid in order if mid not in curated_order
    ]

    result: list[ModelOption] = []
    for base_id in sorted_ids:
        levels = normalize_effort_levels(grouped_levels[base_id])
        supports = bool(levels)
        result.append(
            ModelOption(
                id=base_id,
                label=grouped_labels[base_id],
                provider="antigravity",
                default_effort=pick_default_effort(levels, "medium"),
                supports_effort=supports,
                effort_levels=levels,
            )
        )
    return result


def discover_agy_models(executable: str | None) -> list[ModelOption]:
    """Query `agy models` (cached 1h) with instant fallback to ANTIGRAVITY_MODELS."""
    if not executable or not Path(executable).is_file():
        return list(ANTIGRAVITY_MODELS)
    now = time.monotonic()
    with _AGY_MODELS_LOCK:
        cached = _AGY_MODELS_CACHE.get(executable)
    if cached and now - cached[0] < _AGY_MODELS_CACHE_TTL:
        return list(cached[1])
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [executable, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=build_cli_env(),
            timeout=5.0,
            creationflags=creationflags,
            check=False,
        )
        parsed = parse_agy_models_output(proc.stdout) if proc.returncode == 0 else []
    except Exception:
        parsed = []
    models = parsed if parsed else list(ANTIGRAVITY_MODELS)
    with _AGY_MODELS_LOCK:
        _AGY_MODELS_CACHE[executable] = (now, models)
    return list(models)


def _extract_agy_text(event: dict, *, saw_deltas: bool) -> tuple[str | None, str | None, bool]:
    """Extract (text_piece, error_text, is_delta) from an agy --output-format stream-json event."""
    # Formato real observado em agy.exe --output-format stream-json:
    #   {"event":"step_update","step_update":{"step_type":"agent_response","text_delta":"..."}}
    #   {"event":"result","result":{"status":"SUCCESS","response":"..."}}
    ev_name = event.get("event")
    if ev_name == "step_update":
        su = event.get("step_update") or {}
        if su.get("step_type") == "agent_response":
            delta = su.get("text_delta")
            if isinstance(delta, str) and delta:
                return delta, None, True
        return None, None, False

    if ev_name == "result":
        res = event.get("result") or {}
        if str(res.get("status", "")).upper() == "ERROR" or res.get("error"):
            return None, str(res.get("error") or "Antigravity CLI returned an error"), False
        if not saw_deltas and isinstance(res.get("response"), str) and res["response"]:
            return res["response"], None, False
        return None, None, False

    etype = event.get("type")

    if etype == "stream_event":
        inner = event.get("event") or {}
        if inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta":
                return delta.get("text") or "", None, True
        return None, None, False

    if etype in {"text_delta", "content_delta"} and isinstance(event.get("delta"), str):
        return event["delta"], None, True

    if etype == "assistant" and not saw_deltas:
        msg = event.get("message") or {}
        parts = [
            block.get("text", "")
            for block in (msg.get("content") or [])
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        joined = "".join(parts)
        return (joined or None), None, False

    if etype == "result":
        if event.get("is_error"):
            return None, str(event.get("result") or "Antigravity CLI returned an error"), False
        if not saw_deltas and isinstance(event.get("result"), str) and event["result"]:
            return event["result"], None, False
        return None, None, False

    if etype == "error":
        err = event.get("error") or event.get("message")
        msg = err.get("message") if isinstance(err, dict) else str(err or "Antigravity CLI error")
        return None, msg, False

    return None, None, False


class AntigravityAdapter:
    provider_id: ProviderId = "antigravity"
    label: str = "Antigravity"

    def _find_executable(self) -> str | None:
        # BAN-SAFE: somente executavel oficial agy.exe / agy
        return resolve_executable(["agy.exe", "agy"])

    def status(self) -> ProviderStatus:
        exe = self._find_executable()
        return ProviderStatus(
            provider=self.provider_id,
            label=self.label,
            available=exe is not None,
            executable=exe,
            reason=None if exe else "agy.exe oficial não encontrado no PATH.",
            models=discover_agy_models(exe) if exe else list(ANTIGRAVITY_MODELS),
        )

    def build_command(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        extra_dirs: list[str] | None = None,
        executable: str | None = None,
    ) -> tuple[list[str], str | None]:
        safe_model = validate_model_id(model)
        args = [
            "--output-format",
            "stream-json",
            "--model",
            safe_model,
            "--effort",
            effort,
            "--disable-slash-commands",
            "--sandbox",
        ]

        if _is_windows_shim(executable):
            # cmd.exe re-parses argv for .cmd/.bat: keep every prompt off the
            # command line. --add-dir paths are also omitted (paths may carry
            # cmd metacharacters); agy officially ships as agy.exe only.
            args.append("-p")
            return args, build_combined_prompt(system_prompt, user_prompt)

        # agy.exe exige argumento explicito em --print=<prompt> (Go flag parser)
        # e --output-format deve vir antes de --print para nao ser engolido por -p.
        # IMPORTANTE: se exceder o limite seguro do argv no Windows, NUNCA truncar o
        # final de user_prompt (onde fica a mensagem atual do aluno e imagens anexadas) —
        # cortar apenas o historico antigo no meio!
        max_argv_prompt = 24_000
        combined = build_combined_prompt(system_prompt, user_prompt)
        if len(combined) > max_argv_prompt:
            # Preserva system_prompt (ate 11_500 chars) + cauda de user_prompt (sempre a mensagem atual!)
            sys_budget = min(len(system_prompt), 11_500)
            sys_part = system_prompt[:sys_budget]
            if len(system_prompt) > sys_budget:
                sys_part += "\n...[system prompt compactado]"
            remaining_for_user = max(4_000, max_argv_prompt - len(sys_part) - 200)
            if len(user_prompt) > remaining_for_user:
                user_part = (
                    "...[mensagens antigas do histórico omitidas para caber no limite de CLI]\n\n"
                    + user_prompt[-remaining_for_user:]
                )
            else:
                user_part = user_prompt
            combined = build_combined_prompt(sys_part, user_part)
            if len(combined) > max_argv_prompt:
                combined = combined[-max_argv_prompt:]
        for d in extra_dirs or []:
            if d:
                args.extend(["--add-dir", d])
        args.append(f"--print={combined}")
        return args, None

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 180.0,
        extra_dirs: list[str] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        exe = self._find_executable()
        if not exe:
            yield StreamEvent(type="error", text="agy.exe oficial não encontrado no PATH.")
            return

        args, stdin_prompt = self.build_command(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            extra_dirs=extra_dirs,
            executable=exe,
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

                text_piece, err_text, is_delta = _extract_agy_text(event, saw_deltas=saw_deltas)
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
