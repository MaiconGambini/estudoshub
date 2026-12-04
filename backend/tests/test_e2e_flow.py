from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app

def _make_readonly_git_repo(base: Path) -> Path:
    repo = base / "sample-ai-repo"
    phases = repo / "phases"
    phases.mkdir(parents=True)
    (repo / "README.md").write_text("# Sample AI Curriculum\n", encoding="utf-8")
    names = [
        "00-setup-and-tooling",
        "01-math-foundations",
        "02-ml-fundamentals",
        "03-deep-learning-core",
        "04-computer-vision",
        "05-nlp-foundations",
        "06-speech-and-audio",
        "07-transformers-deep-dive",
        "08-generative-ai",
        "09-reinforcement-learning",
        "10-llms-from-scratch",
        "11-llm-engineering",
        "12-multimodal",
        "13-tool-use",
        "14-agents",
        "15-evals",
        "16-serving",
        "17-infra",
        "18-safety",
        "19-capstone-projects",
    ]
    for name in names:
        d = phases / name
        d.mkdir()
        (d / "README.md").write_text(f"# {name}\n\nConteúdo da fase {name}.\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    return repo

QUIZ_RESPONSE = (
    "Vamos entender Scaled Dot-Product Attention.\n\n"
    ":::quiz\n"
    "question: Por que dividimos o produto escalar QK^T por sqrt(d_k)?\n"
    "options:\n"
    "  - A: Para acelerar a multiplicacao de matrizes na GPU\n"
    "  - B: Para evitar que o softmax sature em regioes de gradiente quase nulo\n"
    "  - C: Para garantir que os pesos fiquem negativos\n"
    "answer: B\n"
    "explanation: Quando d_k e grande, a variancia cresce e empurra o softmax para extremos.\n"
    "nudge: Pense no comportamento de exp(x) para valores grandes.\n"
    ":::"
)


@dataclass(frozen=True)
class _ControlledEvent:
    type: str
    text: str = ""
    stage: str | None = None
    meta: dict | None = None


@dataclass(frozen=True)
class _ControlledStatus:
    provider: str
    label: str
    available: bool = True
    executable: str | None = "controlled.exe"
    reason: str | None = None
    models: list = field(default_factory=list)


class _ControlledAdapter:
    def __init__(self, provider_id: str = "claude") -> None:
        self.provider_id = provider_id
        self.label = provider_id.capitalize()

    def status(self) -> _ControlledStatus:
        return _ControlledStatus(provider=self.provider_id, label=self.label)

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: str = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 180.0,
    ) -> AsyncIterator[_ControlledEvent]:
        if "[SIDE-CHAT" in system_prompt or "duvida paralela" in user_prompt.lower():
            yield _ControlledEvent(type="token", text="Side-chat: d_k é a dimensão das chaves.")
            yield _ControlledEvent(type="done")
            return

        yield _ControlledEvent(type="stage", stage="practicing")
        mid = len(QUIZ_RESPONSE) // 2
        yield _ControlledEvent(type="token", text=QUIZ_RESPONSE[:mid])
        yield _ControlledEvent(type="token", text=QUIZ_RESPONSE[mid:])
        yield _ControlledEvent(type="done", stage="practicing")


class _ControlledRegistry:
    def list_statuses(self) -> list[_ControlledStatus]:
        return [_ControlledStatus(provider="claude", label="Claude")]

    def get(self, provider: str) -> _ControlledAdapter:
        return _ControlledAdapter(provider)


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_json = "{}"
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_json = line[len("data: ") :].strip()
        events.append((event_name, json.loads(data_json)))
    return events


def _git_porcelain(repo_path: Path) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_path), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout


