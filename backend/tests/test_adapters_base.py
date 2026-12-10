from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.adapters import AdapterRegistry  # noqa: E402
from app.adapters.base import (  # noqa: E402
    CliExecutionError,
    _terminate_process,
    detect_ai_stage,
    resolve_executable,
    run_cli_lines,
)


def test_adapter_registry_lists_all_four_official_providers() -> None:
    registry = AdapterRegistry()
    statuses = registry.list_statuses()
    ids = [s.provider for s in statuses]
    assert ids == ["claude", "codex", "opencode", "antigravity"]
    assert registry.get("claude").provider_id == "claude"
    assert registry.get("codex").provider_id == "codex"
    assert registry.get("opencode").provider_id == "opencode"
    assert registry.get("antigravity").provider_id == "antigravity"

    with pytest.raises(KeyError):
        registry.get("unknown")  # type: ignore[arg-type]


def test_resolve_executable_finds_python() -> None:
    found = resolve_executable(["nonexistent_binary_xyz_123", sys.executable])
    assert found is not None


def test_detect_ai_stage_variants() -> None:
    assert detect_ai_stage("") is None
    assert detect_ai_stage(":::quiz\nquestion: x\n:::") == "practicing"
    assert detect_ai_stage(":::checkpoint\nprompt: x\n:::") == "practicing"
    assert detect_ai_stage(":::nudge\nDica\n:::") == "probing"
    assert detect_ai_stage("O que você já sabe sobre atenção?") == "probing"
    assert (
        detect_ai_stage(
            "Transformers usam self-attention para relacionar tokens.\n\nCada token projeta Q, K e V."
        )
        == "explaining"
    )


@pytest.mark.asyncio
async def test_run_cli_lines_handles_large_utf8_stdin_beyond_windows_32kb_limit() -> None:
    # 50KB exceeds Windows CreateProcess 32KB command-line limit; stdin must handle it cleanly.
    large_prompt = "Ação prática com acentuação 🚀 — " + ("x" * 50_000)
    script = (
        "import sys; "
        "data = sys.stdin.read(); "
        "print(f'LEN={len(data)}'); "
        "print('PREFIX=' + data[:12])"
    )
    lines: list[str] = []
    async for line in run_cli_lines(
        sys.executable,
        ["-c", script],
        stdin_text=large_prompt,
        timeout_seconds=10.0,
    ):
        lines.append(line)

    assert lines[0] == f"LEN={len(large_prompt)}"
    assert lines[1] == "PREFIX=Ação prática"


@pytest.mark.asyncio
async def test_run_cli_lines_timeout_kills_process_cleanly() -> None:
    script = "import time, sys; print('started', flush=True); time.sleep(20)"
    seen: list[str] = []
    with pytest.raises(asyncio.TimeoutError):
        async for line in run_cli_lines(
            sys.executable,
            ["-c", script],
            timeout_seconds=1.5,
        ):
            seen.append(line)
    assert seen == ["started"]


@pytest.mark.asyncio
async def test_run_cli_lines_timeout_during_large_stdin_write_m1() -> None:
    # Child sleeps without reading stdin; writing ~300KB fills pipe buffer and must respect deadline.
    large_unconsumed = "z" * 300_000
    script = "import time; time.sleep(20)"
    started = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        async for _ in run_cli_lines(
            sys.executable,
            ["-c", script],
            stdin_text=large_unconsumed,
            timeout_seconds=1.0,
        ):
            pass
    elapsed = time.monotonic() - started
    assert elapsed < 5.0


@pytest.mark.asyncio
async def test_run_cli_lines_reads_single_stdout_line_over_64kb_m2() -> None:
    # Single 100KB line exceeds asyncio StreamReader default 64KiB limit.
    script = "import sys; sys.stdout.write('A' * 102400 + '\\n'); sys.stdout.flush()"
    lines: list[str] = []
    async for line in run_cli_lines(
        sys.executable,
        ["-c", script],
        timeout_seconds=10.0,
    ):
        lines.append(line)
    assert len(lines) == 1
    assert len(lines[0]) == 102_400
    assert lines[0] == "A" * 102_400


