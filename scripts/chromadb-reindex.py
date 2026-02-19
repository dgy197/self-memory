#!/usr/bin/env python3
"""ChromaDB reindex — embedding cache + incremental sync + BM25 corpus export."""
import subprocess, json, os, hashlib, time, sys, pickle

CHROMA_URL = "http://localhost:8100"
OLLAMA_URL = "http://localhost:11434"
COLLECTION_ID = "c09d75f7-9135-4fb4-9111-964124b7e5d5"
WORKSPACE = "/Users/openclaw/.openclaw/workspace"
BASE = f"{CHROMA_URL}/api/v2/tenants/default_tenant/databases/default_database/collections/{COLLECTION_ID}"

CACHE_FILE = os.path.join(WORKSPACE, "tmp/embedding-cache.json")
SYNC_STATE_FILE = os.path.join(WORKSPACE, "tmp/chromadb-sync-state.json")
BM25_CORPUS_FILE = os.path.join(WORKSPACE, "tmp/bm25-corpus.pkl")

INDEX_PATHS = [
    "MEMORY.md", "SOUL.md", "USER.md", "IDENTITY.md", "TOOLS.md", "GOALS.md",
    "AGENTS.md", "HEARTBEAT.md", "RESURRECTION.md",
    "memory/", "agents/", ".learnings/",
]

MAX_CHUNK_SIZE = 1200  # mxbai-embed-large has 512 token limit, ~1200 chars is safe
MAX_AGENT_CHUNK_SIZE = 800
OVERLAP = 150

# Priority mapping based on file path
def get_priority(rel_path):
    """Determine priority level for a file."""
    core_files = {"MEMORY.md", "USER.md", "SOUL.md", "IDENTITY.md", "GOALS.md"}
    core_paths = {"memory/warm/WARM_MEMORY.md", "memory/hot/HOT_MEMORY.md"}
    system_files = {"AGENTS.md", "HEARTBEAT.md", "TOOLS.md"}
    
    basename = os.path.basename(rel_path)
    if basename in core_files or rel_path in core_paths:
        return "core"
    if basename in system_files:
        return "system"
    if rel_path.startswith("memory/"):
        return "memory"
    if rel_path.startswith("agents/"):
        return "agent"
    if rel_path.startswith(".learnings/"):
        return "learning"
    return "system"

# --- Embedding Cache ---

def load_embedding_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE) as f:
                return json.load(f)
        except:
            pass
    return {}

def save_embedding_cache(cache):
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f)

def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()

def get_embedding(text, cache, stats, retries=3):
    """Get embedding with cache support and retry."""
    h = text_hash(text[:1200])
    if h in cache:
        stats["cache_hit"] += 1
        return cache[h]
    
    for attempt in range(retries):
        try:
            r = subprocess.run(
                ["curl", "-s", OLLAMA_URL + "/api/embed", "-d",
                 json.dumps({"model": "mxbai-embed-large", "input": text[:1200]})],
                capture_output=True, text=True, timeout=30
            )
            data = json.loads(r.stdout)
            emb = data.get("embeddings", [None])[0]
            if emb and any(v != 0.0 for v in emb[:10]):
                cache[h] = emb
                stats["cache_miss"] += 1
                return emb
        except Exception:
            pass
        if attempt < retries - 1:
            time.sleep(1)
    return None

# --- Incremental Sync ---

def load_sync_state():
    if os.path.exists(SYNC_STATE_FILE):
        try:
            with open(SYNC_STATE_FILE) as f:
                return json.load(f)
        except:
            pass
    return {}

