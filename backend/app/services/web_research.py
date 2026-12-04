from __future__ import annotations

import html
import ipaddress
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import httpx

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
}

_INJECTION_PATTERNS = [
    re.compile(r"(?i)\bignore\s+(all\s+)?(previous|above|prior)\s+instructions?\b"),
    re.compile(r"(?i)</?system>"),
    re.compile(r":::(?:quiz|checkpoint|nudge|roadmap)"),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(url: str) -> str:
    """
    Validate that a URL is a public http/https URL (SSRF guard).
    Blocks file://, localhost, loopback, private networks (10/8, 172.16/12, 192.168/16),
    and link-local (169.254/16).
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("URL vazia.")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Esquema de URL não permitido: '{scheme or 'vazio'}'. Apenas http/https são aceitos.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("URL sem host válido.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Porta de URL inválida.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Porta fora do intervalo válido.")

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost") or hostname.endswith(".local"):
        raise ValueError(f"Host local/privado bloqueado pelo guarda SSRF: '{hostname}'.")

    # Direct IP literal check
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise ValueError(f"Endereço IP privado/reservado bloqueado pelo guarda SSRF: '{hostname}'.")
        return cleaned

    # DNS resolution check
    try:
        addr_infos = socket.getaddrinfo(hostname, port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Host inválido ou inacessível: '{hostname}'.") from exc

    if not addr_infos:
        raise ValueError(f"Nenhum endereço resolvido para '{hostname}'.")

    for info in addr_infos:
        sockaddr = info[4]
        resolved_ip_str = sockaddr[0].split("%")[0]
        resolved_ip = ipaddress.ip_address(resolved_ip_str)
        if _is_forbidden_ip(resolved_ip):
            raise ValueError(
                f"Host '{hostname}' resolve para IP privado/reservado bloqueado ({resolved_ip_str})."
            )

    return cleaned


def sanitize_snippet(text: str, max_chars: int = 420) -> str:
    """Clean HTML entities, whitespace, and basic prompt-injection markers from web snippets."""
    cleaned = html.unescape(text or "")
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", cleaned)
    for pat in _INJECTION_PATTERNS:
        cleaned = pat.sub("[removido]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 3].rstrip() + "..."
    return cleaned


def _unwrap_ddg_url(raw_href: str) -> str:
    href = html.unescape((raw_href or "").strip())
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.netloc or "").lower() and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return unquote(qs["uddg"][0])
    return href


class _DDGHtmlParser(HTMLParser):
    """Lightweight fallback parser for DuckDuckGo HTML/Lite results when bs4 is absent."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title_link = False
        self._in_snippet = False
        self._current_href = ""
        self._current_title: list[str] = []
        self._current_snippet: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and ("result__a" in cls or "result-link" in cls):
            self._in_title_link = True
            self._current_href = attr_map.get("href") or ""
            self._current_title = []
        elif tag in {"a", "div", "td", "span"} and ("result__snippet" in cls or "result-snippet" in cls):
            self._in_snippet = True
            self._current_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title_link:
            self._in_title_link = False
            title = "".join(self._current_title).strip()
            url = _unwrap_ddg_url(self._current_href)
            if title and url:
                self.results.append({"title": title, "url": url, "snippet": ""})
        elif self._in_snippet and tag in {"a", "div", "td", "span"}:
            self._in_snippet = False
            if self.results and not self.results[-1]["snippet"]:
                self.results[-1]["snippet"] = "".join(self._current_snippet).strip()

    def handle_data(self, data: str) -> None:
        if self._in_title_link:
            self._current_title.append(data)
        elif self._in_snippet:
            self._current_snippet.append(data)


def parse_duckduckgo_html(html_text: str, max_results: int = 4) -> list[dict[str, str]]:
    """Extract (title, url, snippet) items from DuckDuckGo HTML or Lite response."""
    raw_items: list[dict[str, str]] = []

    try:
        from bs4 import BeautifulSoup  # type: ignore[import-not-found]

        soup = BeautifulSoup(html_text, "html.parser")
        for block in soup.select(".result, tr"):
            link = block.select_one("a.result__a, a.result-link")
            if not link:
                continue
            title = link.get_text(" ", strip=True)
            url = _unwrap_ddg_url(str(link.get("href") or ""))
            snip_el = block.select_one(".result__snippet, .result-snippet")
            snippet = snip_el.get_text(" ", strip=True) if snip_el else ""
            if title and url:
                raw_items.append({"title": title, "url": url, "snippet": snippet})
    except ImportError:
        parser = _DDGHtmlParser()
        parser.feed(html_text)
        raw_items = parser.results

    cleaned: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    now = utc_now_iso()
    for item in raw_items:
        url = item["url"]
        if url in seen_urls:
            continue
        try:
            safe_url = validate_public_url(url)
        except ValueError:
            continue
        seen_urls.add(safe_url)
        cleaned.append(
            {
                "title": sanitize_snippet(item["title"], max_chars=180),
                "url": safe_url,
                "snippet": sanitize_snippet(item["snippet"], max_chars=420),
                "fetched_at": now,
            }
        )
        if len(cleaned) >= max_results:
            break
    return cleaned


async def _search_wikipedia(
    client: httpx.AsyncClient,
    query: str,
    max_results: int,
) -> list[dict[str, str]]:
    now = utc_now_iso()
    for lang in ("pt", "en"):
        api_url = f"https://{lang}.wikipedia.org/w/api.php"
        resp = await client.get(
            api_url,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "format": "json",
                "srlimit": max_results,
            },
        )
        if resp.status_code != 200:
            continue
        payload = resp.json()
        hits = (payload.get("query") or {}).get("search") or []
        if not hits:
            continue
        results: list[dict[str, str]] = []
        for hit in hits[:max_results]:
            title = str(hit.get("title") or "").strip()
            if not title:
                continue
            page_url = f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"
            raw_snip = re.sub(r"<[^>]+>", " ", str(hit.get("snippet") or ""))
            results.append(
                {
                    "title": sanitize_snippet(f"{title} — Wikipedia ({lang})", max_chars=180),
                    "url": page_url,
                    "snippet": sanitize_snippet(raw_snip, max_chars=420),
                    "fetched_at": now,
                }
            )
        if results:
            return results
    return []


async def search_web_sources(
    query: str,
    max_results: int = 4,
    timeout: float = 12.0,
) -> tuple[list[dict[str, str]], str | None]:
    """
    Perform real web search via DuckDuckGo HTML/Lite with Wikipedia API fallback.
    Honest failure: returns ([], error_reason) on network/rate-limit failure and never fabricates results.
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return [], "Consulta de pesquisa vazia."

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Extudos/2.0",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    }

    errors: list[str] = []
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, headers=headers) as client:
        # 1. DuckDuckGo HTML
        try:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": cleaned_query},
            )
            if resp.status_code == 200:
                items = parse_duckduckgo_html(resp.text, max_results=max_results)
                if items:
                    return items, None
                errors.append("DuckDuckGo retornou 0 resultados parseáveis.")
            else:
                errors.append(f"DuckDuckGo HTTP {resp.status_code}.")
        except Exception as exc:
            errors.append(f"DuckDuckGo falhou: {exc}")

        # 2. Wikipedia API fallback
        try:
            wiki_items = await _search_wikipedia(client, cleaned_query, max_results=max_results)
            if wiki_items:
                return wiki_items, None
            errors.append("Wikipedia retornou 0 resultados.")
        except Exception as exc:
            errors.append(f"Wikipedia falhou: {exc}")

    return [], " ; ".join(errors) if errors else "Nenhum resultado encontrado na busca web."
