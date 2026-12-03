from src.chunkers import fixed_chunks, heading_chunks


def test_fixed_chunks_have_overlap():
    chunks = fixed_chunks("abcdefghij", size=6, overlap=2)
    assert [item["text"] for item in chunks] == ["abcdef", "efghij", "ij"]


def test_heading_chunks_preserve_heading_path():
    chunks = heading_chunks("# Parent\n\nIntro\n\n## Child\n\nDetails here.", min_chars=1)
    assert chunks[0]["heading_path"] == "Parent"
    assert chunks[1]["heading_path"] == "Parent > Child"
