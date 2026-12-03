import csv
import re
from pathlib import Path

BAD = re.compile(r"\b(this|the) (paper|post|article|text|passage|excerpt|page|section|author|authors|study)\b"
                 r"|\bthe authors?\b|\bwas adopted\b|\bwere used\b", re.I)

for f in Path("data/benchmark").glob("draft_*.csv"):
    rows = list(csv.DictReader(open(f, encoding="utf-8-sig")))
    for r in rows:
        r["suspicious"] = bool(BAD.search(r["question"]))
    out = f.with_name(f.name.replace("draft_", "flagged_"))
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f.name, "->", sum(r["suspicious"] for r in rows), "suspicious")
