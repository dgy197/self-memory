# Self-Memory — Részletes Specifikáció

**Verzió:** v1.0  
**Dátum:** 2026-02-19  
**Státusz:** CURRENT — Production

---

## Összefoglaló

### Mi ez?
A Self-Memory egy hibrid keresőrendszer az OpenClaw AI agent hosszú távú memóriájához. Az agent session-ök között elveszíti kontextusát — ez a rendszer biztosítja, hogy korábban szerzett tudás, preferenciák és tapasztalatok szemantikusan és kulcsszó-alapon is visszakereshetők legyenek.

### Milyen problémát old meg?
- **Session amnézia**: Az agent minden session-ben tiszta lappal indul
- **Keresési minőség**: Puszta vektor-keresés gyenge pontos kifejezéseknél (hibaüzenetek, kódok)
- **Teljesítmény**: Embedding újraszámolás felesleges ismételt indexelésnél
- **Frissesség**: Manuális teljes reindex helyett inkrementális szinkron

### Architektúra

```
                        ┌─────────────────────────────────────────┐
                        │           INDEXELÉS (reindex.py)         │
                        │                                         │
  Memory Files ────────►│  Fájl Hash Check ──► Chunking           │
  (HOT/WARM/COLD/       │       │                  │              │
   Daily/SOUL/USER/     │   unchanged?         Embedding          │
   AGENTS/TOOLS...)     │   → skip             (cache-elt!)       │
                        │                          │              │
                        │              ┌───────────┼──────────┐   │
                        │              ▼           ▼          │   │
                        │         ChromaDB    BM25 Corpus     │   │
                        │         (vektor)    (pickle)        │   │
                        └──────────────┼───────────┼──────────┘   │
                                       │           │              
                        ┌──────────────┼───────────┼──────────┐   
                        │         KERESÉS (hybrid-search.py)  │   
                        │              │           │          │   
  Query ───────────────►│    Vector Search    BM25 Search     │   
                        │         │                │          │   
                        │         └───┬────────────┘          │   
                        │             ▼                       │   
                        │      Weighted Fusion                │   
                        │      (70% vec + 30% BM25)           │   
                        │             │                       │   
                        │             ▼                       │   
                        │      Cohere Rerank                  │   
                        │      (opcionális)                   │   
                        │             │                       │   
                        │             ▼                       │   
                        │        Top-N Results                │   
                        └─────────────────────────────────────┘   
```

---

## Komponensek Részletes Leírása

### 1. ChromaDB Vektor Tár

- **Szerep**: Szemantikus hasonlóság alapú keresés
- **Backend**: ChromaDB szerver (Docker), REST API (`/api/v2/...`)
- **Embedding modell**: Ollama `mxbai-embed-large` (1024 dimenziós)
- **Hasonlóság**: Cosine distance → similarity konverzió: `score = max(0, 1 - distance)`
- **Collection**: Egyetlen collection UUID-vel azonosítva
- **Műveletek**: `upsert` (batch, max 20), `query` (embedding + n_results), `delete` (where filter)
- **Metadata**: Minden chunk-hoz `source` mező (relatív fájl útvonal)

### 2. BM25 Keyword Search

- **Szerep**: Pontos kulcsszó egyezés (hibaüzenetek, függvénynevek, konfigurációs értékek)
- **Library**: `rank_bm25.BM25Okapi`
- **Tokenizálás**: `re.findall(r'\w+', text.lower())` — egyszerű szó-tokenizálás
- **Corpus**: Pickle fájl (`tmp/bm25-corpus.pkl`) — reindex generálja
- **Tartalom**: `ids`, `documents`, `sources` listák
- **Normalizálás**: Score-ok `[0, 1]` tartományba normalizálva (`score / max_score`)
- **Korlát**: A teljes corpus memóriába töltődik — nagy corpus-nál lassulhat

### 3. Weighted Score Fusion

- **Logika**: `combined = VECTOR_WEIGHT * v_score + BM25_WEIGHT * b_score`
- **Súlyok**: 70% vektor + 30% BM25 (default)
- **Unió**: Ha egy chunk csak az egyik keresésben jelenik meg, a másik score = 0
- **Rendezés**: Csökkenő combined score szerint
- **Miért 70/30?**: A szemantikus keresés általánosabb és robusztusabb; a BM25 pontos egyezéseknél kiegészíti

