"""Shared OpenAI-compatible API client with a prompt-and-model response cache."""

import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
_db_lock = threading.Lock()
_client = None


def get_client():
    global _client
    if _client is None:
        _client = OpenAI(
            base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
            api_key=os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY"),
        )
    return _client


def _cache_path():
    path = Path(os.getenv("LLM_CACHE_PATH", "data/cache/llm_calls.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _cache_key(model, messages, temperature):
    payload = json.dumps(
        {"model": model, "messages": messages, "temperature": temperature},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def chat_completion(messages, model, temperature=0, reasoning_effort=None,
                    use_cache=True):
    key = _cache_key(model, messages, temperature)
    path = _cache_path()
    with _db_lock, sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS responses "
            "(cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        if use_cache:
            row = db.execute(
                "SELECT payload FROM responses WHERE cache_key = ?", (key,)
            ).fetchone()
            if row:
                result = json.loads(row[0])
                result["cached"] = True
                return result

    request = {"model": model, "messages": messages, "temperature": temperature}
    if reasoning_effort:
        request["reasoning_effort"] = reasoning_effort
    started = time.perf_counter()
    response = None
    for attempt in range(3):
        try:
            response = get_client().chat.completions.create(**request)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    usage = getattr(response, "usage", None)
    result = {
        "text": response.choices[0].message.content or "",
        "model": model,
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "latency_seconds": time.perf_counter() - started,
        "cached": False,
    }
    if use_cache:
        with _db_lock, sqlite3.connect(path) as db:
            db.execute(
                "INSERT OR REPLACE INTO responses VALUES (?, ?, ?)",
                (key, json.dumps(result), time.time()),
            )
    return result


def stream_completion(messages, model, temperature=0):
    """Yield text deltas and cache the completed response for later identical calls."""
    key = _cache_key(model, messages, temperature)
    path = _cache_path()
    with _db_lock, sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS responses "
            "(cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        row = db.execute(
            "SELECT payload FROM responses WHERE cache_key = ?", (key,)
        ).fetchone()
    if row:
        cached = json.loads(row[0])
        yield {"type": "token", "text": cached["text"]}
        yield {"type": "usage", "usage": {"cached": True}}
        return

    pieces = []
    stream = get_client().chat.completions.create(
        model=model, messages=messages, temperature=temperature, stream=True
    )
    for event in stream:
        delta = event.choices[0].delta.content if event.choices else None
        if delta:
            pieces.append(delta)
            yield {"type": "token", "text": delta}
    result = {
        "text": "".join(pieces), "model": model, "prompt_tokens": None,
        "completion_tokens": None, "latency_seconds": None, "cached": False,
    }
    with _db_lock, sqlite3.connect(path) as db:
        db.execute(
            "INSERT OR REPLACE INTO responses VALUES (?, ?, ?)",
            (key, json.dumps(result), time.time()),
        )
    yield {"type": "usage", "usage": {"cached": False}}
