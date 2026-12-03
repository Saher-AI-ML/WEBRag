import json
from types import SimpleNamespace

import src.search as search_module
from src.search import (
    bm25_rank,
    deduplicate_chunks,
    diversify_sources,
    _metadata_relevance_boost,
    _preferred_language,
    dense_search,
    reciprocal_rank_fusion,
)


def test_bm25_places_matching_document_first():
    rows = [
        {"chunk_id": "a", "text": "The blue whale lives in oceans.", "url": "a"},
        {"chunk_id": "b", "text": "A red bicycle is used on roads.", "url": "b"},
    ]
    hits = bm25_rank("where does the blue whale live", rows, k=2)
    assert hits[0][1]["chunk_id"] == "a"


def test_reciprocal_rank_fusion_deduplicates_chunks():
    a = (0.9, {"chunk_id": "a", "text": "one"})
    b = (0.8, {"chunk_id": "b", "text": "two"})
    fused = reciprocal_rank_fusion([a, b], [b, a])
    assert len(fused) == 2
    assert fused[0][1]["chunk_id"] == "a"


def test_bm25_matches_title_and_heading_metadata():
    rows = [
        {
            "chunk_id": "generic",
            "title": "FastAPI",
            "heading_path": "FastAPI > Dependencies",
            "text": "A framework for building APIs.",
        },
        {
            "chunk_id": "install",
            "title": "Tutorial - User Guide",
            "heading_path": "FastAPI installation options",
            "text": 'Use pip install "fastapi[standard]".',
        },
    ]
    hits = bm25_rank(
        "What command installs FastAPI with standard optional dependencies?", rows, 2
    )
    assert hits[0][1]["chunk_id"] == "install"


def test_command_query_prefers_matching_action_in_section_heading():
    query = "What command is used to install a package?"
    specific = {"title": "Package Guide", "heading_path": "Package installation"}
    general = {"title": "Package", "heading_path": "Optional dependencies"}
    assert _metadata_relevance_boost(query, specific) > _metadata_relevance_boost(query, general)


def test_preferred_site_language_uses_the_dominant_crawled_language(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    site_dir = tmp_path / "data" / "processed" / "multilingual"
    site_dir.mkdir(parents=True)
    rows = [{"language": "en"}, {"language": "fr"}, {"language": "en-GB"}]
    (site_dir / "pages.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows), encoding="utf-8"
    )
    _preferred_language.cache_clear()

    assert _preferred_language("multilingual") == "en"


def test_dense_search_filters_by_site_and_preferred_language(monkeypatch):
    captured = {}

    class FakeModel:
        def encode(self, *_args, **_kwargs):
            return SimpleNamespace(tolist=lambda: [0.1, 0.2])

    class FakeClient:
        def query_points(self, collection, **kwargs):
            captured["collection"] = collection
            captured.update(kwargs)
            return SimpleNamespace(points=[])

    monkeypatch.setattr(search_module, "_get_model", lambda: FakeModel())
    monkeypatch.setattr(search_module, "_get_client", lambda: FakeClient())
    monkeypatch.setattr(search_module, "_preferred_language", lambda _site: "en")

    dense_search("question", strategy="heading", site="docs", k=5)

    conditions = captured["query_filter"].must
    assert {condition.key: condition.match.value for condition in conditions} == {
        "site_id": "docs",
        "language": "en",
    }


def test_deduplicate_chunks_removes_same_text_from_different_chunk_ids():
    first = (0.9, {"chunk_id": "a", "url": "https://docs.test/a", "text": "same evidence"})
    duplicate = (0.8, {"chunk_id": "b", "url": "https://docs.test/b", "text": "same  evidence"})
    assert deduplicate_chunks([first, duplicate]) == [first]


def test_diversify_sources_merges_chunks_and_returns_one_result_per_url():
    hits = [
        (0.9, {"chunk_id": "a1", "url": "https://docs.test/a/", "heading_path": "Install", "text": "Command A"}),
        (0.8, {"chunk_id": "a2", "url": "https://docs.test/a", "heading_path": "Options", "text": "Option A"}),
        (0.7, {"chunk_id": "b1", "url": "https://docs.test/b", "heading_path": "Install", "text": "Command B"}),
    ]
    results = diversify_sources(hits, k=2)
    assert [row[1]["url"] for row in results] == [
        "https://docs.test/a/", "https://docs.test/b"
    ]
    assert results[0][1]["chunk_ids"] == ["a1", "a2"]
    assert "Option A" in results[0][1]["text"]


def test_reranking_keeps_top_five_candidates_before_source_grouping(monkeypatch):
    candidates = [
        (1.0 - index / 100, {
            "chunk_id": f"chunk-{index}", "url": f"https://docs.test/{index}",
            "title": "Guide", "heading_path": "Section", "text": f"evidence {index}",
        })
        for index in range(20)
    ]
    captured = {}

    def fake_rerank(_query, rows, keep):
        captured["candidate_count"] = len(rows)
        captured["keep"] = keep
        return rows[:keep]

    monkeypatch.setattr(search_module, "dense_search", lambda *_args, **_kwargs: candidates)
    monkeypatch.setattr(search_module, "_rerank", fake_rerank)

    result = search_module.search(
        "query", strat="heading", site="docs", k=5, mode="dense", rerank=True
    )

    assert captured == {"candidate_count": 20, "keep": 5}
    assert len(result) == 5
