from __future__ import annotations

import asyncio
import html
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from app.services.web_research import sanitize_snippet, utc_now_iso, validate_public_url

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PREFERRED_YT_LANGS = ["pt", "pt-BR", "en", "en-US"]
_MAX_URL_TEXT_CHARS = 80_000


def _format_ts(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def extract_youtube_video_id(url: str) -> str:
    """Extract the 11-char YouTube video ID from watch, youtu.be, shorts, embed, or live URLs."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("URL do YouTube vazia.")
    if _YT_ID_RE.match(raw):
        return raw

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m."):
        host = host[2:]

    if host == "youtu.be":
        vid = parsed.path.strip("/").split("/")[0]
        if _YT_ID_RE.match(vid):
            return vid

    if host in {"youtube.com", "youtube-nocookie.com"}:
        if parsed.path == "/watch":
            qs = parse_qs(parsed.query)
            vid = (qs.get("v") or [""])[0]
            if _YT_ID_RE.match(vid):
                return vid
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
            if _YT_ID_RE.match(parts[1]):
                return parts[1]

    raise ValueError(f"Não foi possível extrair o ID do vídeo do YouTube a partir de '{url}'.")


def is_youtube_url(url: str) -> bool:
    try:
        extract_youtube_video_id(url)
        return True
    except ValueError:
        return False


def _fetch_youtube_transcript_sync(video_id: str) -> tuple[list[dict[str, Any]], str]:
    """Fetch transcript snippets via youtube_transcript_api (supports both v1.x and v0.x)."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Biblioteca youtube-transcript-api não instalada no ambiente backend."
        ) from exc

    # Try v1.x instance API first
    api = YouTubeTranscriptApi()
    if hasattr(api, "fetch") and callable(getattr(api, "fetch")):
        try:
            fetched = api.fetch(video_id, languages=_PREFERRED_YT_LANGS)
            snippets = [
                {
                    "start": getattr(s, "start", s["start"] if isinstance(s, dict) else 0.0),
                    "text": getattr(s, "text", s["text"] if isinstance(s, dict) else ""),
                }
                for s in fetched
            ]
            lang = getattr(fetched, "language_code", _PREFERRED_YT_LANGS[0])
            return snippets, str(lang)
        except Exception as primary_exc:
            if hasattr(api, "list") and callable(getattr(api, "list")):
                try:
                    tlist = api.list(video_id)
                    first = next(iter(tlist), None)
                    if first is not None:
                        fetched = first.fetch()
                        snippets = [
                            {
                                "start": getattr(s, "start", s["start"] if isinstance(s, dict) else 0.0),
                                "text": getattr(s, "text", s["text"] if isinstance(s, dict) else ""),
                            }
                            for s in fetched
                        ]
                        lang = getattr(first, "language_code", "unknown")
                        return snippets, str(lang)
                except Exception:
                    pass
            raise ValueError("Este vídeo não possui transcrição disponível via API.") from primary_exc

    # Fallback v0.x classmethod API
    if hasattr(YouTubeTranscriptApi, "get_transcript"):
        try:
            raw_list = YouTubeTranscriptApi.get_transcript(video_id, languages=_PREFERRED_YT_LANGS)
            snippets = [{"start": s["start"], "text": s["text"]} for s in raw_list]
            return snippets, _PREFERRED_YT_LANGS[0]
        except Exception as primary_exc:
            if hasattr(YouTubeTranscriptApi, "list_transcripts"):
                try:
                    tlist = YouTubeTranscriptApi.list_transcripts(video_id)
                    first = next(iter(tlist), None)
                    if first is not None:
                        raw_list = first.fetch()
                        snippets = [{"start": s["start"], "text": s["text"]} for s in raw_list]
                        return snippets, str(getattr(first, "language_code", "unknown"))
                except Exception:
                    pass
            raise ValueError("Este vídeo não possui transcrição disponível via API.") from primary_exc

    raise ValueError("Este vídeo não possui transcrição disponível via API.")


