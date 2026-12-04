from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator

from fastapi.testclient import TestClient

from app import main
from app.main import app


@dataclass(frozen=True)
class _FakeEvent:
    type: str
    text: str = ""
    stage: str | None = None
    meta: dict | None = None


@dataclass(frozen=True)
class _FakeStatus:
    provider: str
    label: str
    available: bool = True
    executable: str | None = "fake.exe"
    reason: str | None = None
    models: list = field(default_factory=list)


class _FakeAdapter:
    provider_id = "claude"
    label = "Claude"

    def status(self) -> _FakeStatus:
        return _FakeStatus(provider="claude", label="Claude")

    async def stream_turn(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        effort: str = "medium",
        cwd: str | None = None,
        timeout_seconds: float = 180.0,
    ) -> AsyncIterator[_FakeEvent]:
        yield _FakeEvent(type="stage", stage="explaining")
        yield _FakeEvent(type="token", text="Olá ")
        yield _FakeEvent(type="token", text="aluno!")
        yield _FakeEvent(type="done")


class _FakeRegistry:
    def list_statuses(self) -> list[_FakeStatus]:
        return [_FakeStatus(provider="claude", label="Claude")]

    def get(self, provider: str) -> _FakeAdapter:
        return _FakeAdapter()


def test_api_end_to_end_core_routes_and_sse(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    repo_dir = tmp_path / "sample_repo"
    (repo_dir / "phases" / "01-intro").mkdir(parents=True)
    (repo_dir / "phases" / "01-intro" / "README.md").write_text("# Intro Phase", encoding="utf-8")

    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(main, "get_registry", lambda: _FakeRegistry())

    client = TestClient(app)

    # Health & providers
    assert client.get("/api/health").json() == {"ok": True, "version": "1.0.0"}
    prov = client.get("/api/providers").json()
    assert prov["providers"][0]["provider"] == "claude"

    # Config GET / PUT
    cfg = client.get("/api/config").json()
    assert cfg["language"] == "pt-BR"
    cfg["voice_tone"] = "objective"
    assert client.put("/api/config", json=cfg).json()["voice_tone"] == "objective"

    # Studies CRUD + read-only file + traversal block
    created = client.post(
        "/api/studies",
        json={"title": "Sample Repo", "kind": "local_repo", "source_path": str(repo_dir)},
    )
    assert created.status_code == 200
    slug = created.json()["slug"]
    assert len(client.get("/api/studies").json()["studies"]) == 1

    file_resp = client.get(f"/api/studies/{slug}/files/phases/01-intro/README.md")
    assert file_resp.status_code == 200
    assert "Intro Phase" in file_resp.json()["content"]

    trav_resp = client.get(f"/api/studies/{slug}/files/..%2F..%2Fsecret.txt")
    assert trav_resp.status_code in (403, 404)

    # Roadmap, memory, notes, obsidian-sync, memory/observe
    assert client.patch(
        f"/api/studies/{slug}/roadmap/01-intro", json={"status": "practicing"}
    ).json()["roadmap_items"][0]["status"] == "practicing"
    assert client.put(f"/api/studies/{slug}/memory", json={"content": "# Mem\n- ok"}).json()["memory_md"] == "# Mem\n- ok"
    assert client.put(f"/api/studies/{slug}/notes", json={"content": "# Notas\n- n1"}).json()["notes_md"] == "# Notas\n- n1"

    obs_sync = client.post(f"/api/studies/{slug}/obsidian-sync").json()
    assert obs_sync["synced"] is False
    assert obs_sync["reason"] == "obsidian_vault_path_not_configured"

    obs_mem = client.post(f"/api/studies/{slug}/memory/observe").json()
    assert "memory_md" in obs_mem

    # Prompt preview
    prev = client.post(
        "/api/prompt/preview",
        json={
            "study_slug": slug,
            "active_item_id": "01-intro",
            "active_file": "phases/01-intro/README.md",
            "snippet_ids": ["analogy"],
            "user_message": "Explica",
        },
    ).json()
    assert "Intro Phase" in prev["system_prompt"]
    assert "[+ Analogia]" in prev["user_prompt"]

    # Main chat SSE stream
    with client.stream(
        "POST",
        f"/api/studies/{slug}/sessions/default/stream",
        json={
            "message": "Oi tutor",
            "thinking_draft": "Pensando...",
            "snippet_ids": ["analogy"],
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "active_item_id": "01-intro",
            "action": "chat",
        },
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
        assert "event: stage" in body
        assert "event: token" in body
        assert "event: done" in body
        assert "Olá aluno!" in body

    # Side-chat SSE stream
    with client.stream(
        "POST",
        f"/api/studies/{slug}/sessions/default/side-chat/stream",
        json={"message": "Dúvida rápida", "provider": "claude", "model": "claude-opus-5-5"},
    ) as resp:
        assert resp.status_code == 200
        sbody = "".join(resp.iter_text())
        assert "Olá aluno!" in sbody

    # Session persisted both user + assistant messages (including side-chat provider/model)
    sess = client.get(f"/api/studies/{slug}/sessions/default").json()
    assert len(sess["messages"]) == 2
    assert sess["messages"][0]["role"] == "user"
    assert sess["messages"][1]["content"] == "Olá aluno!"
    assert sess["ai_stage"] == "explaining"
    assert len(sess["side_messages"]) == 2
    assert sess["side_messages"][1]["provider"] == "claude"
    assert sess["side_messages"][1]["model"] == "claude-opus-5-5"

    # Invalid slug returns HTTP 400 (never 500)
    assert client.put("/api/studies/..bad/roadmap", json={"content": "# x"}).status_code == 400
    assert client.put("/api/studies/..bad/memory", json={"content": "# x"}).status_code == 400
    assert client.put("/api/studies/..bad/notes", json={"content": "# x"}).status_code == 400
    assert client.post("/api/studies/..bad/obsidian-sync").status_code == 400
    assert client.post("/api/studies/..bad/memory/observe").status_code == 400
    assert client.post("/api/prompt/preview", json={"study_slug": "..bad"}).status_code == 400

    # Delete study
    assert client.delete(f"/api/studies/{slug}").json() == {"ok": True}
