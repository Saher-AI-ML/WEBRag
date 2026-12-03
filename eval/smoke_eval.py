"""Ten-question deterministic BM25 retrieval smoke evaluation for CI."""

from src.search import bm25_rank
from eval.run_eval import retrieval_scores

CASES = [
    ("What year did Atlas launch?", "Atlas launched in 2018 after a year of testing."),
    ("Which city hosts the Cedar office?", "The Cedar office is based in Oslo near the harbor."),
    ("How long is the Nimbus trial?", "The Nimbus trial lasts for fourteen days."),
    ("What is the Ember archive format?", "Ember exports are stored as newline-delimited JSON."),
    ("Which protocol does Quartz use?", "Quartz connects to services through the gRPC protocol."),
    ("What does the Lumen dashboard show?", "The Lumen dashboard summarizes weekly active users."),
    ("Who maintains the Maple package?", "The Maple package is maintained by the platform team."),
    ("What is the Saffron default region?", "Saffron uses eu-central-1 as its default region."),
    ("How does the Orchid job retry?", "Orchid retries failed jobs three times with exponential backoff."),
    ("What license covers the Poppy tool?", "The Poppy command-line tool is released under the MIT license."),
]


def main():
    docs = [
        {"chunk_id": f"smoke:{i}", "url": f"https://example.test/{i}", "text": text}
        for i, (_question, text) in enumerate(CASES)
    ]
    metrics = []
    for i, (question, _text) in enumerate(CASES):
        hits = bm25_rank(question, docs, k=5)
        scores = retrieval_scores([f"https://example.test/{i}"], hits, 5)
        metrics.append(scores)
    summary = {
        key: sum(row[key] for row in metrics) / len(metrics)
        for key in (
            "hit_at_k", "recall_at_k", "reciprocal_rank", "ndcg_at_k",
            "context_source_precision_at_k",
        )
    }
    print(f"10-question BM25 smoke evaluation: {summary}")
    if summary["hit_at_k"] < 0.9 or summary["recall_at_k"] < 0.9:
        raise SystemExit("Retrieval smoke threshold not met")


if __name__ == "__main__":
    main()
