"""Same-origin site discovery and document text extraction for course building.

Every network hop reuses the SSRF-hardened helpers from
:mod:`app.services.web_research`; nothing here resolves or connects on its own.
Discovery never downloads the candidate pages: it only reads ``sitemap.xml``
and the root HTML so the user can curate the list first.
"""

from __future__ import annotations

import asyncio
import io
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

from app.services.web_research import fetch_public_url, validate_public_url

MAX_DISCOVERY_PAGES = 100
MAX_PAGE_TEXT_CHARS = 40_000
MAX_SITEMAP_BYTES = 512 * 1024
MAX_SITEMAP_CHILDREN = 5
MAX_SITEMAP_SOURCES = 4
MAX_SITEMAP_LOCS = 2_000
MAX_DOCX_ENTRIES = 2_000
MAX_DOCX_UNCOMPRESSED_BYTES = 60 * 1024 * 1024

_SKIP_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".tif",
    ".tiff",
    ".css",
    ".js",
    ".mjs",
    ".map",
    ".xml",
    ".zip",
    ".gz",
    ".tar",
    ".rar",
    ".7z",
    ".exe",
    ".dmg",
    ".msi",
    ".mp3",
    ".mp4",
    ".mov",
    ".avi",
    ".webm",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".pdf",
}

_CULTURE_SEGMENT_RE = re.compile(
    r"(?:^|-)(sobre-nos|quem-somos|missao|valores|cultura|manifesto|historia|carreiras"
    r"|about-us|mission|values|culture)(?:-|$)"
)
_NOISE_RE = re.compile(
    r"(?i)(^|/)(login|signin|sign-in|entrar|logout|sair|register|cadastro|cart|carrinho|checkout|conta|account|wp-admin|wp-login)(/|$)"
)
# Segments of a site that never carry course content. Matched after camelCase and
# accents are normalized, so `/Auth/ForgotPassword` and `/política-de-privacidade`
# both match the plain-ASCII form each site actually publishes.
_DOC_EXEMPT_PREFIX_RE = re.compile(
    r"(?i)^/(?:docs|guias|guides|help|manual|ajuda|kb)(?:/|$)"
)
_AUTH_PATH_RE = re.compile(
    r"(?i)(?:^|/)(?:auth|login|sign[-_]?in|sign[-_]?up|register|forgot[-_]?password"
    r"|reset[-_]?password|logout|oauth|sso)(?:\.(?:aspx|ashx|php|html?|jsp))?(?:/|$)"
)
_NOISE_PATH_RE = re.compile(
    r"(?i)(?:^|/)(?:cdn-cgi|politica[-_]?de[-_]?privacidade|politica[-_]?de[-_]?cookies"
    r"|privacy|terms|termos|cookies|planos|pricing|contato|contact|trabalhe[-_]?conosco"
    r"|careers|wp[-_]?login|wp[-_]?admin|cart|carrinho|checkout)(?:\.(?:aspx|ashx|php|html?|jsp))?(?:/|$)"
)
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_PASSWORD_INPUT_RE = re.compile(r"""(?i)\btype\s*=\s*["']?password\b""")
_ROBOTS_SITEMAP_RE = re.compile(r"(?im)^\s*sitemap\s*:\s*(\S+)\s*$")

# Cross-page chrome detection: a line on this share of the readable pages is
# navigation, not content.
BOILERPLATE_LINE_SHARE = 0.6
BOILERPLATE_MIN_LINE_CHARS = 18
BOILERPLATE_MIN_PREFIX_CHARS = 40
BOILERPLATE_MAX_PREFIX_CHARS = 400
BOILERPLATE_MIN_REMAINING_CHARS = 40

_USER_AGENT = "EstudosHubBot/1.0 (user-initiated crawl)"


