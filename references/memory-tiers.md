# Memory Tier System

## 3-Tier Architecture

### 🔥 HOT — `memory/hot/HOT_MEMORY.md`
- Active tasks, session state, today's todos
- Load every session start
- Aggressively prune — max 1-2 pages
- Completed task → delete or archive to COLD

### 🌡️ WARM — `memory/warm/WARM_MEMORY.md`
- Stable preferences, tool config, important people, recurring errors
- Load every session start
- Rarely changes but always relevant

### ❄️ COLD — `MEMORY.md`
- Archive, distilled lessons, project history
- Load only in main session (not shared/group contexts)
- Heartbeat review: promote important daily log entries here

### 📝 Daily Logs — `memory/YYYY-MM-DD.md`
- Raw daily logs of what happened

## Session Load Order
1. HOT_MEMORY.md (active state)
2. WARM_MEMORY.md (preferences)
3. MEMORY.md (main session only)
4. memory/YYYY-MM-DD.md (today + yesterday)

## Tier Maintenance (during heartbeats)
- Completed task in HOT → delete or archive to COLD
- New stable info → promote to WARM
- Daily log lessons → promote to COLD

## Search Flow
1. `memory_search` — local SQLite FTS + vector
2. `chromadb_search` — semantic search across all tiers
3. Hybrid search script — BM25 + vector + reranking (most thorough)
