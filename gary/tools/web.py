"""Web search and page fetching.

Search backends are chosen in ``[web]`` in the config:

- ``duckduckgo`` (default): no key needed, reads the HTML results page
- ``searxng``: needs ``searxng_url`` pointing at an instance with the JSON format enabled
- ``brave``: needs ``brave_api_key_env`` (default ``BRAVE_API_KEY``)
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx2

from gary import __version__
from gary.tools.base import Tool, ToolContext, ToolResult, truncate

USER_AGENT = f"gary-agent/{__version__}"
FETCH_TIMEOUT = 30.0
DEFAULT_FETCH_CHARS = 20_000
MAX_FETCH_BYTES = 5_000_000
DEFAULT_RESULTS = 8

_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "template", "head", "nav", "footer"})
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "article",
        "pre",
        "blockquote",
        "table",
        "ul",
        "ol",
    }
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        if tag in _SKIP_TAGS and tag != "head":
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in _SKIP_TAGS and tag != "head":
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """Readable text and the page title from an HTML document."""
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip(), " ".join(parser.title.split())


def _client(ctx: ToolContext) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        # X-Gary-Agent: Gary's own API refuses settings changes from its tools (see
        # docs/design/security.md, self-protection)
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "nb,en;q=0.8",
            "X-Gary-Agent": "1",
        },
        timeout=FETCH_TIMEOUT,
        follow_redirects=True,
        transport=ctx.http_transport,
    )


async def web_fetch(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    url = args["url"]
    max_chars = max(500, int(args.get("max_chars", DEFAULT_FETCH_CHARS)))
    if urlparse(url).scheme not in ("http", "https"):
        return ToolResult("Only http and https URLs can be fetched.", is_error=True)
    try:
        async with _client(ctx) as client, client.stream("GET", url) as response:
            if response.status_code >= 400:
                return ToolResult(f"{url} answered HTTP {response.status_code}.", is_error=True)
            content_type = response.headers.get("content-type", "").lower()
            if not any(kind in content_type for kind in ("text", "json", "xml", "html")):
                return ToolResult(
                    f"{url} is not text (content-type: {content_type or 'unknown'}).",
                    is_error=True,
                )
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_FETCH_BYTES:
                    break
            encoding = response.encoding or "utf-8"
            final_url = str(response.url)
    except httpx2.HTTPError as exc:
        return ToolResult(f"Could not fetch {url}: {exc}", is_error=True)

    raw = bytes(body).decode(encoding, "replace")
    if "html" in content_type:
        text, title = html_to_text(raw)
        header = f"# {title}\n{final_url}\n\n" if title else f"{final_url}\n\n"
    else:
        text, header = raw, f"{final_url}\n\n"
    return ToolResult(header + truncate(text, max_chars), source=f"web_fetch {final_url}")


# search backends ---------------------------------------------------------------------------

_DDG_RESULT = re.compile(
    r'<a[^>]*class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>'
    r'(?:.*?class="result__snippet"[^>]*>(?P<snippet>.*?)</a>)?',
    re.DOTALL,
)


def _strip_tags(fragment: str) -> str:
    text, _ = html_to_text(fragment)
    return " ".join(text.split())


def _ddg_url(href: str) -> str:
    """DuckDuckGo wraps result links in a redirect; pull the real address out."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


def parse_duckduckgo(html: str, limit: int) -> list[dict[str, str]]:
    results = []
    for match in _DDG_RESULT.finditer(html):
        results.append(
            {
                "title": _strip_tags(match["title"]),
                "url": _ddg_url(match["href"].replace("&amp;", "&")),
                "snippet": _strip_tags(match["snippet"] or ""),
            }
        )
        if len(results) >= limit:
            break
    return results


async def _search_duckduckgo(client: httpx2.AsyncClient, query: str, limit: int, web: dict):
    response = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
    response.raise_for_status()
    return parse_duckduckgo(response.text, limit)


async def _search_searxng(client: httpx2.AsyncClient, query: str, limit: int, web: dict):
    base = str(web.get("searxng_url", "")).rstrip("/")
    if not base:
        raise ValueError("web.searxng_url is not set in the config")
    response = await client.get(f"{base}/search", params={"q": query, "format": "json"})
    response.raise_for_status()
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
        for r in response.json().get("results", [])[:limit]
    ]


async def _search_brave(client: httpx2.AsyncClient, query: str, limit: int, web: dict):
    key = os.environ.get(str(web.get("brave_api_key_env", "BRAVE_API_KEY")))
    if not key:
        raise ValueError("the Brave API key is not set in the environment")
    response = await client.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": limit},
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
    )
    response.raise_for_status()
    hits = response.json().get("web", {}).get("results", [])
    return [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "snippet": _strip_tags(r.get("description", "")),
        }
        for r in hits[:limit]
    ]


_BACKENDS = {
    "duckduckgo": _search_duckduckgo,
    "searxng": _search_searxng,
    "brave": _search_brave,
}


async def web_search(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    query = args["query"].strip()
    limit = max(1, min(int(args.get("max_results", DEFAULT_RESULTS)), 20))
    backend_name = str(ctx.web.get("search", "duckduckgo"))
    backend = _BACKENDS.get(backend_name)
    if backend is None:
        return ToolResult(f"Unknown web search backend '{backend_name}'.", is_error=True)
    if not query:
        return ToolResult("query must not be empty.", is_error=True)
    try:
        async with _client(ctx) as client:
            results = await backend(client, query, limit, ctx.web)
    except (httpx2.HTTPError, ValueError) as exc:
        return ToolResult(f"Web search failed ({backend_name}): {exc}", is_error=True)
    if not results:
        return ToolResult("[no results]")
    lines = []
    for number, result in enumerate(results, 1):
        lines.append(f"{number}. {result['title']}\n   {result['url']}")
        if result["snippet"]:
            lines.append(f"   {result['snippet']}")
    return ToolResult("\n".join(lines), source=f"web_search {query}")


WEB_FETCH = Tool(
    name="web_fetch",
    description="Fetch a web page or text resource and return it as plain text.",
    input_schema={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "An http or https URL."},
            "max_chars": {
                "type": "integer",
                "description": f"Cut the text after this many characters. "
                f"Default {DEFAULT_FETCH_CHARS}.",
            },
        },
        "required": ["url"],
        "additionalProperties": False,
    },
    run=web_fetch,
    summarize=lambda args: str(args.get("url", "")),
    read_only=True,
)

WEB_SEARCH = Tool(
    name="web_search",
    description=(
        "Search the web. Returns titles, URLs and short snippets. Use web_fetch to read a result."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "max_results": {
                "type": "integer",
                "description": f"Default {DEFAULT_RESULTS}, max 20.",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
    run=web_search,
    summarize=lambda args: str(args.get("query", "")),
    read_only=True,
)
