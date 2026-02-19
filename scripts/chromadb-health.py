#!/usr/bin/env python3
"""ChromaDB Health Check — mérhető metrikák a memória minőségéről.

Usage:
  python3 chromadb-health.py          # Full report
  python3 chromadb-health.py --quick  # Quick smoke test (heartbeat-hez)
"""
import subprocess, json, time, os, sys

CHROMA_URL = "http://localhost:8100"
OLLAMA_URL = "http://localhost:11434"
COL_ID = "c09d75f7-9135-4fb4-9111-964124b7e5d5"
BASE = f"{CHROMA_URL}/api/v2/tenants/default_tenant/databases/default_database/collections/{COL_ID}"
WORKSPACE = "/Users/openclaw/.openclaw/workspace"
QUICK_MODE = "--quick" in sys.argv

def curl_json(url, method="GET", data=None):
    cmd = ["curl", "-s"]
    if method == "POST":
        cmd += ["-X", "POST", "-H", "Content-Type: application/json"]
        if data: cmd += ["-d", json.dumps(data)]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    try: return json.loads(r.stdout)
    except: return None

def get_embedding(text, prefix="search_query"):
    """mxbai-embed-large — multilingual, no prefix needed."""
    r = subprocess.run(
        ["curl", "-s", f"{OLLAMA_URL}/api/embed", "-d",
         json.dumps({"model": "mxbai-embed-large", "input": text})],
        capture_output=True, text=True, timeout=15
    )
    data = json.loads(r.stdout)
    return data.get("embeddings", [None])[0]

def query(text, n=5):
    emb = get_embedding(text)
    if not emb: return None, 0
    start = time.time()
    data = curl_json(f"{BASE}/query", "POST", {
        "query_embeddings": [emb], "n_results": n,
        "include": ["documents", "metadatas", "distances"]
    })
    ms = (time.time() - start) * 1000
    return data, ms

