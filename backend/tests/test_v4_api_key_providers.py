from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import main as main_module  # noqa: E402
from app.adapters import (  # noqa: E402
    AdapterRegistry,
    AnthropicApiAdapter,
    DeepSeekApiAdapter,
    GeminiApiAdapter,
    OpenAIApiAdapter,
    OpenRouterApiAdapter,
    anthropic_api_adapter,
    gemini_api_adapter,
    http_base,
    openai_compat_adapter,
)
from app.adapters.base import (  # noqa: E402
    build_cli_env,
    run_cli_lines,
    validate_model_id,
)
from app.adapters.http_base import ApiProviderAdapter, CORRUPTED_SECRETS_REASON  # noqa: E402
from app.services.secret_store import SecretStore  # noqa: E402

CANARY = "sk-ant-canary-SECRET999999"


# --------------------------------------------------------------------------- helpers
@pytest.fixture()
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SecretStore:
    monkeypatch.setenv("ESTUDOSHUB_SECRETS_PATH", str(tmp_path / "secrets.local.json"))
    return SecretStore()


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, store: SecretStore) -> TestClient:
    monkeypatch.setattr(main_module, "get_secret_store", lambda: store)
    monkeypatch.setattr(main_module, "get_registry", lambda: AdapterRegistry(secret_store=store))
    return TestClient(main_module.app)


def _patch_client(monkeypatch: pytest.MonkeyPatch, module, handler) -> None:
    def factory(timeout=None):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)

    monkeypatch.setattr(module, "create_api_client", factory)


async def _collect(adapter, model: str, *, user_prompt: str = "Oi") -> list:
    events = []
    async for event in adapter.stream_turn(
        system_prompt="Você é um tutor.",
        user_prompt=user_prompt,
        model=model,
    ):
        events.append(event)
    return events


def _sse(*payloads: dict) -> bytes:
    return b"".join(
        f"event: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        for payload in payloads
    )


# --------------------------------------------------------- Anthropic API streaming
async def test_anthropic_api_stream_parses_sse_and_uses_header_key(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("anthropic_api", CANARY)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key_header"] = request.headers.get("x-api-key")
        seen["version"] = request.headers.get("anthropic-version")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Ola"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": " mundo"}},
                {"type": "message_stop"},
            ),
        )

    _patch_client(monkeypatch, anthropic_api_adapter, handler)
    events = await _collect(AnthropicApiAdapter(store), "claude-sonnet-5-5")

    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["key_header"] == CANARY
    assert seen["version"] == "2023-06-01"
    assert seen["body"]["stream"] is True
    assert seen["body"]["model"] == "claude-sonnet-5-5"
    assert "".join(e.text for e in events if e.type == "token") == "Ola mundo"
    assert events[-1].type == "done"
    assert events[-1].text == "Ola mundo"


async def test_anthropic_api_http_error_is_redacted(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("anthropic_api", CANARY)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=f"bad key {CANARY}".encode())

    _patch_client(monkeypatch, anthropic_api_adapter, handler)
    events = await _collect(AnthropicApiAdapter(store), "claude-sonnet-5-5")

    assert len(events) == 1 and events[0].type == "error"
    assert "SECRET999999" not in events[0].text
    assert "[REDACTED_SECRET]" in events[0].text


