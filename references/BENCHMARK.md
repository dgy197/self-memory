# 📊 Self-Memory Benchmark & Hatékonysági Keretrendszer

> **Szabály:** Minden fejlesztés előtt mérünk, utána is mérünk. Ha nincs mérhető javulás, nem implementáljuk.

## Fejlesztési Folyamat

```
1. Ötlet/Videó/Kutatás
      ↓
2. Hatékonyság-becslés (ELŐZETES KUTATÁS)
   - Mi a jelenlegi baseline?
   - Mekkora javulást ígér? (forrás, benchmark adatok)
   - Mekkora effort az implementáció?
   - ROI: javulás / effort arány
      ↓
3. Döntés: GO / NO-GO
      ↓
4. Baseline mérés (JELENLEGI ÁLLAPOT rögzítése)
      ↓
5. Implementáció
      ↓
6. Utómérés (UGYANAZOKKAL a tesztekkel)
      ↓
7. Eredmény: ✅ MEGTARTJUK / ❌ VISSZAVONJUK
```

## Mérési Dimenziók

### 1. Keresési Relevancia (legfontosabb!)
- **Teszt**: 10 standard kérdés, mindegyikhez elvárt top-3 forrás
- **Metrika**: Precision@3, Recall@3, MRR (Mean Reciprocal Rank)
- **Cél**: ≥80% accuracy a teszt kérdésekre

### 2. Keresési Sebesség
- **Metrika**: Átlag latency ms-ben (5 query átlaga)
- **Cél**: <500ms hybrid search, <100ms vector-only

### 3. Indexelési Hatékonyság
- **Metrika**: Idő (sec), Ollama API hívások száma, cache hit rate
- **Cél**: Incremental sync <5sec ha nincs változás

### 4. Token Hatékonyság
- **Metrika**: Mennyi kontextus kell a helyes válaszhoz (kevesebb = jobb)
- **Cél**: Progressive retrieval kevesebb tokennel ad jobb választ

### 5. Cross-Session Memória
- **Metrika**: Sub-agent képes-e megtalálni korábbi session információt?
- **Teszt**: Spawn sub-agent → kérdezd meg korábbi munkáról → helyes válasz?

## Standard Teszt Kérdések (v1.0)

| # | Kérdés | Elvárt top forrás | Típus |
|---|--------|-------------------|-------|
| 1 | Ki a Gyuri? | USER.md | Személyes |
| 2 | Mi a ChromaDB URL? | WARM_MEMORY.md | Tech konfig |
| 3 | Milyen projektek vannak? | MEMORY.md, GOALS.md | Projekt |
| 4 | Mi volt tegnap? | memory/YYYY-MM-DD.md | Időbeli |
| 5 | Tűzvédelmi tervező | USER.md | Szakmai |
| 6 | Morning brief cron | MEMORY.md, HEARTBEAT.md | Rendszer |
| 7 | SafetyDesk RAG | MEMORY.md | Projekt-specifikus |
| 8 | Email szabályok | SOUL.md, MEMORY.md | Szabály |
| 9 | Cohere reranker | WARM_MEMORY.md | Tech |
| 10 | Gyerekek neve | USER.md | Személyes |

## Baseline Eredmények

### v1.0 (2026-02-19) — Hybrid Search + Reranking + Cache + Incremental Sync

| Dimenzió | Vector-only | Hybrid | Hybrid+Rerank |
|----------|-------------|--------|---------------|
| Precision@3 | 30% → 40% | 40% → 60% | **100%** ✅ |
| MRR | 0.167 | 0.417 | **0.950** ✅ |
| Latency avg | 15ms | 120ms | 730ms |
| Grade | D | C | **A** 🏆 |

| Dimenzió | Érték | Megjegyzés |
|----------|-------|------------|
| Indexelési idő (full) | ~1s | 150 chunk, embedding cache-ből |
| Indexelési idő (incremental) | ~0s | 0 változás esetén |
| Cache hit rate (2. futás) | 98%+ | Embedding cache |
| Collection méret | 150 docs | ChromaDB |

**Fejlődési ív:** 30% (D) → 40% → 60% → 80% → **100% (A)** — priority boost, hybrid fusion, Cohere rerank, tartalom frissítés

## Értékelési Sablon Új Fejlesztésekhez

### [Fejlesztés neve]
- **Forrás**: (videó URL, paper, stb.)
- **Ígért javulás**: (mit mondanak a szerzők)
- **Releváns dimenzió**: (relevancia / sebesség / token / stb.)
- **Effort becslés**: (óra / nap)
- **Előzetes ROI**: ⭐⭐⭐⭐⭐ (1-5)
- **Baseline mérés**: (számok)
- **Utómérés**: (számok)
- **Döntés**: ✅ GO / ❌ NO-GO / ⏸️ LATER

---

### Értékelés: Git Context Controller (Branch-based Memory)
- **Forrás**: https://youtu.be/pAIF7vZm5k0
- **Ígért javulás**: +13-14% coding task teljesítmény (paper szerint)
- **Releváns dimenzió**: Cross-session memória, token hatékonyság
- **Effort becslés**: 1-2 nap (branch/commit/merge scriptek + progressive search)
- **Előzetes ROI**: ⭐⭐⭐ — coding agent-ekre mérték, nem memória keresésre. Nálunk a fő use case információ retrieval, nem hosszú coding session. A branch-based struktúra akkor hasznos ha sok párhuzamos projekt fut és az agent összekeveri őket.
- **Baseline mérés**: _MÉRENDŐ_ — hány esetben keveri össze az agent a projekt kontextust?
- **Döntés**: ⏸️ LATER — először mérjük meg hogy van-e egyáltalán ilyen probléma nálunk

### Értékelés: Hybrid Search (BM25 + Vector Fusion)
- **Forrás**: https://youtu.be/SpReZZk_13w
- **Ígért javulás**: Jobb exact match keresés (hibakódok, függvénynevek)
- **Releváns dimenzió**: Keresési relevancia
- **Effort becslés**: ✅ KÉSZ (v1.0-ban implementálva)
- **Baseline mérés**: _MÉRENDŐ_
- **Döntés**: ✅ Implementálva — utómérés szükséges
