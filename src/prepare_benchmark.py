"""Convert reviewed per-site CSV files into a stable JSONL benchmark."""

import csv
import json
from pathlib import Path

SITES = ("blog", "company", "python_docs")


def convert(source_dir="data/benchmark", output="eval/benchmark.jsonl"):
    root = Path(source_dir)
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for site in SITES:
        path = root / f"final_{site}.csv"
        if not path.exists():
            raise FileNotFoundError(f"Missing reviewed benchmark file: {path}")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for index, row in enumerate(csv.DictReader(stream), start=1):
                question = row.get("question", "").strip()
                reference = row.get("ground_truth", "").strip()
                url = row.get("url", "").strip()
                if not question or not reference:
                    raise ValueError(f"Blank question/reference at {path}:{index + 1}")
                rows.append({
                    "id": f"{site}-{index:03d}",
                    "site_id": site,
                    "type": row.get("type", "fact").strip().lower(),
                    "question": question,
                    "reference": reference,
                    "gold_urls": [url] if url else [],
                    "answer_span": row.get("evidence", "").strip(),
                    "evidence_found": row.get("evidence_found", "").strip().lower() == "true",
                    "history": [],
                })
    with target.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    converted = convert()
    print(f"Wrote {len(converted)} rows to eval/benchmark.jsonl")
