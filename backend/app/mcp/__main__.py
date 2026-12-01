import sys

from app.extraction.fetcher import PoliteFetcher
from app.mcp.research_server import ResearchContext, build_research_server
from app.search.arxiv import ArxivSearch
from app.search.factory import build_search_provider

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "research"
    if which == "research":
        build_research_server(ResearchContext(build_search_provider(), ArxivSearch(), PoliteFetcher())).run()
    elif which == "content":
        from app.core.config import get_settings
        from app.mcp.content_server import ContentContext, build_content_server
        from app.providers.llm import LLMClient, build_backend
        s = get_settings()
        build_content_server(ContentContext(LLMClient(build_backend(s.llm_provider), s.llm_model))).run()
    else:
        sys.exit("usage: python -m app.mcp [research|content]")
