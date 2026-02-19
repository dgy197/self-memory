#!/usr/bin/env python3
"""Daily system self-test with auto-fix. Output: tmp/daily-system-test.json + human-readable summary.

Usage:
  python3 scripts/daily-system-test.py              # Test only
  python3 scripts/daily-system-test.py --auto-fix   # Test + auto-fix failures
"""

import json
import os
import sys
import time
import subprocess
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(os.environ.get("WORKSPACE_DIR", "/Users/openclaw/.openclaw/workspace"))
AUTO_FIX = "--auto-fix" in sys.argv
RESULTS = []
FIXES = []  # Track auto-fix actions


def test(name, fn, fix_fn=None):
    """Run test, optionally auto-fix on failure."""
    start = time.time()
    try:
        ok, detail = fn()
        elapsed = round((time.time() - start) * 1000)
        fix_result = None

        if not ok and AUTO_FIX and fix_fn:
            fix_start = time.time()
            try:
                fix_ok, fix_detail = fix_fn()
                fix_elapsed = round((time.time() - fix_start) * 1000)
                fix_result = {"action": fix_detail, "success": fix_ok, "ms": fix_elapsed}
                FIXES.append({"test": name, **fix_result})
                # Re-test after fix
                if fix_ok:
                    ok2, detail2 = fn()
                    if ok2:
                        ok, detail = ok2, f"{detail2} (auto-fixed: {fix_detail})"
            except Exception as e:
                fix_result = {"action": str(e), "success": False, "ms": round((time.time() - fix_start) * 1000)}
                FIXES.append({"test": name, **fix_result})

        RESULTS.append({"name": name, "ok": ok, "detail": detail, "ms": elapsed, "fix": fix_result})
    except Exception as e:
        elapsed = round((time.time() - start) * 1000)
        RESULTS.append({"name": name, "ok": False, "detail": str(e), "ms": elapsed, "fix": None})


def check_url(url, timeout=3):
    import urllib.request
    req = urllib.request.Request(url)
    resp = urllib.request.urlopen(req, timeout=timeout)
    return resp.status == 200


# ============================================================
# TESTS + AUTO-FIX FUNCTIONS
# ============================================================

def t_chromadb():
    ok = check_url("http://localhost:8100/api/v2/heartbeat")
    return ok, "reachable" if ok else "unreachable"

def fix_chromadb():
    """Restart ChromaDB docker container."""
    r = subprocess.run(["docker", "restart", "chromadb"], capture_output=True, text=True, timeout=30)
    if r.returncode == 0:
        time.sleep(3)  # Wait for startup
        return True, "docker restart chromadb"
    return False, f"docker restart failed: {r.stderr.strip()}"


def t_ollama():
    import urllib.request
    resp = urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3)
    data = json.loads(resp.read())
    models = [m["name"] for m in data.get("models", [])]
    has_embed = any("mxbai" in m for m in models)
    return has_embed, f"models: {', '.join(models)}"

