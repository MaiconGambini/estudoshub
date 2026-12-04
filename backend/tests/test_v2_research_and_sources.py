from __future__ import annotations

import sys
import types
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas import SourceRecord, StudyCreateRequest, TutorConfig
from app.services.prompt_builder import build_prompts
from app.services.source_ingestor import (
    extract_youtube_video_id,
    ingest_local_source,
    ingest_youtube_source,
    select_relevant_source_excerpts,
)
from app.services.storage import StorageService
from app.services.web_research import parse_duckduckgo_html, search_web_sources, validate_public_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8000",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/",
    ],
)
def test_ssrf_guard_blocks_private_and_local_urls(bad_url: str) -> None:
    with pytest.raises(ValueError):
        validate_public_url(bad_url)


@pytest.mark.parametrize(
    ("url", "expected_id"),
    [
        ("https://www.youtube.com/watch?v=iKwPaB5TUdI", "iKwPaB5TUdI"),
        ("https://youtu.be/nfTDljFG2g0?t=42", "nfTDljFG2g0"),
        ("https://www.youtube.com/shorts/abcDEF12345", "abcDEF12345"),
        ("https://www.youtube.com/embed/xyz12345678", "xyz12345678"),
        ("https://m.youtube.com/live/qweRTY98765", "qweRTY98765"),
    ],
)
def test_extract_youtube_video_id_all_formats(url: str, expected_id: str) -> None:
    assert extract_youtube_video_id(url) == expected_id


@pytest.mark.asyncio
async def test_ingest_youtube_source_with_mock_api_and_missing_captions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Snippet:
        def __init__(self, start: float, text: str) -> None:
            self.start = start
            self.text = text

    class _Fetched(list):
        language_code = "en"

    class _FakeYouTubeTranscriptApi:
        def fetch(self, video_id: str, languages=None):
            if video_id == "noCaptions1":
                raise RuntimeError("TranscriptsDisabled")
            res = _Fetched([_Snippet(5.0, "Hello everyone"), _Snippet(65.0, "Welcome to English class")])
            return res

    fake_mod = types.ModuleType("youtube_transcript_api")
    fake_mod.YouTubeTranscriptApi = _FakeYouTubeTranscriptApi  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", fake_mod)

    # Mock oEmbed HTTP call
    async def _fake_get(self, url, **kwargs):
        return httpx.Response(200, json={"title": "English Meetings 101"})

    monkeypatch.setattr(httpx.AsyncClient, "get", _fake_get)

    ingested = await ingest_youtube_source("https://youtu.be/iKwPaB5TUdI")
    assert ingested["kind"] == "youtube"
    assert ingested["title"] == "English Meetings 101"
    assert "[00:05] Hello everyone" in ingested["text"]
    assert "[01:05] Welcome to English class" in ingested["text"]

    with pytest.raises(ValueError, match="não possui transcrição"):
        await ingest_youtube_source("https://www.youtube.com/watch?v=noCaptions1")


def test_parse_duckduckgo_html_and_unwrap_redirect() -> None:
    sample_html = """
    <html><body>
      <div class="result">
        <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fcefr-guide">CEFR Guide</a>
        <a class="result__snippet">Official CEFR B1 to B2 progression guide.</a>
      </div>
      <div class="result">
        <a class="result__a" href="http://127.0.0.1:9000/secret">Localhost leak</a>
        <a class="result__snippet">Should be blocked by SSRF guard.</a>
      </div>
    </body></html>
    """
    # Bypass DNS lookup for example.org in offline unit test
    import app.services.web_research as wr

    orig_validate = wr.validate_public_url

    def _safe_test_validate(url: str) -> str:
        if "example.org" in url:
            return url
        return orig_validate(url)

    wr.validate_public_url = _safe_test_validate  # type: ignore[assignment]
    try:
        items = parse_duckduckgo_html(sample_html, max_results=4)
    finally:
        wr.validate_public_url = orig_validate  # type: ignore[assignment]

    assert len(items) == 1
    assert items[0]["title"] == "CEFR Guide"
    assert items[0]["url"] == "https://example.org/cefr-guide"
    assert "B1 to B2" in items[0]["snippet"]


@pytest.mark.asyncio
async def test_search_web_sources_honest_failure_on_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _boom(*args, **kwargs):
        raise httpx.ConnectError("Network unreachable")

    monkeypatch.setattr(httpx.AsyncClient, "post", _boom)
    monkeypatch.setattr(httpx.AsyncClient, "get", _boom)

    items, err = await search_web_sources("cefr english b1", max_results=3)
    assert items == []
    assert err is not None and len(err) > 0


