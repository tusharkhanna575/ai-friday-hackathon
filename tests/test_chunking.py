from backend.services.chunking import MAX_CHARS, chunk_pages
from backend.services.knowledge import parse_text

PAGES = [
    "ACME Pump Manual\n1. Safety Overview\nIsolate power first.\n2. Pump Service\n2.1 Seal Replacement\n"
    "1. Turn off power\n2. Drain the casing.\n3. Remove the old seal\nPage 1 of 3",
    "ACME Pump Manual\n4. Fit the new seal and torque to 25 Nm.\n2.2 Bearing Lubrication\nUse grease:\n- type A\n- type B\nPage 2 of 3",
    "ACME Pump Manual\n3. Fault Codes\n• E01: Overheat.\n• E02: Low pressure.\nPage 3 of 3",
]


def test_procedure_stays_whole_across_pages():
    chunk = next(c for c in chunk_pages(PAGES) if "Turn off power" in c.text)
    assert chunk.text.startswith("Pump Service > Seal Replacement:")
    assert chunk.text.index("Turn off power") < chunk.text.index("Drain") < chunk.text.index("25 Nm")
    assert (chunk.page, chunk.section) == (1, "2. Pump Service > 2.1 Seal Replacement")


def test_definitions_split_but_plain_lists_do_not():
    texts = [c.text for c in chunk_pages(PAGES)]
    assert "Fault Codes: E01: Overheat." in texts and "Fault Codes: E02: Low pressure." in texts
    assert any("type A" in t and "type B" in t for t in texts)


def test_headers_and_page_numbers_are_dropped():
    assert not any("ACME" in c.text or "of 3" in c.text for c in chunk_pages(PAGES))


def test_long_text_splits_at_sentences_with_overlap():
    sentences = [f"Sentence number {i} explains one part of the pump." for i in range(60)]
    chunks = [c.text for c in chunk_pages([" ".join(sentences)])]
    assert len(chunks) > 1
    assert all(len(c) <= MAX_CHARS and c.endswith(".") for c in chunks)
    assert all(s in " ".join(chunks) for s in sentences)
    assert chunks[1].startswith(chunks[0][chunks[0].rindex("Sentence"):])


def test_text_without_breaks_is_still_bounded():
    assert all(len(c.text) <= MAX_CHARS for c in chunk_pages(["x" * 5000, "word " * 2000]))


def test_markdown():
    [passage] = parse_text(b"# Pumps\n## Seals\nReplace yearly.", "a.md")
    assert passage.text == "Pumps > Seals: Replace yearly." and passage.source == "a.md, section Pumps > Seals"