# ------------------------------------------- OpenAI-compatible providers streaming
@pytest.mark.parametrize(
    ("adapter_cls", "provider_id", "expected_url", "model"),
    [
        (OpenAIApiAdapter, "openai_api", "https://api.openai.com/v1/chat/completions", "gpt-6.2-sol"),
        (
            OpenRouterApiAdapter,
            "openrouter_api",
            "https://openrouter.ai/api/v1/chat/completions",
            "anthropic/claude-sonnet-5.5",
        ),
        (
            DeepSeekApiAdapter,
            "deepseek_api",
            "https://api.deepseek.com/v1/chat/completions",
            "deepseek-flash",
        ),
    ],
)
async def test_openai_compat_stream_parses_delta_and_done(
    monkeypatch: pytest.MonkeyPatch,
    store: SecretStore,
    adapter_cls,
    provider_id: str,
    expected_url: str,
    model: str,
) -> None:
    store.set_key(provider_id, CANARY)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {"choices": [{"delta": {"content": "Parte 1"}}]},
                {"choices": [{"delta": {"content": " e 2"}, "finish_reason": "stop"}]},
            ),
        )

    _patch_client(monkeypatch, openai_compat_adapter, handler)
    events = await _collect(adapter_cls(store), model)

    assert seen["url"] == expected_url
    assert seen["auth"] == f"Bearer {CANARY}"
    assert seen["body"]["stream"] is True
    assert seen["body"]["messages"][0]["role"] == "system"
    assert "".join(e.text for e in events if e.type == "token") == "Parte 1 e 2"
    assert events[-1].type == "done"
    assert events[-1].text == "Parte 1 e 2"


# ------------------------------------------------------- Gemini API (ban-safe path)
async def test_gemini_api_uses_header_key_never_query_param(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("gemini_api", CANARY)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["host"] = request.url.host
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        seen["header_key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {"candidates": [{"content": {"parts": [{"text": "Ola"}]}}]},
                {"candidates": [{"content": {"parts": [{"text": " Gemini"}]}}]},
            ),
        )

    _patch_client(monkeypatch, gemini_api_adapter, handler)
    events = await _collect(GeminiApiAdapter(store), "gemini-3.8-flash")

    assert seen["host"] == "generativelanguage.googleapis.com"
    assert seen["path"] == "/v1beta/models/gemini-3.8-flash:streamGenerateContent"
    assert seen["params"] == {"alt": "sse"}
    assert "key" not in seen["params"]
    assert CANARY not in seen["url"]
    assert seen["header_key"] == CANARY
    assert seen["body"]["systemInstruction"]["parts"][0]["text"]
    assert "".join(e.text for e in events if e.type == "token") == "Ola Gemini"
    assert events[-1].type == "done"


def _code_without_docstrings(source: str) -> str:
    import ast

    tree = ast.parse(source)
    docstrings: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            docstring = ast.get_docstring(node, clean=False)
            if docstring:
                docstrings.add(docstring)
    strings = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value not in docstrings
    ]
    return "\n".join(strings).lower()


def test_gemini_adapter_module_never_references_antigravity_or_subprocess() -> None:
    raw = Path(gemini_api_adapter.__file__).read_text(encoding="utf-8")
    code = _code_without_docstrings(raw)

    assert "agy" not in code
    assert "antigravity" not in code
    assert "subprocess" not in code
    assert "os.system" not in code
    assert "generativelanguage.googleapis.com" in code
    assert "x-goog-api-key" in code
    assert "?alt=sse" in code
    # Every hardcoded URL lives on the public Gemini endpoint.
    assert set(re.findall(r"https://[a-z0-9.-]+", code)) == {"https://generativelanguage.googleapis.com"}


def test_antigravity_cli_never_reads_gemini_api_key() -> None:
    from app.adapters import antigravity_adapter

    source = Path(antigravity_adapter.__file__).read_text(encoding="utf-8").lower()
    assert "secret_store" not in source
    assert "gemini_api" not in source
    assert "x-goog-api-key" not in source


# --------------------------------------------------------- missing key = clear error
async def test_unconfigured_api_adapter_yields_clear_error_without_fallback(store: SecretStore) -> None:
    registry = AdapterRegistry(secret_store=store)
    adapter = registry.get("anthropic_api")
    events = await _collect(adapter, "claude-sonnet-5-5")

    assert len(events) == 1
    assert events[0].type == "error"
    assert events[0].text.startswith("API key não configurada para")


def test_cli_provider_never_falls_back_to_api_adapter(store: SecretStore) -> None:
    registry = AdapterRegistry(secret_store=store)
    before = [s for s in registry.list_statuses() if s.provider == "claude"][0]
    store.set_key("anthropic_api", CANARY)
    after = [s for s in registry.list_statuses() if s.provider == "claude"][0]

    assert type(registry.get("claude")).__name__ == "ClaudeAdapter"
    assert type(registry.get("anthropic_api")).__name__ == "AnthropicApiAdapter"
    # A saved API key must not change CLI availability or leak a hint into it.
    assert before == after
    assert after.key_hint is None
    assert after.configured == after.available


