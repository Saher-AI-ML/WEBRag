# WEBRag

Chat with any public website. Enter a URL, and the app crawls the site, indexes its content, and answers your questions with grounded responses and source citations.

<img width="1252" height="865" alt="WebRag ss" src="https://github.com/user-attachments/assets/45bce546-c263-4fa6-8e74-240bcf1ff6f6" />
<img width="1426" height="809" alt="WebRag ss2" src="https://github.com/user-attachments/assets/c6a611ed-463c-4d95-a2d8-5ce8d995f23f" />



## Tech Stack

Python · FastAPI · LangChain · Qdrant · Groq · RAGAS · Trafilatura · Docker · GitHub Actions · Pytest · Ruff

## How It Works

1. **Crawl** – Fetches public pages with URL validation and SSRF protection.
2. **Extract & Chunk** – Pulls clean text with Trafilatura and splits it using fixed-size or heading-aware chunking.
3. **Embed & Index** – Generates embeddings and stores them in Qdrant.
4. **Retrieve** – Combines dense and BM25 results with RRF, then optionally reranks with a cross-encoder.
5. **Generate** – Sends the selected context to the LLM and returns a streamed answer with citations.

```mermaid
flowchart LR
    A[Website URL] --> B[Crawler]
    B --> C[Trafilatura]
    C --> D[Chunking]
    D --> E[Embeddings]
    E --> F[(Qdrant)]
    G[Question] --> H[Dense + BM25]
    F --> H
    H --> I[RRF + Reranker]
    I --> J[LLM]
    J --> K[Answer + Citations]
```

## Results

Retrieval benchmark: **55 questions across 3 websites**.

| Configuration | Hit@5 | MRR | nDCG@5 | Latency |
|---|---:|---:|---:|---:|
| Fixed + Dense | 0.978 | 0.895 | 0.916 | 0.105 s |
| Heading + Dense | 0.957 | 0.870 | 0.892 | 0.093 s |
| Fixed + Hybrid | **1.000** | **0.948** | **0.961** | 0.315 s |
| Heading + Hybrid | **1.000** | 0.935 | 0.951 | 0.282 s |
| Heading + Hybrid + Reranker | **1.000** | 0.946 | 0.960 | 1.672 s |

**Key findings**

- Hybrid retrieval reached 100% Hit@5 and outperformed dense-only search on ranking quality.
- Fixed-size chunks with hybrid retrieval gave the best MRR and nDCG@5.
- Reranking fixed a hard case (moved the correct source from rank 3 to rank 1) but added ~1.4 s latency.

**Answer quality (RAGAS 0.4.4)**

RAGAS was run on five benchmark questions (`blog-001` to `blog-005`) using the heading-aware hybrid + reranker configuration, scored by a separate judge model. All five are from the blog site, so this is a small pilot rather than a representative estimate across all sites. Aggregate scores and run details are in `eval/ragas_sample_results.csv`.

| Metric | Mean Score |
|---|---:|
| Faithfulness | 0.9333 |
| Answer Relevancy | 0.9436 |
| Context Precision | 1.0000 |
| Context Recall | 1.0000 |

**Citations (55-question run):** URL-level source precision 0.961, recall 0.978.

## 1. Run and try the site

**Requirements:** Python 3.12+, Node.js, and a Groq API key. Make sure the Python dependencies are installed in `venv`, the frontend dependencies are installed, and your `.env` file contains `LLM_API_KEY`.

### Running the Project Locally

Open **two PowerShell windows** from the project directory (repository root).

**Window 1 — Start the API:**

```powershell
.\venv\Scripts\python.exe -m uvicorn src.api:app --reload
```

**Window 2 — Start the Website:**

```powershell
cd web
npm run dev
```

## Getting Started

WEBRag supports two ways to run the application: Docker (recommended) or manual setup.

### Option 1: Run with Docker (Recommended)

**Requirements:**
- Docker Desktop
- Groq API key

**1. Clone the repository**

```bash
git clone <your-repository-url>
cd WEBRag
```

**2. Configure environment variables**

Create a `.env` file in the project root:

```env
LLM_API_KEY=your_groq_api_key
```

**3. Build and start the application**

From the repository root, run:

```bash
docker compose up --build
```

**4. Access the application**

Open the frontend using the URL configured in your Docker Compose file.

**To stop the application:**

```bash
docker compose down
```

### Option 2: Run Locally

**Requirements:**
- Python 3.12+
- Node.js and npm
- Groq API key
- Python dependencies installed in a virtual environment
- Frontend dependencies installed

Create a `.env` file in the project root:

```env
LLM_API_KEY=your_groq_api_key
```

**1. Start the API**

Open a PowerShell window from the repository root:

```powershell
.\venv\Scripts\python.exe -m uvicorn src.api:app --reload
```

**2. Start the frontend**

Open a second PowerShell window from the repository root:

```powershell
cd web
npm run dev
```

## Evaluation

```bash
# Retrieval only (no API calls)
python -m eval.run_eval --config configs/baseline.yaml

# Answer generation + RAGAS
python -m eval.run_eval --config configs/heading_hybrid_rerank.yaml --limit 5 --generation --ragas
```

## API

| Method | Endpoint | Description |
|---|---|---|
| POST | `/ingest` | Start website ingestion |
| GET | `/ingest/{job_id}` | Check ingestion status |
| POST | `/chat` | Get an answer with citations |
| POST | `/chat/stream` | Stream the answer over SSE |
| POST | `/feedback` | Submit answer feedback |

## Testing

```bash
python -m pytest -q
python -m ruff check src eval tests
```

CI runs linting, unit tests, and a 10-question BM25 smoke evaluation on every push.

## Limitations & Next Steps

- Jobs and sessions are stored in memory; persistent storage is planned.
- RAGAS evaluation covers only a small pilot; the benchmark will be expanded.
- Reranking runs on CPU and adds latency.
- Claim-level citation evaluation and public deployment are future work.
