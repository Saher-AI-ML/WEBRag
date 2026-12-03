# Project handoff

## Current state

This is a website-grounded question-answering application. FastAPI accepts a public site URL, the crawler saves bounded same-site HTML snapshots, Trafilatura extracts page text and metadata, two chunking strategies create passages, local BGE embeddings index them in local Qdrant, and a hosted LLM answers questions using retrieved passages. The Next.js client streams answers and links source citations.

The retrieval-quality investigation is implemented and measured. The original 54-question benchmark has one FastAPI installation regression question added, for 55 questions total. The current app UI requests heading-aware chunks, hybrid retrieval, and cross-encoder reranking.

## FastAPI retrieval issue: diagnosis

Reproduced the user's query through `/chat` with the UI settings: heading chunks, hybrid dense+BM25 retrieval, cross-encoder reranking, top 5.

Before the changes, the five returned chunks were:

1. `https://fastapi.tiangolo.com/release-notes/` — `0.116.0 > Features`; discusses `fastapi-cloud-cli`.
2. `https://fastapi.tiangolo.com/` — `Dependencies > standard Dependencies`; lists the standard dependency group using `uv add`.
3. `https://fastapi.tiangolo.com/tutorial/` — `FastAPI installation options`; includes `pip install "fastapi[standard]"` as the pip/virtual-environment command.
4. `https://fastapi.tiangolo.com/release-notes/` — `0.112.0 > Breaking Changes > Technical Details`; explicitly contains `pip install "fastapi[standard]"`.
5. `https://fastapi.tiangolo.com/` — `Additional Optional Dependencies`; discusses `orjson` and `ujson`, which are unrelated to the question.

The old answer cited `[4]`. That retrieved Release Notes passage did contain the requested command, so the answer was supported by retrieved content. The issue was ranking and source selection: duplicate URLs occupied four of five positions, and the dedicated installation section was third.

The crawler had saved 45 pages for this site: 33 English and 12 translated pages. Exact identical page text was removed during extraction, but the result list could still contain multiple different chunks from one URL. Dense Qdrant results were filtered by `site_id`; BM25 loaded chunks from the selected site. RRF deduplicated chunks shared by dense and BM25 via `chunk_id`, but not identical chunk text from different IDs and not repeated chunks from the same source page. The cross-encoder originally saw chunk text without title/heading metadata.

## Changes made

- BM25 now searches page title, heading path, and body text. The cross-encoder receives the same metadata with each candidate.
- Command-style questions get a small generic heading relevance boost when their requested action appears in a section heading. This is not tied to FastAPI or a specific command.
- Repeated chunk text is removed. Search retrieves 20 candidates, optionally reranks and keeps the top 5 chunks, then groups those chunks by canonical URL. Up to two distinct evidence sections from one page are combined under one source so multi-section evidence remains available without duplicate page citations.
- Extraction records each page's HTML language. Search uses the dominant language for a site in both Qdrant metadata filtering and BM25 candidate filtering. The FastAPI site's index was rebuilt locally with English selected as its dominant language.
- The answer prompt explicitly forbids using prior knowledge or filling gaps and requires exact refusal when the sources do not directly support an answer. Retrieved source context includes title and heading metadata.
- Non-streaming and streaming answers now return citations only for source numbers the model actually cited. Invalid citation numbers remain reported.
- Evaluation reports URL-deduplicated hit@5, recall@5, MRR, nDCG@5, URL-level context source precision, retrieval latency, citation-reference validity, and URL-level citation precision/recall.
- Added the exact FastAPI question and official Tutorial URL as a regression row in `eval/benchmark.jsonl`.

## Retrieval results

All final runs use the same 55 questions, with site-level URL gold labels. Latencies were measured locally on this machine; reranking uses CPU.

| Configuration | Hit@5 | Recall@5 | MRR | nDCG@5 | URL context precision | Mean latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed + dense | 0.9783 | 0.9783 | 0.8949 | 0.9164 | 0.4605 | 0.105 s |
| Heading + dense | 0.9565 | 0.9565 | 0.8703 | 0.8917 | 0.4551 | 0.093 s |
| Fixed + hybrid | 1.0000 | 1.0000 | 0.9475 | 0.9607 | 0.4942 | 0.315 s |
| Heading + hybrid | 1.0000 | 1.0000 | 0.9348 | 0.9513 | 0.5018 | 0.282 s |
| Heading + hybrid + reranker | 1.0000 | 1.0000 | 0.9464 | 0.9598 | 0.5098 | 1.672 s |

Hybrid retrieval improved MRR over the original fixed+dense baseline. Fixed+hybrid has the best broad-set MRR; heading+hybrid+reranking is close but takes about 5.9 times as long as heading+hybrid without reranking. On the original 54 questions, reranking slightly reduced MRR (0.9452 vs 0.9481) while increasing URL source precision (0.5137 vs 0.5056). On all 55 questions including the regression case, it improved MRR (0.9464 vs 0.9348).

For the FastAPI regression question, the gold Tutorial URL ranked third under fixed+dense (MRR 0.5), third under fixed+hybrid (0.333), third under heading+hybrid without reranking (0.333), and first under heading+hybrid with reranking (1.0). The final result returned three unique English source pages from the five selected chunks; the Tutorial installation section was first and contained the exact pip command. Results and per-question output are saved under ignored `eval/results/`; the tracked summary is `eval/ablation_results.csv`.

