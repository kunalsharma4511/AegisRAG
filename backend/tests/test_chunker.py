from app.ingestion.chunker import PageText, approx_token_count, chunk_pages, parse_blocks

TARGET = 60


def _chunks(md: str, page: int = 1, target: int = TARGET, overlap: int = 8):
    return chunk_pages([PageText(page, md)], approx_token_count, target, overlap)


def test_parse_blocks_kinds():
    md = "# Title\n\nSome text.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n\nmore\n```\n"
    kinds = [k for k, _, _ in parse_blocks(md)]
    assert kinds == ["heading", "paragraph", "table", "paragraph"]


def test_heading_path_tracks_nesting():
    long = " ".join(["word"] * 40)
    md = f"# HR\n\n## Leave\n\n{long}\n\n## Pay\n\n{long}\n"
    cs = _chunks(md)
    paths = [c.heading_path for c in cs]
    assert ["HR", "Leave"] in paths and ["HR", "Pay"] in paths


def test_small_sections_merge_instead_of_tiny_chunks():
    md = "# A\n\nshort one.\n\n# B\n\nshort two.\n"
    cs = _chunks(md)
    assert len(cs) == 1 and "short one." in cs[0].text and "short two." in cs[0].text


def test_chunks_respect_budget():
    para = ". ".join(f"Sentence number {i} has several words in it" for i in range(80)) + "."
    cs = _chunks(f"# Doc\n\n{para}\n")
    assert len(cs) > 1
    for c in cs:
        assert approx_token_count(c.embed_text()) <= TARGET + 3, approx_token_count(c.embed_text())


def test_overlap_between_split_pieces():
    para = ". ".join(f"Sentence number {i} has several words in it" for i in range(40)) + "."
    cs = _chunks(para)
    first_tail = cs[0].text.split()[-3:]
    assert " ".join(first_tail) in cs[1].text


def test_table_kept_whole_and_flagged():
    md = "# Pay\n\n| Grade | Band |\n|---|---|\n| L1 | 10 |\n| L2 | 20 |\n"
    cs = _chunks(md, target=200)
    tables = [c for c in cs if c.kind == "table"]
    assert len(tables) == 1 and "| L2 | 20 |" in tables[0].text


def test_big_table_split_repeats_header():
    rows = "\n".join(f"| item{i} | {i * 7} |" for i in range(60))
    md = f"| Name | Value |\n|---|---|\n{rows}\n"
    cs = _chunks(md, target=40)
    tables = [c for c in cs if c.kind == "table"]
    assert len(tables) > 1
    for t in tables:
        assert t.text.startswith("| Name | Value |\n|---|---|")
    assert sum(t.text.count("| item") for t in tables) == 60  # no row lost or duplicated


def test_page_numbers_exact_and_headings_persist_across_pages():
    long = " ".join(["word"] * 30)
    pages = [PageText(1, f"# Policy\n\n{long}\n"), PageText(2, f"{long}\n")]
    cs = chunk_pages(pages, approx_token_count, TARGET, 8)
    assert [c.page_number for c in cs] == [1, 2]
    assert cs[1].heading_path == ["Policy"]


def test_heading_only_content_yields_no_chunk():
    assert _chunks("# Just a title\n") == []


def test_oversized_unbroken_text_is_word_split():
    cs = _chunks(" ".join(["tok"] * 500), target=50)
    assert len(cs) > 5 and all(approx_token_count(c.text) <= 50 for c in cs)
