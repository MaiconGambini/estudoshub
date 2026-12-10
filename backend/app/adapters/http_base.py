"""Shared `httpx` plumbing for API-key providers (no third-party SDKs).

Every outbound call uses a fixed, hardcoded provider base URL, never follows
redirects (a redirect could move the request to an attacker-chosen host while
carrying the key header), and reuses one explicit timeout policy.

`create_api_client` is the single seam tests patch: adapters never construct a
client themselves, so no test needs real network access.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from ..services.secret_store import SecretStore, SecretStoreError, get_secret_store, mask_key
from .base import API_BILLING_NOTE, ModelOption, ProviderId, ProviderStatus

DEFAULT_API_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)

CORRUPTED_SECRETS_REASON = "Arquivo de segredos corrompido"

# Live `/models` catalogs are cached per provider for one hour: the curated
# list is the offline fallback, never the source of truth when the API answers.
LIVE_MODELS_CACHE_TTL_SECONDS = 3600.0
MAX_LIVE_MODELS = 40
_LIVE_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")


def create_api_client(timeout: httpx.Timeout | float | None = None) -> httpx.AsyncClient:
    """Build the outbound client for API providers (redirects always disabled)."""
    return httpx.AsyncClient(
        timeout=timeout if timeout is not None else DEFAULT_API_TIMEOUT,
        follow_redirects=False,
    )


def sanitize_api_error(exc_or_text: BaseException | str) -> str:
    """Redact stored keys and well-known key shapes from an error message.

    Provider errors often echo the request URL or headers; this is the only
    path an API error takes before it reaches an SSE payload or a log.
    """
    text = str(exc_or_text) if isinstance(exc_or_text, BaseException) else (exc_or_text or "")
    return get_secret_store().redact_text(text)


async def iter_sse_data(response: httpx.Response) -> AsyncIterator[str]:
    """Yield the payload of each `data:` line, skipping comments and `[DONE]`."""
    async for raw_line in response.aiter_lines():
        line = raw_line.strip()
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        payload = line[len("data:") :].strip()
        if not payload or payload == "[DONE]":
            continue
        yield payload


async def read_error_body(response: httpx.Response, *, limit: int = 600) -> str:
    """Read a bounded, decoded error body (never the whole stream)."""
    try:
        raw = await response.aread()
    except Exception:
        return ""
    return raw.decode("utf-8", errors="replace")[:limit]


class ApiProviderAdapter:
    """Base for API-key providers: key resolution, status and catalog resolution."""

    provider_id: ProviderId
    label: str
    transport: Literal["api"] = "api"
    MODEL_CATALOG: tuple[ModelOption, ...] = ()
    # `GET` endpoint that lists the provider's live models; empty = curated only.
    MODELS_URL: str = ""

    # Shared across instances so a reload/registry rebuild does not re-hit the API.
    _live_models_cache: dict[str, tuple[float, list[ModelOption]]] = {}
    _live_models_lock = threading.Lock()

    def __init__(self, secret_store: SecretStore | None = None) -> None:
        self._secret_store = secret_store

    @property
    def secret_store(self) -> SecretStore:
        # Resolved per call so an environment override is honoured in tests and
        # in a long-running process started before the key was saved.
        return self._secret_store or get_secret_store()

    def models(self) -> list[ModelOption]:
        return list(self.MODEL_CATALOG)

    def models_url(self) -> str:
        return self.MODELS_URL

    def _models_request_headers(self, api_key: str) -> dict[str, str]:
        raise NotImplementedError

    def _normalize_live_model_id(self, raw: str) -> str:
        model_id = (raw or "").strip()
        if model_id.startswith("models/"):
            model_id = model_id[len("models/") :]
        return model_id if _LIVE_MODEL_ID_RE.match(model_id) else ""

    def _live_model_ids(self, payload: Any) -> list[str]:
        """Extract model ids from either `{"data": [...]}` or `{"models": [...]}`."""
        if not isinstance(payload, dict):
            return []
        items = payload.get("data")
        if not isinstance(items, list):
            items = payload.get("models")
        if not isinstance(items, list):
            return []
        ids: list[str] = []
        for item in items:
            if isinstance(item, dict):
                raw = item.get("id") or item.get("name") or ""
            elif isinstance(item, str):
                raw = item
            else:
                continue
            normalized = self._normalize_live_model_id(str(raw))
            if normalized and normalized not in ids:
                ids.append(normalized)
        return ids[:MAX_LIVE_MODELS]

    def _option_for_live_id(self, model_id: str) -> ModelOption:
        for option in self.MODEL_CATALOG:
            if option.id == model_id:
                return option
        return ModelOption(id=model_id, label=model_id, provider=self.provider_id, supports_effort=False)

    @classmethod
    def clear_live_models_cache(cls) -> None:
        """Drop every cached live catalog (tests and explicit refresh)."""
        with cls._live_models_lock:
            cls._live_models_cache.clear()

    async def fetch_live_models(self, api_key_override: str | None = None) -> list[ModelOption]:
        """Live catalog with a 1 h in-memory TTL; curated list when offline.

        Never raises: a missing key, non-200 answer, network error or unparsable
        body all fall back to the curated catalog of the adapter.
        """
        provider = str(self.provider_id)
        now = time.monotonic()
        with self._live_models_lock:
            cached = self._live_models_cache.get(provider)
        if cached and now - cached[0] < LIVE_MODELS_CACHE_TTL_SECONDS:
            return list(cached[1])

        url = self.models_url()
        api_key = self.resolve_api_key(api_key_override)
        if not url or not api_key:
            return self.models()
        try:
            async with create_api_client(timeout=15.0) as client:
                response = await client.get(url, headers=self._models_request_headers(api_key))
                if response.status_code != 200:
                    return self.models()
                payload = response.json()
        except Exception:
            return self.models()

        ids = self._live_model_ids(payload)
        if not ids:
            return self.models()
        options = [self._option_for_live_id(model_id) for model_id in ids]
        with self._live_models_lock:
            self._live_models_cache[provider] = (now, options)
        return list(options)

    def resolve_api_key(self, api_key_override: str | None = None) -> str | None:
        candidate = (api_key_override or "").strip()
        if candidate:
            return candidate
        return self.secret_store.get_key(self.provider_id)

    def missing_key_message(self) -> str:
        return (
            f"API key não configurada para {self.label}. "
            "Cole a chave do provedor em Configurações → API Keys."
        )

    def status(self) -> ProviderStatus:
        """Provider status with one secrets read; never raises on a corrupt file."""
        try:
            # One read supplies both "configured" and the masked hint.
            api_key = self.secret_store.get_key(self.provider_id)
        except SecretStoreError:
            return ProviderStatus(
                provider=self.provider_id,
                label=self.label,
                available=False,
                executable=None,
                reason=CORRUPTED_SECRETS_REASON,
                models=self.models(),
                transport="api",
                billing_note=API_BILLING_NOTE,
                configured=False,
                key_hint=None,
            )
        configured = bool(api_key)
        return ProviderStatus(
            provider=self.provider_id,
            label=self.label,
            available=configured,
            executable=None,
            reason=None if configured else self.missing_key_message(),
            models=self.models(),
            transport="api",
            billing_note=API_BILLING_NOTE,
            configured=configured,
            key_hint=mask_key(api_key) if api_key else None,
        )