class _LinkParser(HTMLParser):
    """Collect ``<a href>`` plus its visible text/title."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._current: tuple[str, str, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attr_map = dict(attrs)
        href = (attr_map.get("href") or "").strip()
        title_attr = (attr_map.get("title") or "").strip()
        self._current = (href, title_attr, [])

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._current[2].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._current is None:
            return
        href, title_attr, parts = self._current
        self._current = None
        text = re.sub(r"\s+", " ", " ".join(parts)).strip()
        label = title_attr or text
        if href:
            self.links.append((href, label))


class _PageTextParser(HTMLParser):
    """Strip markup to plain text, dropping boilerplate containers."""

    # `header`/`form` stay: a landing hero ("<header><h1>Nossa missão…") and every
    # ASP.NET WebForms page (whole body inside `<form runat=server>`) live there.
    _SKIP_TAGS = {"script", "style", "nav", "footer", "aside", "noscript", "svg", "iframe"}
    _BLOCK_TAGS = {
        "p",
        "div",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "br",
        "tr",
        "section",
        "article",
        "main",
        "pre",
        "blockquote",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name in self._SKIP_TAGS:
            self._skip_depth += 1
        elif name == "title" and self._skip_depth == 0:
            self._in_title = True
        elif name in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif name == "title":
            self._in_title = False
        elif name in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


def _decode(fetched: Any) -> str:
    return fetched.content.decode(fetched.encoding or "utf-8", errors="replace")


def _origin_of(url: str) -> str:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def _canonical_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    # `/sobre-nos` and `/sobre-nos/` are the same page: without this, discovery
    # returned both and burned the candidate cap on duplicates.
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    return urlunparse(
        (
            (parsed.scheme or "").lower(),
            (parsed.netloc or "").lower(),
            path,
            "",
            parsed.query or "",
            "",
        )
    )


def _site_host(host: str | None) -> str:
    lowered = (host or "").lower().rstrip(".")
    return lowered[4:] if lowered.startswith("www.") else lowered


def _same_site(candidate: str, origin: str) -> bool:
    """True when both URLs share a host, treating `www.` and apex as equivalent."""
    left, right = urlparse(candidate), urlparse(origin)
    if not left.hostname or not right.hostname:
        return False
    if _site_host(left.hostname) != _site_host(right.hostname):
        return False
    left_port = left.port or (443 if (left.scheme or "https") == "https" else 80)
    right_port = right.port or (443 if (right.scheme or "https") == "https" else 80)
    return left_port == right_port


def _accent_free(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")


def _slug_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _accent_free((text or "").lower())).strip("-")


def _path_text(path: str) -> str:
    stem = re.sub(r"\.(html?|php|aspx?)$", "", path or "", flags=re.IGNORECASE)
    parts = [p for p in stem.split("/") if p]
    label = parts[-1] if parts else ""
    label = re.sub(r"[-_]+", " ", label).strip()
    return label[:1].upper() + label[1:] if label else ""


def _classify(page_url: str, title: str = "") -> str:
    haystack = _slug_text(f"{urlparse(page_url).path} {title}")
    return "culture" if _CULTURE_SEGMENT_RE.search(haystack) else "product"


def _is_noise(path: str) -> bool:
    return bool(_NOISE_RE.search(path or ""))


def _normalized_path_tokens(url: str) -> str:
    """Path with camelCase split and accents stripped, ready for segment matching."""
    path = urlparse(url or "").path or "/"
    spaced = _CAMEL_BOUNDARY_RE.sub("-", path)
    return _accent_free(spaced).lower()


def _is_noise_or_auth_path(url: str) -> tuple[bool, str]:
    """``(filtered, reason)`` with reason ``"auth"``, ``"noise"`` or ``""``.

    Auth walls (``/login``, ``/Auth/ForgotPassword``, ``/sso``) and marketing or
    utility boilerplate (``/cdn-cgi/``, ``/politica-de-privacidade``, ``/planos``)
    never contain course material, so discovery drops both before the user ever
    sees them in the curation list.
    """
    normalized = _normalized_path_tokens(url)
    if _DOC_EXEMPT_PREFIX_RE.match(normalized):
        return False, ""
    if _AUTH_PATH_RE.search(normalized):
        return True, "auth"
    if _NOISE_PATH_RE.search(normalized):
        return True, "noise"
    return False, ""


def _is_binary(path: str) -> bool:
    lowered = (path or "").lower()
    return any(lowered.endswith(ext) for ext in _SKIP_EXTENSIONS)


def _safe_decode_xml(content: bytes, encoding: str | None) -> str:
    text = content.decode(encoding or "utf-8", errors="replace")
    head = text[:4000].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise ValueError("XML com DTD/entidades não é aceito.")
    return text


def _parse_sitemap(content: bytes, encoding: str | None) -> tuple[bool, list[str]]:
    """Return ``(is_sitemap_index, locs)``; hostile DTD/ENTITY is rejected."""
    text = _safe_decode_xml(content, encoding)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False, []
    root_tag = root.tag.rsplit("}", 1)[-1].lower()
    locs: list[str] = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        if tag == "loc" and element.text and element.text.strip():
            locs.append(element.text.strip())
    return root_tag == "sitemapindex", locs


def _accept_candidate(page_url: str, origin: str) -> bool:
    parsed = urlparse(page_url)
    if parsed.scheme not in {"http", "https"}:
        return False
    # `example.com` and `www.example.com` are the same site; comparing raw
    # origins made every absolute link on a www page fail after an apex redirect.
    if not _same_site(page_url, origin):
        return False
    if _is_binary(parsed.path) or _is_noise(parsed.path):
        return False
    return True


def _accept_sitemap_url(url: str, origin: str) -> bool:
    """Child sitemaps end in `.xml`, which `_is_binary` rejects for pages."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not _same_site(url, origin):
        return False
    return parsed.path.lower().endswith(".xml")


