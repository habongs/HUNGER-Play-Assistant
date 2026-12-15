"""SQLite query-plan, latency, memory, and UI-stall benchmark for v0.7.0 multi-profile DB.

Runs strictly against temporary cloned / synthetic databases — NEVER mutates user DB.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import statistics
import tempfile
import time
import tracemalloc

from growth import GrowthGuide
from recommendation import evaluate_item, sync_catalog_objectives
from store import Store


LIVE_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "HungerLocalAssistant" / "hunger.sqlite3"


def sqlite_clone(src: Path, dst: Path) -> None:
    """Safely clone a WAL-mode SQLite DB using SQLite's online backup API (never mutates source)."""
    con_src = sqlite3.connect(str(src))
    con_dst = sqlite3.connect(str(dst))
    try:
        con_src.backup(con_dst)
    finally:
        con_dst.close()
        con_src.close()


def explain_plans(db) -> dict[str, list[str]]:
    queries = {
        "active_quests_by_profile_status": (
            "EXPLAIN QUERY PLAN SELECT quest_id, status FROM HA_UserQuestProgress WHERE profile_id=? AND status IN ('in_progress','pinned')",
            (1,),
        ),
        "objectives_by_item_quest": (
            "EXPLAIN QUERY PLAN SELECT * FROM HA_QuestObjective WHERE item_id=? AND quest_id=?",
            ("ID_Common_DampRag", "[메인] 엘루아즈 · 최소한의 생필품"),
        ),
        "stash_by_profile_item_loc": (
            "EXPLAIN QUERY PLAN SELECT owned_qty, shared_usable FROM HA_StashInventory WHERE profile_id=? AND item_id=? AND location=?",
            (1, "ID_Common_DampRag", "stash"),
        ),
        "build_steps_ordered": (
            "EXPLAIN QUERY PLAN SELECT * FROM HA_BuildStep WHERE build_id=? ORDER BY step_order",
            ("preset_farming_efficiency",),
        ),
        "active_objective_view": (
            "EXPLAIN QUERY PLAN SELECT * FROM HA_V_ActiveObjectiveNeeds WHERE profile_id=?",
            (1,),
        ),
    }
    out = {}
    for name, (sql, params) in queries.items():
        rows = db.execute(sql, params).fetchall()
        out[name] = [r["detail"] for r in rows]
    return out


def bench_store(store: Store, item_ids: list[str], label: str) -> dict:
    # Cold cache build
    cold_ms = []
    for _ in range(15):
        store.invalidate_caches()
        t0 = time.perf_counter()
        evaluate_item(store, item_ids[0])
        cold_ms.append((time.perf_counter() - t0) * 1000.0)

    # Warm per-hover evaluate_item (1000 calls, measured WITHOUT tracemalloc overhead)
    warm_us = []
    for idx in range(1000):
        iid = item_ids[idx % len(item_ids)]
        t0 = time.perf_counter()
        evaluate_item(store, iid)
        warm_us.append((time.perf_counter() - t0) * 1_000_000.0)

    # Simulated 114-slot full-stash frame evaluation (worst-case UI-thread evaluation budget)
    frame_ms = []
    for _ in range(50):
        t0 = time.perf_counter()
        for idx in range(114):
            evaluate_item(store, item_ids[idx % len(item_ids)])
        frame_ms.append((time.perf_counter() - t0) * 1000.0)

    # Growth guide evaluation
    guide = GrowthGuide(store)
    growth_ms = []
    for _ in range(100):
        t0 = time.perf_counter()
        guide.evaluate_build()
        growth_ms.append((time.perf_counter() - t0) * 1000.0)

    # Measure memory footprint separately so tracemalloc does not inflate latency
    tracemalloc.start()
    store.invalidate_caches()
    evaluate_item(store, item_ids[0])
    for idx in range(114):
        evaluate_item(store, item_ids[idx % len(item_ids)])
    _cur_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    def stats(vals):
        s = sorted(vals)
        p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
        return {"mean": round(statistics.mean(s), 3), "p95": round(p95, 3), "max": round(max(s), 3)}

    return {
        "label": label,
        "item_count": len(item_ids),
        "scope_note": "DB/recommendation evaluation only (excludes screen capture, template matching, and OCR)",
        "cold_cache_load_ms": stats(cold_ms),
        "warm_hover_us": stats(warm_us),
        "full_114_slot_eval_ms": stats(frame_ms),
        "growth_eval_ms": stats(growth_ms),
        "peak_py_ram_kb": round(peak_mem / 1024.0, 1),
        "query_plans": explain_plans(store.db),
    }


def main():
    results = []
    # 1. Real cloned personal DB benchmark via WAL-safe SQLite online backup API (if present)
    if LIVE_DB.is_file():
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td) / "clone.sqlite3"
            sqlite_clone(LIVE_DB, clone)
            s = Store(clone)
            try:
                # Migration v4 backfills HA_QuestObjective automatically without manual call
                for qk in list(s.planner.journal().keys())[:10]:
                    s.planner.set_state(qk, "in_progress")
                item_ids = [r[0] for r in s.db.execute("SELECT id FROM items WHERE active=1").fetchall()]
                results.append(bench_store(s, item_ids, "cloned_personal_db_907_items"))
            finally:
                s.db.close()

    # 2. Large synthetic scale DB: 5 profiles x 1,500 items x 120 quests x 360 objectives x 1,000 stock rows/profile (5,000 total)
    with tempfile.TemporaryDirectory() as td:
        syn = Path(td) / "synthetic_scale.sqlite3"
        s = Store(syn)
        try:
            with s.db:
                for i in range(1500):
                    qtags = [f"[메인] NPC{i % 12} · 퀘스트{i % 120} ×{(i % 15) + 1}"] if i < 360 else []
                    s.db.execute(
                        "INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                        (f"ID_Syn_{i:04d}", f"Item {i}", f"아이템 {i}", f"아이템 {i}", "Generic", "Common",
                         (i % 25) * 100, 10, "C", json.dumps(qtags, ensure_ascii=False)),
                    )
                sync_catalog_objectives(s)
            for p_idx in range(5):
                prof = s.profiles.create(f"캐릭터_{p_idx}", "gabriel", 20 + p_idx * 10, activate=True)
                for q_idx in range(30):
                    qkey = f"[메인] NPC{q_idx % 12} · 퀘스트{q_idx}"
                    s.planner.set_state(qkey, "in_progress", allow_unknown_quest=True)
                with s.db:
                    for i in range(500):
                        s.db.execute(
                            "INSERT OR REPLACE INTO HA_StashInventory(profile_id,item_id,location,owned_qty) VALUES(?,?,?,?)",
                            (prof.profile_id, f"ID_Syn_{i:04d}", "stash", i % 12),
                        )
                        s.db.execute(
                            "INSERT OR REPLACE INTO HA_StashInventory(profile_id,item_id,location,owned_qty) VALUES(?,?,?,?)",
                            (prof.profile_id, f"ID_Syn_{i:04d}", "bag", i % 4),
                        )
            item_ids = [f"ID_Syn_{i:04d}" for i in range(1500)]
            results.append(bench_store(s, item_ids, "synthetic_scale_5prof_1500items_360obj_5000stock"))
        finally:
            s.db.close()

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
