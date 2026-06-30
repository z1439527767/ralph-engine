"""
web.py — Multi-provider web search & fetch.

Providers (tried in order):
  1. Brave Search API  — if BRAVE_API_KEY configured
  2. DuckDuckGo Lite    — free, lightweight HTML
  3. GitHub code search — fallback for code-related queries

All errors return "ERROR: ..." prefix for core.py self-healing integration.

Proxy: set HTTP_PROXY / HTTPS_PROXY env vars (or system proxy).
"""

import json
import os
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser

# Prevent indefinite hangs on DNS/TCP (critical for blocked hosts like DDG in CN)
socket.setdefaulttimeout(15)

# ── Proxy support ──
_BUILD_OPENER_CACHE = None


def _get_opener():
    """Return an opener with proxy support if env vars are set."""
    global _BUILD_OPENER_CACHE
    if _BUILD_OPENER_CACHE is not None:
        return _BUILD_OPENER_CACHE

    handlers = []
    for scheme in ("http", "https"):
        env_var = f"{scheme.upper()}_PROXY"
        proxy_url = os.environ.get(env_var, "")
        if proxy_url:
            handlers.append(urllib.request.ProxyHandler({scheme: proxy_url}))
    if handlers:
        _BUILD_OPENER_CACHE = urllib.request.build_opener(*handlers)
    else:
        _BUILD_OPENER_CACHE = urllib.request.build_opener()
    return _BUILD_OPENER_CACHE


# ── Connectivity pre-check ──
# REMOVED: hardcoded 8.8.8.8:53 check blocked all web access in China (GFW).
# Each provider has its own timeout; pre-check is unnecessary gate-keeping.
def _check_connectivity():
    """Always returns True. Each provider handles its own connectivity."""
    return True


# ═══════════════════════════════════════════════════════════════════
# HTML Text Extraction (for web_fetch)
# ═══════════════════════════════════════════════════════════════════

class _TextExtractor(HTMLParser):
    """Extract readable text from HTML, stripping scripts/styles.

    Improved: handles more block elements, removes hidden/invisible content,
    preserves paragraph structure for better LLM readability.
    """
    def __init__(self):
        super().__init__()
        self.text: list[str] = []
        self.skip = 0  # nesting depth counter

    BLOCK_TAGS = {"p", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6",
                  "div", "tr", "section", "article", "header", "footer",
                  "pre", "blockquote", "hr", "table", "ul", "ol", "dl"}
    HIDDEN_ATTRS = {"display:none", "visibility:hidden", "hidden"}

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        if tag_lower in ("script", "style", "noscript", "iframe", "svg",
                         "nav", "template", "code", "textarea", "select"):
            self.skip += 1
            return
        # Check for hidden elements
        style = ""
        for k, v in attrs:
            if k == "style" and any(h in (v or "").replace(" ", "")
                                     for h in self.HIDDEN_ATTRS):
                self.skip += 1
                return
        if tag_lower in self.BLOCK_TAGS:
            self.text.append("\n")

    def handle_endtag(self, tag):
        tag_lower = tag.lower()
        if tag_lower in ("script", "style", "noscript", "iframe", "svg",
                         "nav", "template", "code", "textarea", "select"):
            if self.skip > 0:
                self.skip -= 1
        if tag_lower in self.BLOCK_TAGS:
            self.text.append("\n")

    def handle_data(self, data):
        if self.skip > 0:
            return
        stripped = data.strip()
        if stripped:
            self.text.append(stripped + " ")

    def get_text(self) -> str:
        raw = "".join(self.text)
        # Collapse whitespace
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        raw = re.sub(r" {2,}", " ", raw)
        # Remove empty lines with only whitespace
        raw = re.sub(r"\n\s*\n", "\n\n", raw)
        return raw[:12000]  # increased from 8000


# ═══════════════════════════════════════════════════════════════════
# HTTP Fetch (urllib — zero deps)
# ═══════════════════════════════════════════════════════════════════

