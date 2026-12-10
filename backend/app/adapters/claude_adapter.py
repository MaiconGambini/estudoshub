"""
Claude Code CLI adapter (official `claude.exe`).

Flags observadas em `claude --help` (Windows 11):
  -p, --print                         Modo nao-interativo (le prompt via stdin quando omitido nos args)
  --output-format stream-json         Streaming NDJSON de eventos (requer --print)
  --verbose                           Necessario para stream-json detalhado em --print
  --include-partial-messages          Inclui deltas parciais em tempo real (requer --print e stream-json)
  --model <model>                     Modelo da sessao (ex: claude-opus-5-5, claude-sonnet-5-5)
  --effort <level>                    Nivel de esforco (low | medium | high)
  --append-system-prompt <prompt>     Anexa instrucoes ao system prompt padrao
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

from .base import (
    MAX_INLINE_FLAG_CHARS,
    CliExecutionError,
    EffortLevel,
    ModelOption,
    ProviderId,
    ProviderStatus,
    validate_model_id,
    StreamEvent,
    build_combined_prompt,
    detect_ai_stage,
    parse_json_line,
    resolve_executable,
    run_cli_lines,
)


def _is_windows_shim(executable: str | None) -> bool:
    """True when the resolved executable is a .cmd/.bat shim parsed by cmd.exe.

    Any argument passed to such a shim goes through cmd.exe, where ``%VAR%``,
    ``^``, ``&``, ``|`` and ``>`` are interpreted. Prompts must travel via stdin.
    """
    if not executable:
        return False
    return Path(executable).suffix.lower() in {".cmd", ".bat"}


CLAUDE_MODELS: list[ModelOption] = [
    ModelOption(
        id="claude-opus-5-5",
        label="Opus 5.5",
        provider="claude",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh", "max"),
    ),
    ModelOption(
        id="claude-sonnet-5-5",
        label="Sonnet 5.5",
        provider="claude",
        default_effort="medium",
        supports_effort=True,
        effort_levels=("low", "medium", "high", "xhigh", "max"),
    ),
]


def _extract_claude_text(event: dict, *, saw_deltas: bool) -> tuple[str | None, str | None]:
    """Extract (delta_text, error_text) from a Claude stream-json event."""
    etype = event.get("type")
    if etype == "stream_event":
        inner = event.get("event") or {}
        if inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta":
                return delta.get("text") or "", None
        return None, None

    if etype == "assistant" and not saw_deltas:
        msg = event.get("message") or {}
        parts = [
            block.get("text", "")
            for block in (msg.get("content") or [])
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        joined = "".join(parts)
        return (joined or None), None

    if etype == "result":
        if event.get("is_error"):
            return None, str(event.get("result") or "Claude CLI returned an error")
        if not saw_deltas and isinstance(event.get("result"), str) and event["result"]:
            return event["result"], None
        return None, None

    if etype == "error":
        err = event.get("error") or {}
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return None, msg or "Claude CLI error"

    return None, None


class ClaudeAdapter:
    provider_id: ProviderId = "claude"
    label: str = "Claude"

    def _find_executable(self) -> str | None:
        return resolve_executable(["claude.exe", "claude"])

    def status(self) -> ProviderStatus:
        exe = self._find_executable()
        return ProviderStatus(
            provider=self.provider_id,
            label=self.label,
            available=exe is not None,
            executable=exe,
            reason=None if exe else "claude.exe não encontrado no PATH.",
            models=list(CLAUDE_MODELS),
        )

    def build_command(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        executable: str | None = None,
        allow_repo_read: bool = False,
    ) -> tuple[list[str], str]:
        safe_model = validate_model_id(model)
        # Never allow write/shell/plan-mode tools; for non-repo studies (free_topic/course),
        # also block filesystem read tools so Claude cannot inspect EstudosHub's own repo.
        disallowed = (
            "Bash,Edit,Write,NotebookEdit,EnterPlanMode,ExitPlanMode"
            if allow_repo_read
            else "Bash,Edit,Write,NotebookEdit,EnterPlanMode,ExitPlanMode,Read,Glob,Grep,Agent"
        )
        args = [
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--model",
            safe_model,
            "--effort",
            effort,
            "--permission-mode",
            "plan",
            "--disallowedTools",
            disallowed,
        ]
        sys_clean = system_prompt.strip()
        # A .cmd/.bat shim is parsed by cmd.exe: never place prompt text in argv.
        if not _is_windows_shim(executable) and sys_clean and len(sys_clean) <= MAX_INLINE_FLAG_CHARS:
            args.extend(["--append-system-prompt", sys_clean])
            stdin_prompt = user_prompt
        else:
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
            yield StreamEvent(type="error", text="claude.exe não encontrado no PATH.")
            return

        args, stdin_prompt = self.build_command(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=model,
            effort=effort,
            executable=exe,
            allow_repo_read=bool(cwd),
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

                if event.get("type") == "stream_event":
                    delta_text, err_text = _extract_claude_text(event, saw_deltas=False)
                    if delta_text:
                        saw_deltas = True
                        chunks.append(delta_text)
                        yield StreamEvent(type="token", text=delta_text)
                    if err_text:
                        yield StreamEvent(type="error", text=err_text)
                        return
                    continue

                text_piece, err_text = _extract_claude_text(event, saw_deltas=saw_deltas)
                if err_text:
                    yield StreamEvent(type="error", text=err_text)
                    return
                if text_piece:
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