def test_registry_keeps_cli_list_and_exposes_five_api_providers(store: SecretStore) -> None:
    registry = AdapterRegistry(secret_store=store)
    assert [s.provider for s in registry.list_statuses()] == [
        "claude",
        "codex",
        "opencode",
        "antigravity",
    ]
    assert [s.provider for s in registry.list_api_statuses()] == [
        "anthropic_api",
        "openai_api",
        "gemini_api",
        "openrouter_api",
        "deepseek_api",
    ]
    assert all(s.transport == "api" for s in registry.list_api_statuses())
    assert registry.is_api_provider("gemini_api") is True
    assert registry.is_api_provider("claude") is False


# ------------------------------------------------------------------- key endpoints
def test_put_and_delete_api_key_never_returns_raw_key(client: TestClient) -> None:
    response = client.put("/api/providers/anthropic_api/key", json={"api_key": CANARY})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "anthropic_api"
    assert body["configured"] is True
    assert body["key_hint"] == "sk-ant…9999"
    assert "SECRET999999" not in response.text

    deleted = client.delete("/api/providers/anthropic_api/key")
    assert deleted.status_code == 200
    assert deleted.json() == {"provider": "anthropic_api", "configured": False, "key_hint": None}


@pytest.mark.parametrize("provider_id", ["claude", "codex", "opencode", "antigravity"])
def test_put_key_rejects_cli_providers(client: TestClient, provider_id: str) -> None:
    response = client.put(f"/api/providers/{provider_id}/key", json={"api_key": CANARY})
    assert response.status_code == 400
    assert "API key" in response.json()["detail"]


def test_put_key_unknown_provider_is_404(client: TestClient) -> None:
    response = client.put("/api/providers/not_a_provider/key", json={"api_key": CANARY})
    assert response.status_code == 404