### 4. Cohere Reranking

- **Modell**: `rerank-v3.5`
- **API**: `cohere.ClientV2`, timeout: 10s
- **Input**: Top `TOP_CANDIDATES` (20) fused eredmény, dokumentumok max 2000 karakter
- **Output**: Top `FINAL_RESULTS` (5) újrarangsorolt eredmény relevance score-ral
- **Fallback**: Ha nincs `COHERE_API_KEY` vagy hiba → fusion score-ok maradnak
- **Graceful degradation**: A rendszer reranking nélkül is teljesen működőképes
- **`--no-rerank` flag**: Explicit kihagyás

### 5. Embedding Cache

- **Szerep**: Ollama hívások minimalizálása ismételt indexelésnél
- **Implementáció**: JSON fájl (`tmp/embedding-cache.json`)
- **Kulcs**: `SHA256(text[:2000])` — a chunk első 2000 karakterének hash-e
- **Érték**: Az embedding vektor (1024 float lista)
- **Hit/Miss tracking**: `cache_hit` és `cache_miss` számlálók a stats-ban
- **Invalidálás**: Automatikus — ha a szöveg változik, új hash → új embedding
- **Figyelmeztetés**: A cache fájl nagy lehet (több MB) sok chunk esetén

### 6. Incremental Sync

- **Szerep**: Csak megváltozott fájlok újraindexelése
- **State fájl**: `tmp/chromadb-sync-state.json` — `{relatív_útvonal: sha256_hash}`
- **Delta detection**:
  - **Changed**: `current_hash != saved_hash` → újraindexelés
  - **Unchanged**: `current_hash == saved_hash` → kihagyás
  - **Deleted**: `saved_hash` létezik de fájl nem → chunk-ok törlése ChromaDB-ből
- **Force mód**: `--force` flag → teljes újraindexelés, sync state resetelés
- **Törlés logika**: `delete_by_source(source)` → where filter a source metadata-n

### 7. Health Monitoring

#### Quick Smoke Test (5 check, <3 sec)
1. ChromaDB szerver elérhető (`/api/v2/heartbeat`)
2. Ollama embedding válaszol
3. Collection-ben vannak dokumentumok (>10)
4. Keresés eredményt ad ("Ki a Gyuri?")
5. Utolsó reindex < 48 órája

**Output**: OK/FAIL + JSON riport (`tmp/chromadb-quick-health.json`)  
**Exit code**: 0 = OK, 1 = FAIL

#### Full Report (grade A-D)
1-5: Quick tesztek  
6: Source coverage (indexelt fájlok / összes memory fájl)  
7: Query quality tesztek (5 ismert query, elvárt source match)  
8: Latency benchmark (3 query átlag)  
9: Utolsó reindex infó  
10: Hybrid search integráció teszt  

**Pontozás** (max 105):
- Szerver online: +20
- Docs > 100: +20
- Coverage > 70%: +20
- Accuracy >= 60%: +20
- Latency < 100ms: +20
- Hybrid search OK: +5

**Grade**: A (≥90) | B (≥70) | C (≥50) | D (<50)

---

## Memory Tier Rendszer

### Tierek

| Tier | Fájl | Tartalom | Betöltés |
|------|------|----------|----------|
| 🔥 HOT | `memory/hot/HOT_MEMORY.md` | Aktív feladatok, session state | Minden session |
| 🌡️ WARM | `memory/warm/WARM_MEMORY.md` | Preferenciák, konfig, személyek | Minden session |
| ❄️ COLD | `MEMORY.md` | Archívum, tanulságok | Csak main session |
| 📝 Daily | `memory/YYYY-MM-DD.md` | Napi naplók | Ma + tegnap |

### Session Load Sorrend
1. HOT_MEMORY.md
2. WARM_MEMORY.md
3. MEMORY.md (main session only)
4. memory/YYYY-MM-DD.md (ma + tegnap)

