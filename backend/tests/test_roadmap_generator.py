from __future__ import annotations

import sys
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import main as app_main  # noqa: E402
from app.adapters.base import StreamEvent  # noqa: E402
from app.services.roadmap_generator import parse_ai_roadmap_lines  # noqa: E402
from app.schemas import RoadmapItem  # noqa: E402


class _FakeRoadmapAdapter:
    async def stream_turn(self, **kwargs) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(
            type="token",
            text=(
                "- [ ] 01 · Memória e Kernels CUDA\n"
                "- [ ] 02 · Tiling e Shared Memory\n"
                "- [ ] 03 · FlashAttention na Prática\n"
            ),
        )
        yield StreamEvent(type="done", text="ok")


class _FakeRegistry:
    def get(self, provider: str):
        return _FakeRoadmapAdapter()


def test_parse_ai_roadmap_lines_preserves_existing_files() -> None:
    existing = [
        RoadmapItem(
            id="07-transformers-deep-dive",
            title="07 · Transformers Deep Dive",
            files=["phases/07-transformers-deep-dive/README.md"],
        )
    ]
    raw = (
        "- [ ] 01 · Atenção e Transformers <!-- id: 07-transformers-deep-dive -->\n"
        "- [ ] 02 · KV Cache e Inferência\n"
    )
    items = parse_ai_roadmap_lines(raw, existing_items=existing)
    assert len(items) == 2
    assert items[0].id == "07-transformers-deep-dive"
    assert items[0].files == ["phases/07-transformers-deep-dive/README.md"]
    assert items[1].id == "02-kv-cache-e-inferencia"


def test_create_study_with_ai_roadmap_records_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(app_main, "get_registry", lambda: _FakeRegistry())

    client = TestClient(app_main.app)
    res = client.post(
        "/api/studies",
        json={
            "title": "CUDA para FlashAttention",
            "kind": "free_topic",
            "topic_description": "Entender kernels CUDA e tiling",
            "generate_roadmap_with_ai": True,
            "provider": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["roadmap_origin"] == "ai:claude/claude-opus-5-5"
    assert len(body["roadmap_items"]) == 3
    assert "CUDA" in body["roadmap_items"][0]["title"]
