"""OpenAI-compatible chat-completions adapters (OpenAI, OpenRouter, DeepSeek).

All three speak the same `POST {base_url}/chat/completions` + SSE contract, so
one class handles the wire format and each provider only contributes its fixed
base URL, label and model catalog.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

from ..services.secret_store import SecretStore
from .base import EffortLevel, ModelOption, ProviderId, StreamEvent, detect_ai_stage, validate_model_id
from .http_base import (
    ApiProviderAdapter,
    create_api_client,
    iter_sse_data,
    read_error_body,
    sanitize_api_error,
)


class OpenAICompatAdapter(ApiProviderAdapter):
    """Chat-completions adapter shared by every OpenAI-compatible provider."""

    BASE_URL: str = ""
    MODEL_CATALOG: tuple[ModelOption, ...] = ()

    def __init__(self, secret_store: SecretStore | None = None) -> None:
        super().__init__(secret_store)

    def _chat_completions_url(self) -> str:
        return f"{self.BASE_URL}/chat/completions"

    def _models_url(self) -> str:
        return f"{self.BASE_URL}/models"

    def models_url(self) -> str:
        return self._models_url()

    def _models_request_headers(self, api_key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {api_key}"}

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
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
            safe_model = validate_model_id(model)
        except ValueError as exc:
            yield StreamEvent(type="error", text=sanitize_api_error(exc))
            return

        payload = {
            "model": safe_model,
            "stream": True,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        collected: list[str] = []
        last_stage: str | None = None
        try:
            async with create_api_client() as client:
                async with client.stream(
                    "POST",
                    self._chat_completions_url(),
                    headers=self._headers(api_key),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = await read_error_body(response)
                        yield StreamEvent(
                            type="error",
                            text=sanitize_api_error(
                                f"{self.label} respondeu HTTP {response.status_code}: {body}"
                            ),
                        )
                        return

                    async for data in iter_sse_data(response):
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(event, dict):
                            continue
                        if event.get("error"):
                            error = event["error"]
                            message = error.get("message") if isinstance(error, dict) else error
                            yield StreamEvent(
                                type="error",
                                text=sanitize_api_error(str(message or f"{self.label} stream error")),
                            )
                            return
                        choices = event.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            collected.append(str(text))
                            yield StreamEvent(type="token", text=str(text))
                            stage = detect_ai_stage("".join(collected))
                            if stage and stage != last_stage:
                                last_stage = stage
                                yield StreamEvent(type="stage", stage=stage)
                        if choices[0].get("finish_reason"):
                            break
        except Exception as exc:  # network, timeout, protocol
            yield StreamEvent(type="error", text=sanitize_api_error(exc))
            return

        full_text = "".join(collected)
        if not full_text.strip():
            yield StreamEvent(
                type="error",
                text=(
                    f"{self.label} retornou resposta vazia "
                    "(modelo descontinuado, limite de tokens ou bloqueio do provedor)."
                ),
            )
            return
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
                    self._models_url(),
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                latency_ms = int((time.perf_counter() - started) * 1000)
                if response.status_code == 200:
                    return True, latency_ms, f"Conexão OK com {self.label}."
                if response.status_code in (401, 403):
                    return False, latency_ms, f"Chave de API recusada por {self.label} (HTTP 401/403)."
                return False, latency_ms, f"{self.label} respondeu HTTP {response.status_code}."
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return False, latency_ms, sanitize_api_error(exc)


class OpenAIApiAdapter(OpenAICompatAdapter):
    provider_id: ProviderId = "openai_api"
    label: str = "OpenAI API"
    BASE_URL = "https://api.openai.com/v1"
    MODEL_CATALOG = (
        ModelOption(id="gpt-6.2-sol", label="GPT-6.2 Sol", provider="openai_api", supports_effort=False),
        ModelOption(id="gpt-6-luna", label="GPT-6 Luna", provider="openai_api", supports_effort=False),
        ModelOption(id="gpt-5.6-luna", label="GPT-5.6 Luna", provider="openai_api", supports_effort=False),
    )


class OpenRouterApiAdapter(OpenAICompatAdapter):
    provider_id: ProviderId = "openrouter_api"
    label: str = "OpenRouter API"
    BASE_URL = "https://openrouter.ai/api/v1"
    MODEL_CATALOG = (
        ModelOption(
            id="anthropic/claude-sonnet-5.5",
            label="Claude Sonnet 5.5 (OpenRouter)",
            provider="openrouter_api",
            supports_effort=False,
        ),
        ModelOption(
            id="openai/gpt-6-luna",
            label="GPT-6 Luna (OpenRouter)",
            provider="openrouter_api",
            supports_effort=False,
        ),
        ModelOption(
            id="deepseek/deepseek-v4-pro",
            label="DeepSeek V4 Pro (OpenRouter)",
            provider="openrouter_api",
            supports_effort=False,
        ),
    )


class DeepSeekApiAdapter(OpenAICompatAdapter):
    provider_id: ProviderId = "deepseek_api"
    label: str = "DeepSeek API"
    BASE_URL = "https://api.deepseek.com/v1"
    MODEL_CATALOG = (
        ModelOption(id="deepseek-flash", label="DeepSeek Flash", provider="deepseek_api", supports_effort=False),
        ModelOption(id="deepseek-v4-pro", label="DeepSeek V4 Pro", provider="deepseek_api", supports_effort=False),
    )
