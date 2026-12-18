from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.schemas import (
    CodeRunRequest,
    CodeRunResponse,
    CodeTestResult,
    RunnerCapabilitiesResponse,
    RunnerCapability,
    RunnerLanguage,
)

MAX_OUTPUT_BYTES = 32_768
EXEC_TIMEOUT_SECONDS = 5.0
RUST_COMPILE_TIMEOUT_SECONDS = 12.0
MSVC_PROBE_TIMEOUT_SECONDS = 15.0
VSWHERE_TIMEOUT_SECONDS = 5.0
RUST_LINKER_MISSING_HINT = (
    "rustc encontrado, mas linker MSVC ausente "
    "(instale Visual Studio C++ Build Tools ou toolchain GNU)"
)

_MSVC_ENV_UPPER_KEYS = (
    "PATH",
    "LIB",
    "INCLUDE",
    "LIBPATH",
    "WINDOWSSDKDIR",
    "WINDOWSSDKVERSION",
    "UCRTVERSION",
    "VCTOOLSINSTALLDIR",
)
_MSVC_ENV_ALIASES = {
    "WINDOWSSDKDIR": "WindowsSdkDir",
    "WINDOWSSDKVERSION": "WindowsSDKVersion",
    "UCRTVERSION": "UCRTVersion",
    "VCTOOLSINSTALLDIR": "VCToolsInstallDir",
}
_NT_ALLOWED_ENV_KEYS = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT")


def _find_vcvars64_bat() -> Path | None:
    candidates: list[Path] = []
    program_files_x86 = Path(
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    )
    vswhere = program_files_x86 / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if vswhere.is_file():
        try:
            proc = subprocess.run(
                [
                    str(vswhere),
                    "-latest",
                    "-products",
                    "*",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property",
                    "installationPath",
                ],
                capture_output=True,
                env=_sanitized_env(),
                timeout=VSWHERE_TIMEOUT_SECONDS,
                check=False,
            )
            out = (proc.stdout or b"").decode("utf-8", errors="replace")
            for line in out.splitlines():
                install_path = line.strip()
                if install_path:
                    candidates.append(
                        Path(install_path)
                        / "VC"
                        / "Auxiliary"
                        / "Build"
                        / "vcvars64.bat"
                    )
        except Exception:
            pass

    roots = (
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    )
    for root in roots:
        try:
            pattern = "Microsoft Visual Studio/*/*/VC/Auxiliary/Build/vcvars64.bat"
            candidates.extend(sorted(Path(root).glob(pattern), reverse=True))
        except Exception:
            continue

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=1)
def _resolve_windows_msvc_env() -> dict[str, str]:
    """Return the safe MSVC build env (PATH/LIB/INCLUDE/...) or an empty dict.

    Resolution is expensive (spawns ``vcvars64.bat``), so it runs at most once per
    process and only exposes whitelisted compiler/linker variables.
    """
    if os.name != "nt":
        return {}
    bat = _find_vcvars64_bat()
    if bat is None:
        return {}
    try:
        proc = subprocess.run(
            [
                "cmd.exe",
                "/d",
                "/c",
                "call",
                str(bat),
                ">nul",
                "2>&1",
                "&&",
                "set",
            ],
            capture_output=True,
            env=_sanitized_env(),
            timeout=MSVC_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except Exception:
        return {}
    raw = (proc.stdout or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0 or not raw:
        return {}

    upper: dict[str, str] = {}
    for line in raw.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().upper()
        if key in _MSVC_ENV_UPPER_KEYS:
            upper[key] = value

    resolved: dict[str, str] = {}
    for key in ("PATH", "LIB", "INCLUDE", "LIBPATH"):
        value = upper.get(key)
        if value:
            resolved[key] = value
    for upper_key, canonical in _MSVC_ENV_ALIASES.items():
        value = upper.get(upper_key)
        if value:
            resolved[canonical] = value
    if not resolved.get("PATH") and not (
        resolved.get("LIB") and resolved.get("INCLUDE")
    ):
        return {}
    return resolved


def _needs_windows_msvc_env(env: dict[str, str]) -> bool:
    if not env.get("LIB") or not env.get("INCLUDE"):
        return True
    return shutil.which("link.exe", path=env.get("PATH", "")) is None


def _sanitized_env(language: RunnerLanguage | None = None) -> dict[str, str]:
    """Return a minimal environment without user tokens, API keys, or secrets.

    For Windows Rust compiles only, whitelisted MSVC linker variables
    (PATH/LIB/INCLUDE/LIBPATH/SDK vars) are injected so ``rustc`` can find
    ``link.exe`` without running user code with those variables.
    """
    if os.name == "nt":
        env = {k: os.environ[k] for k in _NT_ALLOWED_ENV_KEYS if k in os.environ}
        if "PATH" not in env:
            env["PATH"] = ""
        if language == "rust" and _needs_windows_msvc_env(env):
            msvc_env = _resolve_windows_msvc_env()
            if msvc_env:
                msvc_path = msvc_env.get("PATH", "")
                if msvc_path:
                    env["PATH"] = (
                        f"{msvc_path};{env['PATH']}" if env["PATH"] else msvc_path
                    )
                for key, value in msvc_env.items():
                    if key != "PATH":
                        env.setdefault(key, value)
        return env
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
    }


def _resolve_runtime(language: RunnerLanguage) -> str | None:
    if language == "python":
        return sys.executable or shutil.which("python") or shutil.which("python3")
    if language == "javascript":
        return shutil.which("node")
    if language == "rust":
        return shutil.which("rustc")
    return None


def _probe_version(executable: str) -> str | None:
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            env=_sanitized_env(),
            timeout=2.0,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or b"").decode("utf-8", errors="replace").strip()
        return raw.splitlines()[0][:120] if raw else None
    except Exception:
        return None


