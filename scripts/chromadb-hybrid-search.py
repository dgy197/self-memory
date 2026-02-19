#!/usr/bin/env python3
"""ChromaDB Hybrid Search — BM25 + vector fusion + Cohere reranking.

Usage: python3 scripts/chromadb-hybrid-search.py "keresési kifejezés" [--top N] [--no-rerank]
"""
import subprocess, json, os, sys, time, pickle, re

CHROMA_URL = "http://localhost:8100"
OLLAMA_URL = "http://localhost:11434"
COLLECTION_ID = "c09d75f7-9135-4fb4-9111-964124b7e5d5"
WORKSPACE = "/Users/openclaw/.openclaw/workspace"
BASE = f"{CHROMA_URL}/api/v2/tenants/default_tenant/databases/default_database/collections/{COLLECTION_ID}"
BM25_CORPUS_FILE = os.path.join(WORKSPACE, "tmp/bm25-corpus.pkl")

VECTOR_WEIGHT = 0.7
BM25_WEIGHT = 0.3
TOP_CANDIDATES = 20
FINAL_RESULTS = 5

PRIORITY_BOOST = {
    "core": 0.15,
    "system": 0.10,
    "memory": 0.05,
    "agent": 0.0,
    "learning": 0.02,
}

def curl_json(url, method="GET", data=None):
    cmd = ["curl", "-s"]
    if method == "POST":
        cmd += ["-X", "POST", "-H", "Content-Type: application/json"]
        if data: cmd += ["-d", json.dumps(data)]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    return json.loads(r.stdout)

def get_embedding(text):
    r = subprocess.run(
        ["curl", "-s", f"{OLLAMA_URL}/api/embed", "-d",
         json.dumps({"model": "mxbai-embed-large", "input": text})],
        capture_output=True, text=True, timeout=15
    )
    return json.loads(r.stdout).get("embeddings", [None])[0]

def vector_search(query_text, n=TOP_CANDIDATES):
    """ChromaDB vector search, returns {id: score} normalized to [0,1]."""
    emb = get_embedding(query_text)
    if not emb: return {}
    data = curl_json(f"{BASE}/query", "POST", {
        "query_embeddings": [emb], "n_results": n,
        "include": ["documents", "metadatas", "distances"]
    })
    if not data or "ids" not in data: return {}
    
    results = {}
    ids = data["ids"][0]
    docs = data["documents"][0]
    metas = data["metadatas"][0]
    dists = data["distances"][0]
    
    # Convert distance to similarity score (cosine distance → similarity)
    for i, (did, doc, meta, dist) in enumerate(zip(ids, docs, metas, dists)):
        score = max(0, 1 - dist)  # cosine distance to similarity
        results[did] = {"score": score, "doc": doc, "source": meta.get("source", "?"), "priority": meta.get("priority", "system"), "rank": i}
    return results

def bm25_search(query_text, n=TOP_CANDIDATES):
    """BM25 keyword search over cached corpus."""
    if not os.path.exists(BM25_CORPUS_FILE):
        print("  ⚠️  BM25 corpus not found. Run chromadb-reindex.py first.")
        return {}
    
    from rank_bm25 import BM25Okapi
    
    with open(BM25_CORPUS_FILE, "rb") as f:
        corpus = pickle.load(f)
    
    # Tokenize
    tokenized = [re.findall(r'\w+', doc.lower()) for doc in corpus["documents"]]
    bm25 = BM25Okapi(tokenized)
    
    query_tokens = re.findall(r'\w+', query_text.lower())
    scores = bm25.get_scores(query_tokens)
    
    # Get top-N
    top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:n]
    
    # Normalize scores to [0,1]
    max_score = max(scores) if max(scores) > 0 else 1
    
    results = {}
    for rank, idx in enumerate(top_indices):
        if scores[idx] <= 0: continue
        did = corpus["ids"][idx]
        priorities = corpus.get("priorities", [])
        results[did] = {
            "score": scores[idx] / max_score,
            "doc": corpus["documents"][idx],
            "source": corpus["sources"][idx],
            "priority": priorities[idx] if idx < len(priorities) else "system",
            "rank": rank,
        }
    return results

