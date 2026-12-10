from app.services.history_logic import REVOKED_NOTICE, apply_revocation, cited_doc_ids, make_title


def _a(content, *doc_ids):
    return {"role": "assistant", "content": content, "citations": [{"doc_id": d} for d in doc_ids]}


def test_answers_with_accessible_sources_are_kept():
    out = apply_revocation([_a("ok", "d1", "d2")], {"d1", "d2"})
    assert out[0]["content"] == "ok" and out[0]["redacted"] is False and len(out[0]["citations"]) == 2


def test_answer_citing_a_revoked_or_deleted_document_is_hidden_entirely():
    out = apply_revocation([_a("secret salary text", "d1", "d_hr")], {"d1"})     # d_hr: no access any more
    assert out[0]["content"] == REVOKED_NOTICE
    assert out[0]["citations"] == [] and out[0]["redacted"] is True


def test_citation_without_doc_id_cannot_be_verified_so_it_is_hidden():
    msg = {"role": "assistant", "content": "x", "citations": [{"filename": "a.pdf"}]}
    assert apply_revocation([msg], {"d1"})[0]["redacted"] is True


def test_user_messages_and_citation_free_answers_are_untouched():
    msgs = [{"role": "user", "content": "q", "citations": []}, _a("no sources")]
    out = apply_revocation(msgs, set())
    assert [m["redacted"] for m in out] == [False, False] and out[1]["content"] == "no sources"


def test_cited_doc_ids_collects_across_messages():
    assert cited_doc_ids([_a("x", "d1"), _a("y", "d2", "d1"), {"role": "user", "content": "q"}]) == {"d1", "d2"}


def test_make_title():
    assert make_title("  How   many days\nof leave?  ") == "How many days of leave?"
    assert make_title("") == "New chat"
    long = make_title("word " * 40)
    assert len(long) <= 60 and long.endswith("…")
