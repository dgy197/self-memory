# 🧠 Self-Memory — Advanced AI Agent Memory System

> Hybrid retrieval memory layer for AI agents. 30% → 100% search accuracy in one morning.

## What is this?

A complete memory management system for OpenClaw (or any AI agent) that combines **vector search**, **BM25 keyword search**, **Cohere reranking**, and **incremental indexing** — all self-hosted with ChromaDB + Ollama.

### The Problem

Default vector search returns ~30% relevant results for real-world queries. Agents "forget" things, mix up contexts, and can't find their own memories reliably.

### The Solution

A 4-layer search pipeline that achieves **100% Precision@3** on standardized test queries:

```
Query → [BM25 keyword search] ──┐
                                 ├─ Weighted Fusion (70/30) → Cohere Rerank → Results
Query → [ChromaDB vector search]┘
```

## 📊 Benchmark Results

| Stage | Precision@3 | MRR | Grade |
|-------|-------------|-----|-------|
| Vector-only (baseline) | 30% | 0.167 | D |
| + Hybrid (BM25+Vector) | 40% | 0.283 | D |
| + Priority boosting | 60% | 0.417 | C |
| + Cohere reranking | 80% | 0.750 | B |
| + Content optimization | **100%** | **0.950** | **A** 🏆 |

## 🏗️ Architecture

### Components

1. **ChromaDB** — Vector storage + cosine similarity search (local, Docker)
2. **Ollama** — Local embeddings via `mxbai-embed-large` (1024d, multilingual)
3. **BM25 Keyword Search** — `rank_bm25` library for exact text matching
4. **Weighted Score Fusion** — 70% vector + 30% BM25 combined scoring
5. **Priority Boosting** — Core files (+0.15) ranked above agent configs (+0.00)
6. **Cohere Reranking** — `rerank-v3.5` for final relevance scoring (optional)
7. **Embedding Cache** — SHA256-based, skip redundant Ollama calls
8. **Incremental Sync** — File hash tracking, only re-index what changed

### Memory Tiers

```
🔥 HOT  — Active tasks, session state (load every session)
🌡️ WARM — Stable preferences, tool config (load every session)
❄️ COLD — Archive, distilled lessons (main session only)
📝 Daily — Raw logs: memory/YYYY-MM-DD.md
```

## 🚀 Quick Start

### Prerequisites

```bash
# ChromaDB
docker run -d --name chromadb -p 8100:8000 chromadb/chroma:latest

# Ollama + embedding model
brew install ollama
ollama pull mxbai-embed-large

# Python deps
pip install rank-bm25 cohere
```

### Usage

```bash
# Index all memory files (incremental — only changed files)
python3 scripts/chromadb-reindex.py

# Full reindex (rebuild everything)
python3 scripts/chromadb-reindex.py --force

# Search with hybrid retrieval
python3 scripts/chromadb-hybrid-search.py "search query"
python3 scripts/chromadb-hybrid-search.py "query" --top 10 --no-rerank

# Quick health check (~2 seconds)
python3 scripts/chromadb-health.py --quick

# Full health report
python3 scripts/chromadb-health.py

# Benchmark (measure search quality)
python3 scripts/chromadb-benchmark.py --hybrid --rerank --save

# Daily system self-test with auto-fix
python3 scripts/daily-system-test.py --auto-fix
```

## 📁 File Structure

```
self-memory/
├── SKILL.md                    # OpenClaw skill definition
├── README.md                   # This file
├── scripts/
│   ├── chromadb-reindex.py     # Incremental sync + embedding cache + priority
│   ├── chromadb-hybrid-search.py  # BM25 + vector + Cohere rerank
│   ├── chromadb-health.py      # Quick smoke test + full report
│   ├── chromadb-benchmark.py   # P@3, MRR, latency measurement
│   └── daily-system-test.py    # 12-point self-test with auto-fix
└── references/
    ├── SPEC.md                 # Full architecture specification
    ├── BENCHMARK.md            # Measurement framework + results
    └── memory-tiers.md         # HOT/WARM/COLD tier documentation
```

## ⚙️ Configuration

| Setting | Default | Description |
|---------|---------|-------------|
| `CHROMA_URL` | `http://localhost:8100` | ChromaDB endpoint |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |
| `VECTOR_WEIGHT` | `0.7` | Vector score weight in fusion |
| `BM25_WEIGHT` | `0.3` | BM25 score weight in fusion |
| `TOP_CANDIDATES` | `20` | Candidates per search before fusion |
| `FINAL_RESULTS` | `5` | Results after reranking |
| `MAX_CHUNK_SIZE` | `1200` | Chars per chunk (mxbai 512 token limit) |

## 🔧 Auto-Fix Capabilities

The daily system test can automatically fix common issues:

| Issue | Auto-Fix |
|-------|----------|
| ChromaDB down | `docker restart chromadb` |
| Embedding model missing | `ollama pull mxbai-embed-large` |
| Stale index (>48h) | Incremental reindex |
| Missing BM25 corpus | Reindex |
| Missing embedding cache | Full reindex |
| Disk bloat (tmp/) | Clean files >7 days |

## 🧪 Methodology

Every improvement follows the **measure → improve → measure** cycle:

1. **Baseline measurement** — Run benchmark, record numbers
2. **Implement change** — One variable at a time
3. **Re-measure** — Same tests, compare results
4. **Accept or reject** — No improvement = rollback

See `references/BENCHMARK.md` for the full evaluation framework.

## 📋 Requirements

- Python 3.13+ (⚠️ Python 3.14 may have ChromaDB incompatibilities)
- ChromaDB (Docker)
- Ollama with `mxbai-embed-large`
- `rank-bm25` (pip)
- `cohere` (pip, optional — graceful fallback without it)

## 🎯 Designed For

- **OpenClaw** AI agents with markdown-based memory
- Any agent system that needs reliable long-term retrieval
- Self-hosted, privacy-first setups (only Cohere reranking is external, and it's optional)

## License

MIT

---

Built with 🧠 by Brainy + Gyuri — measured, not guessed.
