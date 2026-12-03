import csv
import json
import os
import random
import re
import time
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(
    base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
    api_key=os.getenv("LLM_API_KEY") or os.environ["GROQ_API_KEY"])
JUDGE = os.environ["JUDGE_MODEL"]

SITES = ["python_docs", "blog", "company"]
PAGES_PER_SITE = 22      # x2 questions = ~44 drafts, you keep the best ~30-35
WINDOW = 5000            # characters of page text shown to the model
OUT = Path("data/benchmark")
OUT.mkdir(parents=True, exist_ok=True)

PROMPT = """You write evaluation questions for a retrieval system over a website.
Below is an excerpt from one page. Write exactly 2 questions that can be answered
ONLY from this excerpt:
  1. a "fact" question (a specific detail, number, name or yes/no)
  2. an "explain" question (how or why, needing a few sentences)

Rules:
- Each question must stand alone for someone who can only search the website. Never say
  "this page", "the text", "the article", "the passage" or "the excerpt".
- Do not copy sentences from the excerpt into the question.
- "answer": a complete reference answer, 1-3 sentences, using only the excerpt.
- "evidence": one short snippet (under 200 characters) copied EXACTLY from the excerpt
  that supports the answer.

Return ONLY a JSON list like:
[{{"type":"fact","question":"...","answer":"...","evidence":"..."}},
 {{"type":"explain","question":"...","answer":"...","evidence":"..."}}]

Page URL: {url}
Excerpt:
\"\"\"
{text}
\"\"\"
"""


def norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def window(text, rng):
    if len(text) <= WINDOW:
        return text
    start = rng.randint(0, len(text) - WINDOW)
    nxt = text.find("\n\n", start)
    start = nxt + 2 if nxt != -1 and nxt < start + 800 else start
    return text[start:start + WINDOW]


def ask(prompt):
    for attempt in range(3):
        try:
            r = client.chat.completions.create(
                model=JUDGE, temperature=0.3, reasoning_effort="medium",
                messages=[{"role": "user", "content": prompt}])
            m = re.search(r"\[.*\]", r.choices[0].message.content or "", re.S)
            return json.loads(m.group(0))
        except Exception as e:
            print(f"   retry {attempt + 1}: {str(e)[:100]}")
            time.sleep(10 * (attempt + 1))
    return []


for site in SITES:
    rng = random.Random(42)
    with open(f"data/processed/{site}/pages.jsonl", encoding="utf-8") as stream:
        pages = [json.loads(line) for line in stream]
    pages = [p for p in pages if len(p["text"].split()) >= 250]
    pages = rng.sample(pages, min(PAGES_PER_SITE, len(pages)))

    rows = []
    for i, p in enumerate(pages, 1):
        w = window(p["text"], rng)
        for q in ask(PROMPT.format(url=p["url"], text=w)):
            try:
                rows.append({
                    "site_id": site, "type": q["type"], "question": q["question"],
                    "ground_truth": q["answer"], "url": p["url"],
                    "evidence": q["evidence"],
                    "evidence_found": norm(q["evidence"]) in norm(p["text"])})
            except KeyError:
                pass
        print(f"{site} {i}/{len(pages)} -> {len(rows)} drafts")
        time.sleep(2)

    with open(OUT / f"draft_{site}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{site}: wrote {len(rows)} drafts, "
          f"{sum(not r['evidence_found'] for r in rows)} with unverified evidence")