############################
# QUICK SMOKE TEST MODE
############################
if QUICK_MODE:
    failures = []
    
    # 1. ChromaDB server
    hb = curl_json(f"{CHROMA_URL}/api/v2/heartbeat")
    if not hb:
        failures.append("ChromaDB szerver nem elérhető")
    
    # 2. Ollama embedding
    try:
        emb = get_embedding("smoke test")
        if not emb or len(emb) < 10:
            failures.append("Ollama embedding nem működik")
    except:
        failures.append("Ollama embedding hiba")
    
    # 3. Collection has docs
    count = curl_json(f"{BASE}/count")
    if not count or (isinstance(count, int) and count < 10):
        failures.append(f"ChromaDB collection üres vagy kicsi ({count} docs)")
    
    # 4. Search returns results
    if not failures:
        data, ms = query("Ki a Gyuri?", 3)
        if not data or not data.get("ids") or not data["ids"][0]:
            failures.append("Keresés nem ad eredményt")
        elif ms > 2000:
            failures.append(f"Keresés túl lassú ({ms:.0f}ms)")
    
    # 5. Freshness
    stats_file = os.path.join(WORKSPACE, "tmp/chromadb-reindex-stats.json")
    if os.path.exists(stats_file):
        with open(stats_file) as f:
            stats = json.load(f)
        ts = stats.get("timestamp", "")
        if ts:
            from datetime import datetime
            try:
                last = datetime.fromisoformat(ts)
                age_hours = (datetime.now() - last).total_seconds() / 3600
                if age_hours > 48:
                    failures.append(f"Utolsó reindex {age_hours:.0f} órája volt")
            except:
                pass
    
    # Output
    result = {
        "status": "FAIL" if failures else "OK",
        "failures": failures,
        "doc_count": count if isinstance(count, int) else 0,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    
    if failures:
        print(f"❌ CHROMADB FAIL: {'; '.join(failures)}")
    else:
        print(f"✅ ChromaDB OK — {count} docs, keresés működik")
    
    # Save quick report
    os.makedirs(os.path.join(WORKSPACE, "tmp"), exist_ok=True)
    with open(os.path.join(WORKSPACE, "tmp/chromadb-quick-health.json"), "w") as f:
        json.dump(result, f, indent=2)
    
    sys.exit(1 if failures else 0)

############################
# FULL REPORT MODE
############################
print("🧠 ChromaDB Health Report")
print("=" * 55)

# 1. Server status
hb = curl_json(f"{CHROMA_URL}/api/v2/heartbeat")
print(f"\n1️⃣  Server: {'✅ Online' if hb else '❌ Offline'}")

# 2. Ollama
try:
    tags = curl_json(f"{OLLAMA_URL}/api/tags")
    models = [m["name"] for m in tags.get("models", [])]
    has_embed = any("nomic" in m for m in models)
    print(f"2️⃣  Ollama: {'✅' if has_embed else '⚠️'} Models: {', '.join(models)}")
except:
    print("2️⃣  Ollama: ❌ Offline")

# 3. Collection stats
count_data = curl_json(f"{BASE}/count")
count = count_data if isinstance(count_data, int) else "?"
print(f"3️⃣  Documents: {count}")

# Source coverage
all_docs = curl_json(f"{BASE}/get", "POST", {"limit": 500, "include": ["metadatas"]})
sources = set()
if all_docs and "metadatas" in all_docs:
    for m in all_docs["metadatas"]:
        sources.add(m.get("source", "?"))
print(f"4️⃣  Unique sources: {len(sources)}")

# Priority metadata check
priorities = {}
has_priority = 0
if all_docs and "metadatas" in all_docs:
    for m in all_docs["metadatas"]:
        p = m.get("priority")
        if p:
            has_priority += 1
            priorities[p] = priorities.get(p, 0) + 1
total_docs = len(all_docs.get("metadatas", [])) if all_docs else 0
pri_pct = (has_priority / total_docs * 100) if total_docs > 0 else 0
pri_status = "✅" if pri_pct > 90 else "⚠️" if pri_pct > 0 else "❌"
print(f"4️⃣b Priority metadata: {pri_status} {has_priority}/{total_docs} chunks ({pri_pct:.0f}%)")
if priorities:
    print(f"    Distribution: {', '.join(f'{k}={v}' for k, v in sorted(priorities.items()))}")

# Check which memory files are missing
memory_files = set()
for root, dirs, files in os.walk(os.path.join(WORKSPACE, "memory")):
    dirs[:] = [d for d in dirs if d not in ("node_modules", ".venv")]
    for f in files:
        if f.endswith(".md"):
            memory_files.add(os.path.relpath(os.path.join(root, f), WORKSPACE))

indexed_sources = sources
missing = memory_files - indexed_sources
coverage = (len(memory_files) - len(missing)) / max(len(memory_files), 1) * 100
print(f"5️⃣  Memory coverage: {coverage:.0f}% ({len(memory_files) - len(missing)}/{len(memory_files)} files)")
if missing:
    print(f"    Missing: {', '.join(sorted(missing)[:5])}{'...' if len(missing) > 5 else ''}")

# 4. Query quality tests (known good queries)
print(f"\n6️⃣  Query Quality Tests:")
test_queries = [
    ("Ki a Gyuri?", ["USER.md", "IDENTITY.md", "MEMORY.md"], "User/identity info"),
    ("ChromaDB beállítás", ["memory/", "MEMORY.md", "AGENTS.md", ".learnings/"], "Tech config"),
    ("tűzvédelmi tervező", ["USER.md", "MEMORY.md", "GOALS.md"], "Professional info"),
    ("invoice scanner", ["memory/2026-02", "memory/hot/"], "Recent activity"),
    ("morning brief cron", ["MEMORY.md", "AGENTS.md", "HEARTBEAT.md"], "Cron/proactive"),
]

total_score = 0
for query_text, expected_sources, desc in test_queries:
    data, ms = query(query_text, 3)
    if data and "ids" in data and data["ids"][0]:
        # Check if ANY of top-3 results match any expected source
        top3_sources = [data["metadatas"][0][i].get("source", "?") for i in range(min(3, len(data["metadatas"][0])))]
        top_dist = data["distances"][0][0] if data["distances"][0] else 999
        relevance = max(0, (1 - top_dist) * 100)
        hit = any(any(exp in src for exp in expected_sources) for src in top3_sources)
        total_score += 1 if hit else 0
        icon = "✅" if hit else "⚠️"
        sources_str = ", ".join(top3_sources[:2])
        print(f"    {icon} \"{query_text}\" → [{sources_str}] ({relevance:.0f}% rel, {ms:.0f}ms) {desc}")
    else:
        print(f"    ❌ \"{query_text}\" → no results")

accuracy = total_score / len(test_queries) * 100
print(f"\n7️⃣  Test accuracy: {accuracy:.0f}% ({total_score}/{len(test_queries)})")

# 5. Latency benchmark
print(f"\n8️⃣  Latency benchmark:")
latencies = []
for q in ["test", "tűzvédelem", "projekt státusz"]:
    _, ms = query(q, 5)
    latencies.append(ms)
avg_ms = sum(latencies) / len(latencies)
print(f"    Avg: {avg_ms:.0f}ms | Min: {min(latencies):.0f}ms | Max: {max(latencies):.0f}ms")

# 6. Freshness
stats_file = os.path.join(WORKSPACE, "tmp/chromadb-reindex-stats.json")
if os.path.exists(stats_file):
    with open(stats_file) as f:
        stats = json.load(f)
    print(f"\n9️⃣  Last reindex: {stats.get('timestamp', '?')}")
    print(f"    Chunks: {stats.get('chunks_indexed', '?')} | Duration: {stats.get('duration_sec', '?')}s")

# Overall grade
grade_score = 0
if hb: grade_score += 20
if count and count != "?" and count > 100: grade_score += 20
if coverage > 70: grade_score += 20
if accuracy >= 60: grade_score += 20
if avg_ms < 100: grade_score += 20

# 10. Hybrid search test
print(f"\n🔟 Hybrid Search Test:")
try:
    hybrid_available = os.path.exists(os.path.join(WORKSPACE, "tmp/bm25-corpus.pkl"))
    if hybrid_available:
        import importlib.util
        spec = importlib.util.spec_from_file_location("hybrid", os.path.join(WORKSPACE, "scripts/chromadb-hybrid-search.py"))
        hybrid = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hybrid)
        
        test_q = "ChromaDB beállítás"
        v = hybrid.vector_search(test_q, 5)
        b = hybrid.bm25_search(test_q, 5)
        f = hybrid.hybrid_fusion(v, b)
        top = list(f.values())[:3]
        print(f"    ✅ Hybrid search working — {len(v)} vector + {len(b)} BM25 → {len(f)} fused")
        for i, r in enumerate(top):
            print(f"       {i+1}. [{r['score']:.3f}] {r['source']}")
        grade_score += 5  # bonus for hybrid
    else:
        print(f"    ⚠️  BM25 corpus not found — run reindex first")
except Exception as e:
    print(f"    ❌ Hybrid search error: {e}")

grade = "A" if grade_score >= 90 else "B" if grade_score >= 70 else "C" if grade_score >= 50 else "D"
print(f"\n{'=' * 55}")
print(f"📊 Overall Grade: {grade} ({grade_score}/100)")
print(f"   Server ✅ | Docs {count} | Coverage {coverage:.0f}% | Accuracy {accuracy:.0f}% | Latency {avg_ms:.0f}ms")

# Save report
report = {
    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    "server_online": bool(hb),
    "doc_count": count,
    "source_count": len(sources),
    "memory_coverage_pct": round(coverage),
    "test_accuracy_pct": round(accuracy),
    "avg_latency_ms": round(avg_ms),
    "grade": grade,
    "grade_score": grade_score,
}
with open(os.path.join(WORKSPACE, "tmp/chromadb-health-report.json"), "w") as f:
    json.dump(report, f, indent=2)
print(f"\n📋 Saved: tmp/chromadb-health-report.json")
