from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.graph import nodes as n
from app.graph.state import BlogState


def build_graph(checkpointer=None):
    g = StateGraph(BlogState)
    g.add_node("plan", n.plan_node)
    g.add_node("plan_approval", n.plan_approval_node)
    g.add_node("web_search", n.search_node)
    g.add_node("extract", n.extract_node)
    g.add_node("assess", n.assess_node)
    g.add_node("synthesize", n.synthesize_node)
    g.add_node("verify", n.verify_node)
    g.add_node("outline", n.outline_node)
    g.add_node("outline_approval", n.outline_approval_node)
    g.add_node("write", n.write_node)
    g.add_node("review", n.review_node)
    g.add_node("revise", n.revise_node)
    g.add_node("seo", n.seo_node)
    g.add_node("cover_image", n.image_node)
    g.add_node("validate", n.validate_node)

    g.add_edge(START, "plan")
    g.add_edge("plan", "plan_approval")
    g.add_conditional_edges("plan_approval", n.route_after_plan_approval, {"plan": "plan", "web_search": "web_search"})
    g.add_edge("web_search", "extract")
    g.add_edge("extract", "assess")
    g.add_edge("assess", "synthesize")
    g.add_edge("synthesize", "verify")
    g.add_conditional_edges("verify", n.route_after_verify, {"web_search": "web_search", "outline": "outline"})
    g.add_edge("outline", "outline_approval")
    g.add_conditional_edges("outline_approval", n.route_after_outline_approval, {"outline": "outline", "write": "write"})
    g.add_edge("write", "review")
    g.add_conditional_edges("review", n.route_after_review, {"revise": "revise", "seo": "seo"})
    g.add_edge("revise", "review")
    g.add_edge("seo", "cover_image")
    g.add_edge("cover_image", "validate")
    g.add_edge("validate", END)
    return g.compile(checkpointer=checkpointer)