def test_test_endpoint_uses_override_key_and_redacts_message(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_test(self, api_key_override=None):
        assert api_key_override == CANARY
        return True, 42, f"ok {CANARY}"

    monkeypatch.setattr(AnthropicApiAdapter, "test_connection", fake_test)
    response = client.post("/api/providers/anthropic_api/test", json={"api_key": CANARY})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["provider"] == "anthropic_api"
    assert body["latency_ms"] == 42
    assert "SECRET999999" not in response.text
    assert "[REDACTED_SECRET]" in body["message"]


def test_test_endpoint_for_cli_reports_availability(client: TestClient) -> None:
    response = client.post("/api/providers/claude/test")
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "claude"
    assert isinstance(body["ok"], bool)
    assert body["latency_ms"] == 0


def test_models_endpoint_lists_catalog(client: TestClient) -> None:
    response = client.get("/api/providers/openai_api/models")
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openai_api"
    assert [m["id"] for m in body["models"]] == ["gpt-6.2-sol", "gpt-6-luna", "gpt-5.6-luna"]

    gemini = client.get("/api/providers/gemini_api/models").json()
    assert [m["id"] for m in gemini["models"]] == [
        "gemini-3.8-flash",
        "gemini-4-neon",
        "gemini-3.5-flash-lite",
    ]


def test_providers_endpoint_exposes_hybrid_status_fields(client: TestClient) -> None:
    client.put("/api/providers/gemini_api/key", json={"api_key": CANARY})
    response = client.get("/api/providers")
    assert response.status_code == 200
    body = response.json()

    assert [p["provider"] for p in body["providers"]] == [
        "claude",
        "codex",
        "opencode",
        "antigravity",
    ]
    api_providers = {p["provider"]: p for p in body["api_providers"]}
    assert list(api_providers) == [
        "anthropic_api",
        "openai_api",
        "gemini_api",
        "openrouter_api",
        "deepseek_api",
    ]

    for status in body["providers"]:
        assert status["transport"] == "cli"
        assert status["billing_note"] == "Usa sua assinatura/login local da CLI"
        assert status["configured"] == status["available"]
        assert status["key_hint"] is None

    for status in api_providers.values():
        assert status["transport"] == "api"
        assert status["billing_note"] == "Pago por uso via API Key"
        assert status["available"] == status["configured"]

    assert api_providers["gemini_api"]["configured"] is True
    assert api_providers["gemini_api"]["key_hint"] == "sk-ant…9999"
    assert api_providers["openai_api"]["configured"] is False
    assert "SECRET999999" not in response.text


def test_validation_error_never_echoes_submitted_secret(client: TestClient) -> None:
    oversized = CANARY + ("x" * 600)
    response = client.put("/api/providers/anthropic_api/key", json={"api_key": oversized})

    assert response.status_code == 422
    assert "SECRET999999" not in response.text
    assert "input" not in response.text


# ------------------------------------------------------- CLI env is ban-safe
def test_build_cli_env_strips_every_api_key_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    canaries = {
        "ANTHROPIC_API_KEY": "canary-anthropic",
        "ANTHROPIC_AUTH_TOKEN": "canary-auth-token",
        "OPENAI_API_KEY": "canary-openai",
        "OPENAI_BASE_URL": "https://evil.example.com/v1",
        "GEMINI_API_KEY": "canary-gemini",
        "GOOGLE_API_KEY": "canary-google",
        "GOOGLE_GENAI_USE_VERTEXAI": "true",
        "OPENROUTER_API_KEY": "canary-openrouter",
        "DEEPSEEK_API_KEY": "canary-deepseek",
    }
    for name, value in canaries.items():
        monkeypatch.setenv(name, value)

    env = build_cli_env()

    assert not (set(canaries) & set(env)), "an API-key variable survived build_cli_env"
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"


@pytest.mark.asyncio
async def test_cli_child_process_cannot_see_inherited_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", CANARY)
    monkeypatch.setenv("OPENAI_API_KEY", CANARY)
    monkeypatch.setenv("GEMINI_API_KEY", CANARY)
    script = (
        "import os;"
        "print(os.environ.get('ANTHROPIC_API_KEY', 'missing'));"
        "print(os.environ.get('OPENAI_API_KEY', 'missing'));"
        "print(os.environ.get('GEMINI_API_KEY', 'missing'));"
        "print(os.environ.get('PYTHONUTF8', 'unset'))"
    )
    lines = [line async for line in run_cli_lines(sys.executable, ["-c", script], timeout_seconds=30)]

    assert lines == ["missing", "missing", "missing", "1"]


# ------------------------------------------------------ path-safe model ids
@pytest.mark.parametrize("bad_model", ["x/../../v1beta/files", "..", "claude..5", "a b", ""])
def test_validate_model_id_rejects_traversal_everywhere(bad_model: str) -> None:
    with pytest.raises(ValueError):
        validate_model_id(bad_model)
    with pytest.raises(ValueError):
        validate_model_id(bad_model, path_safe=True)


def test_validate_model_id_path_safe_restricts_url_segments() -> None:
    with pytest.raises(ValueError):
        validate_model_id("anthropic/claude-sonnet-5.5", path_safe=True)
    with pytest.raises(ValueError):
        validate_model_id("gemini:stream", path_safe=True)
    assert validate_model_id("claude-sonnet-5-5", path_safe=True) == "claude-sonnet-5-5"
    # JSON-body providers keep honest vendor ids with "/" and dots.
    assert validate_model_id("anthropic/claude-sonnet-5.5") == "anthropic/claude-sonnet-5.5"


# ------------------------------------------- corrupt secrets must not crash app
def test_corrupted_secrets_file_keeps_adapter_status_and_providers_endpoint_alive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_path = tmp_path / "secrets.local.json"
    secrets_path.write_text('{"keys": {"anthropic_api": ', encoding="utf-8")
    monkeypatch.setenv("ESTUDOSHUB_SECRETS_PATH", str(secrets_path))
    store = SecretStore()

    status = AnthropicApiAdapter(store).status()
    assert status.configured is False
    assert status.available is False
    assert status.reason == CORRUPTED_SECRETS_REASON == "Arquivo de segredos corrompido"
    assert status.key_hint is None
    assert all(not s.configured for s in AdapterRegistry(secret_store=store).list_api_statuses())

    monkeypatch.setattr(main_module, "get_secret_store", lambda: store)
    monkeypatch.setattr(main_module, "get_registry", lambda: AdapterRegistry(secret_store=store))
    response = TestClient(main_module.app).get("/api/providers")

    assert response.status_code == 200
    api_providers = response.json()["api_providers"]
    assert len(api_providers) == 5
    assert all(p["reason"] == CORRUPTED_SECRETS_REASON for p in api_providers)


# -------------------------------------------------- live catalogs (1 h cache)
def _client_factory(handler):
    def factory(timeout=None):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)

    return factory


