from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

ProviderId = Literal[
    "claude",
    "codex",
    "opencode",
    "antigravity",
    "anthropic_api",
    "openai_api",
    "gemini_api",
    "openrouter_api",
    "deepseek_api",
]
EffortLevel = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
EFFORT_ORDER: tuple[EffortLevel, ...] = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
)
_EFFORT_SET: frozenset[str] = frozenset(EFFORT_ORDER)
ApiTransport = Literal["cli", "api"]


def normalize_effort_levels(raw_levels: Sequence[str]) -> tuple[EffortLevel, ...]:
    """Filter unknown strings and return effort levels in canonical low->high order."""
    seen: set[str] = set()
    for item in raw_levels:
        clean = str(item or "").strip().lower()
        if clean in _EFFORT_SET:
            seen.add(clean)
    return tuple(lvl for lvl in EFFORT_ORDER if lvl in seen)


def pick_default_effort(
    effort_levels: Sequence[EffortLevel],
    preferred: str | None = "medium",
) -> EffortLevel:
    """Choose preferred default if supported, else medium/high/first supported level."""
    levels = tuple(effort_levels)
    if not levels:
        return "medium"
    if preferred and preferred in levels:
        return preferred  # type: ignore[return-value]
    for fallback in ("medium", "high", "low"):
        if fallback in levels:
            return fallback  # type: ignore[return-value]
    return levels[0]

CLI_BILLING_NOTE = "Usa sua assinatura/login local da CLI"
API_BILLING_NOTE = "Pago por uso via API Key"

# Threshold below which system prompts are safe as CLI flags on Windows (CreateProcess limit is 32KB).
MAX_INLINE_FLAG_CHARS = 6000


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    provider: ProviderId
    default_effort: EffortLevel = "medium"
    supports_effort: bool = True
    effort_levels: tuple[EffortLevel, ...] = ()

    def __post_init__(self) -> None:
        if self.supports_effort and not self.effort_levels:
            object.__setattr__(self, "effort_levels", ("low", "medium", "high"))
        elif not self.supports_effort and self.effort_levels:
            object.__setattr__(self, "effort_levels", ())


@dataclass(frozen=True)
class ProviderStatus:
    provider: ProviderId
    label: str
    available: bool
    executable: str | None
    reason: str | None = None
    models: list[ModelOption] = field(default_factory=list)
    transport: ApiTransport = "cli"
    billing_note: str = ""
    configured: bool = False
    # Masked hint only ("sk-ant…9999"); the raw key must never enter a status.
    key_hint: str | None = None


@dataclass(frozen=True)
class StreamEvent:
    type: Literal["token", "stage", "done", "error"]
    text: str = ""
    stage: str | None = None
    meta: dict | None = None


class ProviderAdapter(Protocol):
    provider_id: ProviderId
    label: str

    def status(self) -> ProviderStatus: ...

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: EffortLevel = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 180.0,
    ) -> AsyncIterator[StreamEvent]: ...


class CliExecutionError(RuntimeError):
    """Raised when a CLI subprocess exits with a non-zero status."""

    def __init__(self, returncode: int, stderr: str) -> None:
        self.returncode = returncode
        self.stderr = stderr.strip()
        msg = self.stderr or f"CLI exited with code {returncode}"
        super().__init__(msg)


def resolve_executable(candidates: Sequence[str]) -> str | None:
    """Resolve the first available executable path from candidate names."""
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    return None


def build_combined_prompt(system_prompt: str, user_prompt: str) -> str:
    """Combine system and user prompts for CLIs without a dedicated system-prompt flag."""
    sys_clean = system_prompt.strip()
    if not sys_clean:
        return user_prompt
    return f"<system>\n{sys_clean}\n</system>\n\n{user_prompt}"


def detect_ai_stage(text: str) -> str | None:
    """Infer the pedagogical stage ('probing' | 'explaining' | 'practicing') from accumulated output."""
    if not text or not text.strip():
        return None
    lower = text.lower()
    if ":::quiz" in lower or ":::checkpoint" in lower or ":::task" in lower:
        return "practicing"
    if ":::nudge" in lower:
        return "probing"
    stripped = text.strip()
    if len(stripped) < 420 and stripped.endswith("?") and "\n\n" not in stripped:
        return "probing"
    return "explaining"


def parse_json_line(line: str) -> dict | None:
    """Parse a single NDJSON line if it is a JSON object, otherwise return None."""
    stripped = line.strip()
    if not stripped or not stripped.startswith("{"):
        return None
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")
# Path-safe ids never reach a URL path segment: no "/" (traversal) and no ":".
_PATH_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")

