"""API key storage kept outside the repository tree, plus secret redaction helpers.

The store is a single JSON document on the user's machine:

    {"version": 1, "keys": {"anthropic_api": "sk-ant-..."}}

Key ids are the provider ids of :mod:`app.adapters.base` (``anthropic_api``,
``openai_api``, ``gemini_api``, ``openrouter_api``, ``deepseek_api``). It never
lives inside the app data directory or the repository by default. Set
``ESTUDOSHUB_SECRETS_PATH`` to override the location (tests rely on this).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

REDACTION_TOKEN = "[REDACTED_SECRET]"

MIN_KEY_LENGTH = 8
_PROVIDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# Prefix patterns of keys that must never reach logs, SSE payloads or exports.
_KEY_PATTERNS = (
    # Legacy OpenAI / DeepSeek / generic ``sk-...`` keys without a provider infix.
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-or-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
)

_SENSITIVE_FILENAMES = {
    ".npmrc",
    ".netrc",
    ".pypirc",
    "credentials.json",
    "id_ed25519",
    "id_rsa",
    "secrets.local.json",
}
_SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}


class SecretStoreError(RuntimeError):
    """Raised when the secrets file exists but cannot be parsed or written safely."""


def default_secrets_path() -> Path:
    """Return the default secrets file location (never inside the repository)."""
    override = os.environ.get("ESTUDOSHUB_SECRETS_PATH", "").strip()
    if override:
        return Path(override).expanduser()

    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "EstudosHub" / "secrets.local.json"

    return Path.home() / ".config" / "estudoshub" / "secrets.local.json"


def is_sensitive_path(path: str | Path) -> bool:
    """True for files that must never be ingested, quoted or uploaded.

    Blocks dotenv files, private keys/certificates, cloud credentials and the
    app's own secrets file.
    """
    raw = str(path or "").strip()
    if not raw:
        return False

    candidate = Path(raw)
    name = candidate.name.lower()
    if name in _SENSITIVE_FILENAMES:
        return True
    if name == ".env" or name.startswith(".env."):
        return True
    if candidate.suffix.lower() in _SENSITIVE_SUFFIXES:
        return True
    if name.startswith("id_rsa") or name.startswith("id_ed25519"):
        return True

    parts = [part.lower() for part in candidate.parts]
    if len(parts) >= 2 and parts[-2:] == [".aws", "credentials"]:
        return True
    return False


def mask_key(value: str) -> str:
    """Masked hint of a key ("sk-ant…9999"); never returns the raw value."""
    if len(value) < 10:
        return "****"
    prefix_len = 6 if len(value) >= 14 else 4
    return f"{value[:prefix_len]}…{value[-4:]}"


def _mask_key(value: str) -> str:
    return mask_key(value)


def _validate_provider_id(provider_id: str) -> str:
    clean = (provider_id or "").strip()
    if not _PROVIDER_ID_RE.match(clean):
        raise ValueError(f"Identificador de provedor inválido: {provider_id!r}")
    return clean


class SecretStore:
    """JSON-backed store for provider API keys with atomic, user-only writes."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_secrets_path()
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ reads
    def _read_all(self) -> dict[str, str]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except UnicodeDecodeError as exc:
            raise SecretStoreError("Arquivo de segredos corrompido (codificação inválida).") from exc
        except OSError as exc:
            raise SecretStoreError(f"Não foi possível ler o arquivo de segredos: {exc}") from exc

        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SecretStoreError("Arquivo de segredos corrompido (JSON inválido).") from exc
        if not isinstance(payload, dict):
            raise SecretStoreError("Arquivo de segredos corrompido (objeto esperado).")

        keys = payload.get("keys")
        if keys is None:
            return {}
        if not isinstance(keys, dict):
            raise SecretStoreError("Arquivo de segredos corrompido (campo 'keys' inválido).")
        return {str(k): str(v) for k, v in keys.items() if isinstance(v, str) and v}

    def get_key(self, provider_id: str) -> str | None:
        clean = _validate_provider_id(provider_id)
        with self._lock:
            return self._read_all().get(clean) or None

    def has_key(self, provider_id: str) -> bool:
        return self.get_key(provider_id) is not None

    def key_hint(self, provider_id: str) -> str | None:
        value = self.get_key(provider_id)
        return _mask_key(value) if value else None

    def list_configured(self) -> dict[str, str]:
        with self._lock:
            return {pid: _mask_key(value) for pid, value in sorted(self._read_all().items())}

    def all_secret_values(self) -> list[str]:
        with self._lock:
            values = [value for value in self._read_all().values() if value]
        return sorted(set(values), key=len, reverse=True)

    # ----------------------------------------------------------------- writes
    def set_key(self, provider_id: str, api_key: str) -> str:
        clean = _validate_provider_id(provider_id)
        value = (api_key or "").strip()
        if not value:
            raise ValueError("API key vazia.")
        if len(value) < MIN_KEY_LENGTH:
            raise ValueError(f"API key curta demais (mínimo {MIN_KEY_LENGTH} caracteres).")

        with self._lock:
            keys = self._read_all()
            keys[clean] = value
            self._write_all(keys)
        return _mask_key(value)

    def delete_key(self, provider_id: str) -> bool:
        clean = _validate_provider_id(provider_id)
        with self._lock:
            keys = self._read_all()
            if clean not in keys:
                return False
            del keys[clean]
            self._write_all(keys)
        return True

    def _write_all(self, keys: dict[str, str]) -> None:
        parent = self.path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise SecretStoreError(f"Não foi possível criar a pasta de segredos: {exc}") from exc
        if os.name != "nt":
            try:
                os.chmod(parent, 0o700)
            except OSError:
                pass

        payload = {"version": 1, "keys": dict(sorted(keys.items()))}
        fd, tmp_name = tempfile.mkstemp(prefix=".secrets-", suffix=".tmp", dir=str(parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self.path)
            if os.name != "nt":
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    pass
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # -------------------------------------------------------------- redaction
    def redact_text(self, text: str) -> str:
        """Scrub stored key values and well-known key shapes from arbitrary text."""
        if not text:
            return text
        cleaned = text
        try:
            stored_values = self.all_secret_values()
        except SecretStoreError:
            # Redaction must never fail closed; pattern scrubbing still runs.
            stored_values = []
        for value in stored_values:
            if len(value) >= 4:
                cleaned = cleaned.replace(value, REDACTION_TOKEN)
        for pattern in _KEY_PATTERNS:
            cleaned = pattern.sub(REDACTION_TOKEN, cleaned)
        return cleaned


_DEFAULT_STORE: SecretStore | None = None
_DEFAULT_LOCK = threading.RLock()


def get_secret_store() -> SecretStore:
    """Process-wide default store (lazily created from the environment)."""
    global _DEFAULT_STORE
    with _DEFAULT_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = SecretStore()
        return _DEFAULT_STORE
