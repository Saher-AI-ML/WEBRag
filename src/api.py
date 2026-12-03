"""FastAPI endpoints for website ingestion and grounded chat."""

import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, HttpUrl
from fastapi.middleware.cors import CORSMiddleware
from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue
from starlette.responses import JSONResponse, StreamingResponse

from src.answer import answer, answer_stream
from src.pipeline import ingest_website
from src.qdrant_store import get_qdrant_client
from src.url_safety import UnsafeURLError, validate_url

app = FastAPI(title="Website RAG API", version="0.1.0")
_allowed_origins = [
    item.strip() for item in os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",") if item.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)
_jobs = {}
_sessions = {}
_lock = threading.Lock()
_request_windows = {}


class IngestRequest(BaseModel):
    url: HttpUrl
    max_pages: int = Field(default=50, ge=1, le=100)
    max_depth: int = Field(default=3, ge=0, le=6)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    site_id: str | None = None
    session_id: str | None = None
    strategy: str = Field(default="fixed", pattern="^(fixed|heading)$")
    retrieval: str = Field(default="hybrid", pattern="^(dense|bm25|hybrid)$")
    rerank: bool = False
    rewrite_query: bool = False
    top_k: int = Field(default=5, ge=1, le=20)


class FeedbackRequest(BaseModel):
    session_id: str
    site_id: str | None = None
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=12000)
    helpful: bool


def _site_id(url):
    host = urlparse(str(url)).hostname.lower()
    slug = "".join(char if char.isalnum() else "_" for char in host).strip("_")
    suffix = hashlib.sha256(host.encode()).hexdigest()[:8]
    return f"{slug[:40]}_{suffix}"


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if request.url.path in {"/ingest", "/chat", "/chat/stream"}:
        now = datetime.now(timezone.utc).timestamp()
        client_ip = request.client.host if request.client else "unknown"
        with _lock:
            recent = [stamp for stamp in _request_windows.get(client_ip, [])
                      if now - stamp < 60]
            if len(recent) >= 30:
                return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})
            recent.append(now)
            _request_windows[client_ip] = recent
    return await call_next(request)


def _run_ingest(job_id, site_id, url, max_pages, max_depth):
    with _lock:
        _jobs[job_id]["status"] = "running"
    try:
        result = ingest_website(site_id, url, max_pages, max_depth)
        with _lock:
            _jobs[job_id].update(status="completed", result=result)
    except Exception as exc:
        with _lock:
            _jobs[job_id].update(status="failed", error=f"{type(exc).__name__}: {exc}")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/sites")
