"""Google Gemini API adapter (AI Studio REST, paid per use).

BAN-SAFE: this module never touches `agy.exe`, the Antigravity CLI or its OAuth
credentials. It speaks only to the public AI Studio endpoint and sends the key
in `x-goog-api-key` (a header), never as a `?key=` query parameter, so the key
cannot leak into URL logs or proxy traces.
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

GEMINI_API_BASE = "https://generativelanguage.googleapis.com"
GEMINI_MODELS_URL = f"{GEMINI_API_BASE}/v1beta/models"


class GeminiApiAdapter(ApiProviderAdapter):
    provider_id: ProviderId = "gemini_api"
    label: str = "Google Gemini API"
    MODELS_URL = GEMINI_MODELS_URL
    MODEL_CATALOG = (
        ModelOption(id="gemini-3.8-flash", label="Gemini 3.8 Flash", provider="gemini_api", supports_effort=False),
        ModelOption(id="gemini-4-neon", label="Gemini 4 Neon", provider="gemini_api", supports_effort=False),
        ModelOption(
            id="gemini-3.5-flash-lite", label="Gemini 3.5 Flash Lite", provider="gemini_api", supports_effort=False
        ),
    )

    def __init__(self, secret_store: SecretStore | None = None) -> None:
        super().__init__(secret_store)

    def _normalize_live_model_id(self, raw: str) -> str:
        model_id = super()._normalize_live_model_id(raw)
        lowered = model_id.lower()
        if not model_id or "gemini" not in lowered:
            return ""
        if any(token in lowered for token in ("embedding", "aqa", "imagen", "tts", "live")):
            return ""
        return model_id

    def _models_request_headers(self, api_key: str) -> dict[str, str]:
        return {"x-goog-api-key": api_key}

    def _stream_url(self, model: str) -> str:
        return f"{GEMINI_API_BASE}/v1beta/models/{model}:streamGenerateContent?alt=sse"

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "x-goog-api-key": api_key,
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

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        }

        collected: list[str] = []
        last_stage: str | None = None
        block_reason: str = ""
        finish_reason: str = ""
        try:
            async with create_api_client() as client:
                async with client.stream(
                    "POST",
                    self._stream_url(safe_model),
                    headers=self._headers(api_key),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        body = await read_error_body(response)
                        yield StreamEvent(
                            type="error",
                            text=sanitize_api_error(
                                f"Gemini API respondeu HTTP {response.status_code}: {body}"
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
                                text=sanitize_api_error(str(message or "Gemini stream error")),
                            )
                            return
                        prompt_feedback = event.get("promptFeedback") or {}
                        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
                            block_reason = str(prompt_feedback["blockReason"])
                        candidates = event.get("candidates") or []
                        if not candidates:
                            continue
                        candidate = candidates[0]
                        if isinstance(candidate, dict) and candidate.get("finishReason"):
                            finish_reason = str(candidate["finishReason"])
                        parts = ((candidate.get("content") or {}).get("parts")) or []
                        for part in parts:
                            text = part.get("text") if isinstance(part, dict) else None
                            if not text:
                                continue
                            collected.append(str(text))
                            yield StreamEvent(type="token", text=str(text))
                            stage = detect_ai_stage("".join(collected))
                            if stage and stage != last_stage:
                                last_stage = stage
                                yield StreamEvent(type="stage", stage=stage)
        except Exception as exc:  # network, timeout, protocol
            yield StreamEvent(type="error", text=sanitize_api_error(exc))
            return

        full_text = "".join(collected)
        if block_reason:
            yield StreamEvent(
                type="error",
                text=f"Gemini bloqueou o prompt (motivo: {block_reason}). Reformule a pergunta.",
            )
            return
        if finish_reason == "SAFETY":
            yield StreamEvent(
                type="error",
                text="Gemini bloqueou a resposta por segurança (finishReason=SAFETY).",
            )
            return
        if not full_text.strip():
            yield StreamEvent(
                type="error",
                text=(
                    "Gemini retornou resposta vazia "
                    f"(finishReason={finish_reason or 'desconhecido'}). Verifique o modelo e o limite de tokens."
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
                    GEMINI_MODELS_URL,
                    headers={"x-goog-api-key": api_key},
                )
                latency_ms = int((time.perf_counter() - started) * 1000)
                if response.status_code == 200:
                    return True, latency_ms, "Conexão OK com a Google Gemini API."
                if response.status_code in (401, 403):
                    return False, latency_ms, "Chave de API recusada pela Google (HTTP 401/403)."
                return False, latency_ms, f"Gemini API respondeu HTTP {response.status_code}."
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return False, latency_ms, sanitize_api_error(exc)