### Tier Maintenance (heartbeat-nél)
- Kész feladat HOT-ból → törlés vagy archiválás COLD-ba
- Új stabil info → WARM-ba
- Napi logokból tanulságok → COLD-ba
- Aggresszív pruning: HOT max 1-2 oldal

### ChromaDB és a Tierek
A ChromaDB MINDEN tier-t indexeli — egyetlen collection-ben. A `source` metadata alapján azonosítható, hogy melyik tier-ből származik egy chunk.

---

## Adatfolyam Diagramok

### 1. Indexelés (Reindex Pipeline)

```
Fájlok begyűjtése (INDEX_PATHS)
        │
        ▼
Fájl hash számítás (SHA256)
        │
        ▼
┌───────┴───────┐
│  Sync State   │──── Összehasonlítás ────┐
│  betöltés     │                         │
└───────────────┘                         ▼
                              ┌─────────────────────┐
                              │ Changed | Unchanged  │
                              │ Deleted              │
                              └─────────────────────┘
                                    │
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
              Changed fájlok   Unchanged:       Deleted:
              → chunking       skip indexing    delete from
              → embedding                      ChromaDB
              (cache-ből ha van)
                    │
                    ▼
              ChromaDB upsert (batch 20)
                    │
                    ▼
              BM25 corpus mentés (ALL chunks, pickle)
                    │
                    ▼
              Sync state + cache mentés
              Stats JSON export
```

### 2. Keresés (Search Pipeline)

```
Query szöveg
    │
    ├──────────────────────┐
    ▼                      ▼
Vector Search          BM25 Search
(Ollama embed          (pickle load
 → ChromaDB query)      → tokenize
                         → score)
    │                      │
    ▼                      ▼
{id: score}            {id: score}
(top 20)               (top 20, normalized)
    │                      │
    └──────────┬───────────┘
               ▼
        Weighted Fusion
        (0.7 * vec + 0.3 * bm25)
               │
               ▼
        Sorted by combined score
               │
               ▼
        Cohere Rerank (optional)
        (top 20 → top 5)
               │
               ▼
        Final Results
```

### 3. Health Check Folyamat

```
--quick flag?
    │
    ├── YES ──► 5 smoke test → OK/FAIL + JSON
    │
    └── NO ───► Full report:
                  1. Server check
                  2. Ollama check
                  3. Doc count
                  4. Source coverage
                  5. Query quality (5 teszt)
                  6. Latency benchmark
                  7. Hybrid search teszt
                  8. Grade számítás
                  → JSON report
```

---

## Konfigurációs Paraméterek

| Paraméter | Default | Leírás |
|-----------|---------|--------|
| `CHROMA_URL` | `http://localhost:8100` | ChromaDB REST API endpoint |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama API endpoint |
| `COLLECTION_ID` | `c09d75f7-...` | ChromaDB collection UUID |
| `WORKSPACE` | `/Users/openclaw/.openclaw/workspace` | Workspace gyökér |
| `VECTOR_WEIGHT` | `0.7` | Vektor score súly fusion-ben |
| `BM25_WEIGHT` | `0.3` | BM25 score súly fusion-ben |
| `TOP_CANDIDATES` | `20` | Jelöltek száma keresés típusonként fusion előtt |
| `FINAL_RESULTS` | `5` | Végeredmények száma reranking után |
| `MAX_CHUNK_SIZE` | `1500` | Maximum chunk méret karakterben |
| `OVERLAP` | `200` | Chunk-ok közötti átfedés karakterben |
| `CACHE_FILE` | `tmp/embedding-cache.json` | Embedding cache útvonal |
| `SYNC_STATE_FILE` | `tmp/chromadb-sync-state.json` | Incremental sync state |
| `BM25_CORPUS_FILE` | `tmp/bm25-corpus.pkl` | BM25 corpus pickle fájl |
| `INDEX_PATHS` | (lásd reindex.py) | Indexelendő fájlok/mappák listája |

---

## Teljesítmény Metrikák