def hybrid_fusion(vector_results, bm25_results):
    """Weighted score fusion: 70% vector + 30% BM25."""
    all_ids = set(vector_results.keys()) | set(bm25_results.keys())
    fused = {}
    
    for did in all_ids:
        v_score = vector_results.get(did, {}).get("score", 0)
        b_score = bm25_results.get(did, {}).get("score", 0)
        
        # Get doc/source/priority from whichever has it
        info = vector_results.get(did) or bm25_results.get(did)
        priority = info.get("priority", "system")
        boost = PRIORITY_BOOST.get(priority, 0)
        combined = (VECTOR_WEIGHT * v_score + BM25_WEIGHT * b_score) + boost
        
        fused[did] = {
            "score": combined,
            "vector_score": v_score,
            "bm25_score": b_score,
            "priority": priority,
            "priority_boost": boost,
            "doc": info["doc"],
            "source": info["source"],
        }
    
    return dict(sorted(fused.items(), key=lambda x: x[1]["score"], reverse=True))

def cohere_rerank(query_text, results, top_n=FINAL_RESULTS):
    """Rerank with Cohere rerank-v3.5. Falls back gracefully."""
    api_key = os.environ.get("COHERE_API_KEY")
    if not api_key:
        print("  ℹ️  No COHERE_API_KEY, skipping reranking")
        return results
    
    try:
        import cohere
        co = cohere.ClientV2(api_key=api_key, timeout=10)
        
        items = list(results.items())[:TOP_CANDIDATES]
        docs = [item[1]["doc"][:2000] for item in items]
        
        response = co.rerank(
            model="rerank-v3.5",
            query=query_text,
            documents=docs,
            top_n=top_n,
        )
        
        reranked = {}
        for r in response.results:
            did, info = items[r.index]
            info["rerank_score"] = r.relevance_score
            info["original_score"] = info["score"]
            info["score"] = r.relevance_score
            reranked[did] = info
        
        return reranked
    except Exception as e:
        print(f"  ⚠️  Cohere rerank failed ({e}), using fusion scores")
        return results

def main():
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        print(__doc__)
        sys.exit(1)
    
    query_text = args[0]
    top_n = FINAL_RESULTS
    no_rerank = "--no-rerank" in args
    
    for i, a in enumerate(args):
        if a == "--top" and i + 1 < len(args):
            top_n = int(args[i + 1])
    
    print(f"🔍 Hybrid Search: \"{query_text}\"")
    print("=" * 55)
    
    # Vector search
    t0 = time.time()
    v_results = vector_search(query_text)
    t_vec = time.time() - t0
    print(f"  🧲 Vector: {len(v_results)} results ({t_vec*1000:.0f}ms)")
    
    # BM25 search
    t0 = time.time()
    b_results = bm25_search(query_text)
    t_bm25 = time.time() - t0
    print(f"  📝 BM25:   {len(b_results)} results ({t_bm25*1000:.0f}ms)")
    
    # Fusion
    fused = hybrid_fusion(v_results, b_results)
    print(f"  🔀 Fused:  {len(fused)} unique results")
    
    # Reranking
    if not no_rerank:
        t0 = time.time()
        final = cohere_rerank(query_text, fused, top_n)
        t_rerank = time.time() - t0
        print(f"  🎯 Reranked: {len(final)} results ({t_rerank*1000:.0f}ms)")
    else:
        final = dict(list(fused.items())[:top_n])
        print(f"  ⏩ Reranking skipped")
    
    # Display results
    print(f"\n{'=' * 55}")
    print(f"📋 Top {min(top_n, len(final))} Results:\n")
    
    for i, (did, info) in enumerate(list(final.items())[:top_n]):
        score = info["score"]
        src = info["source"]
        v = info.get("vector_score", 0)
        b = info.get("bm25_score", 0)
        preview = info["doc"][:120].replace("\n", " ")
        
        pri = info.get("priority", "?")
        boost = info.get("priority_boost", 0)
        print(f"  {i+1}. [{score:.3f}] {src} ({pri})")
        print(f"     vec={v:.3f} bm25={b:.3f} boost={boost:.2f}")
        print(f"     {preview}...")
        print()

if __name__ == "__main__":
    main()