def list_indexed_sites():
    """List sites represented in the heading chunks and indexed collection."""
    chunk_dir = Path("data/chunks")
    if not chunk_dir.exists():
        return {"sites": []}
    client = get_qdrant_client()
    if not client.collection_exists("heading"):
        return {"sites": []}

    sites = {}
    for path in sorted(chunk_dir.glob("*_heading.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                site_id = row.get("site_id")
                url = row.get("url", "")
                if not site_id or not url:
                    continue
                entry = sites.setdefault(site_id, {
                    "site_id": site_id,
                    "name": urlparse(url).hostname or site_id,
                    "url": url,
                    "pages": set(),
                    "chunks": 0,
                })
                entry["pages"].add(url)
                entry["chunks"] += 1

    indexed = []
    for site_id, entry in sites.items():
        try:
            count = client.count(
                collection_name="heading",
                count_filter=Filter(must=[FieldCondition(
                    key="site_id", match=MatchValue(value=site_id)
                )]),
                exact=True,
            ).count
        except Exception:
            continue
        if count:
            indexed.append({
                "site_id": site_id,
                "name": entry["name"],
                "url": entry["url"],
                "pages": len(entry["pages"]),
                "chunks": count,
            })
    return {"sites": indexed}


@app.delete("/sites/{site_id}")
def remove_indexed_site(site_id: str):
    """Remove a site's vectors and local crawl artifacts."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", site_id):
        raise HTTPException(status_code=400, detail="Invalid site ID")
    with _lock:
        if any(job.get("site_id") == site_id and job.get("status") in {"queued", "running"}
               for job in _jobs.values()):
            raise HTTPException(status_code=409, detail="This site is currently being saved")

    client = get_qdrant_client()
    selector = FilterSelector(filter=Filter(must=[FieldCondition(
        key="site_id", match=MatchValue(value=site_id)
    )]))
    for collection in ("fixed", "heading"):
        if client.collection_exists(collection):
            client.delete(collection_name=collection, points_selector=selector)

    data_root = Path("data").resolve()
    targets = [
        data_root / "snapshots" / site_id,
        data_root / "processed" / site_id,
        data_root / "chunks" / f"{site_id}_fixed.jsonl",
        data_root / "chunks" / f"{site_id}_heading.jsonl",
    ]
    for target in targets:
        resolved = target.resolve()
        if data_root not in resolved.parents:
            raise HTTPException(status_code=400, detail="Invalid site storage path")
        if resolved.is_dir():
            shutil.rmtree(resolved)
        elif resolved.is_file():
            resolved.unlink()

    try:
        from src.search import _site_chunks, _preferred_language
        _site_chunks.cache_clear()
        _preferred_language.cache_clear()
    except (ImportError, AttributeError):
        pass
    return {"status": "removed", "site_id": site_id}


@app.post("/ingest", status_code=202)
def start_ingest(request: IngestRequest, background_tasks: BackgroundTasks):
    url = str(request.url)
    try:
        validate_url(url)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    site_id = _site_id(url)
    job_id = str(uuid.uuid4())
    with _lock:
        _jobs[job_id] = {"job_id": job_id, "site_id": site_id, "status": "queued"}
    background_tasks.add_task(
        _run_ingest, job_id, site_id, url, request.max_pages, request.max_depth
    )
    return {"job_id": job_id, "site_id": site_id, "status": "queued"}


@app.get("/ingest/{job_id}")
def ingest_status(job_id: str):
    with _lock:
        result = _jobs.get(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found")
    return result


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str):
    with _lock:
        existed = _sessions.pop(session_id, None) is not None
    return {"status": "removed" if existed else "not_found"}


@app.post("/chat")
def chat(request: ChatRequest):
    session_id = request.session_id or str(uuid.uuid4())
    with _lock:
        history = list(_sessions.get(session_id, []))
    try:
        result = answer(
            request.question,
            strat=request.strategy,
            site=request.site_id,
            k=request.top_k,
            mode=request.retrieval,
            rerank=request.rerank,
            history=history,
            rewrite=request.rewrite_query,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Answer generation failed: {exc}") from exc
    history.extend([
        {"role": "user", "content": request.question},
        {"role": "assistant", "content": result["answer"]},
    ])
    with _lock:
        _sessions[session_id] = history[-20:]
    return {**result, "session_id": session_id}


@app.post("/chat/stream")
def chat_stream(request: ChatRequest):
    session_id = request.session_id or str(uuid.uuid4())
    with _lock:
        history = list(_sessions.get(session_id, []))

    def events():
        accumulated = []
        try:
            for event in answer_stream(
                request.question, strat=request.strategy, site=request.site_id,
                k=request.top_k, mode=request.retrieval, rerank=request.rerank,
                history=history, rewrite=request.rewrite_query,
            ):
                if event["type"] == "token":
                    accumulated.append(event["text"])
                payload = {**event, "session_id": session_id}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            history.extend([
                {"role": "user", "content": request.question},
                {"role": "assistant", "content": "".join(accumulated)},
            ])
            with _lock:
                _sessions[session_id] = history[-20:]
        except Exception as exc:
            payload = {"type": "error", "message": f"{type(exc).__name__}: {exc}"}
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/feedback", status_code=201)
def feedback(request: FeedbackRequest):
    path = Path("data/feedback.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    row = request.model_dump()
    row["created_at"] = datetime.now(timezone.utc).isoformat()
    with _lock, path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"status": "recorded"}
