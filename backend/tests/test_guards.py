from app.agents.guards import check_article, quote_in_text

SRC = {"S1": "OpenAI said that the new coding agent resolved 45% of issues on the benchmark, a record for autonomous tools in 2026. "
             "Developers reported that review time dropped while the team kept humans in the approval loop for every merge."}


def test_quote_in_text_normalises():
    assert quote_in_text("resolved 45% of issues on the benchmark", SRC["S1"])
    assert not quote_in_text("resolved 99% of issues on the benchmark", SRC["S1"])


def test_invalid_citation_and_fabricated_quote_and_number():
    md = ('Teams adopted agents widely this year [S1]. Another [S9] claim here.\n\n'
          'A leader said "we have completely reinvented how software gets built forever" in a talk. It grew 77% overall.')
    r = check_article(md, SRC)
    assert r.invalid_citations == ["S9"]
    assert r.unverifiable_quotes and any("77%" in n for n in r.unsupported_numbers)
    assert r.blocking


def test_supported_number_ok_and_copy_detected():
    ok = check_article("Agents resolved 45% of issues in the benchmark run [S1].", SRC)
    assert ok.unsupported_numbers == [] and not ok.blocking
    copied = check_article(SRC["S1"], SRC)
    assert copied.overlapping_paragraphs and copied.blocking
