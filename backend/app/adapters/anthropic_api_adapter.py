"""Anthropic Messages API adapter (API key, paid per use).

Wire protocol: `POST https://api.anthropic.com/v1/messages` with `stream: true`
and Server-Sent Events of `content_block_delta` / `message_stop`.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from ..services.secret_store import SecretStore
from .base import EffortLevel, ModelOption, ProviderId, StreamEvent, detect_ai_stage, validate_model_id
from .http_base import (
    ApiProviderAdapter,
    create_api_client,
    iter_sse_data,
    read_error_body,
    sanitize_api_error,
)

ANTHROPIC_API_BASE = "https://api.anthropic.com"
ANTHROPIC_MESSAGES_URL = f"{ANTHROPIC_API_BASE}/v1/messages"
ANTHROPIC_MODELS_URL = f"{ANTHROPIC_API_BASE}/v1/models"
ANTHROPIC_VERSION = "2023-06-01"
# 5.x models reason by default and the thinking tokens count against max_tokens,
# so 4096 truncated mid-block (:::quiz / :::task / mermaid) without an error.
ANTHROPIC_MAX_TOKENS = 16384
ANTHROPIC_EFFORT_LEVELS = {"low", "medium", "high", "max"}


class AnthropicApiAdapter(ApiProviderAdapter):
    provider_id: ProviderId = "anthropic_api"
    label: str = "Anthropic API"
    MODELS_URL = ANTHROPIC_MODELS_URL
    MODEL_CATALOG = (
        ModelOption(
            id="claude-sonnet-5-5",
            label="Claude Sonnet 5.5",
            provider="anthropic_api",
            effort_levels=("low", "medium", "high", "max"),
        ),
        ModelOption(
            id="claude-opus-5-5",
            label="Claude Opus 5.5",
            provider="anthropic_api",
            effort_levels=("low", "medium", "high", "max"),
        ),
        ModelOption(
            id="claude-haiku-5-5",
            label="Claude Haiku 5.5",
            provider="anthropic_api",
            effort_levels=("low", "medium", "high"),
        ),
    )

    def __init__(self, secret_store: SecretStore | None = None) -> None:
        super().__init__(secret_store)

    def _models_request_headers(self, api_key: str) -> dict[str, str]:
        return {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION}

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
            "accept": "text/event-stream",
        }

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
        api_key = self.resolve_api_key()
        if not api_key:
            yield StreamEvent(type="error", text=self.missing_key_message())
            return
        try:
            safe_model = validate_model_id(model, path_safe=True)
        except ValueError as exc:
            yield StreamEvent(type="error", text=sanitize_api_error(exc))
            return

        payload: dict[str, Any] = {
            "model": safe_model,
            "max_tokens": ANTHROPIC_MAX_TOKENS,
            "stream": True,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if effort in ANTHROPIC_EFFORT_LEVELS:
            payload["output_config"] = {"effort": effort}

        collected: list[str] = []
        last_stage: str | None = None
        stop_reason: str | None = None
        try:
            async with create_api_client() as client:
                async with client.stream(
                    "POST",
                    ANTHROPIC_MESSAGES_URL,
                    headers=self._headers(api_key),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = await read_error_body(response)
                        yield StreamEvent(
                            type="error",
                            text=sanitize_api_error(
                                f"Anthropic API respondeu HTTP {response.status_code}: {body}"
                            ),
                        )
                        return

                    async for data in iter_sse_data(response):
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        event_type = event.get("type")
                        if event_type == "content_block_delta":
                            delta = event.get("delta") or {}
                            text = delta.get("text")
                            if not text:
                                continue
                            collected.append(str(text))
                            yield StreamEvent(type="token", text=str(text))
                            stage = detect_ai_stage("".join(collected))
                            if stage and stage != last_stage:
                                last_stage = stage
                                yield StreamEvent(type="stage", stage=stage)
                        elif event_type == "error":
                            message = (event.get("error") or {}).get("message") or "Anthropic stream error"
                            yield StreamEvent(type="error", text=sanitize_api_error(str(message)))
                            return
                        elif event_type == "message_delta":
                            delta = event.get("delta") or {}
                            if delta.get("stop_reason"):
                                stop_reason = str(delta["stop_reason"])
                        elif event_type == "message_stop":
                            break
        except Exception as exc:  # network, timeout, protocol
            yield StreamEvent(type="error", text=sanitize_api_error(exc))
            return

        full_text = "".join(collected)
        if not full_text.strip():
            yield StreamEvent(
                type="error",
                text="Anthropic API retornou resposta vazia (possível bloqueio ou falha de streaming).",
            )
            return
        if stop_reason == "max_tokens":
            yield StreamEvent(
                type="error",
                text=(
                    f"Resposta truncada pela Anthropic (max_tokens={ANTHROPIC_MAX_TOKENS}). "
                    "Reduza o contexto ou aumente o limite."
                ),
            )
        yield StreamEvent(
            type="done",
            text=full_text,
            stage=last_stage or detect_ai_stage(full_text),
        )

    async def test_connection(self, api_key_override: str | None = None) -> tuple[bool, int, str]:
        api_key = self.resolve_api_key(api_key_override)
        if not api_key:
            return False, 0, self.missing_key_message()

        started = time.perf_counter()
        try:
            async with create_api_client() as client:
                response = await client.get(
                    ANTHROPIC_MODELS_URL,
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": ANTHROPIC_VERSION,
                    },
                )
                latency_ms = int((time.perf_counter() - started) * 1000)
                if response.status_code == 200:
                    return True, latency_ms, "Conexão OK com a Anthropic API."
                if response.status_code in (401, 403):
                    return False, latency_ms, "Chave de API recusada pela Anthropic (HTTP 401/403)."
                return False, latency_ms, f"Anthropic API respondeu HTTP {response.status_code}."
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return False, latency_ms, sanitize_api_error(exc)
