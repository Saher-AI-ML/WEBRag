"""Dense, BM25 hybrid, and optional cross-encoder retrieval."""

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from qdrant_client.models import FieldCondition, Filter, MatchValue
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer
from src.qdrant_store import get_qdrant_client

MODEL_NAME = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
COMMAND_INTENT_WORDS = {"command", "commands", "instruction", "instructions"}
INSTALL_ACTION_WORDS = {"install", "setup", "configure"}
_model = None
_reranker = None


def _get_model():
    global _model
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def _get_client():
    return get_qdrant_client()


def _tokens(text):
    tokens = re.findall(r"[\w]+", text.lower())
    normalized = []
    for token in tokens:
        if len(token) > 5 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 6 and token.endswith("ation"):
            token = token[:-5]
        elif len(token) > 5 and token.endswith("ing"):
            token = token[:-3]
        elif len(token) > 4 and token.endswith("ed"):
            token = token[:-2]
        elif len(token) > 4 and token.endswith("es"):
            token = token[:-2]
        elif len(token) > 3 and token.endswith("s"):
            token = token[:-1]
        normalized.append(token)
    return normalized


def _searchable_text(row):
    """Include section metadata in lexical matching as well as page content."""
    return "\n".join((row.get("title", ""), row.get("heading_path", ""), row["text"]))


def _metadata_relevance_boost(query, row):
    """Prefer sections whose title/heading names the action requested by a command query."""
    query_tokens = set(_tokens(query))
    metadata_tokens = set(_tokens(" ".join((row.get("title", ""), row.get("heading_path", "")))))
    boost = 0.15 * len(query_tokens & metadata_tokens)
    if query_tokens & COMMAND_INTENT_WORDS and metadata_tokens & INSTALL_ACTION_WORDS:
        boost += 1.5
    return boost


