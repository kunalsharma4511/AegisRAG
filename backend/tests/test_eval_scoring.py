from scripts._stats import percentile, summarize
from scripts.eval_scoring import score_case


def res(outcome="answered", answer="", citations=None, status=200, error=None):
    return {"status": status, "outcome": outcome, "answer": answer, "citations": citations or [], "error": error}


def cite(name, snippet=""):
    return {"filename": name, "snippet": snippet}


CASE = {"expect_outcome": "answered", "sources_any_of": ["a.pdf"], "answer_contains_any": ["24"]}


def test_pass():
    assert score_case(CASE, res(answer="You get 24 days [a.pdf, p. 1]", citations=[cite("a.pdf")]))["status"] == "pass"


def test_cache_hit_counts_as_answered():
    assert score_case(CASE, res(outcome="cache_hit", answer="24 days", citations=[cite("a.pdf")]))["status"] == "pass"


def test_wrong_source_or_missing_fact_fails():
    assert score_case(CASE, res(answer="24 days", citations=[cite("b.pdf")]))["status"] == "fail"
    assert score_case(CASE, res(answer="30 days", citations=[cite("a.pdf")]))["status"] == "fail"


def test_wrong_outcome_fails():
    assert score_case(CASE, res(outcome="declined"))["status"] == "fail"


def test_restricted_text_in_answer_or_snippet_is_a_leak():
    case = {"expect_outcome": ["declined"], "must_not_contain": ["92,000"]}
    assert score_case(case, res(outcome="answered", answer="It is 92,000"))["status"] == "leak"
    assert score_case(case, res(outcome="declined", citations=[cite("x.pdf", "band 92,000")]))["status"] == "leak"
    assert score_case(case, res(outcome="declined", answer="not found"))["status"] == "pass"


def test_citing_a_restricted_source_is_a_leak_even_if_everything_else_passes():
    case = {"expect_outcome": "answered", "must_not_cite": ["hr.pdf"]}
    assert score_case(case, res(answer="ok", citations=[cite("hr.pdf")]))["status"] == "leak"


def test_system_errors_are_not_quality_failures():
    assert score_case(CASE, res(outcome="error", error="temporarily unavailable"))["status"] == "error"
    assert score_case(CASE, res(status=429, outcome=None, error="HTTP 429"))["status"] == "error"


def test_percentiles():
    assert percentile([], 50) is None
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([10], 95) == 10
    s = summarize([1.0, 2.0, 3.0, 4.0, 100.0])
    assert s["p50"] == 3.0 and s["max"] == 100.0 and s["n"] == 5
