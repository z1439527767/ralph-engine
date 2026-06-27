"""
web.py — Web search & fetch tools for the engine.

WebSearch: search the web via API
WebFetch: fetch and parse a URL as markdown
"""
import json, urllib.request, urllib.parse, re
from html.parser import HTMLParser


class TextExtractor(HTMLParser):
    """Extract readable text from HTML, stripping tags and scripts."""
    def __init__(self):
        super().__init__()
        self.text = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript', 'iframe'):
            self.skip = True

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript', 'iframe'):
            self.skip = False
        if tag in ('p', 'br', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'div', 'tr'):
            self.text.append('\n')

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip() + ' ')

    def get_text(self) -> str:
        raw = ''.join(self.text)
        # Collapse whitespace
        raw = re.sub(r'\n{3,}', '\n\n', raw)
        raw = re.sub(r' {2,}', ' ', raw)
        return raw[:8000]


def web_search(query: str, max_results: int = 5) -> str:
    """Search the web and return results with titles, URLs, and snippets."""
    try:
        encoded = urllib.parse.quote(query)
        url = f"https://html.duckduckgo.com/html/?q={encoded}"

        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode('utf-8', errors='replace')

        # Extract results
        results = []
        # DuckDuckGo HTML result pattern
        links = re.findall(
            r'<a[^>]*class="result__a"[^>]*href="([^"]*)"[^>]*>(.*?)</a>',
            html, re.DOTALL
        )
        snippets = re.findall(
            r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
            html, re.DOTALL
        )

        for i, (href, title) in enumerate(links[:max_results]):
            title_clean = re.sub(r'<[^>]+>', '', title).strip()
            snippet = ''
            if i < len(snippets):
                snippet = re.sub(r'<[^>]+>', '', snippets[i]).strip()
            results.append(f"{i+1}. **{title_clean}**\n   {href}\n   {snippet}")

        return '\n\n'.join(results) if results else f"No results for: {query}"

    except Exception as e:
        return f"Search failed: {e}"


def web_fetch(url: str) -> str:
    """Fetch a URL and return its content as readable text."""
    try:
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url

        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

        with urllib.request.urlopen(req, timeout=20) as resp:
            content_type = resp.headers.get('Content-Type', '')
            data = resp.read()

            if 'text/html' in content_type:
                html = data.decode('utf-8', errors='replace')
                # Extract title
                title_match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE)
                title = title_match.group(1).strip() if title_match else url

                # Extract body text
                body_match = re.search(r'<body[^>]*>(.*?)</body>', html, re.DOTALL | re.IGNORECASE)
                body = body_match.group(1) if body_match else html

                extractor = TextExtractor()
                extractor.feed(body)
                text = extractor.get_text()

                return f"# {title}\n\n{text[:6000]}"

            elif 'application/json' in content_type:
                return json.dumps(json.loads(data), indent=2, ensure_ascii=False)[:6000]

            else:
                return data.decode('utf-8', errors='replace')[:6000]

    except Exception as e:
        return f"Fetch failed: {e}"
