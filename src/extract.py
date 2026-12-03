import hashlib
import json
import sys
from pathlib import Path
from lxml import html as lxml_html
import trafilatura

SNAP = Path("data/snapshots")
OUT = Path("data/processed")
MIN_WORDS = 150

# pages that make poor benchmark material
SKIP_SUBSTR = ("improve-page-nojs", "/download.html", "/contents.html",
               "/about.html", "plausible.io/plausible.io")
SKIP_EXACT = {
    "https://lilianweng.github.io/",
    "https://lilianweng.github.io/faq/",
    "https://lilianweng.github.io/posts/",
    "https://plausible.io/blog",
    "https://plausible.io/tools",
    "https://plausible.io/changelog",
}

def extract_site(site_id):
    site_dir = SNAP / site_id
    out_dir = OUT / site_id
    out_dir.mkdir(parents=True, exist_ok=True)
    seen, kept, dropped = set(), [], []

    for line in open(site_dir / "index.jsonl", encoding="utf-8"):
        rec = json.loads(line)
        url = rec["url"]
        if url in SKIP_EXACT or any(s in url for s in SKIP_SUBSTR):
            dropped.append((url, "skip-list"))
            continue
        html = (site_dir / rec["file"]).read_text(encoding="utf-8", errors="ignore")
        try:
            root = lxml_html.fromstring(html)
            language = (root.get("lang") or root.xpath("string(//html/@lang)") or "")
            language = language.split("-", 1)[0].strip().lower() or None
        except (ValueError, TypeError):
            language = None
        text = trafilatura.extract(
            html, output_format="markdown", include_tables=True,
            include_comments=False, favor_precision=True)
        if not text:
            dropped.append((url, "no text"))
            continue
        if len(text.split()) < MIN_WORDS:
            dropped.append((url, f"too short ({len(text.split())} words)"))
            continue
        h = hashlib.sha256(text.encode()).hexdigest()
        if h in seen:
            dropped.append((url, "duplicate"))
            continue
        seen.add(h)
        meta = trafilatura.extract_metadata(html)
        title = (meta.title if meta and meta.title else url).replace("¶", "").strip()
        kept.append({
            "site_id": site_id,
            "url": url,
            "title": title,
            "language": language,
            "text": text,
            "text_hash": h,
            "content_hash": rec.get("content_hash", h),
            "crawled_at": rec.get("crawled_at"),
        })

    with open(out_dir / "pages.jsonl", "w", encoding="utf-8") as f:
        for p in kept:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    print(f"{site_id}: kept {len(kept)}, dropped {len(dropped)}")
    for u, why in dropped:
        print(f"   dropped {u}  ({why})")


if __name__ == "__main__":
    for s in (sys.argv[1:] or ["python_docs", "blog", "company"]):
        extract_site(s)
