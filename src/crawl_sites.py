import sys
from src.crawler import crawl

SITES = {
    "python_docs": dict(
        site_id="python_docs",
        start_url="https://docs.python.org/3/tutorial/",
        allowed_prefix="https://docs.python.org/3/",
        max_pages=80,
        exclude=("genindex", "py-modindex", "/search", "/_sources/",
                 "/whatsnew/", "/c-api/", "/bugs", "/license", "/copyright"),
    ),
    "blog": dict(
        site_id="blog",
        start_url="https://lilianweng.github.io/",
        max_pages=50,
        exclude=("/tags/", "/archives", "/search", "/page/"),
    ),
    "company": dict(
        site_id="company",
        start_url="https://plausible.io/",
        max_pages=50,
        exclude=("/docs", "/login", "/register", "/sites", "/js/"),
    ),
}

if __name__ == "__main__":
    # usage: python -m src.crawl_sites <name> [max_pages]
    name = sys.argv[1]
    config = dict(SITES[name])
    if len(sys.argv) > 2:
        config["max_pages"] = int(sys.argv[2])
    crawl(**config)