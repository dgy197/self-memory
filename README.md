# Self-Memory

Hybrid retrieval memory system for AI agents. Uses ChromaDB vector search + BM25 keyword search + optional Cohere reranking over markdown-based memory files.

Built for [OpenClaw](https://github.com/openclaw/openclaw) but the scripts work standalone with any ChromaDB + Ollama setup.

## Why

AI agents lose context between sessions. Vector search alone gives poor results for exact matches (error codes, config values, names). This system layers BM25 keyword search on top of vector search, fuses the scores, and optionally reranks with Cohere for better retrieval quality.

## How it works

### Indexing (`chromadb-reindex.py`)

1. Collects markdown files from configured paths (memory/, agents/, core files like USER.md, SOUL.md)
2. Computes SHA256 hash per file — only re-indexes changed files (incremental sync)
3. Chunks text with overlap (1200 chars max, 150 char overlap — tuned for mxbai-embed-large's 512 token limit)
4. Checks embedding cache (SHA256 of chunk text → cached vector) — skips Ollama call if cached
5. Upserts to ChromaDB with metadata: `source` (file path), `priority` (core/system/memory/agent/learning)
6. Exports BM25 corpus as pickle file for keyword search

### Searching (`chromadb-hybrid-search.py`)

```
Query → Ollama embedding → ChromaDB cosine search (top 20)
Query → BM25 tokenize → BM25Okapi score (top 20)
                    ↓
        Weighted fusion: 0.7 * vector_score + 0.3 * bm25_score
        + priority boost (core: +0.15, system: +0.10, memory: +0.05)
                    ↓
        Cohere rerank-v3.5 (optional, top 20 → top 5)
                    ↓
        Results with source, score, preview
```

### Health monitoring (`chromadb-health.py`)

- `--quick`: 5 checks in ~2 seconds (server up, embedding works, has docs, search returns results, reindex fresh). Exit code 1 on failure.
- Full mode: source coverage, query quality tests, latency benchmark, hybrid search test, grade A-D.

### Benchmarking (`chromadb-benchmark.py`)

Runs 10 standardized queries with known expected sources. Measures Precision@3, MRR, latency. Modes: `--hybrid`, `--rerank`, `--save`.

### Self-test (`daily-system-test.py`)

12-point system health check. With `--auto-fix`:
- ChromaDB down → `docker restart chromadb`
- Embedding model missing → `ollama pull mxbai-embed-large`
- Stale index (>48h) → incremental reindex
- Missing BM25 corpus or cache → reindex
- Disk bloat → clean tmp/ files >7 days

Won't auto-fix: gateway restart, config changes, external service outages.

## Priority system

Files are assigned priority levels that boost their fusion score:

| Priority | Boost | Files |
|----------|-------|-------|
| core | +0.15 | MEMORY.md, USER.md, SOUL.md, GOALS.md, HOT_MEMORY.md, WARM_MEMORY.md |
| system | +0.10 | AGENTS.md, HEARTBEAT.md, TOOLS.md |
| memory | +0.05 | memory/*.md (daily logs) |
| learning | +0.02 | .learnings/*.md |
| agent | +0.00 | agents/*.md |

This prevents agent role files (which are many and similar) from drowning out core knowledge files.

## Memory tiers

The system expects a tiered memory structure:

- **HOT** (`memory/hot/HOT_MEMORY.md`) — active tasks, today's state. Load every session. Prune aggressively.
- **WARM** (`memory/warm/WARM_MEMORY.md`) — stable preferences, tool config, key people. Load every session.
- **COLD** (`MEMORY.md`) — archive, distilled lessons. Load in main session only.
- **Daily** (`memory/YYYY-MM-DD.md`) — raw daily logs.

All tiers are indexed into a single ChromaDB collection. The `source` metadata identifies origin.

## Requirements

- Python 3.13+ (3.14 has known ChromaDB incompatibilities)
- ChromaDB running locally: `docker run -d --name chromadb -p 8100:8000 chromadb/chroma:latest`
- Ollama with mxbai-embed-large: `ollama pull mxbai-embed-large`
- `pip install rank-bm25` (required)
- `pip install cohere` (optional — system degrades gracefully without it)
- `COHERE_API_KEY` env var (optional)

## Usage

```bash
# Index memory files (incremental — only changed files)
python3 scripts/chromadb-reindex.py

# Full reindex
python3 scripts/chromadb-reindex.py --force

# Search
python3 scripts/chromadb-hybrid-search.py "query text"
python3 scripts/chromadb-hybrid-search.py "query" --top 10 --no-rerank

# Health check
python3 scripts/chromadb-health.py --quick
python3 scripts/chromadb-health.py

# Benchmark
python3 scripts/chromadb-benchmark.py --hybrid --rerank --save

# Self-test with auto-fix
python3 scripts/daily-system-test.py --auto-fix
```

## Configuration

All scripts share constants at the top of each file:

| Setting | Default | Notes |
|---------|---------|-------|
| `CHROMA_URL` | `http://localhost:8100` | ChromaDB REST endpoint |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |
| `COLLECTION_ID` | (your UUID) | Create via ChromaDB API |
| `VECTOR_WEIGHT` | `0.7` | Vector score weight |
| `BM25_WEIGHT` | `0.3` | BM25 score weight |
| `TOP_CANDIDATES` | `20` | Per-search candidates before fusion |
| `FINAL_RESULTS` | `5` | After reranking |
| `MAX_CHUNK_SIZE` | `1200` | mxbai 512 token ≈ 1200 chars |

## Benchmark results (our setup)

Measured on 10 queries against ~50 markdown files (150 chunks):

| Mode | Precision@3 | MRR | Latency |
|------|-------------|-----|---------|
| Vector-only | 40% | 0.233 | 15ms |
| Hybrid (BM25+vector) | 60% | 0.417 | 120ms |
| Hybrid + Cohere rerank | 100% | 0.950 | 730ms |

Your mileage will vary depending on content, language, and query patterns. The benchmark script lets you measure your own setup.

## Known limitations

- BM25 corpus loads entirely into memory (fine for <10k chunks, may slow down beyond that)
- Embedding cache is a flat JSON file (grows with chunk count)
- Scripts use `subprocess.run(curl)` for HTTP — could be faster with native Python HTTP
- Single ChromaDB collection — no per-project isolation
- Simple `\w+` tokenization — no stemming, synonyms, or language-specific handling
- Chunk boundaries are line-based, not section-aware

## File structure

```
scripts/
├── chromadb-reindex.py          # Indexing with cache + incremental sync
├── chromadb-hybrid-search.py    # BM25 + vector + rerank search
├── chromadb-health.py           # Quick smoke test + full report
├── chromadb-benchmark.py        # Precision, MRR, latency measurement
└── daily-system-test.py         # 12-point self-test with auto-fix

tmp/ (generated at runtime)
├── embedding-cache.json         # SHA256 → embedding vector
├── chromadb-sync-state.json     # File path → content hash
├── bm25-corpus.pkl              # BM25 corpus (ids, docs, sources)
├── chromadb-reindex-stats.json  # Last reindex stats
├── chromadb-quick-health.json   # Last quick health result
└── benchmark-*.json             # Benchmark results
```

## License

MIT
