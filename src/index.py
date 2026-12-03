"""Build or update local Qdrant collections from JSONL chunk files."""

import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PointStruct,
    VectorParams,
)
from sentence_transformers import SentenceTransformer
from src.qdrant_store import get_qdrant_client

MODEL_NAME = "BAAI/bge-small-en-v1.5"
VECTOR_SIZE = 384
SITES = ["python_docs", "blog", "company"]
DATA_DIR = Path("data")
_model = None


def _get_client():
    return get_qdrant_client()


def _get_model():
    global _model
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def read_chunks(path):
    with open(path, encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def embedding_text(row, strategy):
    if strategy == "heading":
        return f"{row.get('title', '')} > {row.get('heading_path', '')}\n{row['text']}"
    return row["text"]


def index_rows(rows, strategy, client=None, model=None, recreate=False,
               replace_site=None):
    """Upsert rows into a local collection. Models and client can be injected in tests."""
    client = client or _get_client()
    model = model or _get_model()
    if client.collection_exists(strategy):
        if recreate:
            client.delete_collection(strategy)
            client.create_collection(
                strategy,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
            )
    else:
        client.create_collection(
            strategy,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )
    if replace_site and client.collection_exists(strategy):
        client.delete(
            collection_name=strategy,
            points_selector=FilterSelector(
                filter=Filter(must=[FieldCondition(
                    key="site_id", match=MatchValue(value=replace_site)
                )])
            ),
        )
    if not rows:
        return 0

    vectors = model.encode(
        [embedding_text(row, strategy) for row in rows],
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    points = [
        PointStruct(
            id=str(uuid5(NAMESPACE_URL, row["chunk_id"])),
            vector=vector.tolist(),
            payload=row,
        )
        for row, vector in zip(rows, vectors)
    ]
    for offset in range(0, len(points), 256):
        client.upsert(strategy, points[offset : offset + 256])
    return len(points)


def index_site(site, strategy, recreate=False):
    rows = read_chunks(DATA_DIR / "chunks" / f"{site}_{strategy}.jsonl")
    return index_rows(rows, strategy, recreate=recreate, replace_site=site)


def main():
    client = _get_client()
    model = _get_model()
    for strategy in ("fixed", "heading"):
        rows = []
        for site in SITES:
            rows.extend(read_chunks(DATA_DIR / "chunks" / f"{site}_{strategy}.jsonl"))
        count = index_rows(rows, strategy, client=client, model=model, recreate=True)
        print(f"{strategy}: indexed {count} chunks")


if __name__ == "__main__":
    main()