def test_e2e_full_flow_with_real_repo_readonly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sample_repo = _make_readonly_git_repo(tmp_path)
    before_git_status = _git_porcelain(sample_repo)

    data_dir = tmp_path / "extudos_data"
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(data_dir))
    client = TestClient(app)

    # 1. Health & real AdapterRegistry providers
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"ok": True, "version": "1.0.0"}

    providers_resp = client.get("/api/providers")
    assert providers_resp.status_code == 200
    provider_ids = [p["provider"] for p in providers_resp.json()["providers"]]
    assert provider_ids == ["claude", "codex", "opencode", "antigravity"]

    # 2. Import synthetic 20-phase repo as local_repo (00-19)
    created = client.post(
        "/api/studies",
        json={
            "title": "AI Engineering From Scratch",
            "kind": "local_repo",
            "source_path": str(sample_repo),
        },
    )
    assert created.status_code == 200
    study = created.json()
    slug = study["slug"]
    assert len(study["roadmap_items"]) == 20
    phase_ids = [item["id"] for item in study["roadmap_items"]]
    assert phase_ids[0].startswith("00-")
    assert any(pid == "07-transformers-deep-dive" for pid in phase_ids)
    assert phase_ids[-1].startswith("19-")

    # 3. Read real file from Phase 07 + block path traversal
    phase7_file = client.get(f"/api/studies/{slug}/files/phases/07-transformers-deep-dive/README.md")
    assert phase7_file.status_code == 200
    assert len(phase7_file.json()["content"].strip()) > 0

    traversal = client.get(f"/api/studies/{slug}/files/..%2F..%2FWindows%2Fwin.ini")
    assert traversal.status_code in (400, 403)

    # 4. Prompt preview deterministic change with Tutor Profile levers + snippets
    prev_default = client.post(
        "/api/prompt/preview",
        json={
            "study_slug": slug,
            "active_item_id": "07-transformers-deep-dive",
            "active_file": "phases/07-transformers-deep-dive/README.md",
            "snippet_ids": [],
            "config_override": None,
            "user_message": "Me explica Scaled Dot-Product Attention",
            "thinking_draft": "",
        },
    ).json()

    prev_modified = client.post(
        "/api/prompt/preview",
        json={
            "study_slug": slug,
            "active_item_id": "07-transformers-deep-dive",
            "active_file": "phases/07-transformers-deep-dive/README.md",
            "snippet_ids": ["analogy", "code"],
            "config_override": {
                "language": "pt-BR",
                "explanation_style": "socratic",
                "voice_tone": "demanding",
                "pace": "predict_teach_check",
                "qa_format": "feynman",
            },
            "user_message": "Me explica Scaled Dot-Product Attention",
            "thinking_draft": "Acho que divide por sqrt(d_k) pela variancia.",
        },
    ).json()

    assert prev_default["system_prompt"] != prev_modified["system_prompt"]
    assert prev_default["user_prompt"] != prev_modified["user_prompt"]
    assert "analogia" in prev_modified["user_prompt"].lower()
    assert "código" in prev_modified["user_prompt"].lower() or "codigo" in prev_modified["user_prompt"].lower()

    # 5. Stream main chat (with :::quiz) and side-chat using controlled adapter
    monkeypatch.setattr(main, "get_registry", lambda: _ControlledRegistry())

    stream_resp = client.post(
        f"/api/studies/{slug}/sessions/default/stream",
        json={
            "message": "Me explica Scaled Dot-Product Attention",
            "thinking_draft": "",
            "snippet_ids": ["analogy"],
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "07-transformers-deep-dive",
            "active_file": "phases/07-transformers-deep-dive/README.md",
            "action": "chat",
        },
    )
    assert stream_resp.status_code == 200
    sse_events = _parse_sse_events(stream_resp.text)
    event_types = [ev[0] for ev in sse_events]
    assert "token" in event_types
    assert event_types[-1] == "done"
    assert ":::quiz" in sse_events[-1][1]["full_text"]

    side_resp = client.post(
        f"/api/studies/{slug}/sessions/default/side-chat/stream",
        json={
            "message": "Duvida paralela: o que e d_k?",
            "provider": "claude",
            "model": "claude-sonnet-5-5",
            "effort": "low",
            "quoted_context": "QK^T / sqrt(d_k)",
        },
    )
    assert side_resp.status_code == 200
    side_events = _parse_sse_events(side_resp.text)
    assert side_events[-1][0] == "done"

    session_data = client.get(f"/api/studies/{slug}/sessions/default").json()
    assert len(session_data["messages"]) == 2
    assert ":::quiz" in session_data["messages"][1]["content"]
    assert len(session_data["side_messages"]) == 2

    # 6. Roadmap patch + memory/observe
    patched = client.patch(
        f"/api/studies/{slug}/roadmap/07-transformers-deep-dive",
        json={"status": "practicing", "active": True},
    )
    assert patched.status_code == 200
    phase7_item = next(i for i in patched.json()["roadmap_items"] if i["id"] == "07-transformers-deep-dive")
    assert phase7_item["status"] == "practicing"

    observed = client.post(f"/api/studies/{slug}/memory/observe")
    assert observed.status_code == 200
    obs_json = observed.json()
    assert "memory_md" in obs_json and "notes_md" in obs_json
    assert len(obs_json["memory_md"].strip()) > 0

    # 7. Obsidian sync: empty path -> synced=False; valid temp dir -> synced=True + YAML frontmatter
    sync_empty = client.post(f"/api/studies/{slug}/obsidian-sync")
    assert sync_empty.status_code == 200
    assert sync_empty.json()["synced"] is False

    vault_dir = tmp_path / "obsidian_vault"
    vault_dir.mkdir(parents=True)
    cfg = client.get("/api/config").json()
    cfg["obsidian_vault_path"] = str(vault_dir)
    assert client.put("/api/config", json=cfg).status_code == 200

    sync_ok = client.post(f"/api/studies/{slug}/obsidian-sync")
    assert sync_ok.status_code == 200
    sync_payload = sync_ok.json()
    assert sync_payload["synced"] is True
    target_dir = Path(sync_payload["target_dir"])
    for md_name in ("roadmap.md", "memory.md", "notes.md"):
        md_file = target_dir / md_name
        assert md_file.exists()
        content = md_file.read_text(encoding="utf-8")
        assert content.startswith("---\n")

    # 8. External repo MUST remain completely untouched
    after_git_status = _git_porcelain(sample_repo)
    assert before_git_status == after_git_status
