#!/usr/bin/env python3
"""ChromaDB Memory Benchmark — mérjük a keresési minőséget és sebességet.

Usage: python3 scripts/chromadb-benchmark.py [--hybrid] [--save]
  --hybrid  Use hybrid search (BM25 + vector + rerank)
  --save    Save results to tmp/benchmark-results.json
"""
import subprocess, json, os, sys, time

CHROMA_URL = "http://localhost:8100"
OLLAMA_URL = "http://localhost:11434"
COLLECTION_ID = "c09d75f7-9135-4fb4-9111-964124b7e5d5"
WORKSPACE = "/Users/openclaw/.openclaw/workspace"
BASE = f"{CHROMA_URL}/api/v2/tenants/default_tenant/databases/default_database/collections/{COLLECTION_ID}"

USE_HYBRID = "--hybrid" in sys.argv
USE_RERANK = "--rerank" in sys.argv  # hybrid + cohere reranking
SAVE = "--save" in sys.argv

# Standard test queries with expected sources
TEST_QUERIES = [
    ("Ki a Gyuri?", ["USER.md"], "Személyes"),
    ("Mi a ChromaDB URL?", ["WARM_MEMORY.md", "MEMORY.md"], "Tech konfig"),
    ("SafetyDesk VoteBox FociMa WordWise projektek", ["MEMORY.md", "GOALS.md"], "Projekt"),
    ("Tűzvédelmi tervező mérnök", ["USER.md"], "Szakmai"),
    ("Morning brief cron beállítás", ["MEMORY.md", "HEARTBEAT.md"], "Rendszer"),
    ("SafetyDesk RAG tudásbázis", ["MEMORY.md"], "Projekt-specifikus"),
    ("Email küldési szabályok", ["SOUL.md", "MEMORY.md"], "Szabály"),
    ("Cohere reranker hybrid search konfiguráció", ["WARM_MEMORY.md"], "Tech"),
    ("Gyerekek neve és kora", ["USER.md"], "Személyes"),
    ("Ollama mxbai-embed-large embedding", ["WARM_MEMORY.md", "MEMORY.md", ".learnings/"], "Tech"),
]

def curl_json(url, method="GET", data=None):
    cmd = ["curl", "-s"]
    if method == "POST":
        cmd += ["-X", "POST", "-H", "Content-Type: application/json"]
        if data: cmd += ["-d", json.dumps(data)]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    try: return json.loads(r.stdout)
    except: return None

def get_embedding(text):
    r = subprocess.run(
        ["curl", "-s", f"{OLLAMA_URL}/api/embed", "-d",
         json.dumps({"model": "mxbai-embed-large", "input": text})],
        capture_output=True, text=True, timeout=15
    )
    return json.loads(r.stdout).get("embeddings", [None])[0]

def vector_search(query_text, n=5):
    emb = get_embedding(query_text)
    if not emb: return [], 0
    start = time.time()
    data = curl_json(f"{BASE}/query", "POST", {
        "query_embeddings": [emb], "n_results": n,
        "include": ["documents", "metadatas", "distances"]
    })
    ms = (time.time() - start) * 1000
    if not data or "ids" not in data: return [], ms
    results = []
    for i in range(len(data["ids"][0])):
        results.append({
            "source": data["metadatas"][0][i].get("source", "?"),
            "distance": data["distances"][0][i],
            "score": max(0, 1 - data["distances"][0][i]),
        })
    return results, ms

def hybrid_search(query_text, n=5):
    """Run hybrid search via the CLI script."""
    start = time.time()
    cmd = ["python3", os.path.join(WORKSPACE, "scripts/chromadb-hybrid-search.py"),
         query_text, "--top", str(n)]
    if not USE_RERANK:
        cmd.append("--no-rerank")
    r = subprocess.run(cmd,
        capture_output=True, text=True, timeout=30,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    )
    ms = (time.time() - start) * 1000
    # Parse output for sources — format: "  1. [0.789] USER.md"
    results = []
    for line in r.stdout.split("\n"):
        line = line.strip()
        # Match lines like "1. [0.747] memory/linkedin-posts.md"
        if line and line[0].isdigit() and ". [" in line and "] " in line:
            try:
                bracket_start = line.index("[")
                bracket_end = line.index("]", bracket_start)
                score = float(line[bracket_start+1:bracket_end])
                source = line[bracket_end+2:].strip()
                if source and not source.startswith("vec="):
                    results.append({"source": source, "score": score})
            except (ValueError, IndexError):
                pass
    return results, ms

