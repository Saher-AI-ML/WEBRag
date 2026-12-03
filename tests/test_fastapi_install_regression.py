import json
from pathlib import Path

from src.search import _rerank


def test_fastapi_install_question_keeps_official_installation_page_as_gold():
    rows = [
        json.loads(line)
        for line in Path("eval/benchmark.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    case = next(row for row in rows if row["id"] == "fastapi-install-standard")

    assert case["question"] == (
        "What command is used to install FastAPI with its standard optional dependencies?"
    )
    assert case["gold_urls"] == ["https://fastapi.tiangolo.com/tutorial/"]


def test_fastapi_install_reranker_uses_section_metadata(monkeypatch):
    question = "What command is used to install FastAPI with its standard optional dependencies?"
    tutorial = {
        "chunk_id": "install-section",
        "title": "Tutorial - User Guide",
        "heading_path": "FastAPI installation options",
        "url": "https://fastapi.tiangolo.com/tutorial/",
        "text": 'Install FastAPI with pip install "fastapi[standard]".',
    }
    release = {
        "chunk_id": "release-history",
        "title": "Release Notes",
        "heading_path": "Features",
        "url": "https://fastapi.tiangolo.com/release-notes/",
        "text": "Installing FastAPI now includes standard dependencies.",
    }

    class SectionAwareReranker:
        def predict(self, pairs, show_progress_bar=False):
            return [2.0 if "FastAPI installation options" in text else 1.0
                    for _query, text in pairs]

    monkeypatch.setattr("src.search._reranker", SectionAwareReranker())
    hits = _rerank(question, [(0.9, release), (0.8, tutorial)], keep=2)

    assert hits[0][1]["url"] == "https://fastapi.tiangolo.com/tutorial/"