async def _fetch_xml(client: httpx.AsyncClient, url: str) -> Any | None:
    try:
        return await fetch_public_url(client, url, max_bytes=MAX_SITEMAP_BYTES, timeout=15.0)
    except (ValueError, httpx.HTTPError, OSError):
        return None


async def _sitemap_sources(client: httpx.AsyncClient, origin: str) -> list[str]:
    """``/sitemap.xml`` plus every ``Sitemap:`` line declared in robots.txt."""
    sources = [urljoin(origin + "/", "sitemap.xml")]
    robots_fetch = await _fetch_xml(client, urljoin(origin + "/", "robots.txt"))
    if robots_fetch is not None:
        robots = _decode(robots_fetch)
        for match in _ROBOTS_SITEMAP_RE.finditer(robots):
            candidate = urljoin(origin + "/", match.group(1).strip())
            if candidate not in sources:
                sources.append(candidate)
            if len(sources) >= MAX_SITEMAP_SOURCES:
                break
    return sources[:MAX_SITEMAP_SOURCES]


async def _collect_sitemap_urls(client: httpx.AsyncClient, sitemap_url: str, origin: str) -> list[str]:
    """Expand one sitemap, or one level of a sitemap index, into page URLs."""
    fetched = await _fetch_xml(client, sitemap_url)
    if fetched is None:
        return []
    is_index, locs = _parse_sitemap(fetched.content, fetched.encoding)
    if not is_index:
        return [
            urljoin(sitemap_url, loc)
            for loc in locs[:MAX_SITEMAP_LOCS]
            if _accept_candidate(urljoin(sitemap_url, loc), origin)
        ]

    pages: list[str] = []
    children = 0
    for child in locs:
        child_url = urljoin(sitemap_url, child)
        if not _accept_sitemap_url(child_url, origin):
            continue
        children += 1
        if children > MAX_SITEMAP_CHILDREN:
            break
        child_fetched = await _fetch_xml(client, child_url)
        if child_fetched is None:
            continue
        _child_index, child_locs = _parse_sitemap(child_fetched.content, child_fetched.encoding)
        for loc in child_locs[:MAX_SITEMAP_LOCS]:
            resolved = urljoin(child_url, loc)
            if _accept_candidate(resolved, origin):
                pages.append(resolved)
    return pages


