from app.agents.guards import quote_in_text
from app.agents.passages import GAP, select_passages
from app.agents.research.agent import is_low_value

FILLER = "\n\n".join(f"Paragraph {i} describes unrelated company history, office locations and hiring plans in general terms." for i in range(60))
KEY = "The benchmark found that the agent resolved 45% of reported issues without human edits."
DOC = "Intro: this article covers coding agents.\n\n" + FILLER + "\n\n" + KEY + "\n\n" + FILLER


def test_relevant_passage_deep_in_the_page_is_selected():
    assert KEY not in DOC[:3500]  # the old behaviour (page head only) would never show it
    out = select_passages(DOC, ["agent resolved issues benchmark"], budget=1500)
    assert KEY in out and out.startswith("Intro:") and GAP.strip() in out and len(out) <= 1500 + 200


def test_short_text_untouched():
    assert select_passages("short text", ["x"]) == "short text"


def test_quote_with_ellipsis_fragments_in_order():
    t = "The model resolved most of the issues in the benchmark. Later, the team said reviews were still required for every merge."
    assert quote_in_text("resolved most of the issues ... reviews were still required for every merge", t)
    assert not quote_in_text("reviews were still required for every merge ... resolved most of the issues", t)  # wrong order
    assert not quote_in_text("resolved ... merge", t)  # fragments too short to be evidence
    assert not quote_in_text("resolved all of the issues ... reviews were still required", t)


def test_low_value_hosts():
    assert is_low_value("https://www.youtube.com/watch?v=x") and is_low_value("https://m.facebook.com/p/1")
    assert is_low_value("https://example.com/shorts/abc") and not is_low_value("https://openai.com/index/introducing-x")