def fix_ollama():
    """Pull mxbai-embed-large model."""
    r = subprocess.run(["ollama", "pull", "mxbai-embed-large"], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, "ollama pull mxbai-embed-large"


def t_memory_search():
    r = subprocess.run(
        ["python3", str(WORKSPACE / "scripts/chromadb-health.py"), "--quick"],
        capture_output=True, text=True, timeout=10
    )
    p = WORKSPACE / "tmp/chromadb-quick-health.json"
    if not p.exists():
        return False, "health check failed"
    health = json.loads(p.read_text())
    return health.get("status") == "OK", f"{health.get('doc_count', 0)} docs"

def fix_memory_search():
    """Run incremental reindex."""
    r = subprocess.run(
        ["python3", str(WORKSPACE / "scripts/chromadb-reindex.py")],
        capture_output=True, text=True, timeout=120
    )
    return r.returncode == 0, "incremental reindex"


def t_hybrid_search():
    benchmarks = sorted(WORKSPACE.glob("tmp/benchmark-hybrid-*.json"))
    if not benchmarks:
        return False, "no benchmark files"
    data = json.loads(benchmarks[-1].read_text())
    return data.get("grade") in ("A", "B"), f"grade={data.get('grade')} mrr={data.get('mrr')}"


def t_embedding_cache():
    p = WORKSPACE / "tmp/embedding-cache.json"
    if not p.exists():
        return False, "missing"
    data = json.loads(p.read_text())
    return len(data) > 0, f"{len(data)} entries"

def fix_embedding_cache():
    """Run reindex to rebuild cache."""
    r = subprocess.run(
        ["python3", str(WORKSPACE / "scripts/chromadb-reindex.py"), "--force"],
        capture_output=True, text=True, timeout=120
    )
    return r.returncode == 0, "full reindex (cache rebuild)"


def t_bm25_corpus():
    p = WORKSPACE / "tmp/bm25-corpus.pkl"
    if not p.exists():
        return False, "missing"
    size_kb = p.stat().st_size / 1024
    return size_kb > 1, f"{size_kb:.0f}KB"

def fix_bm25_corpus():
    """Run reindex to rebuild BM25 corpus."""
    r = subprocess.run(
        ["python3", str(WORKSPACE / "scripts/chromadb-reindex.py")],
        capture_output=True, text=True, timeout=120
    )
    return r.returncode == 0, "reindex (BM25 corpus rebuild)"


def t_reindex_freshness():
    p = WORKSPACE / "tmp/chromadb-reindex-stats.json"
    if not p.exists():
        return False, "no reindex stats"
    data = json.loads(p.read_text())
    ts = datetime.fromisoformat(data["timestamp"])
    age_h = (datetime.now() - ts).total_seconds() / 3600
    return age_h < 48, f"last reindex {age_h:.1f}h ago"

def fix_reindex_freshness():
    """Run incremental reindex."""
    r = subprocess.run(
        ["python3", str(WORKSPACE / "scripts/chromadb-reindex.py")],
        capture_output=True, text=True, timeout=120
    )
    return r.returncode == 0, "incremental reindex"


def t_cohere():
    key = os.environ.get("COHERE_API_KEY", "")
    if not key:
        return False, "COHERE_API_KEY not set"
    import urllib.request
    req = urllib.request.Request(
        "https://api.cohere.com/v1/models",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    )
    resp = urllib.request.urlopen(req, timeout=5)
    return resp.status == 200, "API responds"

def fix_cohere():
    """Try sourcing .zshrc for the key."""
    # Can't actually source in subprocess, but check if it's in .zshrc
    zshrc = Path.home() / ".zshrc"
    if zshrc.exists() and "COHERE_API_KEY" in zshrc.read_text():
        return False, "COHERE_API_KEY is in ~/.zshrc but not loaded. Run: source ~/.zshrc"
    return False, "COHERE_API_KEY not found in ~/.zshrc — add it manually"


def t_gateway():
    ok = check_url("http://localhost:18789")
    return ok, "reachable" if ok else "unreachable"
    # NO auto-fix: too risky to restart gateway


def t_rag_api():
    try:
        ok = check_url("http://localhost:8000/health")
        return ok, "reachable"
    except Exception:
        return False, "unreachable (may not be running)"


def t_cron_jobs():
    try:
        r = subprocess.run(["openclaw", "cron", "list"], capture_output=True, text=True, timeout=5)
        lines = [l for l in r.stdout.strip().split("\n") if l.strip()]
        count = max(0, len(lines) - 1)
        return count > 0, f"{count} cron jobs"
    except Exception as e:
        return False, str(e)


def t_disk_space():
    """Check workspace isn't bloating."""
    r = subprocess.run(["du", "-sm", str(WORKSPACE)], capture_output=True, text=True, timeout=10)
    if r.returncode == 0:
        size_mb = int(r.stdout.split()[0])
        ok = size_mb < 2000  # warn if >2GB
        return ok, f"workspace: {size_mb}MB"
    return False, "du failed"

def fix_disk_space():
    """Clean tmp files older than 7 days."""
    r = subprocess.run(
        ["find", str(WORKSPACE / "tmp"), "-type", "f", "-mtime", "+7", "-delete"],
        capture_output=True, text=True, timeout=10
    )
    return True, "cleaned tmp/ files older than 7 days"


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    test("1. ChromaDB elérhető",        t_chromadb,           fix_chromadb)
    test("2. Ollama + mxbai-embed",     t_ollama,             fix_ollama)
    test("3. Memory search működik",    t_memory_search,      fix_memory_search)
    test("4. Hybrid search grade",      t_hybrid_search,      None)  # No auto-fix: needs benchmark
    test("5. Embedding cache",          t_embedding_cache,    fix_embedding_cache)
    test("6. BM25 corpus",             t_bm25_corpus,        fix_bm25_corpus)
    test("7. Reindex frissesség",       t_reindex_freshness,  fix_reindex_freshness)
    test("8. Cohere API",              t_cohere,             fix_cohere)
    test("9. OpenClaw Gateway",         t_gateway,            None)  # No auto-fix: too risky
    test("10. External RAG API",         t_rag_api,            None)  # No auto-fix: separate service
    test("11. Cron job-ok",            t_cron_jobs,          None)
    test("12. Disk space",             t_disk_space,         fix_disk_space)

    passed = sum(1 for r in RESULTS if r["ok"])
    total = len(RESULTS)
    
    report = {
        "timestamp": datetime.now().isoformat(),
        "mode": "auto-fix" if AUTO_FIX else "test-only",
        "passed": passed,
        "failed": total - passed,
        "total": total,
        "results": RESULTS,
        "fixes_applied": FIXES,
        "overall": "healthy" if passed == total else "degraded" if passed >= total - 2 else "critical",
    }

    out_path = WORKSPACE / "tmp/daily-system-test.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    # Human-readable summary
    print(f"\n{'='*50}")
    print(f"  DAILY SYSTEM TEST — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  Mode: {'🔧 AUTO-FIX' if AUTO_FIX else '🔍 TEST ONLY'}")
    print(f"{'='*50}\n")

    for r in RESULTS:
        icon = "✅" if r["ok"] else "❌"
        fix_info = ""
        if r.get("fix"):
            fx = r["fix"]
            fix_icon = "🔧✅" if fx["success"] else "🔧❌"
            fix_info = f" → {fix_icon} {fx['action']}"
        print(f"  {icon} {r['name']}: {r['detail']} ({r['ms']}ms){fix_info}")

    if FIXES:
        print(f"\n  {'─'*30}")
        print(f"  🔧 Auto-fix akcióik: {len(FIXES)}")
        for f in FIXES:
            icon = "✅" if f["success"] else "❌"
            print(f"     {icon} {f['test']}: {f['action']} ({f['ms']}ms)")

    print(f"\n  {'='*30}")
    print(f"  Eredmény: {passed}/{total} sikeres | {report['overall'].upper()}")
    if passed == total:
        print("  🎉 Minden rendben!")
    elif FIXES:
        fixed_count = sum(1 for f in FIXES if f["success"])
        print(f"  🔧 {fixed_count} probléma automatikusan javítva")
    else:
        print(f"  ⚠️  {total - passed} teszt hibás! Futtasd --auto-fix -szel")
    print()