async def discover_site_pages_with_diagnostics(
    root_url: str, max_urls: int = 30
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Discover same-origin pages without downloading them, plus crawl diagnostics.

    The origin is resolved from the *final* URL of the root fetch (so
    ``example.com`` → ``www.example.com`` redirects work), the home page is
    always candidate #1, the menu links of the home win the cap over sitemap
    URLs, and ``<sitemapindex>``/``robots.txt`` sitemaps are expanded one level.
    ``root_url`` is validated by the SSRF guard first; private/local/CGNAT or
    non-http(s) targets raise :class:`ValueError`.

    Auth walls and marketing/legal boilerplate are dropped from the candidate
    list and reported through ``diagnostics["auth_wall_detected"]`` and
    ``diagnostics["filtered_noise_count"]``, so a login-gated app is surfaced as
    such instead of handing the user a list of ``/login`` and ``/planos`` pages.
    """
    root = validate_public_url(root_url)
    requested_origin = _origin_of(root)
    cap = max(1, min(int(max_urls or 1), MAX_DISCOVERY_PAGES))
    pages: list[dict[str, str]] = []
    seen: set[str] = set()
    filtered_seen: set[str] = set()
    diagnostics: dict[str, Any] = {
        "apex_redirect": False,
        "sitemap_urls": 0,
        "js_rendered_suspect": False,
        "resolved_origin": requested_origin,
        "auth_wall_detected": False,
        "filtered_noise_count": 0,
    }
    headers = {"User-Agent": _USER_AGENT}

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False, headers=headers) as client:
        root_fetched = None
        try:
            root_fetched = await fetch_public_url(client, root, max_bytes=1_500_000, timeout=15.0)
        except (ValueError, httpx.HTTPError, OSError):
            root_fetched = None

        origin = _origin_of(root_fetched.url) if root_fetched is not None else requested_origin
        diagnostics["resolved_origin"] = origin
        diagnostics["apex_redirect"] = origin != requested_origin

        def _push(candidate: str, title_hint: str = "") -> bool:
            if len(pages) >= cap:
                return False
            if not _same_site(candidate, origin):
                return False
            filtered, _reason = _is_noise_or_auth_path(candidate)
            if filtered:
                key = _canonical_url(candidate).lower()
                if key not in filtered_seen:
                    filtered_seen.add(key)
                    diagnostics["filtered_noise_count"] += 1
                return False
            try:
                cleaned = _canonical_url(validate_public_url(candidate))
            except ValueError:
                return False
            if not _accept_candidate(cleaned, origin) or cleaned in seen:
                return False
            seen.add(cleaned)
            hint = (title_hint or "").strip() or _path_text(urlparse(cleaned).path) or cleaned
            pages.append(
                {
                    "url": cleaned,
                    "title_hint": hint[:180],
                    "category_hint": _classify(cleaned, hint),
                }
            )
            return True

        root_title = ""
        nav_links: list[tuple[str, str]] = []
        base = root_fetched.url if root_fetched is not None else root
        has_password_input = False
        if root_fetched is not None:
            decoded = _decode(root_fetched)
            root_title, visible_text = _html_to_text(decoded)
            parser = _LinkParser()
            try:
                parser.feed(decoded)
            except Exception:
                pass
            nav_links = parser.links
            has_password_input = bool(_PASSWORD_INPUT_RE.search(decoded))
            diagnostics["js_rendered_suspect"] = len(visible_text) < 200

        # Home first: on a company landing page the mission/values live there,
        # and its menu links are the curated set the user actually wants.
        _push(base, root_title)
        auth_link_count = 0
        candidate_link_count = 0
        for href, label in nav_links:
            raw = (href or "").strip()
            if not raw or raw.startswith("#"):
                continue
            if raw.lower().startswith(("mailto:", "tel:", "javascript:", "data:")):
                continue
            if len(pages) >= cap:
                break
            absolute = urljoin(base, raw)
            if not _same_site(absolute, origin):
                continue
            candidate_link_count += 1
            if _is_noise_or_auth_path(absolute)[1] == "auth":
                auth_link_count += 1
            _push(absolute, label)

        # Sitemap URLs come last so a 60-post blog sitemap never drowns the menu.
        for sitemap_source in await _sitemap_sources(client, origin):
            sitemap_pages = await _collect_sitemap_urls(client, sitemap_source, origin)
            diagnostics["sitemap_urls"] += len(sitemap_pages)
            for loc in sitemap_pages:
                if len(pages) >= cap:
                    break
                _push(loc)

    root_final = _canonical_url(base)
    content_pages = [page for page in pages if page["url"] != root_final]
    # An app that answers its home URL with a login screen, a password field and
    # at most a couple of real links is gated: its "pages" are the auth flow.
    auth_share = auth_link_count / candidate_link_count if candidate_link_count else 0.0
    auth_wall = (
        _is_noise_or_auth_path(root_final)[1] == "auth"
        or (has_password_input and len(content_pages) <= 2)
        or (auth_link_count >= 2 and auth_share >= 0.6)
    )
    if auth_wall:
        removed_root = any(page["url"] == root_final for page in pages)
        pages = content_pages
        if removed_root:
            diagnostics["filtered_noise_count"] += 1
        diagnostics["auth_wall_detected"] = True

    return pages[:cap], diagnostics


async def discover_site_pages(root_url: str, max_urls: int = 30) -> list[dict[str, str]]:
    """Backward-compatible discovery: the page list only (diagnostics dropped)."""
    pages, _diagnostics = await discover_site_pages_with_diagnostics(root_url, max_urls=max_urls)
    return pages


def _html_to_text(html_text: str) -> tuple[str, str]:
    parser = _PageTextParser()
    try:
        parser.feed(html_text)
    except Exception:
        pass
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    raw = "".join(parser.text_parts)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    text = "\n".join(line for line in lines if line)
    return title, text


async def _fetch_one(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    try:
        cleaned = validate_public_url(url)
    except ValueError as exc:
        return {"url": url, "title": "", "text": "", "ok": False, "error": str(exc)}

    try:
        fetched = await fetch_public_url(client, cleaned, max_bytes=1_500_000, timeout=20.0)
    except Exception as exc:  # network, HTTP status, SSRF re-check
        return {"url": cleaned, "title": "", "text": "", "ok": False, "error": str(exc)}

    decoded = _decode(fetched)
    content_type = (fetched.headers.get("content-type") or "").lower()
    if "html" in content_type or "<html" in decoded[:600].lower():
        title, text = _html_to_text(decoded)
    else:
        title = _path_text(urlparse(fetched.url).path)
        text = decoded.strip()

    text = text[:MAX_PAGE_TEXT_CHARS].strip()
    if not text:
        return {
            "url": fetched.url,
            "title": title or fetched.url,
            "text": "",
            "ok": False,
            "error": "Página sem conteúdo textual legível (possível app renderizado por JavaScript).",
        }
    return {"url": fetched.url, "title": title or fetched.url, "text": text, "ok": True, "error": ""}


def _normalize_boilerplate_line(line: str) -> str:
    return re.sub(r"\s+", " ", line or "").strip()


def _shared_prefix(left: str, right: str, limit: int) -> str:
    end = min(len(left), len(right), limit)
    index = 0
    while index < end and left[index] == right[index]:
        index += 1
    return left[:index]


def strip_repeated_boilerplate(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop site-wide chrome (header menus, language switchers, cookie bars) from pages.

    A line present on at least 60% of the readable pages — and on at least two of
    them — is chrome by definition, so it is removed from every page carrying it.
    The same rule trims an identical leading header prefix. A page whose text
    would fall below 40 characters keeps its original text: losing the body to the
    cleaner is worse than keeping the header.
    """
    readable = [page for page in pages if page.get("ok") and (page.get("text") or "").strip()]
    if len(readable) < 2:
        return pages

    threshold = max(2, math.ceil(len(readable) * BOILERPLATE_LINE_SHARE))
    counts: Counter[str] = Counter()
    for page in readable:
        body_lines = {
            _normalize_boilerplate_line(line) for line in page["text"].splitlines()
        }
        counts.update(
            line
            for line in body_lines
            if len(line) >= BOILERPLATE_MIN_LINE_CHARS
            and not line.startswith(("#", "```"))
        )
    repeated = {line for line, seen in counts.items() if seen >= threshold}

    texts = [page["text"] for page in readable]
    prefix = ""
    for index, left in enumerate(texts):
        for right in texts[index + 1 :]:
            candidate = _shared_prefix(left, right, BOILERPLATE_MAX_PREFIX_CHARS)
            # Only a prefix that ends with a newline is a complete header block;
            # including '\n' guarantees startswith() never slices mid-line.
            boundary = candidate.rfind("\n")
            if boundary < BOILERPLATE_MIN_PREFIX_CHARS:
                continue
            candidate = candidate[: boundary + 1]
            if len(candidate) <= len(prefix):
                continue
            if sum(1 for text in texts if text.startswith(candidate)) >= threshold:
                prefix = candidate

    readable_ids = {id(page) for page in readable}
    cleaned_pages: list[dict[str, Any]] = []
    for page in pages:
        text = page.get("text") or ""
        if id(page) not in readable_ids or not text:
            cleaned_pages.append(page)
            continue
        body = text[len(prefix) :].strip() if prefix and text.startswith(prefix) else text
        kept = [
            line
            for line in body.splitlines()
            if _normalize_boilerplate_line(line) not in repeated
        ]
        candidate_text = "\n".join(kept).strip()
        if len(candidate_text) < BOILERPLATE_MIN_REMAINING_CHARS:
            cleaned_pages.append(page)
            continue
        cleaned_pages.append({**page, "text": candidate_text})
    return cleaned_pages


async def fetch_selected_pages(urls: list[str], max_pages: int = 20) -> list[dict[str, Any]]:
    """Fetch curated pages concurrently, returning one result per URL (never raising)."""
    cap = max(1, min(int(max_pages or 1), MAX_DISCOVERY_PAGES))
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in urls or []:
        cleaned = (raw or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    ordered = ordered[:cap]
    if not ordered:
        return []

    headers = {"User-Agent": _USER_AGENT}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False, headers=headers) as client:
        semaphore = asyncio.Semaphore(4)

        async def _run(target: str) -> dict[str, Any]:
            async with semaphore:
                return await _fetch_one(client, target)

        fetched_pages = list(await asyncio.gather(*(_run(target) for target in ordered)))
    return strip_repeated_boilerplate(fetched_pages)


def _decode_plain(raw_bytes: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _extract_docx_text(raw_bytes: bytes) -> str:
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Arquivo .docx inválido (não é um zip OOXML).") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_DOCX_ENTRIES:
            raise ValueError("Arquivo .docx excede o limite de entradas.")
        if sum(info.file_size for info in infos) > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise ValueError("Arquivo .docx excede o limite de tamanho descompactado.")
        try:
            document_xml = archive.read("word/document.xml")
        except KeyError as exc:
            raise ValueError("Arquivo .docx sem 'word/document.xml'.") from exc

    if b"<!ENTITY" in document_xml[:4000].upper():
        raise ValueError("DOCX com entidades XML não é aceito.")
    try:
        root = ET.fromstring(document_xml)
    except ET.ParseError as exc:
        raise ValueError("Arquivo .docx com XML inválido.") from exc

    paragraphs: list[str] = []
    for paragraph in root.iter(f"{ns}p"):
        parts = [node.text for node in paragraph.iter(f"{ns}t") if node.text]
        line = re.sub(r"\s+", " ", "".join(parts)).strip()
        if line:
            paragraphs.append(line)
    return "\n\n".join(paragraphs)


def _extract_pdf_text(raw_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValueError(
            "Leitura de PDF indisponível: instale 'pypdf' no ambiente backend ou envie MD/DOCX/TXT."
        ) from exc

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError("PDF inválido ou ilegível.") from exc

    pages: list[str] = []
    for page in list(reader.pages)[:200]:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            continue
    text = "\n\n".join(chunk.strip() for chunk in pages if chunk.strip())
    if not text:
        raise ValueError("PDF sem texto extraível (pode ser digitalizado; use OCR antes).")
    return text


def extract_document_text(filename: str, raw_bytes: bytes) -> str:
    """Extract plain text from an uploaded document, with zero optional deps for DOCX."""
    name = (filename or "").strip()
    if not name:
        raise ValueError("Nome de arquivo não informado.")
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""

    if suffix in {".md", ".markdown", ".txt", ".csv", ".json", ".yaml", ".yml"}:
        return _decode_plain(raw_bytes)
    if suffix == ".docx":
        return _extract_docx_text(raw_bytes)
    if suffix == ".pdf":
        return _extract_pdf_text(raw_bytes)
    raise ValueError(
        f"Formato não suportado: '{suffix or name}'. Use .md, .txt, .csv, .json, .yaml, .yml, .docx ou .pdf."
    )
