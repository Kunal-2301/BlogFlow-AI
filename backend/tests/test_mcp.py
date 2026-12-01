import httpx
import pytest
import respx

from app.agents.schemas import OutlineOut, OutlineSectionItem
from app.extraction.fetcher import PoliteFetcher
from app.mcp.client import McpPermissionError, McpRateLimited, SecureMcpClient
from app.mcp.content_server import ContentContext, build_content_server
from app.mcp.research_server import ResearchContext, build_research_server
from app.providers.llm import LLMClient
from tests.e2e_fixtures import URLS, StubSearch, mount_web
from tests.fakes import ScriptedBackend


async def pub(host):
    return ["93.184.216.34"]


@pytest.fixture
async def mcp_client():
    logs = []

    async def sink(r): logs.append(r)
    with respx.mock(assert_all_called=False) as router:
        mount_web(router)
        async with httpx.AsyncClient() as http:
            research = build_research_server(ResearchContext(StubSearch(), None, PoliteFetcher(client=http, resolver=pub), pub))
            backend = ScriptedBackend({
                "OutlineOut": lambda s, u: OutlineOut(title="T", search_intent="i", angle="a", introduction_plan="p", conclusion_plan="c",
                                                      sections=[OutlineSectionItem(heading="One"), OutlineSectionItem(heading="Two")]),
                "text": lambda s, u: "A short passage [S1]."})
            content = build_content_server(ContentContext(LLMClient(backend, "gpt-4o-mini")))
            yield SecureMcpClient({"research": research, "content": content}, sink=sink, rate_limit=3), logs


async def test_discovery_is_limited_to_granted_tools(mcp_client):
    c, _ = mcp_client
    names = {t["name"] for t in await c.discover("web_research")}
    assert names == {"web_search", "search_news", "search_research_papers"}  # exactly the granted set, nothing else (no fetch/validate)
    ex = {t["name"] for t in await c.discover("extraction")}
    assert ex == {"fetch_article", "extract_article_content", "retrieve_source_metadata"}
    assert await c.discover("unknown_agent") == []
    assert all(t["description"] and t["input_schema"] for t in await c.discover("seo"))


async def test_permission_denied_and_logged(mcp_client):
    c, logs = mcp_client
    with pytest.raises(McpPermissionError):
        await c.call("writer", "research", "fetch_article", {"url": "https://x.com"})
    with pytest.raises(McpPermissionError):
        await c.call("web_research", "content", "export_blog", {"markdown": "x", "title": "t"})
    assert [r["status"] for r in logs] == ["denied", "denied"]


async def test_research_tools_work(mcp_client):
    c, logs = mcp_client
    r = await c.call("web_research", "research", "web_search", {"query": "agentic coding"})
    assert len(r.results) == 7 and r.results[0].published_at.startswith("2026")
    ex = await c.call("extraction", "research", "extract_article_content", {"url": URLS[1]})
    assert ex.status == "ok" and ex.date_status == "verified" and ex.untrusted and "resolved 11%" in ex.text
    md = await c.call("extraction", "research", "retrieve_source_metadata", {"url": URLS[2]})
    assert md.publisher == "Publisher 2" and md.published_at.startswith("2026")
    v = await c.call("source_quality", "research", "validate_source", {"url": URLS[1]})
    assert v.safe_to_fetch and v.https and v.reachable and "not a credibility score" in v.caveat
    assert all(r["status"] == "ok" and r["duration_ms"] >= 0 for r in logs)


async def test_malicious_urls_are_refused_by_tools(mcp_client):
    c, _ = mcp_client
    v = await c.call("source_quality", "research", "validate_source", {"url": "http://169.254.169.254/latest/meta-data"})
    assert v.safe_to_fetch is False
    f = await c.call("extraction", "research", "fetch_article", {"url": "http://127.0.0.1/admin"})
    assert f.status == "unsafe" and f.text_preview == ""


async def test_input_validation_and_rate_limit(mcp_client):
    c, logs = mcp_client
    from fastmcp.exceptions import ToolError
    with pytest.raises(ToolError):
        await c.call("web_research", "research", "web_search", {"query": "x"})  # too short: schema-rejected
    assert logs[-1]["status"] == "error"
    for _ in range(2):
        await c.call("web_research", "research", "web_search", {"query": "valid query"})
    with pytest.raises(McpRateLimited):
        await c.call("web_research", "research", "web_search", {"query": "valid query"})


async def test_content_tools(mcp_client):
    c, _ = mcp_client
    o = await c.call("strategy", "content", "generate_blog_outline", {"topic": "Agentic coding in practice", "findings": "#0 [VERIFIED] x (sources: S1)"})
    assert o.title == "T" and len(o.sections) == 2
    rep = await c.call("editorial", "content", "generate_content_report", {"body": "Agents grew 77% [S9].\n\n## H\n\ntext", "evidence_texts": {"S1": "nothing here"}})
    assert rep.invalid_citations == ["S9"] and rep.unsupported_numbers and rep.headings == ["H"]
    ex = await c.call("publishing", "content", "export_blog", {"markdown": "## A\n\nhi <script>x</script>", "title": "T", "format": "html"})
    assert "<script>" not in ex.content and "<h2" in ex.content
    s = await c.call("writer", "content", "generate_blog_section", {"heading": "H", "key_points": ["a"], "evidence": "[S1] ..."})
    assert s.markdown.startswith("## H")
