from __future__ import annotations

from .antigravity_adapter import AntigravityAdapter
from .base import (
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
from .opencode_adapter import OpenCodeAdapter


class AdapterRegistry:
    """Registry of the 4 official, ban-safe CLI provider adapters."""

    def __init__(self, adapters: dict[ProviderId, ProviderAdapter] | None = None) -> None:
        if adapters is not None:
            self._adapters: dict[ProviderId, ProviderAdapter] = dict(adapters)
        else:
            self._adapters = {
                "claude": ClaudeAdapter(),
                "codex": CodexAdapter(),
                "opencode": OpenCodeAdapter(),
                "antigravity": AntigravityAdapter(),
            }

    def list_statuses(self) -> list[ProviderStatus]:
        return [adapter.status() for adapter in self._adapters.values()]

    def get(self, provider: ProviderId) -> ProviderAdapter:
        if provider not in self._adapters:
            raise KeyError(f"Unknown provider: {provider}")
        return self._adapters[provider]


__all__ = [
    "AdapterRegistry",
    "AntigravityAdapter",
    "ClaudeAdapter",
    "CliExecutionError",
    "CodexAdapter",
    "EffortLevel",
    "ModelOption",
    "OpenCodeAdapter",
    "ProviderAdapter",
    "ProviderId",
    "ProviderStatus",
    "StreamEvent",
]