def test_prompt_builder_languages_domain_no_code_bias_and_cites_sources(tmp_path: Path) -> None:
    storage = StorageService(data_dir=tmp_path / "data")
    study = storage.create_study(
        StudyCreateRequest(
            title="Inglês para Reuniões",
            kind="free_topic",
            topic_description="Conversação B1 para B2",
            domain_profile="languages",
            research_mode="web_research",
        )
    )
    src = SourceRecord(
        id="src_yt1",
        kind="youtube",
        title="Business English Phrases",
        url="https://www.youtube.com/watch?v=iKwPaB5TUdI",
        language="en",
        excerpt="[00:10] Let's circle back on this topic.",
        char_count=42,
        fetched_at="2026-12-03T10:00:00Z",
    )
    sources_ctx = select_relevant_source_excerpts(
        [(src.model_dump(), "[00:10] Let's circle back on this topic.")],
        query="circle back meetings",
    )
    prompts = build_prompts(
        config=TutorConfig(),
        study=study,
        user_message="",
        snippet_ids=["roleplay"],
        sources_context=sources_ctx,
        sources_list=[src],
        action="start_session",
    )
    assert "Idiomas" in prompts.system_prompt
    assert "repositório/código" not in prompts.system_prompt
    assert "projeto/código" not in prompts.user_prompt
    assert "[F1]" in prompts.system_prompt
    assert "Business English Phrases" in prompts.system_prompt
    assert "Simular diálogo" in prompts.user_prompt


def test_v2_api_routes_domains_steps_graph_sources_and_research(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXTUDOS_DATA_DIR", str(tmp_path / "data"))
    client = TestClient(app)

    # 1. Domains & Suggest
    doms = client.get("/api/domains")
    assert doms.status_code == 200
    assert len(doms.json()["domains"]) == 5

    sugg = client.post(
        "/api/domains/suggest",
        json={"title": "Inglês para trabalho", "topic_description": "CEFR B1", "kind": "free_topic"},
    )
    assert sugg.status_code == 200
    assert sugg.json()["suggested"] == "languages"

    # 2. Create study with roadmap via PUT /roadmap
    created = client.post(
        "/api/studies",
        json={
            "title": "Inglês Técnico",
            "kind": "free_topic",
            "domain_profile": "languages",
            "research_mode": "model_only",
        },
    )
    assert created.status_code == 200
    slug = created.json()["slug"]

    client.put(
        f"/api/studies/{slug}/roadmap",
        json={"content": "- [ ] `01-small-talk` | 01 · Small Talk em Reuniões\n- [ ] `02-negotiation` | 02 · Negociação\n"},
    )

    # 3. Step notebook GET / PUT
    step_get = client.get(f"/api/studies/{slug}/steps/01-small-talk")
    assert step_get.status_code == 200
    assert "## Conceitos Aprendidos" in step_get.json()["content_md"]

    step_put = client.put(
        f"/api/studies/{slug}/steps/01-small-talk",
        json={"content": "# Passo 01\n## Conceitos Aprendidos\n- Icebreakers\n"},
    )
    assert step_put.status_code == 200
    assert "Icebreakers" in step_put.json()["content_md"]

    # 4. Knowledge Graph
    graph = client.get(f"/api/studies/{slug}/graph")
    assert graph.status_code == 200
    assert len(graph.json()["nodes"]) >= 2

    # 5. Sources: local file + SSRF block + DELETE
    local_doc = tmp_path / "vocab.txt"
    local_doc.write_text("circle back: retomar assunto depois", encoding="utf-8")

    add_local = client.post(
        f"/api/studies/{slug}/sources",
        json={"kind": "local_file", "local_path": str(local_doc)},
    )
    assert add_local.status_code == 200
    src_id = add_local.json()["source"]["id"]

    add_ssrf = client.post(
        f"/api/studies/{slug}/sources",
        json={"kind": "url", "url": "http://127.0.0.1:8000/api/health"},
    )
    assert add_ssrf.status_code == 400

    listed = client.get(f"/api/studies/{slug}/sources")
    assert listed.status_code == 200
    assert len(listed.json()["sources"]) == 1

    deleted = client.delete(f"/api/studies/{slug}/sources/{src_id}")
    assert deleted.status_code == 200
    assert len(client.get(f"/api/studies/{slug}/sources").json()["sources"]) == 0

    # 6. Research endpoint (mocked web_research)
    import app.main as main_mod

    async def _fake_search(query: str, max_results: int = 4):
        return (
            [
                {
                    "title": "Cambridge English B2",
                    "url": "https://www.cambridgeenglish.org/exams-and-tests/first/",
                    "snippet": "B2 First qualification overview.",
                    "fetched_at": "2026-12-03T10:00:00Z",
                }
            ],
            None,
        )

    monkeypatch.setattr(main_mod, "search_web_sources", _fake_search)
    res_resp = client.post(f"/api/studies/{slug}/research", json={"query": "cambridge b2", "max_results": 2})
    assert res_resp.status_code == 200
    assert res_resp.json()["ok"] is True
    assert len(res_resp.json()["sources"]) == 1
