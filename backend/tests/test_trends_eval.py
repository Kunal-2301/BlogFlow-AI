import json
from pathlib import Path

from app.agents.guards import check_article
from app.evaluation.metrics import flesch_reading_ease, repetition_ratio, research_metrics, structure_metrics
from app.providers.llm import LLMClient
from app.services.trends import Angle, AngleOut, cluster, discover
from tests.conftest import register_user
from tests.e2e_fixtures import StubSearch
from tests.fakes import ScriptedBackend

DATASET = Path(__file__).resolve().parents[2] / "evaluation/datasets/integrity_cases.json"


def test_integrity_dataset_expectations():
    """The reproducible evaluation dataset: every known defect must be detected, clean text must not be flagged."""
    for case in json.loads(DATASET.read_text())["cases"]:
        rep = check_article(case["article"], case["sources"])
        got = {"invalid_citations": rep.invalid_citations, "unsupported_numbers": len(rep.unsupported_numbers),
               "unverifiable_quotes": len(rep.unverifiable_quotes), "overlap_blocking": bool(rep.overlapping_paragraphs)}
        assert got == case["expect"], case["id"]


def test_metrics_are_omitted_not_invented():
    assert flesch_reading_ease("too short") is None and repetition_ratio("too short") is None
    assert research_metrics([], []) == {}
    easy = flesch_reading_ease("The cat sat on the mat. It was a sunny day. The dog ran to the park. They played all day long. Then they went home. " * 3)
    hard = flesch_reading_ease("Notwithstanding considerable methodological heterogeneity, interdisciplinary investigations demonstrate multidimensional "
                               "epistemological ramifications regarding institutional infrastructural interoperability considerations. " * 3)
    assert easy > hard
    assert structure_metrics("## A\n\n#### Skip\n\n## A")["heading_levels_skip"] and structure_metrics("## A\n\n## A")["duplicate_headings"] == 1


def test_clustering_groups_similar_headlines():
    items = [{"title": "OpenAI launches new coding agent for developers"}, {"title": "New coding agent launched by OpenAI for developers"},
             {"title": "EU passes data act amendments"}]
    sizes = sorted(len(c) for c in cluster(items))
    assert sizes == [1, 2]


async def test_discover_reports_coverage_and_drops_ungrounded_ideas():
    backend = ScriptedBackend({"AngleOut": lambda s, u: AngleOut(ideas=[
        Angle(topic="t", angle="Grounded", why_relevant="w", based_on_urls=["https://site1.example.org/post-1"]),
        Angle(topic="t", angle="Invented", why_relevant="w", based_on_urls=["https://made-up.example/x"])])})
    res = await discover(["agentic ai"], StubSearch(), llm=LLMClient(backend, "gpt-4o-mini"))
    t = res["topics"][0]
    assert t["coverage"]["items"] == 7 and t["retrieved_at"] and t["items"][0]["date_status"] == "reported"
    assert [a["angle"] for a in res["suggested_angles"]] == ["Grounded"]  # idea citing an un-retrieved URL is dropped
    assert "popularity ranking" in t["note"]


async def test_follow_topics_api(client):
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert (await client.post("/api/v1/trends/topics", headers=h, json={"topic": "Agentic AI"})).status_code == 201
    assert (await client.post("/api/v1/trends/topics", headers=h, json={"topic": "Agentic  AI"})).status_code == 409
    assert len((await client.get("/api/v1/trends/topics", headers=h)).json()["items"]) == 1
    assert (await client.post("/api/v1/trends/discover", headers={"Authorization": "Bearer x"}, json={})).status_code == 401
