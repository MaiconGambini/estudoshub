"""
OpenAI Codex CLI adapter (official `codex.exe`).

Flags observadas em `codex exec --help` (Windows 11):
  exec                                Subcomando nao-interativo
  --json                              Emite eventos em stdout como JSONL
  -m, --model <MODEL>                 Modelo a usar (ex: gpt-6-luna, gpt-5.6-luna)
  -c, --config <key=value>            Override de config.toml (ex: model_reasoning_effort="medium")
  -s, --sandbox <SANDBOX_MODE>        Politica de sandbox (read-only | workspace-write | danger-full-access)
  -C, --cd <DIR>                      Diretorio de trabalho do agente
  -                                   Le instrucoes da entrada padrao (stdin)
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from .base import (
    CliExecutionError,
    EffortLevel,
    ModelOption,
    ProviderId,
    ProviderStatus,
    StreamEvent,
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


CODEX_MODELS: list[ModelOption] = [
    ModelOption(
        id="gpt-6-luna",
        label="GPT-6 Luna",
        provider="codex",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh", "max"),
    ),
    ModelOption(
        id="gpt-5.6-luna",
        label="GPT-5.6 Luna",
        provider="codex",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh", "max"),
    ),
]


def parse_codex_models_cache(payload: dict) -> list[ModelOption]:
    """Extract visible Codex models and their exact supported_reasoning_levels."""
    raw_models = payload.get("models")
    if not isinstance(raw_models, list):
        return []
    result: list[ModelOption] = []
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        if item.get("visibility") != "list":
            continue
        slug = str(item.get("slug") or "").strip()
        if not slug:
            continue
        label = str(item.get("display_name") or slug).strip()
        raw_levels = item.get("supported_reasoning_levels") or []
        extracted = [
            entry.get("effort") if isinstance(entry, dict) else str(entry)
            for entry in raw_levels
        ]
        levels = normalize_effort_levels(extracted)
        supports = bool(levels)
        default_lvl = pick_default_effort(levels, str(item.get("default_reasoning_level") or "medium"))
        result.append(
            ModelOption(
                id=slug,
                label=label,
                provider="codex",
                default_effort=default_lvl,
                supports_effort=supports,
                effort_levels=levels,
            )
        )
    return result


def discover_codex_models(cache_path: Path | None = None) -> list[ModelOption]:
    """Read `~/.codex/models_cache.json` (instant local file) with curated fallback."""
    target = cache_path or (Path.home() / ".codex" / "models_cache.json")
    try:
        if target.is_file():
            payload = json.loads(target.read_text(encoding="utf-8"))
            parsed = parse_codex_models_cache(payload)
            if parsed:
                return parsed
    except Exception:
        pass
    return list(CODEX_MODELS)


def _extract_codex_text(event: dict) -> tuple[str | None, str | None]:
    """Extract (text_piece, error_text) from a Codex exec --json event."""
    etype = event.get("type")

    if etype in {"response.output_text.delta", "agent_message_delta"}:
        delta = event.get("delta")
        if isinstance(delta, str) and delta:
            return delta, None
        return None, None

    if etype == "item.completed":
        item = event.get("item") or {}
        if item.get("type") in {"agent_message", "message"}:
            if isinstance(item.get("text"), str) and item["text"]:
                return item["text"], None
            parts = [
                c.get("text", "")
                for c in (item.get("content") or [])
                if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            joined = "".join(parts)
            return (joined or None), None
        return None, None

    if etype in {"error", "turn.failed"}:
        err = event.get("error") or event.get("message")
        msg = err.get("message") if isinstance(err, dict) else str(err or "Codex CLI error")
        return None, msg

    return None, None


class CodexAdapter:
    provider_id: ProviderId = "codex"
    label: str = "Codex"

    def _find_executable(self) -> str | None:
        return resolve_executable(["codex.exe", "codex"])

    def status(self) -> ProviderStatus:
        exe = self._find_executable()
        return ProviderStatus(
            provider=self.provider_id,
            label=self.label,
            available=exe is not None,
            executable=exe,
            reason=None if exe else "codex.exe não encontrado no PATH.",
            models=discover_codex_models() if (exe and Path(exe).is_file()) else list(CODEX_MODELS),
        )

    def build_command(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
        executable: str | None = None,
    ) -> tuple[list[str], str]:
        safe_model = validate_model_id(model)
        args = [
            "exec",
            "--skip-git-repo-check",
            "--json",
            "-m",
            safe_model,
            "-c",
            f'model_reasoning_effort="{effort}"',
            "-s",
            "read-only",
        ]
        # cwd is applied to the subprocess itself; only promise it in argv for
        # real executables, never for a .cmd shim (path chars reach cmd.exe).
        if cwd and not _is_windows_shim(executable):
            args.extend(["-C", cwd])
        args.append("-")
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
        exe = self._find_executable()
        if not exe:
            yield StreamEvent(type="error", text="codex.exe não encontrado no PATH.")
            return

        args, stdin_prompt = self.build_command(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            cwd=cwd,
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

                etype = event.get("type")
                text_piece, err_text = _extract_codex_text(event)
                if err_text:
                    yield StreamEvent(type="error", text=err_text)
                    return

                if etype in {"response.output_text.delta", "agent_message_delta"} and text_piece:
                    saw_deltas = True
                    chunks.append(text_piece)
                    yield StreamEvent(type="token", text=text_piece)
                elif etype == "item.completed" and text_piece and not saw_deltas:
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