@lru_cache(maxsize=4)
def _rust_liveness_ok(executable: str) -> bool:
    """Compile a tiny Rust program once to prove the linker works."""
    if not executable:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="extudos_rust_probe_") as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "probe.rs"
            src.write_text("fn main() {}\n", encoding="utf-8")
            bin_name = "probe.exe" if os.name == "nt" else "probe"
            bin_path = tmp_path / bin_name
            try:
                proc = subprocess.run(
                    [executable, str(src), "-o", str(bin_path)],
                    cwd=str(tmp_path),
                    env=_sanitized_env("rust"),
                    capture_output=True,
                    timeout=RUST_COMPILE_TIMEOUT_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return False
            return proc.returncode == 0 and bin_path.exists()
    except Exception:
        return False


@lru_cache(maxsize=1)
def _detect_runner_capabilities_cached() -> RunnerCapabilitiesResponse:
    caps: list[RunnerCapability] = []
    for lang in ("python", "javascript", "rust"):
        exe = _resolve_runtime(lang)  # type: ignore[arg-type]
        version = _probe_version(exe) if exe else None
        available = bool(exe)
        if lang == "rust" and available and exe:
            if not _rust_liveness_ok(exe):
                available = False
                if os.name == "nt" and not _resolve_windows_msvc_env():
                    hint = RUST_LINKER_MISSING_HINT
                else:
                    hint = "compilação de teste falhou; verifique o linker/toolchain Rust"
                version = f"{version} — {hint}" if version else hint
        caps.append(
            RunnerCapability(
                language=lang,  # type: ignore[arg-type]
                available=available,
                executable=exe,
                version=version,
            )
        )
    return RunnerCapabilitiesResponse(
        capabilities=caps,
        sandbox_mode="isolated_subprocess_tempdir",
    )


def detect_runner_capabilities() -> RunnerCapabilitiesResponse:
    return _detect_runner_capabilities_cached().model_copy(deep=True)


def clear_runner_cache() -> None:
    """Clear cached capability/liveness/MSVC probes (used by tests)."""
    for fn in (
        _resolve_windows_msvc_env,
        _rust_liveness_ok,
        _detect_runner_capabilities_cached,
    ):
        clear = getattr(fn, "cache_clear", None)
        if callable(clear):
            clear()


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                env=_sanitized_env(),
                timeout=1.5,
                check=False,
            )
        proc.kill()
    except Exception:
        pass


def _read_stream_capped(stream: Any, bucket: bytearray, limit: int = MAX_OUTPUT_BYTES) -> None:
    """Read stream incrementally, buffering at most `limit` bytes in RAM and draining excess."""
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            remaining = limit - len(bucket)
            if remaining > 0:
                bucket.extend(chunk[:remaining])
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _decode_capped(data: bytes | bytearray | None) -> str:
    if not data:
        return ""
    if len(data) > MAX_OUTPUT_BYTES:
        data = data[:MAX_OUTPUT_BYTES]
    return bytes(data).decode("utf-8", errors="replace")


