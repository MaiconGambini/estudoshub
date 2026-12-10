from __future__ import annotations

from dataclasses import replace

from .anthropic_api_adapter import AnthropicApiAdapter
from .antigravity_adapter import AntigravityAdapter
from .base import (
    API_BILLING_NOTE,
    CLI_BILLING_NOTE,
    CliExecutionError,
    EffortLevel,
    ModelOption,
    ProviderAdapter,
    ProviderId,
    ProviderStatus,
    StreamEvent,
)
from .claude_adapter import ClaudeAdapter
from .codex_adapter import CodexAdapter
from .gemini_api_adapter import GeminiApiAdapter
from .http_base import ApiProviderAdapter, create_api_client, sanitize_api_error
from .openai_compat_adapter import (
    DeepSeekApiAdapter,
    OpenAIApiAdapter,
    OpenAICompatAdapter,
    OpenRouterApiAdapter,
)
from .opencode_adapter import OpenCodeAdapter

CLI_PROVIDER_IDS: tuple[ProviderId, ...] = ("claude", "codex", "opencode", "antigravity")
API_PROVIDER_IDS: tuple[ProviderId, ...] = (
    "anthropic_api",
    "openai_api",
    "gemini_api",
    "openrouter_api",
    "deepseek_api",
)


def _normalize_cli_status(status: ProviderStatus) -> ProviderStatus:
    """Fill the hybrid fields on a CLI adapter status without touching the adapters."""
    return replace(
        status,
        transport="cli",
        billing_note=status.billing_note or CLI_BILLING_NOTE,
        configured=status.available,
        key_hint=None,
    )


class AdapterRegistry:
    """Registry of the 4 ban-safe CLI adapters plus the 5 API-key adapters.

    ``list_statuses`` keeps returning only the CLI providers so existing callers
    and contracts keep their exact list; API providers are exposed through
    ``list_api_statuses`` and are never mixed into a CLI status. Each provider id
    maps to exactly one adapter: there is no CLI -> API fallback of any kind.
    """

    def __init__(
        self,
        adapters: dict[ProviderId, ProviderAdapter] | None = None,
        *,
        secret_store=None,
    ) -> None:
        if adapters is not None:
            self._adapters: dict[ProviderId, ProviderAdapter] = dict(adapters)
            return
        self._adapters = {
            "claude": ClaudeAdapter(),
            "codex": CodexAdapter(),
            "opencode": OpenCodeAdapter(),
            "antigravity": AntigravityAdapter(),
            "anthropic_api": AnthropicApiAdapter(secret_store),
            "openai_api": OpenAIApiAdapter(secret_store),
            "gemini_api": GeminiApiAdapter(secret_store),
            "openrouter_api": OpenRouterApiAdapter(secret_store),
            "deepseek_api": DeepSeekApiAdapter(secret_store),
        }

    def list_statuses(self) -> list[ProviderStatus]:
        return [
            _normalize_cli_status(self._adapters[provider].status())
            for provider in CLI_PROVIDER_IDS
            if provider in self._adapters
        ]

    def list_api_statuses(self) -> list[ProviderStatus]:
        return [
            self._adapters[provider].status()
            for provider in API_PROVIDER_IDS
            if provider in self._adapters
        ]

    def list_all_statuses(self) -> list[ProviderStatus]:
        return [*self.list_statuses(), *self.list_api_statuses()]

    def is_known(self, provider: str) -> bool:
        return provider in self._adapters

    def is_api_provider(self, provider: str) -> bool:
        adapter = self._adapters.get(provider)  # type: ignore[arg-type]
        return isinstance(adapter, ApiProviderAdapter)

    def get(self, provider: ProviderId) -> ProviderAdapter:
        if provider not in self._adapters:
            raise KeyError(f"Unknown provider: {provider}")
        return self._adapters[provider]


__all__ = [
    "API_BILLING_NOTE",
    "API_PROVIDER_IDS",
    "AdapterRegistry",
    "AnthropicApiAdapter",
    "AntigravityAdapter",
    "ApiProviderAdapter",
    "CLI_BILLING_NOTE",
    "CLI_PROVIDER_IDS",
    "ClaudeAdapter",
    "CliExecutionError",
    "CodexAdapter",
    "DeepSeekApiAdapter",
    "EffortLevel",
    "GeminiApiAdapter",
    "ModelOption",
    "OpenAIApiAdapter",
    "OpenAICompatAdapter",
    "OpenRouterApiAdapter",
    "OpenCodeAdapter",
    "ProviderAdapter",
    "ProviderId",
    "ProviderStatus",
    "StreamEvent",
    "create_api_client",
    "sanitize_api_error",
]