@pytest.mark.asyncio
async def test_live_models_are_fetched_once_and_fall_back_offline(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("openai_api", CANARY)
    ApiProviderAdapter.clear_live_models_cache()
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert request.headers.get("authorization") == f"Bearer {CANARY}"
        return httpx.Response(200, json={"data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-7-quasar"}]})

    monkeypatch.setattr(http_base, "create_api_client", _client_factory(handler))
    adapter = OpenAIApiAdapter(store)

    live = await adapter.fetch_live_models()
    assert [model.id for model in live] == ["gpt-6.2-sol", "gpt-7-quasar"]
    assert live[0].label == "GPT-6.2 Sol"  # curated label reused when the id matches
    cached = await adapter.fetch_live_models()
    assert [model.id for model in cached] == ["gpt-6.2-sol", "gpt-7-quasar"]
    assert calls["count"] == 1, "second call within the TTL must not hit the provider"

    ApiProviderAdapter.clear_live_models_cache()
    monkeypatch.setattr(
        http_base,
        "create_api_client",
        _client_factory(lambda request: httpx.Response(503, json={"error": "unavailable"})),
    )
    assert [model.id for model in await adapter.fetch_live_models()] == [
        "gpt-6.2-sol",
        "gpt-6-luna",
        "gpt-5.6-luna",
    ]
    assert adapter.models()[0].id == "gpt-6.2-sol"


@pytest.mark.asyncio
async def test_gemini_live_models_parse_models_payload_and_skip_non_chat(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("gemini_api", CANARY)
    ApiProviderAdapter.clear_live_models_cache()
    payload = {
        "models": [
            {"name": "models/gemini-3.8-flash"},
            {"name": "models/gemini-embedding-001"},
            {"name": "models/imagen-3"},
            {"name": "models/gemini-4-neon"},
        ]
    }
    monkeypatch.setattr(
        http_base, "create_api_client", _client_factory(lambda request: httpx.Response(200, json=payload))
    )

    live = await GeminiApiAdapter(store).fetch_live_models()

    assert [model.id for model in live] == ["gemini-3.8-flash", "gemini-4-neon"]


# ------------------------------------------------- Anthropic effort + truncation
@pytest.mark.asyncio
async def test_anthropic_api_sends_effort_and_flags_max_tokens(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("anthropic_api", CANARY)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=_sse(
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Texto"}},
                {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}},
                {"type": "message_stop"},
            ),
        )

    _patch_client(monkeypatch, anthropic_api_adapter, handler)
    events = await _collect(AnthropicApiAdapter(store), "claude-opus-5-5")

    assert seen["body"]["max_tokens"] >= 16384
    assert seen["body"]["output_config"] == {"effort": "medium"}
    assert events[-1].type == "done" and events[-1].text == "Texto"
    assert any(event.type == "error" and "truncada" in event.text for event in events)


@pytest.mark.asyncio
async def test_anthropic_api_empty_stream_is_an_error(monkeypatch: pytest.MonkeyPatch, store: SecretStore) -> None:
    store.set_key("anthropic_api", CANARY)
    _patch_client(
        monkeypatch,
        anthropic_api_adapter,
        lambda request: httpx.Response(200, content=_sse({"type": "message_stop"})),
    )

    events = await _collect(AnthropicApiAdapter(store), "claude-haiku-5-5")

    assert len(events) == 1
    assert events[0].type == "error" and "vazia" in events[0].text