def _canonical_url(url):
    if not url:
        return ""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def _chunk_fingerprint(row):
    normalized = " ".join(row.get("text", "").lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def deduplicate_chunks(ranked):
    """Drop repeated chunk IDs and identical text while retaining the best rank."""
    seen = set()
    unique = []
    for score, row in ranked:
        fingerprint = (row.get("chunk_id"), _chunk_fingerprint(row))
        text_fingerprint = _chunk_fingerprint(row)
        if fingerprint in seen or text_fingerprint in seen:
            continue
        seen.add(fingerprint)
        seen.add(text_fingerprint)
        unique.append((score, row))
    return unique


def diversify_sources(ranked, k, chunks_per_source=2):
    """Return unique source pages, combining their best distinct evidence chunks."""
    sources = {}
    for score, row in ranked:
        source_url = _canonical_url(row.get("url", ""))
        source_key = source_url or row.get("chunk_id", str(len(sources)))
        source = sources.setdefault(source_key, {"score": score, "rows": []})
        fingerprint = _chunk_fingerprint(row)
        if any(_chunk_fingerprint(existing) == fingerprint for existing in source["rows"]):
            continue
        if len(source["rows"]) < chunks_per_source:
            source["rows"].append(row)

    results = []
    for source in sources.values():
        if not source["rows"]:
            continue
        primary = dict(source["rows"][0])
        sections = [
            {
                "heading_path": row.get("heading_path", ""),
                "text": row.get("text", ""),
                "chunk_id": row.get("chunk_id", ""),
            }
            for row in source["rows"]
        ]
        primary["evidence_sections"] = sections
        primary["chunk_ids"] = [section["chunk_id"] for section in sections]
        primary["heading_path"] = " | ".join(
            dict.fromkeys(section["heading_path"] for section in sections
                          if section["heading_path"])
        )
        primary["text"] = "\n\n".join(
            (f"Section: {section['heading_path']}\n" if section["heading_path"] else "")
            + section["text"]
            for section in sections
        )
        results.append((source["score"], primary))
    return results[:k]


@lru_cache(maxsize=12)
def _site_chunks(site, strategy):
    path = Path("data/chunks") / f"{site}_{strategy}.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


@lru_cache(maxsize=32)
def _preferred_language(site):
    """Choose the site's dominant crawled language to avoid ranking translations together."""
    path = Path("data/processed") / site / "pages.jsonl"
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as stream:
        counts = Counter(
            row["language"].split("-", 1)[0].lower()
            for line in stream if line.strip()
            for row in (json.loads(line),)
            if row.get("language")
        )
    return counts.most_common(1)[0][0] if counts else None


def dense_search(query, strategy="fixed", site=None, k=5):
    vector = _get_model().encode(
        QUERY_PREFIX + query, normalize_embeddings=True
    ).tolist()
    conditions = []
    if site:
        conditions.append(FieldCondition(key="site_id", match=MatchValue(value=site)))
        language = _preferred_language(site)
        if language:
            conditions.append(FieldCondition(key="language", match=MatchValue(value=language)))
    query_filter = Filter(must=conditions) if conditions else None
    result = _get_client().query_points(
        strategy, query=vector, query_filter=query_filter, limit=k
    )
    return [(point.score, point.payload) for point in result.points]


def bm25_search(query, strategy="fixed", site=None, k=5):
    sites = [site] if site else sorted(
        path.name[: -len(f"_{strategy}.jsonl")]
        for path in Path("data/chunks").glob(f"*_{strategy}.jsonl")
    )
    rows = [row for name in sites for row in _site_chunks(name, strategy)]
    language = _preferred_language(site) if site else None
    if language:
        rows = [row for row in rows if row.get("language") in (None, language)]
    if not rows:
        return []
    return bm25_rank(query, rows, k)


def bm25_rank(query, rows, k=5):
    if not rows:
        return []
    model = BM25Okapi([_tokens(_searchable_text(row)) for row in rows])
    scores = model.get_scores(_tokens(query))
    order = sorted(range(len(rows)), key=lambda i: scores[i], reverse=True)[:k]
    return [(float(scores[i]), rows[i]) for i in order]


def reciprocal_rank_fusion(*ranked_lists, k=60):
    """Fuse ranked result lists using reciprocal-rank fusion."""
    fused = {}
    payloads = {}
    for ranked in ranked_lists:
        for rank, (_score, payload) in enumerate(ranked, start=1):
            key = payload.get("chunk_id") or payload.get("url", "") + payload.get("text", "")
            fused[key] = fused.get(key, 0.0) + 1.0 / (k + rank)
            payloads[key] = payload
    ordered = sorted(fused, key=fused.get, reverse=True)
    return [(fused[key], payloads[key]) for key in ordered]


def _rerank(query, candidates, keep):
    global _reranker
    if not candidates:
        return []
    if _reranker is None:
        from sentence_transformers import CrossEncoder

        _reranker = CrossEncoder(
            "cross-encoder/ms-marco-MiniLM-L-6-v2", device="cpu"
        )
    pairs = [
        (query, _searchable_text(row[1]))
        for row in candidates
    ]
    scores = _reranker.predict(pairs, show_progress_bar=False)
    reranked = sorted(
        [
            (float(score) + _metadata_relevance_boost(query, row[1]), row[1])
            for score, row in zip(scores, candidates)
        ],
        key=lambda item: item[0],
        reverse=True,
    )
    return reranked[:keep]


def search(query, strat="fixed", site=None, k=5, mode="dense", rerank=False,
           candidate_k=20):
    """Retrieve candidates, keep the best k chunks, then group evidence by source URL."""
    take = max(candidate_k, k * 4, 20)
    if mode == "dense":
        hits = dense_search(query, strat, site, take)
    elif mode == "bm25":
        hits = bm25_search(query, strat, site, take)
    elif mode == "hybrid":
        hits = reciprocal_rank_fusion(
            dense_search(query, strat, site, take),
            bm25_search(query, strat, site, take),
        )
    else:
        raise ValueError("mode must be one of: dense, bm25, hybrid")
    hits = deduplicate_chunks(hits)
    if rerank:
        candidates = hits[:take]
        hits = _rerank(query, candidates, min(k, len(candidates)))
    else:
        hits = hits[:k]
    return diversify_sources(hits, k)


if __name__ == "__main__":
    import sys

    strat, site, question = sys.argv[1], sys.argv[2], sys.argv[3]
    for score, payload in search(question, strat, site):
        print(
            f"{score:.3f}  {payload['url']}\n"
            f"        [{payload.get('heading_path', '')}] {payload['text'][:120]!r}\n"
        )