## Generation and citation spot checks

Two uncached API checks are in `eval/generation_spot_checks.json`:

- The FastAPI answer contained the expected pip command and also the official `uv add` alternative. Its citations were retrieved pages: Tutorial and homepage. The Tutorial passage supports both commands; the homepage supports the uv command, so the homepage citation is redundant but not unrelated. At URL-label level, citation precision is 0.5 and recall is 1.0 because only the Tutorial URL was labeled as gold.
- The unanswerable question “What are the steps for installing Python on an iPhone?” retrieved three insufficient Python documentation pages, then returned the exact refusal and no citations.

Three uncached answer requests were made during investigation, totaling 4,166 prompt tokens and 216 completion tokens. At that time, no full benchmark generation run or RAGAS judge run had been made.

## Full generation evaluation (2026-12-03)

The `heading_hybrid_rerank_top5` configuration was run with answer generation across all 55 benchmark questions. The tracked summary is `eval/generation_summary.json`; per-question outputs are saved in ignored files under `eval/results/`.

- Retrieval: Hit@5 1.000, Recall@5 1.000, MRR 0.9464, nDCG@5 0.9598, URL-level context source precision 0.5098.
- Generation: mean answer latency 7.79 seconds, 78,038 prompt tokens, 4,195 completion tokens.
- Citation checks after correcting the parser to accept `[n]` and `【n】`: citation-reference validity 0.8364, URL-level citation source precision 0.9606, and URL-level source recall 0.9783. The previously lower counts were caused in part by valid full-width citation markers not being recognized.

These are custom evaluation metrics and generation measurements, separate from the five-question RAGAS judge pilot. URL-level citation metrics do not check whether a citation entails each answer claim.

RAGAS 0.4.4 was completed on the first five benchmark rows using the separate judge model. All five rows are from the blog site, so this is a limited pilot, not a representative full-benchmark estimate. Results are also tabulated in `eval/ragas_sample_results.csv`:

| Metric | Mean | Scored / total |
| --- | ---: | ---: |
| Faithfulness | 0.9333 | 5 / 5 |
| Answer relevancy | 0.9436 | 5 / 5 |
| Context precision | 1.0000 | 5 / 5 |
| Context recall | 1.0000 | 5 / 5 |

The initial `blog-001` context-precision request timed out. A targeted retry on the same saved answer and passages succeeded, bringing that metric to 5 / 5 scored samples. The RAGAS harness now retries provider rate-limit, timeout, and incomplete-output errors with bounded waits. The full-benchmark generation run and its separate retrieval/citation measurements are summarized in `eval/generation_summary.json`.

## Validation

- `python -m pytest -q -p no:cacheprovider`: 33 passed.
- `python -m ruff check src eval tests`: passed.
- `python -m eval.smoke_eval`: all 10 deterministic retrieval cases scored 1.0 on hit@5, recall@5, MRR, and nDCG@5.
- Full retrieval-only evaluation: 55 questions, no answer or judge API usage.
- Full answer-generation evaluation: 55 questions completed on 2026-12-03 and recomputed after citation parsing was corrected. RAGAS pilot: five questions; a targeted retry resolved the context-precision timeout. `tests/test_answer.py` passes (7 tests), and Ruff passes for the changed evaluator, answer code, and tests. After the `/sites` endpoint and UI changes, `npm run build` and `python -m py_compile src/api.py` passed; the full Python test suite has not yet been rerun.

## How to reproduce retrieval evaluation

Run from the repository root. If model weights are already cached, PowerShell offline mode avoids unnecessary Hugging Face checks:

```powershell
$env:HF_HUB_OFFLINE = '1'
python -m eval.run_eval --config configs/baseline.yaml
python -m eval.run_eval --config configs/heading_dense.yaml
python -m eval.run_eval --config configs/fixed_hybrid.yaml
python -m eval.run_eval --config configs/heading_hybrid.yaml
python -m eval.run_eval --config configs/heading_hybrid_rerank.yaml
```

Generation adds `--generation` and consumes answer API quota. `--ragas` additionally consumes judge API quota. Check API settings and quota before running those over all 55 questions.

## Remaining work and limits

- Expand the benchmark beyond the current 18 questions per original site and add the planned comparison, multi-page, multi-chunk, and follow-up cases.
- Expand RAGAS beyond the five-question blog-only pilot when quota allows.
- Review answer correctness and citation entailment; the custom citation-source metrics are URL-label metrics, not automatic claim entailment. The spot check exposed a redundant homepage citation even though the Tutorial citation alone supports both listed commands.
- Categorize representative wrong answers by retrieval, extraction, generation, and citation causes; the failure-analysis template was removed because it contained only an empty header, and no failure review has yet been completed.
- The dominant-language filter supports a site's main language, not arbitrary multilingual question routing. The current English BGE model is optimized for English.
- Reranking improves the specific FastAPI source rank and URL context precision slightly, but adds substantial CPU latency and does not improve MRR on the original 54-question set. Keep it configurable and compare the trade-off before using it in a latency-sensitive deployment.
- Ingestion/session state remains in process memory; public deployment, Docker validation, and CI execution on GitHub have not been completed.