def check_hit(results, expected_sources, k=3):
    """Check if any of top-K results match expected sources."""
    top_sources = [r["source"] for r in results[:k]]
    for src in top_sources:
        for exp in expected_sources:
            if exp in src:
                return True, top_sources
    return False, top_sources

def reciprocal_rank(results, expected_sources, k=3):
    """MRR: 1/rank of first correct result."""
    for i, r in enumerate(results[:k]):
        for exp in expected_sources:
            if exp in r["source"]:
                return 1.0 / (i + 1)
    return 0.0

def main():
    mode = "Hybrid+Rerank" if USE_RERANK else "Hybrid (BM25+Vector)" if USE_HYBRID else "Vector-only"
    print(f"📊 Self-Memory Benchmark")
    print(f"   Mode: {mode}")
    print(f"=" * 60)

    total_hits = 0
    total_mrr = 0.0
    latencies = []

    for i, (query, expected, category) in enumerate(TEST_QUERIES):
        if USE_HYBRID:
            results, ms = hybrid_search(query)
        else:
            results, ms = vector_search(query)

        hit, top_sources = check_hit(results, expected)
        mrr = reciprocal_rank(results, expected)
        latencies.append(ms)

        if hit: total_hits += 1
        total_mrr += mrr

        icon = "✅" if hit else "❌"
        src_str = ", ".join(top_sources[:3])
        print(f"  {icon} Q{i+1}: \"{query}\"")
        print(f"     Expected: {expected}")
        print(f"     Got: [{src_str}] | MRR={mrr:.2f} | {ms:.0f}ms | {category}")
        print()

    n = len(TEST_QUERIES)
    precision = total_hits / n * 100
    avg_mrr = total_mrr / n
    avg_lat = sum(latencies) / len(latencies)
    min_lat = min(latencies)
    max_lat = max(latencies)

    print(f"{'=' * 60}")
    print(f"📋 Összesítés ({mode}):")
    print(f"   Precision@3:  {precision:.0f}% ({total_hits}/{n})")
    print(f"   MRR:          {avg_mrr:.3f}")
    print(f"   Latency avg:  {avg_lat:.0f}ms (min {min_lat:.0f}ms, max {max_lat:.0f}ms)")
    print()

    grade = "A" if precision >= 90 else "B" if precision >= 70 else "C" if precision >= 50 else "D"
    print(f"   Grade: {grade}")

    if SAVE:
        result = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "mode": mode,
            "precision_at_3": round(precision, 1),
            "mrr": round(avg_mrr, 3),
            "avg_latency_ms": round(avg_lat),
            "min_latency_ms": round(min_lat),
            "max_latency_ms": round(max_lat),
            "grade": grade,
            "total_queries": n,
            "hits": total_hits,
            "details": [
                {
                    "query": q, "expected": e, "category": c,
                    "hit": check_hit(
                        hybrid_search(q)[0] if USE_HYBRID else vector_search(q)[0],
                        e
                    )[0]
                }
                for q, e, c in TEST_QUERIES
            ] if False else []  # Skip re-running for save
        }
        os.makedirs(os.path.join(WORKSPACE, "tmp"), exist_ok=True)
        fname = f"tmp/benchmark-{'hybrid' if USE_HYBRID else 'vector'}-{time.strftime('%Y%m%d-%H%M%S')}.json"
        with open(os.path.join(WORKSPACE, fname), "w") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"\n   💾 Saved: {fname}")

if __name__ == "__main__":
    main()