def _run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    stdin_data: str = "",
    timeout_seconds: float = EXEC_TIMEOUT_SECONDS,
    env: dict[str, str] | None = None,
) -> tuple[int | None, str, str, bool]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env if env is not None else _sanitized_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out_buf = bytearray()
    err_buf = bytearray()
    t_out = threading.Thread(target=_read_stream_capped, args=(proc.stdout, out_buf), daemon=True)
    t_err = threading.Thread(target=_read_stream_capped, args=(proc.stderr, err_buf), daemon=True)
    t_out.start()
    t_err.start()

    try:
        if proc.stdin is not None:
            try:
                if stdin_data:
                    proc.stdin.write(stdin_data.encode("utf-8"))
                proc.stdin.close()
            except Exception:
                pass
        proc.wait(timeout=timeout_seconds)
        t_out.join(timeout=0.5)
        t_err.join(timeout=0.5)
        return proc.returncode, _decode_capped(out_buf), _decode_capped(err_buf), False
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=0.5)
        except Exception:
            pass
        t_out.join(timeout=0.3)
        t_err.join(timeout=0.3)
        return None, _decode_capped(out_buf), _decode_capped(err_buf), True


def run_code_sandbox(req: CodeRunRequest) -> CodeRunResponse:
    exe = _resolve_runtime(req.language)
    if not exe:
        return CodeRunResponse(
            executed=False,
            language=req.language,
            error="Runtime nao disponivel localmente — use a analise estatica do tutor.",
        )

    started = time.perf_counter()
    tmp_dir_obj = tempfile.TemporaryDirectory(prefix="extudos_run_")
    tmp_path = Path(tmp_dir_obj.name)
    try:
        exec_cmd: list[str]
        if req.language == "python":
            src = tmp_path / "main.py"
            src.write_text(req.code, encoding="utf-8")
            exec_cmd = [exe, "-I", str(src)]
        elif req.language == "javascript":
            src = tmp_path / "main.js"
            src.write_text(req.code, encoding="utf-8")
            exec_cmd = [exe, str(src)]
        else:
            src = tmp_path / "main.rs"
            src.write_text(req.code, encoding="utf-8")
            bin_name = "main.exe" if os.name == "nt" else "main"
            bin_path = tmp_path / bin_name
            c_code, c_out, c_err, c_to = _run_subprocess(
                [exe, str(src), "-o", str(bin_path)],
                cwd=tmp_path,
                timeout_seconds=RUST_COMPILE_TIMEOUT_SECONDS,
                env=_sanitized_env("rust"),
            )
            if c_to or c_code != 0 or not bin_path.exists():
                duration_ms = int((time.perf_counter() - started) * 1000)
                return CodeRunResponse(
                    executed=True,
                    language=req.language,
                    passed_all=False if req.tests else None,
                    stdout=c_out,
                    stderr=c_err,
                    exit_code=c_code,
                    timed_out=c_to,
                    duration_ms=duration_ms,
                )
            exec_cmd = [str(bin_path)]

        if req.tests:
            results: list[CodeTestResult] = []
            for idx, tc in enumerate(req.tests, start=1):
                code, out, err, timed_out = _run_subprocess(
                    exec_cmd,
                    cwd=tmp_path,
                    stdin_data=tc.stdin,
                    timeout_seconds=EXEC_TIMEOUT_SECONDS,
                )
                passed = (not timed_out) and (code == 0) and (out.strip() == tc.expected_stdout.strip())
                results.append(
                    CodeTestResult(
                        name=tc.name or f"Teste {idx}",
                        passed=passed,
                        stdout=out,
                        stderr=err,
                        expected_stdout=tc.expected_stdout,
                        timed_out=timed_out,
                    )
                )
            duration_ms = int((time.perf_counter() - started) * 1000)
            passed_all = all(r.passed for r in results)
            first_fail = next((r for r in results if not r.passed), results[0])
            return CodeRunResponse(
                executed=True,
                language=req.language,
                passed_all=passed_all,
                stdout=first_fail.stdout,
                stderr=first_fail.stderr,
                exit_code=0 if passed_all else 1,
                timed_out=any(r.timed_out for r in results),
                duration_ms=duration_ms,
                test_results=results,
            )

        code, out, err, timed_out = _run_subprocess(
            exec_cmd,
            cwd=tmp_path,
            stdin_data=req.stdin,
            timeout_seconds=EXEC_TIMEOUT_SECONDS,
        )
        duration_ms = int((time.perf_counter() - started) * 1000)
        return CodeRunResponse(
            executed=True,
            language=req.language,
            passed_all=None,
            stdout=out,
            stderr=err,
            exit_code=code,
            timed_out=timed_out,
            duration_ms=duration_ms,
        )
    finally:
        try:
            tmp_dir_obj.cleanup()
        except Exception:
            shutil.rmtree(tmp_path, ignore_errors=True)
