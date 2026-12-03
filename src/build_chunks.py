"""Create fixed and heading-aware chunks from extracted page JSONL."""

import json
from pathlib import Path

from src.chunkers import fixed_chunks, heading_chunks

SITES = ["python_docs", "blog", "company"]
STRATEGIES = {"fixed": fixed_chunks, "heading": heading_chunks}


def build_site(site, data_dir="data"):
    root = Path(data_dir)
    source = root / "processed" / site / "pages.jsonl"
    output_dir = root / "chunks"
    output_dir.mkdir(parents=True, exist_ok=True)
    with source.open(encoding="utf-8") as stream:
        pages = [json.loads(line) for line in stream if line.strip()]

    summaries = {}
    for strategy, chunker in STRATEGIES.items():
        rows = []
        for page in pages:
            for index, chunk in enumerate(chunker(page["text"])):
                rows.append({
                    "chunk_id": f"{site}:{strategy}:{page['text_hash'][:8]}:{index}",
                    "site_id": site,
                    "url": page["url"],
                    "title": page["title"],
                    "language": page.get("language"),
                    "content_hash": page.get("content_hash", page["text_hash"]),
                    "crawled_at": page.get("crawled_at"),
                    "heading_path": chunk["heading_path"],
                    "text": chunk["text"],
                })
        target = output_dir / f"{site}_{strategy}.jsonl"
        with target.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        summaries[strategy] = {"pages": len(pages), "chunks": len(rows), "path": str(target)}
    return summaries


def main():
    for site in SITES:
        print(site, build_site(site))


if __name__ == "__main__":
    main()
