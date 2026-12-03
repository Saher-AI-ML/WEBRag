import math

from eval.run_eval import citation_scores, retrieval_scores


def test_retrieval_metrics_ignore_repeated_chunks_from_one_source():
    hits = [
        (0.9, {"url": "https://docs.test/other", "text": "unrelated"}),
        (0.8, {"url": "https://docs.test/other/", "text": "overlapping chunk"}),
        (0.7, {"url": "https://docs.test/gold", "text": "direct evidence"}),
    ]
    scores = retrieval_scores(["https://docs.test/gold"], hits, k=5)

    assert scores["hit_at_k"] == 1.0
    assert scores["recall_at_k"] == 1.0
    assert scores["reciprocal_rank"] == 0.5
    assert scores["ndcg_at_k"] == 1 / math.log2(3)
    assert scores["context_source_precision_at_k"] == 0.5


def test_citation_metrics_check_the_cited_sources():
    scores = citation_scores(
        ["https://docs.test/install"],
        [{"number": 2, "url": "https://docs.test/install"}],
        citation_numbers=[2],
        invalid_numbers=[],
    )
    assert scores == {
        "citation_reference_validity": 1.0,
        "citation_source_precision": 1.0,
        "citation_source_recall": 1.0,
    }
