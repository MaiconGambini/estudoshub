from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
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


def _sanitized_env() -> dict[str, str]:
    """Return a minimal environment without user tokens, API keys, or secrets."""
    if os.name == "nt":
        allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT")
        env = {k: os.environ[k] for k in allowed if k in os.environ}
        if "PATH" not in env:
            env["PATH"] = ""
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


def detect_runner_capabilities() -> RunnerCapabilitiesResponse:
    caps: list[RunnerCapability] = []
    for lang in ("python", "javascript", "rust"):
        exe = _resolve_runtime(lang)  # type: ignore[arg-type]
        version = _probe_version(exe) if exe else None
        caps.append(
            RunnerCapability(
                language=lang,  # type: ignore[arg-type]
                available=bool(exe),
                executable=exe,
                version=version,
            )
        )
    return RunnerCapabilitiesResponse(
        capabilities=caps,
        sandbox_mode="isolated_subprocess_tempdir",
    )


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
) -> tuple[int | None, str, str, bool]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=_sanitized_env(),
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
