import hashlib
import json
import re
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urldefrag, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from lxml import html as lxml_html

from src.url_safety import validate_url, UnsafeURLError

USER_AGENT = "WebRAGBot/0.1 (learning project)"
MAX_BYTES = 3_000_000
MAX_REDIRECTS = 5
SKIP_EXT = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg",
            ".css", ".js", ".xml", ".gz", ".mp4", ".webp", ".ico")


def normalize(url: str) -> str:
    url, _ = urldefrag(url)
    p = urlparse(url)
    return p._replace(netloc=p.netloc.lower(), query="").geturl()


def safe_get(client, url, headers=None):
    """GET that re-validates every redirect hop (SSRF-safe)."""
    for _ in range(MAX_REDIRECTS + 1):
        validate_url(url)
        r = client.get(url, headers=headers)
        if r.is_redirect:
            url = urljoin(url, r.headers["location"])
            continue
        return r, url
    raise UnsafeURLError("Too many redirects")


def fetch(client, url, retries=3, headers=None):
    for attempt in range(retries):
        try:
            r, final = safe_get(client, url, headers=headers)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            return r, final
        except httpx.TransportError:
            time.sleep(2 ** attempt)
    return None, url


def load_robots(client, start_url):
    p = urlparse(start_url)
    rp = RobotFileParser()
    try:
        r, _ = fetch(client, f"{p.scheme}://{p.netloc}/robots.txt")
        rp.parse(r.text.splitlines() if r is not None and r.status_code == 200 else [])
    except UnsafeURLError:
        rp.parse([])
    rp.modified()
    return rp


def sitemap_urls(client, sitemap_url, limit=500, depth=0):
    urls = []
    try:
        r, _ = fetch(client, sitemap_url)
    except UnsafeURLError:
        return urls
    if r is None or r.status_code != 200:
        return urls
    for loc in re.findall(r"<loc>\s*(.*?)\s*</loc>", r.text):
        if loc.endswith(".xml") and depth < 2:
            urls += sitemap_urls(client, loc, limit, depth + 1)
        elif not loc.endswith(".gz"):
            urls.append(loc)
        if len(urls) >= limit:
            break
    return urls


def extract_links(content: bytes, base_url: str):
    try:
        tree = lxml_html.fromstring(content)
    except Exception:
        return []
    links = []
    for href in tree.xpath("//a/@href"):
        if href.startswith(("mailto:", "javascript:", "tel:")):
            continue
        full = urljoin(base_url, href)
        if urlparse(full).scheme in ("http", "https"):
            links.append(full)
    return links


def crawl(site_id, start_url, allowed_prefix=None, max_pages=60,
          max_depth=3, delay=1.0, out_dir="data/snapshots", exclude=()):
    start_url = normalize(start_url)
    prefix = allowed_prefix or start_url

    def in_scope(u):
        return (u.startswith(prefix)
                and not u.lower().endswith(SKIP_EXT)
                and not any(x in u for x in exclude))

    out = Path(out_dir) / site_id
    out.mkdir(parents=True, exist_ok=True)
    index_path = out / "index.jsonl"
    old_records = {}
    if index_path.exists():
        for line in index_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                old = json.loads(line)
                old_records[normalize(old["url"])] = old
    index_path.write_text("")

    saved, seen_hashes, saved_urls = 0, set(), set()

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15,
                      follow_redirects=False) as client:
        rp = load_robots(client, start_url)
        p = urlparse(start_url)
        sitemaps = rp.site_maps() or [f"{p.scheme}://{p.netloc}/sitemap.xml"]

        queue = deque([(start_url, 0)])
        queued = {start_url}
        pool = []  # sitemap URLs, used only when link-following runs dry
        for sm in sitemaps:
            pool += [normalize(u) for u in sitemap_urls(client, sm)]
        pool = [u for u in pool if in_scope(u)]

        while saved < max_pages:
            if not queue:
                if not pool:
                    break
                u = pool.pop(0)
                if u in queued:
                    continue
                queued.add(u)
                queue.append((u, 1))
            url, depth = queue.popleft()

            if not rp.can_fetch(USER_AGENT, url):
                print(f"[robots] skipped {url}")
                continue
            old_record = old_records.get(url)
            conditional_headers = {}
            if old_record:
                if old_record.get("etag"):
                    conditional_headers["If-None-Match"] = old_record["etag"]
                if old_record.get("last_modified"):
                    conditional_headers["If-Modified-Since"] = old_record["last_modified"]
            try:
                r, final = fetch(client, url, headers=conditional_headers or None)
            except UnsafeURLError as e:
                print(f"[blocked] {url}: {e}")
                continue
            time.sleep(delay)

            if r is None or r.status_code not in (200, 304):
                print(f"[fail] {url} -> {None if r is None else r.status_code}")
                continue
            if r.status_code == 304:
                if not old_record:
                    print(f"[fail] {url} returned 304 without a saved snapshot")
                    continue
                content = (out / old_record["file"]).read_bytes()
            else:
                content = r.content
            if r.status_code != 304 and "text/html" not in r.headers.get("content-type", ""):
                continue
            if len(content) > MAX_BYTES:
                continue

            final = normalize(final)
            if not in_scope(final) or final in saved_urls:
                continue
            digest = hashlib.sha256(content).hexdigest()
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            saved_urls.add(final)

            fname = f"{digest[:16]}.html"
            snapshot_path = out / fname
            if not snapshot_path.exists():
                snapshot_path.write_bytes(content)
            record = {
                "url": final,
                "file": fname,
                "content_hash": digest,
                "depth": depth,
                "crawled_at": datetime.now(timezone.utc).isoformat(),
                "etag": r.headers.get("etag") or (old_record or {}).get("etag"),
                "last_modified": r.headers.get("last-modified") or (old_record or {}).get("last_modified"),
            }
            with index_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
            saved += 1
            print(f"[{saved}/{max_pages}] {final}")

            if depth < max_depth:
                for link in extract_links(content, final):
                    link = normalize(link)
                    if link not in queued and in_scope(link):
                        queued.add(link)
                        queue.append((link, depth + 1))

    print(f"Done: {saved} pages saved to {out}")
    return saved