@pytest.mark.skipif(os.name != "nt", reason="Windows process tree termination test")
@pytest.mark.asyncio
async def test_terminate_process_kills_windows_grandchild_tree_m3() -> None:
    child_script = (
        "import subprocess, sys, time; "
        "gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']); "
        "print(gc.pid, flush=True); "
        "time.sleep(20)"
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        child_script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stdout is not None
    pid_line = await asyncio.wait_for(proc.stdout.readline(), timeout=5.0)
    grandchild_pid = int(pid_line.decode("utf-8").strip())

    await _terminate_process(proc)

    check = subprocess.run(
        ["tasklist", "/FI", f"PID eq {grandchild_pid}", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert str(grandchild_pid) not in check.stdout


@pytest.mark.asyncio
async def test_run_cli_lines_nonzero_exit_raises_cli_execution_error() -> None:
    script = "import sys; sys.stderr.write('boom error'); sys.exit(2)"
    with pytest.raises(CliExecutionError) as exc_info:
        async for _ in run_cli_lines(sys.executable, ["-c", script], timeout_seconds=5.0):
            pass
    assert exc_info.value.returncode == 2
    assert "boom error" in exc_info.value.stderr



def test_antigravity_adapter_never_truncates_current_user_message_tail() -> None:
    from app.adapters.antigravity_adapter import AntigravityAdapter

    adapter = AntigravityAdapter()
    big_system = "SYSTEM_RULE " * 1500
    old_history = "## Histórico Recente desta Sessão\n" + ("MSG_ANTIGA " * 2500)
    tail = "\n\n## Mensagem do Aluno\nAcertei o quiz (marquei C: Move invalida s1)!"
    args, _ = adapter.build_command(
        system_prompt=big_system,
        user_prompt=old_history + tail,
        model="gemini-4-neon",
        effort="high",
        extra_dirs=["C:/tmp/attachments"],
    )
    print_arg = next(a for a in args if a.startswith("--print="))
    assert "Acertei o quiz (marquei C: Move invalida s1)!" in print_arg
    assert "--add-dir" in args
    assert "C:/tmp/attachments" in args


def test_image_attachment_upload_and_serve(tmp_path, monkeypatch) -> None:
    import base64
    from fastapi.testclient import TestClient
    from app import main as app_main
    from app.schemas import StudyCreateRequest
    from app.services.storage import StorageService

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    storage = StorageService()
    created = storage.create_study(StudyCreateRequest(title="Img Test", kind="free_topic"))

    # Minimal valid 1x1 PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc`\x00\x00"
        b"\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    b64 = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    client = TestClient(app_main.app)
    up = client.post(
        f"/api/studies/{created.slug}/attachments",
        json={"filename": "print.png", "mime_type": "image/png", "data_base64": b64},
    )
    assert up.status_code == 200, up.text
    att = up.json()
    assert att["id"].startswith("img_")
    assert att["url"].startswith(f"/api/studies/{created.slug}/attachments/")

    fetched = client.get(att["url"])
    assert fetched.status_code == 200
    assert fetched.content == png_bytes

    bad = client.get(f"/api/studies/{created.slug}/attachments/..%5Cstudy.json")
    assert bad.status_code in (400, 404)


@pytest.mark.asyncio
async def test_run_cli_lines_threaded_streams_immediately_without_64kb_stall() -> None:
    """First line must arrive well before EOF (regression for BufferedReader.read(65536) stall)."""
    from app.adapters.base import _run_cli_lines_threaded, build_cli_env

    script = (
        "import time; "
        "print('first-token', flush=True); "
        "time.sleep(1.5); "
        "print('second-token', flush=True)"
    )
    timestamps: list[tuple[str, float]] = []
    started = time.monotonic()
    async for line in _run_cli_lines_threaded(
        [sys.executable, "-c", script],
        env=build_cli_env(),
        stdin_text=None,
        cwd=None,
        timeout_seconds=8.0,
    ):
        timestamps.append((line, time.monotonic() - started))

    assert [t[0] for t in timestamps] == ["first-token", "second-token"]
    # First token must stream immediately (< 1.0s), NOT wait for second-token at 1.5s EOF
    assert timestamps[1][1] - timestamps[0][1] >= 1.0

