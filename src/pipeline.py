"""Reusable ingestion pipeline for a single website."""

from urllib.parse import urlparse

from src.build_chunks import build_site
from src.crawler import crawl
from src.extract import extract_site
from src.index import index_site
from src.search import _preferred_language, _site_chunks


def ingest_website(site_id, url, max_pages=50, max_depth=3):
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}/"
    saved = crawl(
        site_id=site_id,
        start_url=url,
        allowed_prefix=origin,
        max_pages=max_pages,
        max_depth=max_depth,
        out_dir="data/snapshots",
    )
    extract_site(site_id)
    summaries = build_site(site_id)
    indexed = {}
    for strategy in ("fixed", "heading"):
        indexed[strategy] = index_site(site_id, strategy)
    _site_chunks.cache_clear()
    _preferred_language.cache_clear()
    return {"pages_crawled": saved, "chunks": summaries, "points_indexed": indexed}
