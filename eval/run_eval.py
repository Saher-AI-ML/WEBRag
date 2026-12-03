"""Config-driven retrieval baseline and optional RAGAS generation evaluation."""

import argparse
import json
import math
import os
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import yaml
from dotenv import load_dotenv

from src.answer import answer
from src.search import search

load_dotenv()


def load_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def retrieval_scores(gold_urls, hits, k):
    if not gold_urls:
        return None
    urls = list(dict.fromkeys(_canonical_url(row.get("url", ""))
                              for _score, row in hits[:k]))
    gold = {_canonical_url(url) for url in gold_urls}
    found_ranks = [rank for rank, url in enumerate(urls, start=1) if url in gold]
    dcg = sum(1.0 / math.log2(rank + 1)
              for rank, url in enumerate(urls, start=1) if url in gold)
    ideal_relevant = min(len(gold), k)
    idcg = sum(1.0 / math.log2(rank + 1)
               for rank in range(1, ideal_relevant + 1))
    return {
        "hit_at_k": float(bool(found_ranks)),
        "recall_at_k": len(set(urls) & gold) / len(gold),
        "reciprocal_rank": 1.0 / found_ranks[0] if found_ranks else 0.0,
        "ndcg_at_k": dcg / idcg if idcg else 0.0,
        "context_source_precision_at_k": len(set(urls) & gold) / len(urls) if urls else 0.0,
    }


def citation_scores(gold_urls, citations, citation_numbers, invalid_numbers):
    cited_urls = list(dict.fromkeys(_canonical_url(item.get("url", ""))
                                    for item in citations))
    gold = {_canonical_url(url) for url in gold_urls}
    valid_fraction = (
        (len(set(citation_numbers)) - len(invalid_numbers)) / len(set(citation_numbers))
        if citation_numbers else 0.0
    )
    return {
        "citation_reference_validity": valid_fraction,
        "citation_source_precision": (
            len(set(cited_urls) & gold) / len(cited_urls)
            if cited_urls and gold else (1.0 if not cited_urls else 0.0)
        ),
        "citation_source_recall": float(bool(set(cited_urls) & gold)) if gold else None,
    }


def _canonical_url(url):
    if not url:
        return ""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def _mean(values):
    return statistics.fmean(values) if values else None


def run(config_path, limit=None, generation=False, with_ragas=False,
        question_ids=None, ragas_metrics=None):
    config = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    rows = load_jsonl(config["dataset"])
    if question_ids:
        requested = set(question_ids)
        found = {row["id"] for row in rows if row["id"] in requested}
        missing = requested - found
        if missing:
            raise ValueError(f"Question IDs not found in dataset: {', '.join(sorted(missing))}")
        rows = [row for row in rows if row["id"] in requested]
    if limit:
        rows = rows[:limit]

    strategy = config.get("strategy", "fixed")
    retrieval = config.get("retrieval", "dense")
    top_k = int(config.get("top_k", 5))
    rerank = bool(config.get("rerank", False))
    rewrite = bool(config.get("rewrite_query", False))
    run_generation = generation or with_ragas or bool(config.get("generation", False))
    outputs, retrieval_metric_rows = [], []
    latencies, prompt_tokens, completion_tokens = [], [], []
    citation_metric_rows = []

    for row in rows:
        start = time.perf_counter()
        hits = search(
            row["question"], strat=strategy, site=row["site_id"], k=top_k,
            mode=retrieval, rerank=rerank, candidate_k=max(top_k * 4, 20),
        )
        retrieval_latency = time.perf_counter() - start
        scores = retrieval_scores(row.get("gold_urls", []), hits, top_k)
        if scores is not None:
            retrieval_metric_rows.append(scores)
        output = {
            "id": row["id"],
            "site_id": row["site_id"],
            "question": row["question"],
            "reference": row["reference"],
            "gold_urls": row.get("gold_urls", []),
            "retrieved_urls": [payload.get("url", "") for _score, payload in hits],
            "retrieved_contexts": [payload.get("text", "") for _score, payload in hits],
            "retrieval_latency_seconds": retrieval_latency,
            "retrieval_metrics": scores,
        }
        if run_generation:
            result = answer(
                row["question"], strat=strategy, site=row["site_id"], k=top_k,
                mode=retrieval, rerank=rerank, history=row.get("history", []),
                rewrite=rewrite,
            )
            output["response"] = result["answer"]
            output["retrieved_contexts"] = result["contexts"]
            output["retrieved_urls"] = result["urls"]
            output["citations"] = result["citations"]
            citation_metrics = citation_scores(
                row.get("gold_urls", []), result.get("citations", []),
                result.get("citation_numbers", []),
                result.get("invalid_citation_numbers", []),
            )
            output["citation_metrics"] = citation_metrics
            if citation_metrics is not None:
                citation_metric_rows.append(citation_metrics)
            output["usage"] = result.get("usage", {})
            if output["usage"].get("latency_seconds") is not None:
                latencies.append(output["usage"]["latency_seconds"])
            if output["usage"].get("prompt_tokens") is not None:
                prompt_tokens.append(output["usage"]["prompt_tokens"])
            if output["usage"].get("completion_tokens") is not None:
                completion_tokens.append(output["usage"]["completion_tokens"])
        outputs.append(output)

    summary = {
        "config": config.get("name", Path(config_path).stem),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "questions": len(outputs),
        "retrieval": {
            metric: _mean([item[metric] for item in retrieval_metric_rows])
            for metric in (
                "hit_at_k", "recall_at_k", "reciprocal_rank", "ndcg_at_k",
                "context_source_precision_at_k",
            )
        },
        "retrieval_latency_seconds_mean": _mean(
            [item["retrieval_latency_seconds"] for item in outputs]
        ),
        "generation": {
            "answer_latency_seconds_mean": _mean(latencies),
            "prompt_tokens_total": sum(prompt_tokens),
            "completion_tokens_total": sum(completion_tokens),
            "citation": {
                metric: _mean([
                    row[metric] for row in citation_metric_rows if row[metric] is not None
                ])
                for metric in (
                    "citation_reference_validity", "citation_source_precision",
                    "citation_source_recall",
                )
            },
        } if run_generation else None,
    }
    if with_ragas:
        try:
            summary["ragas"] = run_ragas(outputs, metric_names=ragas_metrics)
        except Exception as exc:
            summary["ragas"] = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            }

    results_dir = Path(config.get("results_dir", "eval/results"))
    results_dir.mkdir(parents=True, exist_ok=True)
    run_name = f"{summary['config']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    (results_dir / f"{run_name}.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    with (results_dir / f"{run_name}.jsonl").open("w", encoding="utf-8") as stream:
        for output in outputs:
            stream.write(json.dumps(output, ensure_ascii=False) + "\n")
    return summary


