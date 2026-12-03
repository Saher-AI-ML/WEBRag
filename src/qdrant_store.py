"""Shared Qdrant client for the local on-disk database."""

from pathlib import Path

from qdrant_client import QdrantClient

_client = None


def get_qdrant_client():
    """Return the process-wide client so local storage is opened only once."""
    global _client
    if _client is None:
        _client = QdrantClient(path=str(Path("data") / "qdrant"))
    return _client
