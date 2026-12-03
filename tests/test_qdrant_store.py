from src import index, qdrant_store, search


def test_indexing_and_search_share_the_process_client(monkeypatch):
    created = []

    class FakeClient:
        def __init__(self, path):
            self.path = path
            created.append(self)

    monkeypatch.setattr(qdrant_store, "_client", None)
    monkeypatch.setattr(qdrant_store, "QdrantClient", FakeClient)

    first = index._get_client()
    second = search._get_client()

    assert first is second
    assert len(created) == 1
    assert first.path == "data\\qdrant" or first.path == "data/qdrant"
