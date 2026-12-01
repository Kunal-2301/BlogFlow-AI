import json

import httpx
import pytest
import respx

from app.search.base import SearchAuthError, SearchError
from app.search.brave import BraveSearch
from app.search.tavily import TavilySearch

ARXIV = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1</id>
<title>Agents  paper</title><summary>S</summary><published>2026-01-05T00:00:00Z</published><link href="http://arxiv.org/abs/1"/></entry></feed>"""


@respx.mock
async def test_tavily_maps_freshness_and_dates():
    route = respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={"results": [
        {"url": "https://a.com/1", "title": "A", "content": "snip", "score": 0.9, "published_date": "2026-02-01"},
        {"url": "https://b.com/2", "title": "B", "content": "x"}]}))
    res = await TavilySearch("k").search("q", kind="news", freshness="7d", include_domains=["a.com"])
    body = json.loads(route.calls[0].request.content)
    assert body["topic"] == "news" and body["days"] == 7 and body["include_domains"] == ["a.com"]
    assert route.calls[0].request.headers["authorization"] == "Bearer k"
    assert res[0].published_at.year == 2026 and res[1].published_at is None  # unknown stays unknown
    assert res[0].domain == "a.com"


@respx.mock
async def test_tavily_errors():
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(401))
    with pytest.raises(SearchAuthError):
        await TavilySearch("bad").search("q")
    with pytest.raises(SearchAuthError):
        await TavilySearch(None).search("q")
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(500))
    with pytest.raises(SearchError):
        await TavilySearch("k").search("q")


@respx.mock
async def test_brave_web_and_news():
    r = respx.get("https://api.search.brave.com/res/v1/web/search").mock(return_value=httpx.Response(200, json={"web": {"results": [
        {"url": "https://x.com/a", "title": "<b>T</b>", "description": "d", "page_age": "2026-04-01T00:00:00", "meta_url": {"hostname": "x.com"}}]}}))
    res = await BraveSearch("k").search("q", freshness="24h", exclude_domains=["spam.com"])
    p = r.calls[0].request.url.params
    assert p["freshness"] == "pd" and "-site:spam.com" in p["q"]
    assert res[0].title == "T" and res[0].published_at.month == 4
    respx.get("https://api.search.brave.com/res/v1/news/search").mock(return_value=httpx.Response(200, json={"results": [{"url": "https://n.com/1", "title": "N", "description": "x"}]}))
    assert (await BraveSearch("k").search("q", kind="news"))[0].url == "https://n.com/1"


@respx.mock
async def test_arxiv_papers():
    from app.search.arxiv import ArxivSearch
    respx.get("https://export.arxiv.org/api/query").mock(return_value=httpx.Response(200, text=ARXIV))
    res = await ArxivSearch().search("agents")
    assert res[0].title == "Agents paper" and res[0].published_at.year == 2026 and res[0].publisher == "arXiv"
