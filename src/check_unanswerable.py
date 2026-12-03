import json
import re

CHECKS = {
    "python_docs": ["Rust", "Docker", "iPhone"],
    "company": ["iOS", "phone", "crypto", "bitcoin"],
    "blog": ["sourdough", "SageMaker", "quantum"],
}

for site, words in CHECKS.items():
    with open(f"data/processed/{site}/pages.jsonl", encoding="utf-8") as stream:
        pages = [json.loads(line) for line in stream]
    for w in words:
        flags = 0 if w == "iOS" else re.IGNORECASE   # "iOS" is case-sensitive
        hits = []
        for p in pages:
            m = re.search(rf"\b{w}\b", p["text"], flags)
            if m:
                s = max(m.start() - 50, 0)
                hits.append((p["url"], p["text"][s:m.end() + 50].replace("\n", " ")))
        print(f"{site:12} {w:10} -> {len(hits)} page(s)")
        for url, snip in hits[:3]:
            print(f"      {url}\n         ...{snip}...")