def save_sync_state(state):
    os.makedirs(os.path.dirname(SYNC_STATE_FILE), exist_ok=True)
    with open(SYNC_STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

def file_content_hash(filepath):
    with open(filepath, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

# --- Chunking ---

def chunk_text(text, source, max_size=MAX_CHUNK_SIZE, overlap=OVERLAP):
    chunks = []
    lines = text.split("\n")
    current = []
    current_len = 0
    
    for line in lines:
        if current_len + len(line) > max_size and current:
            ct = "\n".join(current)
            cid = hashlib.md5(f"{source}:{ct[:100]}".encode()).hexdigest()
            chunks.append({"id": cid, "text": ct, "source": source})
            overlap_lines, overlap_len = [], 0
            for l in reversed(current):
                if overlap_len + len(l) > overlap: break
                overlap_lines.insert(0, l)
                overlap_len += len(l)
            current, current_len = overlap_lines, overlap_len
        current.append(line)
        current_len += len(line) + 1
    
    if current:
        ct = "\n".join(current)
        cid = hashlib.md5(f"{source}:{ct[:100]}".encode()).hexdigest()
        chunks.append({"id": cid, "text": ct, "source": source})
    return chunks

def collect_files():
    files = []
    for path in INDEX_PATHS:
        full = os.path.join(WORKSPACE, path)
        if os.path.isfile(full):
            files.append(full)
        elif os.path.isdir(full):
            for root, dirs, fnames in os.walk(full):
                dirs[:] = [d for d in dirs if d not in ("node_modules", ".venv", "__pycache__", ".git")]
                for f in fnames:
                    if f.endswith(".md"):
                        files.append(os.path.join(root, f))
    return files

def upsert_batch(ids, embeddings, documents, metadatas):
    payload = {"ids": ids, "embeddings": embeddings, "documents": documents, "metadatas": metadatas}
    r = subprocess.run(
        ["curl", "-s", "-X", "POST", f"{BASE}/upsert",
         "-H", "Content-Type: application/json", "-d", json.dumps(payload)],
        capture_output=True, text=True
    )
    return r.returncode == 0 and "error" not in r.stdout.lower()

def delete_by_source(source):
    """Delete all chunks from a specific source file."""
    payload = {"where": {"source": source}}
    r = subprocess.run(
        ["curl", "-s", "-X", "POST", f"{BASE}/delete",
         "-H", "Content-Type: application/json", "-d", json.dumps(payload)],
        capture_output=True, text=True
    )
    return r.returncode == 0

def save_bm25_corpus(all_chunks):
    """Save BM25 corpus for hybrid search."""
    corpus_data = {
        "ids": [c["id"] for c in all_chunks],
        "documents": [c["text"] for c in all_chunks],
        "sources": [c["source"] for c in all_chunks],
        "priorities": [c.get("priority", "system") for c in all_chunks],
    }
    os.makedirs(os.path.dirname(BM25_CORPUS_FILE), exist_ok=True)
    with open(BM25_CORPUS_FILE, "wb") as f:
        pickle.dump(corpus_data, f)
    print(f"📚 BM25 corpus saved: {len(all_chunks)} docs → {BM25_CORPUS_FILE}")

def main():
    force = "--force" in sys.argv
    
    print("🧠 ChromaDB Reindex" + (" (FORCE)" if force else " (Incremental)"))
    print("=" * 50)
    
    files = collect_files()
    print(f"📁 {len(files)} files found")
    
    # Load states
    embed_cache = load_embedding_cache()
    sync_state = load_sync_state() if not force else {}
    cache_stats = {"cache_hit": 0, "cache_miss": 0}
    
    # Determine changed/unchanged/deleted
    current_files = {}
    for f in files:
        rel = os.path.relpath(f, WORKSPACE)
        current_files[rel] = file_content_hash(f)
    
    if force:
        changed = set(current_files.keys())
        unchanged = set()
        deleted = set()
    else:
        changed = {p for p, h in current_files.items() if sync_state.get(p) != h}
        unchanged = {p for p, h in current_files.items() if sync_state.get(p) == h}
        deleted = set(sync_state.keys()) - set(current_files.keys())
    
    print(f"📊 {len(changed)} changed, {len(unchanged)} unchanged, {len(deleted)} deleted")
    
    # Delete removed files' chunks
    for d in deleted:
        delete_by_source(d)
        print(f"  🗑️  Deleted chunks for: {d}")
    
    # Chunk only changed files
    all_chunks = []
    for rel_path in changed:
        full = os.path.join(WORKSPACE, rel_path)
        try:
            text = open(full).read()
            if not text.strip(): continue
            priority = get_priority(rel_path)
            source_prefix = f"[Source: {rel_path} | Priority: {priority}]\n"
            max_size = MAX_AGENT_CHUNK_SIZE if rel_path.startswith("agents/") else MAX_CHUNK_SIZE
            chunks = chunk_text(source_prefix + text, rel_path, max_size=max_size)
            # Add priority to chunk metadata
            for c in chunks:
                c["priority"] = priority
            all_chunks.extend(chunks)
        except Exception as e:
            print(f"  ⚠️ Skip {rel_path}: {e}")
    
    # Also collect ALL chunks for BM25 corpus (including unchanged)
    all_chunks_for_bm25 = list(all_chunks)  # start with changed
    for rel_path in unchanged:
        full = os.path.join(WORKSPACE, rel_path)
        try:
            text = open(full).read()
            if not text.strip(): continue
            priority = get_priority(rel_path)
            source_prefix = f"[Source: {rel_path} | Priority: {priority}]\n"
            max_size = MAX_AGENT_CHUNK_SIZE if rel_path.startswith("agents/") else MAX_CHUNK_SIZE
            chunks = chunk_text(source_prefix + text, rel_path, max_size=max_size)
            for c in chunks:
                c["priority"] = priority
            all_chunks_for_bm25.extend(chunks)
        except:
            pass
    
    print(f"📦 {len(all_chunks)} chunks to index (skipping {len(unchanged)} unchanged files)")
    
    if all_chunks:
        # Delete old chunks for changed sources before upserting
        if not force:
            for rel_path in changed:
                delete_by_source(rel_path)
        
        BATCH = 20
        indexed, errors = 0, 0
        start = time.time()
        
        for i in range(0, len(all_chunks), BATCH):
            batch = all_chunks[i:i+BATCH]
            ids = [c["id"] for c in batch]
            docs = [c["text"] for c in batch]
            metas = [{"source": c["source"], "priority": c.get("priority", "system")} for c in batch]
            
            embeddings = []
            for doc in docs:
                try:
                    emb = get_embedding(doc, embed_cache, cache_stats)
                    embeddings.append(emb if emb and len(emb) > 0 else [0.0] * 1024)
                    if not emb: errors += 1
                except Exception as e:
                    embeddings.append([0.0] * 1024)
                    errors += 1
            
            ok = upsert_batch(ids, embeddings, docs, metas)
            if ok:
                indexed += len(batch)
            else:
                errors += len(batch)
            
            pct = min(100, int((i + len(batch)) / len(all_chunks) * 100))
            elapsed = time.time() - start
            print(f"  [{pct:3d}%] {indexed}/{len(all_chunks)} indexed ({elapsed:.0f}s)", end="\r")
        
        elapsed = time.time() - start
        print(f"\n\n{'=' * 50}")
        print(f"✅ Kész: {indexed} chunk indexelve, {errors} hiba")
        print(f"⏱️  Idő: {elapsed:.0f}s")
    else:
        print("\n✅ Nincs változás, semmi újraindexelendő.")
    
    # Cache stats
    print(f"💾 Embedding cache: {cache_stats['cache_hit']} hit, {cache_stats['cache_miss']} miss")
    
    # Save states
    save_embedding_cache(embed_cache)
    new_state = {p: h for p, h in current_files.items()}
    save_sync_state(new_state)
    
    # Save BM25 corpus
    save_bm25_corpus(all_chunks_for_bm25)
    
    # Verify
    r = subprocess.run(
        ["curl", "-s", f"{CHROMA_URL}/api/v2/tenants/default_tenant/databases/default_database/collections/{COLLECTION_ID}/count"],
        capture_output=True, text=True
    )
    print(f"📊 Collection méret: {r.stdout.strip()} docs")
    
    # Save stats
    stats = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "mode": "force" if force else "incremental",
        "files_found": len(files),
        "files_changed": len(changed),
        "files_unchanged": len(unchanged),
        "files_deleted": len(deleted),
        "chunks_indexed": indexed if all_chunks else 0,
        "errors": errors if all_chunks else 0,
        "cache_hits": cache_stats["cache_hit"],
        "cache_misses": cache_stats["cache_miss"],
        "duration_sec": round(time.time() - (start if all_chunks else time.time())),
    }
    with open(os.path.join(WORKSPACE, "tmp/chromadb-reindex-stats.json"), "w") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)
    print(f"📋 Stats: tmp/chromadb-reindex-stats.json")

if __name__ == "__main__":
    main()
