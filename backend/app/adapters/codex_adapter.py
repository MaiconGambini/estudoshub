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
from collections.abc import AsyncIterator

from .base import (
    CliExecutionError,
    EffortLevel,
    ModelOption,
    ProviderId,
    ProviderStatus,
    StreamEvent,
    validate_model_id,
    build_combined_prompt,
    detect_ai_stage,
    parse_json_line,
    resolve_executable,
    run_cli_lines,
)

CODEX_MODELS: list[ModelOption] = [
    ModelOption(
        id="gpt-6-luna",
        label="GPT-6 Luna",
        provider="codex",
        default_effort="medium",
        supports_effort=True,
    ),
    ModelOption(
        id="gpt-5.6-luna",
        label="GPT-5.6",
        provider="codex",
        default_effort="medium",
        supports_effort=True,
    ),
]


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
            models=list(CODEX_MODELS),
        )

    def build_command(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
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
        if cwd:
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