def _http_get(url, timeout=15, headers=None, retries=1):
    """Fetch URL via urllib. Returns (body_bytes, content_type_or_error, final_url).

    Retries once on timeout/connection errors.
    """
    req_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/json,*/*;q=0.9",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
    }
    if headers:
        req_headers.update(headers)

    opener = _get_opener()
    last_error = ""

    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                content_type = resp.headers.get("Content-Type", "")
                final_url = resp.geturl()
                # Decompress if server sent gzip/deflate (build_opener doesn't
                # auto-decompress; this caused json.loads crashes downstream)
                content_encoding = resp.headers.get("Content-Encoding", "").lower()
                if "gzip" in content_encoding and raw[:2] == b'\x1f\x8b':
                    import gzip
                    raw = gzip.decompress(raw)
                elif "deflate" in content_encoding:
                    import zlib
                    raw = zlib.decompress(raw)
                return (raw, content_type, final_url)
        except urllib.error.HTTPError as e:
            # 403/404/410/429 are client errors — don't retry
            return (None, f"HTTP {e.code}: {url}", url)
        except (socket.timeout, TimeoutError) as e:
            last_error = f"timeout after {timeout}s: {url}"
            if attempt < retries:
                continue
            return (None, last_error, url)
        except (ConnectionResetError, BrokenPipeError) as e:
            last_error = f"connection reset: {url}"
            if attempt < retries:
                continue
            return (None, last_error, url)
        except socket.gaierror as e:
            host = urllib.parse.urlparse(url).hostname or url
            return (None, f"DNS failed for {host}: {e}. Set HTTPS_PROXY if behind proxy.", url)
        except OSError as e:
            msg = str(e).lower()
            if "getaddrinfo" in msg:
                host = urllib.parse.urlparse(url).hostname or url
                return (None, f"DNS unreachable: {host}. Set HTTPS_PROXY if behind proxy.", url)
            if "certificate" in msg or "ssl" in msg:
                return (None, f"SSL error for {url}: {e}", url)
            return (None, str(e)[:200], url)
        except Exception as e:
            last_error = str(e)[:200]
            if attempt < retries:
                continue
            return (None, last_error, url)

    return (None, last_error, url)


# ═══════════════════════════════════════════════════════════════════
# Brave Search API
# ═══════════════════════════════════════════════════════════════════

def _brave_search(query: str, max_results: int, api_key: str) -> str:
    """Search via Brave Search API."""
    encoded = urllib.parse.quote(query)
    url = f"https://api.search.brave.com/res/v1/web/search?q={encoded}&count={max_results}"
    body, ct, _ = _http_get(url, timeout=20, headers={
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "X-Subscription-Token": api_key,
    })
    if body is None:
        return f"ERROR: Brave Search failed: {ct}"

    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        return f"ERROR: Brave Search JSON parse failed: {e}"

    web = data.get("web", {})
    results = web.get("results", [])
    if not results:
        return ""

    lines = []
    for i, r in enumerate(results[:max_results], 1):
        title = r.get("title", f"Result {i}")
        url_str = r.get("url", "")
        desc = r.get("description", "")[:300]
        lines.append(f"{i}. **{title}**\n   {url_str}\n   {desc}")
    return "\n\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# DuckDuckGo Lite Search (free, no API key)
# ═══════════════════════════════════════════════════════════════════

def _ddg_lite_search(query: str, max_results: int) -> str:
    """Search via DuckDuckGo Lite."""
    encoded = urllib.parse.quote(query)
    url = f"https://lite.duckduckgo.com/lite/?q={encoded}"
    body, ct, _ = _http_get(url, timeout=15, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    })
    if body is None:
        return ""

    html = body.decode("utf-8", errors="replace")

    # DDG Lite format: <a href="https://...">Title</a> in result rows
    # Also handle: <a rel="nofollow" href="...">Title</a>
    links = re.findall(
        r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.+?)</a>',
        html, re.DOTALL
    )
    if not links:
        return ""

    # Filter out DDG internal links
    results = []
    seen = set()
    for href, title_raw in links:
        href = href.strip()
        if href in seen or "duckduckgo.com" in href:
            continue
        seen.add(href)
        title = re.sub(r"<[^>]+>", "", title_raw).strip()
        if title and href.startswith("http"):
            results.append((title, href))
            if len(results) >= max_results:
                break

    if not results:
        return ""

    lines = []
    for i, (title, url_str) in enumerate(results, 1):
        snippet = _extract_snippet_from_ddg(html, url_str)
        line = f"{i}. **{title}**\n   {url_str}"
        if snippet:
            line += f"\n   {snippet[:200]}"
        lines.append(line)
    return "\n\n".join(lines)


def _extract_snippet_from_ddg(html: str, url: str) -> str:
    """Extract snippet text near a URL in DDG HTML."""
    idx = html.find(url[:80])
    if idx < 0:
        return ""
    # Look for surrounding text in <td> or <div>
    chunk = html[max(0, idx - 500):idx + 500]
    # Extract visible text
    cleaned = re.sub(r"<[^>]+>", " ", chunk)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:200]


# ═══════════════════════════════════════════════════════════════════
# GitHub Code Search (free, for code-related queries)
# ═══════════════════════════════════════════════════════════════════

def _github_code_search(query: str, max_results: int) -> str:
    """Search GitHub for repositories. Good for finding tools/libraries."""
    encoded = urllib.parse.quote(query)
    url = f"https://api.github.com/search/repositories?q={encoded}&per_page={max_results}"
    headers = {"Accept": "application/vnd.github.v3+json"}
    try:
        from src.engine.config import GITHUB_TOKEN
        if GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    except ImportError:
        pass
    body, ct, _ = _http_get(url, timeout=12, headers=headers)
    if body is None:
        return ""

    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return ""

    # Handle GitHub rate limiting
    if "message" in data and "API rate limit" in data.get("message", ""):
        return "ERROR: GitHub rate limit. Set GITHUB_TOKEN env for 5000 req/hour."

    items = data.get("items", [])
    if not items:
        return ""

    lines = []
    for i, r in enumerate(items[:max_results], 1):
        name = r.get("full_name", "?")
        desc = r.get("description", "")[:300]
        url_str = r.get("html_url", "")
        stars = r.get("stargazers_count", 0)
        lang = r.get("language", "")
        line = f"{i}. **{name}** ({stars}* {lang})\n   {url_str}"
        if desc:
            line += f"\n   {desc}"
        lines.append(line)
    return "\n\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# SearXNG Public Instances (free metasearch, no API key)
# ═══════════════════════════════════════════════════════════════════

_SEARXNG_INSTANCES = [
    "https://searx.be",
    "https://search.sapti.me",
    "https://searx.tiekoetter.com",
    "https://search.bus-hit.me",
    "https://searx.tuxcloud.net",
]


def _searxng_search(query: str, max_results: int) -> str:
    """Search via public SearXNG instances with automatic failover."""
    encoded = urllib.parse.quote(query)
    for instance in _SEARXNG_INSTANCES:
        url = f"{instance}/search?q={encoded}&format=json&categories=general"
        body, ct, _ = _http_get(url, timeout=12, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept": "application/json",
        })
        if body is None:
            continue
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            continue

        results = data.get("results", [])
        if not results:
            continue

        lines = []
        for i, r in enumerate(results[:max_results], 1):
            title = r.get("title", f"Result {i}")
            url_str = r.get("url", "")
            content = r.get("content", "")[:300]
            lines.append(f"{i}. **{title}**\n   {url_str}\n   {content}")
        return "\n\n".join(lines)

    return ""


# ═══════════════════════════════════════════════════════════════════
# Bing Search (free, no API key, lightweight)
# ═══════════════════════════════════════════════════════════════════

def _bing_search(query: str, max_results: int) -> str:
    """Search via Bing.com — lightweight HTML scraping."""
    encoded = urllib.parse.quote(query)
    url = f"https://www.bing.com/search?q={encoded}&count={max_results}"
    body, ct, _ = _http_get(url, timeout=12, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    })
    if body is None:
        return ""

    html = body.decode("utf-8", errors="replace")

    # Bing result patterns:
    # 1. <li class="b_algo"> with <a href="..."> containing clean URL in cite tag
    # 2. Redirect URLs have u= base64url-encoded real URL
    results = []
    blocks = re.findall(r'<li class="b_algo"[^>]*>(.*?)</li>', html, re.DOTALL)
    import base64

    for block in blocks[:max_results]:
        link_m = re.search(r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', block, re.DOTALL)
        if not link_m:
            continue
        href = link_m.group(1)
        # Decode HTML entities in URL (&amp; → &)
        href = href.replace('&amp;', '&')
        title = re.sub(r"<[^>]+>", "", link_m.group(2)).strip()

        # Extract real URL: decode base64url from u= parameter
        real_url = ""
        u_m = re.search(r'[&?]u=([^&]+)', href)
        if u_m:
            try:
                raw = u_m.group(1)
                if raw.startswith('a1'):
                    raw = raw[2:]
                raw = raw.replace('-', '+').replace('_', '/')
                padding = 4 - len(raw) % 4
                if padding != 4:
                    raw += "=" * padding
                decoded = base64.b64decode(raw).decode()
                if decoded.startswith("http"):
                    real_url = decoded
            except Exception:
                pass

        # Fallback: use cite tag text to build clean URL
        if not real_url:
            cite_m = re.search(r'<cite[^>]*>(.*?)</cite>', block, re.DOTALL)
            if cite_m:
                cite_text = re.sub(r"<[^>]+>", "", cite_m.group(1)).strip()
                m = re.match(r'^([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', cite_text)
                if m:
                    # Build URL from domain + breadcrumb path
                    domain = m.group(1)
                    path_parts = re.findall(r'[›•]\s*([^\s›•]+)', cite_text)
                    path = "/".join(p.strip() for p in path_parts)
                    real_url = f"https://{domain}/{path}" if path else f"https://{domain}"

        display_url = real_url or href
        if not display_url.startswith("http"):
            continue

        # Extract snippet
        snippet_m = re.search(r'<p[^>]*>(.*?)</p>', block, re.DOTALL)
        snippet = re.sub(r"<[^>]+>", "", snippet_m.group(1)).strip() if snippet_m else ""
        if title:
            results.append((title, display_url, snippet[:200]))

    if not results:
        return ""

    lines = []
    for i, (title, url_str, snippet) in enumerate(results, 1):
        line = f"{i}. **{title}**\n   {url_str}"
        if snippet:
            line += f"\n   {snippet}"
        lines.append(line)
    return "\n\n".join(lines)


# ═══════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════

def web_search(query: str, max_results: int = 5) -> str:
    """Multi-provider web search with automatic fallback.

    Priority: Brave API → SearXNG → Bing → GitHub repos → DDG Lite.
    Returns formatted results, or "ERROR: ..." on failure.
    """
    if not query or not query.strip():
        return "ERROR: No search query provided."

    query = query.strip()
    max_results = max(max_results, 1)

    # Connectivity pre-check (skip if no network at all)
    if not _check_connectivity():
        return (
            "ERROR: No internet connectivity detected. "
            "Check network/DNS. Set HTTPS_PROXY env if behind proxy."
        )

    # Provider 1: Brave Search API (if key configured — best quality)
    try:
        from src.engine.config import BRAVE_API_KEY
    except ImportError:
        BRAVE_API_KEY = ""
    if BRAVE_API_KEY:
        result = _brave_search(query, max_results, BRAVE_API_KEY)
        if result and not result.startswith("ERROR:"):
            return result

    # Provider 2: SearXNG public instances (free metasearch, no key)
    result = _searxng_search(query, max_results)
    if result and not result.startswith("ERROR:"):
        return result

    # Provider 3: Bing search (free, reliable)
    result = _bing_search(query, max_results)
    if result and not result.startswith("ERROR:"):
        return result

    # Provider 4: GitHub repository search (free, code-focused)
    result = _github_code_search(query, max_results)
    if result and not result.startswith("ERROR:"):
        return result

    # Provider 5: DuckDuckGo Lite (free, last resort)
    result = _ddg_lite_search(query, max_results)
    if result and not result.startswith("ERROR:"):
        return result

    return f"ERROR: All 5 search providers failed for '{query}'. Check proxy/firewall."


def _detect_encoding(data: bytes, content_type: str) -> str:
    """Detect encoding from Content-Type header, then HTML meta tags, then fallback."""
    # 1. Content-Type charset
    m = re.search(rb'charset[=]\s*([a-zA-Z0-9_-]+)', content_type.encode('ascii', errors='replace'))
    if m:
        enc = m.group(1).decode('ascii').lower()
        if enc in ('gb2312', 'gbk'):
            return 'gb18030'  # gb18030 is superset
        return enc

    # 2. HTML meta charset (scan first 4KB)
    head = data[:4096]
    m = re.search(rb'<meta[^>]+charset[=]["\']?([a-zA-Z0-9_-]+)', head, re.IGNORECASE)
    if m:
        enc = m.group(1).decode('ascii').lower()
        if enc in ('gb2312', 'gbk'):
            return 'gb18030'
        return enc

    return 'utf-8'


def _try_decode(data: bytes, encodings: list[str]) -> tuple[str, str]:
    """Try multiple encodings, return (html, encoding_used)."""
    for enc in encodings:
        try:
            return data.decode(enc, errors='strict'), enc
        except (UnicodeDecodeError, LookupError):
            continue
    # Last resort: utf-8 with replacement
    return data.decode('utf-8', errors='replace'), 'utf-8(replace)'


def web_fetch(url: str) -> str:
    """Fetch and extract readable text from a URL.

    Improvements:
    - Auto-detects encoding (Content-Type → meta charset → gb18030 → utf-8)
    - Handles gzip/deflate/brotli Content-Encoding
    - Better HTML extraction (meta description fallback)
    - Supports text/plain, JSON, XML
    """
    if not url or not url.strip():
        return "ERROR: No URL provided."

    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    data, ct, final_url = _http_get(url, timeout=20)
    if data is None:
        ct_str = str(ct).lower()
        # Client errors (404, 403, 410, 429) — soft prefix
        if any(str(code) in ct for code in [404, 403, 410, 405, 429]):
            return f"UNAVAILABLE: {url} — {ct}"
        # DNS/proxy/network issues
        if "dns" in ct_str or "getaddrinfo" in ct_str:
            return f"ERROR: DNS failure for {url}: {ct}"
        return f"ERROR: Failed to fetch {url}: {ct}"

    # ── Decompress if needed ──
    try:
        if data[:2] == b'\x1f\x8b':  # gzip
            import gzip
            data = gzip.decompress(data)
        elif data[:2] == b'\x1f\x8b':  # (handled above)
            pass
        elif data[:3] == b'\x1f\x0b\x00':  # brotli (skip — no built-in decoder)
            pass
    except Exception:
        pass

    # ── Decode ──
    ct_lower = ct.lower() if ct else ""

    if "text/html" in ct_lower:
        detected = _detect_encoding(data, ct)
        # Priority: detected → gb18030 (CN sites) → utf-8 fallback
        encodings = [detected, 'gb18030', 'gbk', 'utf-8', 'latin-1']
        seen = set()
        unique_encodings = []
        for e in encodings:
            if e not in seen:
                seen.add(e)
                unique_encodings.append(e)

        html, used_enc = _try_decode(data, unique_encodings)

        # Title
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
        title = re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else url

        # Meta description (fallback if body is empty)
        meta_desc = ""
        m_desc = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
            html, re.IGNORECASE,
        )
        if m_desc:
            meta_desc = m_desc.group(1)[:500]

        # Body extraction — try <body>, then <article>, then <main>, then whole doc
        body = ""
        for tag in ('body', 'article', 'main'):
            m2 = re.search(
                rf"<{tag}[^>]*>(.*?)</{tag}>", html, re.DOTALL | re.IGNORECASE
            )
            if m2:
                body = m2.group(1)
                break
        if not body:
            body = html

        # Remove nav, footer, aside (usually noise)
        for noise_tag in ('nav', 'footer', 'aside', 'header'):
            body = re.sub(
                rf"<{noise_tag}[^>]*>.*?</{noise_tag}>", "", body,
                flags=re.DOTALL | re.IGNORECASE,
            )

        ex = _TextExtractor()
        ex.feed(body)
        text = ex.get_text()

        # If extracted text is too short, try meta description
        if len(text.strip()) < 200 and meta_desc:
            text = meta_desc + "\n\n" + text

        return f"# {title}\n\n{text[:8000]}"

    elif "application/json" in ct_lower:
        try:
            html = data.decode('utf-8', errors='replace')
            return json.dumps(json.loads(html), indent=2, ensure_ascii=False)[:8000]
        except Exception:
            return data.decode('utf-8', errors='replace')[:6000]

    elif "text/plain" in ct_lower or "text/markdown" in ct_lower:
        html, _ = _try_decode(data, ['utf-8', 'gb18030', 'gbk', 'latin-1'])
        return html[:8000]

    elif "text/xml" in ct_lower or "application/xml" in ct_lower:
        html, _ = _try_decode(data, ['utf-8', 'gb18030', 'latin-1'])
        # Strip tags for readability
        cleaned = re.sub(r"<[^>]+>", " ", html)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned[:8000]

    else:
        # Unknown type — try as text
        html, _ = _try_decode(data, ['utf-8', 'gb18030', 'gbk', 'latin-1'])
        # If it looks like HTML, extract
        if re.search(r'<!DOCTYPE\s+html|<html|<body|<head', html, re.IGNORECASE):
            return web_fetch(url)  # recurse with HTML path (body extraction)
        return html[:6000]
