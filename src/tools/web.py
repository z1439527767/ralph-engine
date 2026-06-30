"""
web.py — Multi-provider web search & fetch.

Providers (tried in order):
  1. Brave Search API  — if BRAVE_API_KEY configured
  2. DuckDuckGo Lite    — free, lightweight HTML
  3. GitHub code search — fallback for code-related queries

All errors return "ERROR: ..." prefix for core.py self-healing integration.
"""

import json
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser

# Prevent indefinite hangs on DNS/TCP (critical for blocked hosts like DDG in CN)
socket.setdefaulttimeout(12)


# ═══════════════════════════════════════════════════════════════════
# HTML Text Extraction (for web_fetch)
# ═══════════════════════════════════════════════════════════════════

class _TextExtractor(HTMLParser):
    """Extract readable text from HTML, stripping scripts/styles."""
    def __init__(self):
        super().__init__()
        self.text = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "iframe"):
            self.skip = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "iframe"):
            self.skip = False
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "tr"):
            self.text.append("\n")

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip() + " ")

    def get_text(self) -> str:
        raw = "".join(self.text)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        raw = re.sub(r" {2,}", " ", raw)
        return raw[:8000]


# ═══════════════════════════════════════════════════════════════════
# HTTP Fetch (urllib — zero deps)
# ═══════════════════════════════════════════════════════════════════

def _http_get(url, timeout=12, headers=None):
    """Fetch URL via urllib. Returns (body_bytes, content_type_or_error, final_url)."""
    req_headers = {
        "User-Agent": "Ralph/1.0 (Windows; coding-assistant)",
        "Accept": "text/html,application/json,*/*",
    }
    if headers:
        req_headers.update(headers)
    try:
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (resp.read(), resp.headers.get("Content-Type", ""), resp.geturl())
    except Exception as e:
        return (None, str(e)[:200], url)


# ═══════════════════════════════════════════════════════════════════
# Brave Search API
# ═══════════════════════════════════════════════════════════════════

def _brave_search(query: str, max_results: int, api_key: str) -> str:
    """Search via Brave Search API."""
    encoded = urllib.parse.quote(query)
    url = f"https://api.search.brave.com/res/v1/web/search?q={encoded}&count={max_results}"
    body, ct, _ = _http_get(url, timeout=15, headers={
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
    body, ct, _ = _http_get(url, timeout=10, headers={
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
        from src.config import GITHUB_TOKEN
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
# Public API
# ═══════════════════════════════════════════════════════════════════

def web_search(query: str, max_results: int = 5) -> str:
    """Multi-provider web search with automatic fallback.

    Priority: Brave API → DDG Lite → GitHub repos.
    Returns formatted results, or "ERROR: ..." on failure.
    """
    if not query or not query.strip():
        return "ERROR: No search query provided."

    query = query.strip()
    max_results = max(max_results, 1)

    # Provider 1: Brave Search API (if key configured)
    try:
        from src.config import BRAVE_API_KEY
    except ImportError:
        BRAVE_API_KEY = ""
    if BRAVE_API_KEY:
        result = _brave_search(query, max_results, BRAVE_API_KEY)
        if result and not result.startswith("ERROR:"):
            return result

    # Provider 2: GitHub repository search (free, more reliable than DDG)
    result = _github_code_search(query, max_results)
    if result:
        return result

    # Provider 3: DuckDuckGo Lite (free, last resort)
    result = _ddg_lite_search(query, max_results)
    if result:
        return result

    return f"ERROR: All search providers failed for '{query}'."


def web_fetch(url: str) -> str:
    """Fetch and extract readable text from a URL."""
    if not url or not url.strip():
        return "ERROR: No URL provided."

    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    data, ct, final_url = _http_get(url, timeout=15)
    if data is None:
        return f"ERROR: Failed to fetch {url}: {ct}"

    try:
        if "text/html" in ct:
            html = data.decode("utf-8", errors="replace")
            m = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE)
            title = m.group(1).strip() if m else url
            m2 = re.search(r"<body[^>]*>(.*?)</body>", html, re.DOTALL | re.IGNORECASE)
            body = m2.group(1) if m2 else html
            ex = _TextExtractor()
            ex.feed(body)
            return f"# {title}\n\n{ex.get_text()[:6000]}"
        elif "application/json" in ct:
            return json.dumps(json.loads(data), indent=2, ensure_ascii=False)[:6000]
        else:
            return data.decode("utf-8", errors="replace")[:6000]
    except Exception as e:
        return f"ERROR: Parse failed for {url}: {e}"
