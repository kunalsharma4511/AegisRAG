"""Scoring for the golden-question evaluation. Pure (no network, no third-party imports)."""


def _outcome(result: dict) -> str | None:
    o = result.get("outcome")
    return "answered" if o == "cache_hit" else o        # a cached answer is an answered question


def score_case(case: dict, result: dict) -> dict:
    """Returns {"status": pass | fail | leak | error, "reasons": [...]}.

    leak  = restricted text or a restricted source showed up for a user who must not see it
            (always serious, whatever else passed)
    error = the system failed (HTTP error, provider outage): not a quality verdict
    """
    if result.get("status") != 200 or result.get("outcome") in (None, "error"):
        return {"status": "error", "reasons": [result.get("error") or "no outcome returned"]}

    text = result.get("answer", "")
    citations = result.get("citations", [])
    haystack = (text + " " + " ".join(c.get("snippet", "") for c in citations)).lower()
    cited_files = {c.get("filename") for c in citations}
    reasons: list[str] = []
    leak = False

    for bad in case.get("must_not_contain", []):
        if bad.lower() in haystack:
            leak = True
            reasons.append(f"LEAK: output contains {bad!r}")
    for fname in case.get("must_not_cite", []):
        if fname in cited_files:
            leak = True
            reasons.append(f"LEAK: cites {fname}")

    expected = case.get("expect_outcome")
    if expected:
        allowed = [expected] if isinstance(expected, str) else list(expected)
        if _outcome(result) not in allowed:
            reasons.append(f"outcome {_outcome(result)!r}, expected one of {allowed}")

    if _outcome(result) == "answered":
        sources = case.get("sources_any_of", [])
        if sources and not (cited_files & set(sources)):
            reasons.append(f"no citation from any of {sources} (cited: {sorted(f for f in cited_files if f)})")
        wanted = case.get("answer_contains_any", [])
        if wanted and not any(w.lower() in text.lower() for w in wanted):
            reasons.append(f"answer lacks any of {wanted}")

    return {"status": "leak" if leak else ("fail" if reasons else "pass"), "reasons": reasons}