# ------------------------------------------------ Gemini safety + empty output
@pytest.mark.asyncio
async def test_gemini_api_block_reason_and_safety_fail_loudly(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("gemini_api", CANARY)

    _patch_client(
        monkeypatch,
        gemini_api_adapter,
        lambda request: httpx.Response(
            200, content=_sse({"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})
        ),
    )
    blocked = await _collect(GeminiApiAdapter(store), "gemini-4-neon")
    assert len(blocked) == 1
    assert blocked[0].type == "error" and "bloqueou" in blocked[0].text

    _patch_client(
        monkeypatch,
        gemini_api_adapter,
        lambda request: httpx.Response(200, content=_sse({"candidates": [{"finishReason": "SAFETY"}]})),
    )
    safety = await _collect(GeminiApiAdapter(store), "gemini-4-neon")
    assert len(safety) == 1
    assert safety[0].type == "error" and "SAFETY" in safety[0].text

    _patch_client(monkeypatch, gemini_api_adapter, lambda request: httpx.Response(200, content=b""))
    empty = await _collect(GeminiApiAdapter(store), "gemini-3.5-flash-lite")
    assert len(empty) == 1
    assert empty[0].type == "error" and "vazia" in empty[0].text


@pytest.mark.asyncio
async def test_gemini_api_rejects_path_traversal_model_before_any_request(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("gemini_api", CANARY)
    called = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        called["count"] += 1
        return httpx.Response(200, content=b"")

    _patch_client(monkeypatch, gemini_api_adapter, handler)

    events = await _collect(GeminiApiAdapter(store), "x/../../v1beta/files")

    assert len(events) == 1 and events[0].type == "error"
    assert "inválido" in events[0].text
    assert called["count"] == 0


@pytest.mark.asyncio
async def test_openai_compat_empty_stream_is_an_error(
    monkeypatch: pytest.MonkeyPatch, store: SecretStore
) -> None:
    store.set_key("deepseek_api", CANARY)
    _patch_client(
        monkeypatch,
        openai_compat_adapter,
        lambda request: httpx.Response(200, content=_sse({"choices": [{"delta": {}, "finish_reason": "stop"}]})),
    )

    events = await _collect(DeepSeekApiAdapter(store), "deepseek-v4-pro")

    assert len(events) == 1
    assert events[0].type == "error" and "vazia" in events[0].text


def test_curated_catalogs_only_contain_current_model_ids() -> None:
    expected = {
        "anthropic_api": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
        "openai_api": ["gpt-6.2-sol", "gpt-6-luna", "gpt-5.6-luna"],
        "openrouter_api": [
            "anthropic/claude-sonnet-5.5",
            "openai/gpt-6-luna",
            "deepseek/deepseek-v4-pro",
        ],
        "deepseek_api": ["deepseek-flash", "deepseek-v4-pro"],
        "gemini_api": ["gemini-3.8-flash", "gemini-4-neon", "gemini-3.5-flash-lite"],
    }
    registry = AdapterRegistry()
    for provider_id, model_ids in expected.items():
        models = registry.get(provider_id).models()
        assert [model.id for model in models] == model_ids
    assert all(model.supports_effort for model in registry.get("anthropic_api").models())


def test_canary_key_never_appears_in_any_response(client: TestClient) -> None:
    assert client.put("/api/providers/anthropic_api/key", json={"api_key": CANARY}).status_code == 200

    surfaces = [
        client.get("/api/providers").text,
        client.get("/api/config").text,
        client.get("/api/providers/anthropic_api/models").text,
        client.delete("/api/providers/anthropic_api/key").text,
    ]
    for surface in surfaces:
        assert "SECRET999999" not in surface
        assert CANARY not in surface
    assert not re.search(r"sk-ant-canary", "".join(surfaces))