| Metrika | Cél | Megjegyzés |
|---------|-----|------------|
| Embedding cache hit rate | >80% ismételt indexelésnél | SHA256 alapú, változatlan chunk-ok nem generálnak Ollama hívást |
| Incremental sync (no change) | 0 Ollama hívás | Fájl hash egyezés → teljes kihagyás |
| Quick health check | <3 sec | 5 egyszerű check, minimális overhead |
| Hybrid search latency | <500ms | Vector + BM25 + fusion (rerank nélkül) |
| Full health report | <30 sec | 5 teszt query + benchmark |

---

## Fejlesztési Roadmap

### v1.0 — CURRENT ✅
- Hybrid search (BM25 + vektor fusion)
- Cohere reranking (opcionális, graceful fallback)
- Embedding cache (SHA256-alapú)
- Incremental sync (fájl hash tracking)
- Health monitoring (quick + full)

### v1.1 — Auto-reindex
- `fswatch` file watcher a memory mappákon
- Változás detektálás → automatikus inkrementális sync
- Daemon mód vagy cron integráció

### v1.2 — Memory Analytics
- Chunk hit counting (melyik chunk hányszor találódik keresésben)
- Elavult chunk detection (soha nem találódó chunk-ok)
- Usage heatmap (melyik fájlból jönnek a leggyakoribb találatok)

### v1.3 — Auto-prune
- Duplikált chunk-ok detektálása (cosine similarity > 0.95)
- Elavult chunk-ok automatikus törlése
- Stale source detection (régen nem frissült fájlok jelzése)

### v1.4 — Multi-collection Support
- Projekt-specifikus collection-ök (pl. FireEng, VoteBox)
- Collection routing kereséskor
- Cross-collection keresés

### v2.0 — OpenClaw Plugin Integráció
- `chromadb_search` tool natív hybrid search támogatás
- OpenClaw gateway-be beépített BM25 + reranking
- Nincs szükség külső Python script-re

---

## Függőségek

| Csomag | Verzió | Szerep | Kötelező? |
|--------|--------|--------|-----------|
| Python | 3.13+ | Runtime | ✅ |
| ChromaDB | latest (Docker) | Vektor tár | ✅ |
| Ollama | latest | Embedding (mxbai-embed-large) | ✅ |
| rank-bm25 | latest | BM25 keyword search | ✅ |
| cohere | latest | Reranking (rerank-v3.5) | ❌ opcionális |
| curl | system | HTTP hívások a script-ekből | ✅ |

---

## Korlátozások és Ismert Problémák

1. **ChromaDB nem támogat natív BM25-öt** → Külső Python index kell (pickle fájl), ami reindex után frissítendő
2. **BM25 corpus pickle** → Teljes corpus memóriába töltődik kereséskor; nagyon nagy corpus-nál lassulhat
3. **Cohere API rate limit** → Rate limited, plusz hálózati latency; fallback mindig elérhető
4. **Embedding cache méret** → JSON fájl, nagy corpus-nál több MB; nem automatikusan prune-olt
5. **Curl-alapú HTTP** → A script-ek `subprocess.run(curl)` hívásokat használnak; natív `requests`/`httpx` gyorsabb lenne
6. **Egyetlen collection** → Minden memória egy helyen; v1.4-ben tervezett multi-collection
7. **Tokenizálás egyszerű** → `\w+` regex; nem kezel szótövezést, szinonimákat
8. **Chunk boundary** → Sor-alapú chunking; fejezet-tudatos chunking jobb lenne

---

## Fájl Struktúra

```
skills/self-memory/
├── SKILL.md                              # Skill leírás és használat
├── references/
│   ├── SPEC.md                           # Ez a fájl
│   └── memory-tiers.md                   # Memory tier részletek
└── scripts/
    ├── chromadb-reindex.py               # Indexelés
    ├── chromadb-hybrid-search.py         # Keresés
    └── chromadb-health.py                # Health monitoring

tmp/ (workspace root-ban)
├── embedding-cache.json                  # Embedding cache
├── chromadb-sync-state.json              # Sync state
├── bm25-corpus.pkl                       # BM25 corpus
├── chromadb-reindex-stats.json           # Utolsó reindex statisztika
├── chromadb-quick-health.json            # Quick health eredmény
└── chromadb-health-report.json           # Full health report
```