async def ingest_youtube_source(url: str, timeout: float = 12.0) -> dict[str, Any]:
    """Ingest a YouTube video's title (oEmbed) and real timestamped transcript."""
    video_id = extract_youtube_video_id(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}"

    title = f"YouTube Video {video_id}"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(
                "https://www.youtube.com/oembed",
                params={"url": canonical_url, "format": "json"},
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("title"):
                    title = str(data["title"]).strip()
    except Exception:
        pass

    snippets, lang = await asyncio.to_thread(_fetch_youtube_transcript_sync, video_id)
    if not snippets:
        raise ValueError("Este vídeo não possui transcrição disponível via API.")

    lines = [
        f"[{_format_ts(float(s.get('start', 0.0)))}] {str(s.get('text', '')).replace(chr(10), ' ').strip()}"
        for s in snippets
        if str(s.get("text", "")).strip()
    ]
    full_text = "\n".join(lines).strip()
    if not full_text:
        raise ValueError("Este vídeo não possui transcrição disponível via API.")

    return {
        "kind": "youtube",
        "title": title,
        "url": canonical_url,
        "local_path": "",
        "language": lang,
        "text": full_text,
        "excerpt": sanitize_snippet(full_text, max_chars=360),
        "char_count": len(full_text),
        "fetched_at": utc_now_iso(),
    }


class _CleanHtmlTextParser(HTMLParser):
    _SKIP_TAGS = {"script", "style", "nav", "footer", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif t == "title" and self._skip_depth == 0:
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False
        elif t in {"p", "div", "li", "h1", "h2", "h3", "h4", "br", "tr"} and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


def _extract_html_title_and_text(html_text: str, fallback_url: str) -> tuple[str, str]:
    try:
        from bs4 import BeautifulSoup  # type: ignore[import-not-found]

        soup = BeautifulSoup(html_text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else fallback_url
        for tag in soup(["script", "style", "nav", "footer", "noscript", "svg"]):
            tag.decompose()
        raw_text = soup.get_text("\n", strip=True)
    except ImportError:
        parser = _CleanHtmlTextParser()
        parser.feed(html_text)
        title = "".join(parser.title_parts).strip() or fallback_url
        raw_text = html.unescape("".join(parser.text_parts))

    lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw_text.splitlines()]
    clean_lines = [ln for ln in lines if ln]
    text = "\n".join(clean_lines)[:_MAX_URL_TEXT_CHARS]
    return title, text


async def ingest_url_source(
    url: str,
    *,
    max_bytes: int = 1_500_000,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Fetch a public web page safely (SSRF-guarded) and extract title + main text."""
    current_url = validate_public_url(url)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Extudos/2.0"}

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, headers=headers) as client:
        resp: httpx.Response | None = None
        for _ in range(4):
            resp = await client.get(current_url)
            if resp.status_code in {301, 302, 303, 307, 308} and resp.headers.get("location"):
                next_url = urljoin(current_url, resp.headers["location"])
                current_url = validate_public_url(next_url)
                continue
            break
        assert resp is not None
        if resp.status_code >= 400:
            raise ValueError(f"Erro HTTP {resp.status_code} ao acessar '{current_url}'.")

        raw_bytes = resp.content[:max_bytes]
        decoded = raw_bytes.decode(resp.encoding or "utf-8", errors="replace")

    content_type = (resp.headers.get("content-type") or "").lower()
    if "html" in content_type or "<html" in decoded[:500].lower():
        title, text = _extract_html_title_and_text(decoded, current_url)
    else:
        title = Path(urlparse(current_url).path).name or current_url
        text = decoded[:_MAX_URL_TEXT_CHARS].strip()

    if not text:
        raise ValueError("A página não retornou conteúdo textual legível.")

    return {
        "kind": "url",
        "title": title,
        "url": current_url,
        "local_path": "",
        "language": "",
        "text": text,
        "excerpt": sanitize_snippet(text, max_chars=360),
        "char_count": len(text),
        "fetched_at": utc_now_iso(),
    }


def ingest_local_source(local_path: str, max_chars: int = 120_000) -> dict[str, Any]:
    """Read a local PDF or text/markdown/code file in strictly read-only mode."""
    raw = (local_path or "").strip()
    if not raw:
        raise ValueError("Caminho do arquivo local não informado.")

    target = Path(raw).expanduser().resolve()
    if not target.exists() or not target.is_file():
        raise ValueError(f"Arquivo local não encontrado: '{raw}'.")

    suffix = target.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("Biblioteca pypdf não instalada no ambiente backend.") from exc

        reader = PdfReader(str(target))
        page_blocks: list[str] = []
        total_len = 0
        for idx, page in enumerate(reader.pages, start=1):
            page_txt = (page.extract_text() or "").strip()
            if not page_txt:
                continue
            block = f"[Página {idx}]\n{page_txt}"
            page_blocks.append(block)
            total_len += len(block)
            if total_len >= max_chars:
                break
        text = "\n\n".join(page_blocks)[:max_chars].strip()
        if not text:
            raise ValueError("O PDF não possui texto extraível.")
        kind = "pdf"
    else:
        text = target.read_text(encoding="utf-8", errors="replace")[:max_chars].strip()
        if not text:
            raise ValueError("O arquivo local está vazio.")
        kind = "local_file"

    return {
        "kind": kind,
        "title": target.name,
        "url": "",
        "local_path": str(target),
        "language": "",
        "text": text,
        "excerpt": sanitize_snippet(text, max_chars=360),
        "char_count": len(text),
        "fetched_at": utc_now_iso(),
    }


def _tokenize_query(query: str) -> set[str]:
    return {tok for tok in re.findall(r"[a-zA-Z0-9À-ÿ_]{3,}", (query or "").lower())}


def select_relevant_source_excerpts(
    sources_with_text: list[tuple[dict[str, Any], str]],
    query: str,
    max_chars: int = 5000,
) -> str:
    """
    Select relevant excerpts from ingested sources formatted with [F1], [F2] identifiers
    for grounded prompt injection.
    """
    if not sources_with_text:
        return ""

    query_tokens = _tokenize_query(query)
    blocks: list[str] = []
    remaining = max_chars

    for idx, (meta, full_text) in enumerate(sources_with_text, start=1):
        if remaining <= 120:
            break
        tag = f"[F{idx}]"
        title = str(meta.get("title") or f"Fonte {idx}")
        loc = str(meta.get("url") or meta.get("local_path") or meta.get("kind") or "")
        header = f"{tag} {title}" + (f" ({loc})" if loc else "")

        text_body = (full_text or "").strip()
        if not text_body:
            text_body = str(meta.get("excerpt") or "").strip()

        # Split into chunks (~600 chars) and rank by lexical overlap when query has tokens
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text_body) if p.strip()]
        if not paragraphs:
            paragraphs = [text_body]

        if query_tokens and len(paragraphs) > 1:
            scored: list[tuple[int, int, str]] = []
            for p_idx, para in enumerate(paragraphs):
                p_tokens = _tokenize_query(para)
                score = len(query_tokens & p_tokens)
                scored.append((score, -p_idx, para))
            scored.sort(reverse=True)
            chosen_text = "\n...\n".join(item[2] for item in scored[:2])
        else:
            chosen_text = "\n\n".join(paragraphs[:3])

        budget = min(remaining - len(header) - 4, 1400)
        if budget <= 80:
            break
        if len(chosen_text) > budget:
            chosen_text = chosen_text[: budget - 3].rstrip() + "..."

        block = f"{header}\n{chosen_text}"
        blocks.append(block)
        remaining -= len(block) + 2

    return "\n\n".join(blocks)