# Environment variables that turn a CLI into a paid API client. A CLI turn must
# bill the local subscription, never an inherited API key, so these are removed
# from every CLI subprocess (async and threaded paths share `build_cli_env`).
STRIPPED_CLI_ENV_VARS = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "OPENROUTER_API_KEY",
        "DEEPSEEK_API_KEY",
    }
)


def build_cli_env() -> dict[str, str]:
    """Environment for CLI subprocesses: provider API keys removed, UTF-8 forced."""
    env = {key: value for key, value in os.environ.items() if key.upper() not in STRIPPED_CLI_ENV_VARS}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def validate_model_id(model: str, *, path_safe: bool = False) -> str:
    """Validate a model identifier against shell metacharacters and injection.

    ``path_safe=True`` is required whenever the id is interpolated into a URL
    path: ``..`` is rejected everywhere, and a path-safe id is restricted to
    ``[A-Za-z0-9._-]``, so ``x/../../v1beta/files`` cannot reach the provider.
    """
    clean = (model or "").strip()
    pattern = _PATH_SAFE_MODEL_RE if path_safe else _SAFE_MODEL_RE
    if not clean or ".." in clean or not pattern.match(clean):
        raise ValueError(f"Identificador de modelo inválido: {model!r}")
    return clean


def _build_subprocess_cmd(executable: str, args: Sequence[str]) -> list[str]:
    """Wrap .cmd/.bat shims via cmd.exe on Windows so create_subprocess_exec works reliably."""
    suffix = Path(executable).suffix.lower()
    if sys.platform == "win32" and suffix in {".cmd", ".bat"}:
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec, "/c", executable, *args]
    return [executable, *args]


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    """Ensure a subprocess (and its process tree on Windows) is terminated and reaped."""
    if proc.returncode is not None:
        return
    if os.name == "nt" and proc.pid:
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/T",
                "/F",
                "/PID",
                str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            await asyncio.wait_for(killer.wait(), timeout=5.0)
        except Exception:
            pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            return
    try:
        await proc.wait()
    except Exception:
        pass


def _terminate_popen_sync(proc: subprocess.Popen[bytes]) -> None:
    """Terminate a synchronous Popen process (and its process tree on Windows)."""
    if proc.poll() is not None:
        return
    if os.name == "nt" and proc.pid:
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=5.0,
                check=False,
            )
        except Exception:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=3.0)
    except Exception:
        pass


async def _run_cli_lines_threaded(
    cmd: list[str],
    *,
    env: dict[str, str],
    stdin_text: str | None,
    cwd: str | None,
    timeout_seconds: float,
) -> AsyncIterator[str]:
    """Thread-backed subprocess runner that works even under WindowsSelectorEventLoop (uvicorn --reload)."""
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    # bufsize=0 (unbuffered FileIO) is CRITICAL on Windows: BufferedReader.read(65536)
    # blocks until 64 KB accumulate or EOF, freezing token-by-token streaming for seconds
    # on verbose stream-json CLIs like Claude Opus. Unbuffered read(4096) returns
    # immediately as soon as the OS pipe delivers any bytes.
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        cwd=cwd or None,
        env=env,
        creationflags=creationflags,
    )

    loop = asyncio.get_running_loop()
    line_queue: asyncio.Queue[tuple[str, str | int | None]] = asyncio.Queue()
    stderr_chunks: list[bytes] = []
    stdin_done = threading.Event()
    stdin_err: list[BaseException] = []

    def _stderr_worker() -> None:
        assert proc.stderr is not None
        try:
            while True:
                chunk = proc.stderr.read(4096)
                if not chunk:
                    break
                stderr_chunks.append(chunk)
        except Exception:
            pass

    def _stdin_worker() -> None:
        assert proc.stdin is not None
        try:
            assert stdin_text is not None
            raw = stdin_text.encode("utf-8")
            view = memoryview(raw)
            written = 0
            while written < len(raw):
                n = proc.stdin.write(view[written:])
                if not n:
                    break
                written += n
            proc.stdin.flush()
            proc.stdin.close()
        except BaseException as exc:
            stdin_err.append(exc)
        finally:
            stdin_done.set()

    def _stdout_worker() -> None:
        assert proc.stdout is not None
        buf = bytearray()
        try:
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    if buf:
                        text = bytes(buf).decode("utf-8", errors="replace").rstrip("\r")
                        loop.call_soon_threadsafe(line_queue.put_nowait, ("line", text))
                        buf.clear()
                    break
                buf.extend(chunk)
                while True:
                    nl_idx = buf.find(b"\n")
                    if nl_idx == -1:
                        break
                    raw_line = bytes(buf[:nl_idx])
                    del buf[: nl_idx + 1]
                    text = raw_line.decode("utf-8", errors="replace").rstrip("\r")
                    loop.call_soon_threadsafe(line_queue.put_nowait, ("line", text))
        except Exception as exc:
            loop.call_soon_threadsafe(line_queue.put_nowait, ("err", str(exc)))
        finally:
            rc = proc.wait()
            loop.call_soon_threadsafe(line_queue.put_nowait, ("eof", rc))

    t_err = threading.Thread(target=_stderr_worker, daemon=True)
    t_out = threading.Thread(target=_stdout_worker, daemon=True)
    t_err.start()
    t_out.start()

    t_in: threading.Thread | None = None
    if stdin_text is not None:
        t_in = threading.Thread(target=_stdin_worker, daemon=True)
        t_in.start()
    else:
        stdin_done.set()

    try:
        deadline = loop.time() + timeout_seconds

        # Aguarda conclusao de escrita de stdin respeitando o deadline (M1)
        if t_in is not None:
            while not stdin_done.is_set():
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError(f"CLI timed out after {timeout_seconds}s")
                await asyncio.sleep(min(0.05, remaining))
            if stdin_err and not isinstance(stdin_err[0], BrokenPipeError):
                raise stdin_err[0]

        returncode: int | None = None
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError(f"CLI timed out after {timeout_seconds}s")
            kind, payload = await asyncio.wait_for(line_queue.get(), timeout=remaining)
            if kind == "line":
                yield str(payload)
            elif kind == "err":
                raise OSError(str(payload))
            elif kind == "eof":
                returncode = int(payload) if payload is not None else 0
                break

        await asyncio.to_thread(t_err.join, 5.0)
        if returncode not in (0, None):
            stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            raise CliExecutionError(returncode, stderr_text)
    except BaseException:
        await asyncio.to_thread(_terminate_popen_sync, proc)
        raise