def run_ragas(outputs, metric_names=None):
    """Run RAGAS 0.4 metrics sequentially, using the separate judge model."""
    import asyncio
    from openai import AsyncOpenAI
    from ragas.embeddings import HuggingFaceEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecision,
        ContextRecall,
        Faithfulness,
    )

    answer_model = os.getenv("ANSWER_MODEL", "")
    judge_model = os.getenv("JUDGE_MODEL", "")
    if not judge_model:
        raise RuntimeError("Set JUDGE_MODEL in .env before running RAGAS")
    if answer_model and judge_model == answer_model:
        raise RuntimeError("JUDGE_MODEL must differ from ANSWER_MODEL")
    base_url = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    api_key = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY")
    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
    judge = llm_factory(judge_model, client=client)
    embeddings = HuggingFaceEmbeddings(model="BAAI/bge-small-en-v1.5", device="cpu")
    available_metrics = {
        "faithfulness": Faithfulness(llm=judge),
        "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
        "context_precision": ContextPrecision(llm=judge),
        "context_recall": ContextRecall(llm=judge),
    }
    metrics = (
        {name: metric for name, metric in available_metrics.items()
         if name in metric_names}
        if metric_names else available_metrics
    )
    unknown_metrics = set(metric_names or ()) - set(available_metrics)
    if unknown_metrics:
        raise ValueError(f"Unknown RAGAS metrics: {', '.join(sorted(unknown_metrics))}")

    async def score_all():
        values = {name: [] for name in metrics}
        for row in outputs:
            sample = {
                "user_input": row["question"],
                "response": row.get("response", ""),
                "retrieved_contexts": row.get("retrieved_contexts", []),
                "reference": row["reference"],
            }
            for name, metric in metrics.items():
                required = {
                    "faithfulness": ("user_input", "response", "retrieved_contexts"),
                    "answer_relevancy": ("user_input", "response"),
                    "context_precision": ("user_input", "reference", "retrieved_contexts"),
                    "context_recall": ("user_input", "retrieved_contexts", "reference"),
                }[name]
                for attempt in range(3):
                    try:
                        result = await metric.ascore(
                            **{key: sample[key] for key in required}
                        )
                        if result.value is not None:
                            values[name].append(float(result.value))
                        break
                    except Exception as exc:  # keep the run alive if one judge call fails
                        message = str(exc)
                        rate_limited = (
                            "ratelimiterror" in type(exc).__name__.lower()
                            or "rate_limit_exceeded" in message.lower()
                            or "rate limit reached" in message.lower()
                        )
                        truncated = "incomplete due to a max_tokens length limit" in message.lower()
                        timed_out = (
                            "timeout" in type(exc).__name__.lower()
                            or "timed out" in message.lower()
                        )
                        if attempt < 2 and (rate_limited or truncated or timed_out):
                            wait_match = re.search(r"try again in ([0-9.]+)s", message)
                            delay = float(wait_match.group(1)) + 0.5 if wait_match else 2 ** attempt
                            retry_reason = (
                                "rate limit" if rate_limited else
                                "truncated output" if truncated else "timeout"
                            )
                            print(
                                f"RAGAS {name} retry {attempt + 1}/2 for {row['id']} "
                                f"after {delay:.1f}s ({retry_reason})",
                                flush=True,
                            )
                            await asyncio.sleep(delay)
                            continue
                        print(f"RAGAS {name} failed for {row['id']}: {exc}", flush=True)
                        break
        return {
            "scores": {name: _mean(scores) for name, scores in values.items()},
            "coverage": {
                name: {"scored": len(scores), "total": len(outputs)}
                for name, scores in values.items()
            },
        }

    return asyncio.run(score_all())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/baseline.yaml")
    parser.add_argument("--limit", type=int, help="Run only the first N questions")
    parser.add_argument("--generation", action="store_true", help="Call the answer LLM")
    parser.add_argument("--ragas", action="store_true", help="Run RAGAS metrics (uses judge API quota)")
    parser.add_argument("--question-ids", nargs="+", help="Evaluate selected benchmark question IDs")
    parser.add_argument(
        "--ragas-metrics", nargs="+",
        choices=("faithfulness", "answer_relevancy", "context_precision", "context_recall"),
        help="Run only these RAGAS metrics (defaults to all four)",
    )
    args = parser.parse_args()
    print(json.dumps(run(
        args.config, args.limit, args.generation, args.ragas,
        question_ids=args.question_ids, ragas_metrics=args.ragas_metrics,
    ), indent=2))


if __name__ == "__main__":
    main()