async def run_cli_lines(
    executable: str,
    args: Sequence[str],
    *,
    stdin_text: str | None = None,
    cwd: str | None = None,
    timeout_seconds: float = 180.0,
) -> AsyncIterator[str]:
    """
    Execute a CLI subprocess asynchronously and yield decoded stdout lines.

    - Forces PYTHONUTF8=1 and PYTHONIOENCODING=utf-8.
    - Strips every provider API-key variable so the CLI bills the local login.
    - Sends prompts via stdin to avoid Windows CreateProcess 32KB argument limits.
    - Guarantees full process-tree termination on timeout or cancellation.
    - Falls back automatically to thread-backed Popen when running under WindowsSelectorEventLoop.
    """
    cmd = _build_subprocess_cmd(executable, args)
    env = build_cli_env()

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
            cwd=cwd or None,
            env=env,
        )
    except NotImplementedError:
        async for line in _run_cli_lines_threaded(
            cmd,
            env=env,
            stdin_text=stdin_text,
            cwd=cwd,
            timeout_seconds=timeout_seconds,
        ):
            yield line
        return

    stderr_chunks: list[bytes] = []

    async def _drain_stderr() -> None:
        assert proc.stderr is not None
        while True:
            chunk = await proc.stderr.read(4096)
            if not chunk:
                break
            stderr_chunks.append(chunk)

    stderr_task = asyncio.create_task(_drain_stderr())

    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_seconds

        if stdin_text is not None and proc.stdin is not None:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError(f"CLI timed out after {timeout_seconds}s")

            async def _write_stdin() -> None:
                assert proc.stdin is not None
                proc.stdin.write(stdin_text.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()

            await asyncio.wait_for(_write_stdin(), timeout=remaining)

        assert proc.stdout is not None
        buf = bytearray()
        while True:
            nl_idx = buf.find(b"\n")
            if nl_idx != -1:
                raw_line = bytes(buf[:nl_idx])
                del buf[: nl_idx + 1]
                yield raw_line.decode("utf-8", errors="replace").rstrip("\r")
                continue

            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError(f"CLI timed out after {timeout_seconds}s")
            chunk = await asyncio.wait_for(proc.stdout.read(65536), timeout=remaining)
            if not chunk:
                if buf:
                    yield bytes(buf).decode("utf-8", errors="replace").rstrip("\r")
                    buf.clear()
                break
            buf.extend(chunk)

        remaining = max(1.0, deadline - loop.time())
        await asyncio.wait_for(proc.wait(), timeout=remaining)
        await asyncio.wait_for(stderr_task, timeout=5.0)

        if proc.returncode not in (0, None):
            stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            raise CliExecutionError(proc.returncode, stderr_text)
    except BaseException:
        await _terminate_process(proc)
        if not stderr_task.done():
            stderr_task.cancel()
            try:
                await stderr_task
            except BaseException:
                pass
        raise
