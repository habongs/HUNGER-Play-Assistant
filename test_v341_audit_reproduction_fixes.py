"""Regression test suite for v3.4.0 independent audit & reproduction fixes.

Covers all 12 critical/high reproduced issues plus vision transform boundaries,
O(1) incremental template learning, map/compass/HUD reliability, profile conflict
HTTP 409 guards, safe-pocket extraction risk accounting, WCAG AA button contrast,
responsive navigation, and accurate third-party EULA/FPS disclosure wording.
"""

from __future__ import annotations

from collections import Counter
from http.client import HTTPConnection
import json
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from auto_stock_sync import (
    GridRowCell,
    build_stock_sync_preview,
    commit_stock_sync,
    merge_scrolled_rows,
    undo_last_stock_sync,
)
import compass_overlay as compass
from core import vision_ops as cv2
from core.api_service import AssistantAPIService, ProfileConflictError
from core.frame_broker import compute_fast_fingerprint
from core.icon_override import reassign_item_templates
from core.inventory_mirror import SharedInventoryMirror
import core.map_bookmarks as bookmarks
from core.mastery_roadmap import build_full_mastery_roadmap
from core.raid_analytics import build_raid_analytics, record_raid_entry
from core.triage import build_post_raid_triage, deposit_bag_to_stash
from hover import Session
import hover_ui
import hotkey_hud as hud
from local_api import create_local_api_server
from loot_hint import _is_bag_item_protected, full_bag_swap_line
import map_overlay as maps
from quest_auto_sync import frame_thumbnail_u8, is_thumbnail_visually_same
import quest_map_guide as guide
from raid_briefing import _lookup_key_status, build_raid_briefing
from recommendation import evaluate_disposal_plan, evaluate_item, sync_catalog_objectives
from store import Store
from vision_v2.hover_bridge import ENGINE_OPENCV, ENGINE_OPENCV_ICON_FIRST
from vision_v2.matcher import IconLibrary, TEMPLATES_V2_KEY


def _http_json(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"Connection": "close"}
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    finally:
        conn.close()


def _rel_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


class TestV340AuditReproductionFixes(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "v340.sqlite3"
        self.store = Store(self.db_path, check_same_thread=False)
        self.addCleanup(self.store.db.close)
        catalog = [
            ("ID_Mat_Rag", "Damp Rag", "축축한 헝겊", "Materials", 60, 10, ["[메인] 엘루아즈 · 최소한의 생필품 ×5"]),
            ("ID_Future_Coal", "Charcoal", "목탄", "Materials", 120, 10, ["[메인] 엘루아즈 · 반죽 만들기 ×4"]),
            ("ID_Med_Ampoule", "Crude Ampoule", "조잡한 앰풀", "Medicine", 150, 5, []),
            ("ID_Rec_Special", "Special Recipe", "특수 도안", "Recipes", 300, 1, []),
            ("ID_Key_Silver", "Silver Key", "은 열쇠", "Keys", 800, 1, []),
            ("ID_Junk_A", "Tin Scrap", "주석 조각", "Generic", 50, 10, []),
            ("ID_Val_Cup", "Gold Cup", "금잔", "Trophies", 1200, 1, []),
        ]
        with self.store.db:
            for iid, en, ko, cat, price, stack, quests in catalog:
                self.store.db.execute(
                    "INSERT INTO items(id,en,ko,base_ko,category,rarity,price,stack,tier,quests,active) "
                    "VALUES(?,?,?,?,?,'Common',?,?, 'C',?,1)",
                    (iid, en, ko, ko, cat, price, stack, json.dumps(quests, ensure_ascii=False)),
                )
                self.store.alias(iid, en)
                self.store.alias(iid, ko)
            sync_catalog_objectives(self.store)
        self.store.invalidate_caches()

    def test_disposal_plan_protects_personal_target_safe_pocket_and_triage_undo(self) -> None:
        # Personal target 3 must NEVER enter safe_sell
        self.store.put("ID_Junk_A", "stash", 0)
        self.store.put("ID_Junk_A", "bag", 3)
        self.store.save_pref("ID_Junk_A", 3, False, False)
        dec, plan = evaluate_disposal_plan(self.store, "ID_Junk_A")
        self.assertFalse(dec.allow_sell_or_discard)
        self.assertEqual(plan.bucket, "keep_store")
        self.assertEqual(plan.sellable_in_bag, 0)

        # Safe pocket survives death while regular bag is at risk
        self.store.put("ID_Junk_A", "safe_pocket", 2)
        self.store.put("ID_Junk_A", "bag", 1)
        _dec2, plan2 = evaluate_disposal_plan(self.store, "ID_Junk_A")
        self.assertEqual(plan2.safe_pocket_qty, 2)
        self.assertEqual(plan2.shortage_if_extracted, 0)
        self.assertEqual(plan2.shortage_if_died, 1)

        # Medicine & FutureQuest items in bag serialize cleanly on triage without safe_sell leak
        self.store.put("ID_Med_Ampoule", "stash", 0)
        self.store.put("ID_Med_Ampoule", "bag", 2)
        self.store.put("ID_Future_Coal", "stash", 0)
        self.store.put("ID_Future_Coal", "bag", 2)
        self.store.put("ID_Val_Cup", "stash", 0)
        self.store.put("ID_Val_Cup", "bag", 1)
        triage = build_post_raid_triage(self.store)
        raw_json = json.dumps(triage, ensure_ascii=False)
        self.assertIn("ID_Future_Coal", raw_json)
        safe_ids = {x["item_id"] for x in triage["buckets"]["safe_sell"]}
        self.assertEqual(safe_ids, {"ID_Val_Cup"})

        # Deposit bag -> stash and 1-click undo restores both stash and bag without IntegrityError
        dep = deposit_bag_to_stash(self.store, only_keep_buckets=False)
        self.assertGreater(dep["moved_types"], 0)
        self.assertEqual(self.store.count("ID_Val_Cup", "stash"), 1)
        self.assertEqual(self.store.count("ID_Val_Cup", "bag"), 0)
        place, restored = undo_last_stock_sync(self.store)
        self.assertEqual(place, "stash")
        self.assertGreater(restored, 0)
        self.assertEqual(self.store.count("ID_Val_Cup", "stash"), 0)
        self.assertEqual(self.store.count("ID_Val_Cup", "bag"), 1)

    def test_satisfied_quest_unknown_qty_and_recipe_swap_guards(self) -> None:
        # Active quest already satisfied in stash -> never suggest dropping 1,200-copper cup for 60-copper rag
        self.store.planner.set_state("[메인] 엘루아즈 · 최소한의 생필품", "in_progress", manual_confirmed=True)
        self.store.put("ID_Mat_Rag", "stash", 5)
        self.store.put("ID_Mat_Rag", "bag", 0)
        bag = {
            "is_full": True,
            "free_slots": 0,
            "unknown_occluded": 0,
            "cells": [{"item_id": "ID_Val_Cup", "row": 0, "col": 0, "qty": 1}],
        }
        line = full_bag_swap_line(self.store, "ID_Mat_Rag", "", 1, live_bag_state=bag)
        self.assertNotIn("교체 추천", line)

        # Stackable item with qty=None holds swap; recipe attribute check never raises AttributeError
        rec_dec = evaluate_item(self.store, "ID_Rec_Special")
        self.assertTrue(_is_bag_item_protected(rec_dec, rec_dec.category))
        bag_unknown = {
            "is_full": True,
            "free_slots": 0,
            "unknown_occluded": 0,
            "cells": [{"item_id": "ID_Junk_A", "row": 0, "col": 0, "qty": None}],
        }
        held_line = full_bag_swap_line(self.store, "ID_Val_Cup", "", 1, live_bag_state=bag_unknown)
        self.assertNotIn("교체 추천", held_line)
        self.assertIn("보류", held_line)

    def test_http_409_profile_conflict_atomic_stock_raid_dedup_and_900_items(self) -> None:
        svc = AssistantAPIService(
            self.store,
            samples_dir=Path(self.tmp.name) / "samples",
            launcher_config_path=Path(self.tmp.name) / "hub.json",
        )
        self.addCleanup(svc.close)

        # Atomic rollback when one stock field is invalid
        self.store.put("ID_Key_Silver", "stash", 1)
        self.store.put("ID_Key_Silver", "bag", 0)
        with self.assertRaises(ValueError):
            svc.update_item_stock("ID_Key_Silver", stash=9, bag=-1)
        self.assertEqual(self.store.count("ID_Key_Silver", "stash"), 1)

        # Profile switch HTTP 409 Conflict guard prevents B's drawer from overwriting A
        prof_a = self.store.active_profile_id
        prof_b = svc.create_profile({"profile_name": "Char B", "activate": False})["profile"]["profile_id"]
        self.store.put("ID_Junk_A", "stash", 2)
        svc.switch_profile(prof_b)
        self.store.put("ID_Junk_A", "stash", 9)
        svc.switch_profile(prof_a)

        srv = create_local_api_server(svc, port=0, integrated=True)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_port
            st_h, health = _http_json(port, "GET", "/api/health")
            self.assertEqual(st_h, 200)
            self.assertIsNotNone(health.get("db_revision"))
            self.assertEqual(health.get("active_profile_id"), prof_a)

            st_c, conflict = _http_json(
                port,
                "PATCH",
                "/api/items/ID_Junk_A/stock",
                {"stash": 11, "expected_profile_id": prof_b},
            )
            self.assertEqual(st_c, 409)
            self.assertEqual(conflict.get("code"), "profile_conflict")
            self.assertEqual(self.store.count("ID_Junk_A", "stash"), 2)

            # Raid dedup key prevents duplicate run inflation and leaves cost=None
            r1 = record_raid_entry(
                self.store,
                {"area": "자크 다리", "outcome": "탈출", "revenue": 300, "cost": None, "dedup_key": "triage:sig1"},
            )
            r2 = record_raid_entry(
                self.store,
                {"area": "자크 다리", "outcome": "탈출", "revenue": 300, "cost": None, "dedup_key": "triage:sig1"},
            )
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(r1["raid_id"], r2["raid_id"])
            summary = build_raid_analytics(self.store)["summary"]
            self.assertEqual(summary["total_runs"], 1)
            self.assertIsNone(summary["total_cost"])

            # 900-item catalog server-side EQUIP macro finds item #900
            with self.store.db:
                self.store.db.executemany(
                    "INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests,active) "
                    "VALUES(?,?,?,?,?,?,1,'[]',1)",
                    [
                        (
                            f"syn{k:04d}",
                            f"syn{k:04d}",
                            f"합성{k:04d}",
                            f"합성{k:04d}",
                            "Weapons" if k == 900 else "Generic",
                            2500 if k == 900 else 10,
                        )
                        for k in range(1, 901)
                    ],
                )
            self.store.invalidate_caches()
            st_eq, eq_res = _http_json(port, "GET", "/api/items?macro=EQUIP&limit=500")
            self.assertEqual(st_eq, 200)
            eq_ids = {x["id"] for x in eq_res["items"]}
            self.assertIn("syn0900", eq_ids)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_vision_single_slot_diff_scaled_hover_f4_recovery_and_transforms(self) -> None:
        # 1. Single 80x80 slot change detected at 1080p & 4K
        for w, h in ((1920, 1080), (3840, 2160)):
            sz = round(80 * w / 1920)
            a = np.full((h, w, 3), 32, np.uint8)
            b = a.copy()
            b[200 : 200 + sz, 300 : 300 + sz] = 220
            self.assertFalse(
                is_thumbnail_visually_same(
                    frame_thumbnail_u8(a, size=(64, 36)),
                    frame_thumbnail_u8(b, size=(64, 36)),
                )
            )
            self.assertNotEqual(compute_fast_fingerprint(a), compute_fast_fingerprint(b))

        # 2. Scaled slots (56, 96, 120) reach resolve_hover on opencv_icon_first
        sample = NS(hwnd=1, bounds=(0, 0, 1920, 1080), point=(125, 125))
        for size in (56, 96, 120):
            for eng in (ENGINE_OPENCV, ENGINE_OPENCV_ICON_FIRST):
                sess = Session(NS(), lambda: sample, None, None, 1000, lambda *_: None)
                sess.worker = NS(executed_engine=eng, alternative="")
                q = queue.SimpleQueue()
                q.put((["A"], bytes(75), (100, 100, size, size)))
                sess.pending = (0, 0, sample, False, time.perf_counter(), q)
                sess.tries, sess.due = 1, None
                with patch("hover.resolve_hover", return_value=(None, "name")) as resolver:
                    sess._receive(sample, time.monotonic())
                self.assertTrue(resolver.called)
                self.assertIsNotNone(sess.due)

        # 3. F4 capture exception clears _stash_scan_busy without NameError
        callbacks: list = []
        dummy = NS(
            app=NS(
                root=NS(after=lambda _t, fn: callbacks.append(fn)),
                s=NS(active_profile_id=1, db=NS(total_changes=0)),
            ),
            _stash_scan_busy=False,
            price=NS(get=lambda: "1000"),
            _selected_window_target=lambda: None,
            _cached_f4_engine=NS(),
            _cached_f4_hp=1000,
            _cached_f4_lib_ver=0,
            hotkey_hud=NS(expand_temporarily=lambda: None),
            status=lambda *_: None,
            _show_toast=lambda *a, **k: None,
        )
        dummy._finish_stash_scan = lambda *args: hover_ui.HoverBar._finish_stash_scan(dummy, *args)
        with (
            patch("hover_ui.get_active_window_bounds", return_value=None),
            patch("auto_stock_sync.capture_live_inventory_bgr", side_effect=RuntimeError("cap fail")),
            patch("hover_ui.threading.Thread", side_effect=lambda target, **_kw: NS(start=target)),
        ):
            hover_ui.HoverBar.scan_stash_now(dummy)
            self.assertEqual(len(callbacks), 1)
            callbacks.pop(0)()
            self.assertFalse(dummy._stash_scan_busy)

        # 4. Shift (+3px, +4px), x0.60 dim, opponent recolor rejection, and reassign version sync
        rng = np.random.default_rng(417)
        art = np.full((80, 80, 3), 30, np.uint8)
        for j in range(6):
            col = tuple(int(x) for x in rng.integers(70, 220, 3))
            p1 = tuple(int(x) for x in rng.integers(18, 62, 2))
            cv2.circle(art, p1, int(rng.integers(5, 13)), col, -1)
        art2 = np.full((80, 80, 3), 26, np.uint8)
        cv2.rectangle(art2, (20, 20), (58, 56), (200, 170, 60), -1)

        lib = IconLibrary(self.store)
        ok, _ = lib.learn_template("ID_Junk_A", art, persist=True)
        self.assertTrue(ok)
        self.assertEqual(lib.identify(np.roll(art, 3, axis=1)).item_id, "ID_Junk_A")
        self.assertEqual(lib.identify(np.roll(art, 4, axis=1)).item_id, "ID_Junk_A")
        self.assertEqual(lib.identify((art * 0.60).astype(np.uint8)).item_id, "ID_Junk_A")

        recolored = art.copy()
        fg = (art != 30).any(axis=2)
        recolored[fg] = np.clip(art[fg].astype(int) + [23, -20, 26], 0, 255)
        self.assertIsNone(lib.identify(recolored).item_id)

        # Reassign in DB followed by learn_template on existing IconLibrary instance preserves reassigned ID
        reassign_item_templates(self.store, "ID_Junk_A", "ID_Mat_Rag")
        ok2, _ = lib.learn_template("ID_Val_Cup", art2, persist=True)
        self.assertTrue(ok2)
        saved_ids = [o["id"] for o in json.loads(self.store.get(TEMPLATES_V2_KEY))]
        self.assertEqual(saved_ids, ["ID_Mat_Rag", "ID_Val_Cup"])

    def test_mirror_occlusion_expiry_and_stock_sync_guards(self) -> None:
        mirror = SharedInventoryMirror()
        cells_clean = [
            NS(row=0, col=i, x=80 * i, y=0, w=80, h=80, qty=1, occluded=False, empty=False)
            for i in range(4)
        ]
        a_clean = NS(
            screen_type="field_container",
            grids=[NS(region="bag", rows=1, cols=4, cells=cells_clean)],
            identified=[
                NS(cell=c, region="bag", match=NS(item_id="ID_Junk_A", uncertain=False, score=0.95))
                for c in cells_clean
            ],
            tooltip=None,
        )
        cells_occ = [
            NS(row=0, col=i, x=80 * i, y=0, w=80, h=80, qty=1, occluded=(i == 0), empty=False)
            for i in range(4)
        ]
        a_occ = NS(
            screen_type="field_container",
            grids=[NS(region="bag", rows=1, cols=4, cells=cells_occ)],
            identified=[
                NS(cell=c, region="bag", match=NS(item_id="ID_Junk_A", uncertain=False, score=0.95))
                for c in cells_occ[1:]
            ],
            tooltip=NS(panel_rect=(0, 0, 80, 80)),
        )
        with patch("core.inventory_mirror.time.monotonic", return_value=100.0):
            mirror.record_analysis(a_clean, profile_id=1)
        with patch("core.inventory_mirror.time.monotonic", return_value=140.0):
            mirror.record_analysis(a_occ, profile_id=1)
            bag = mirror.get_live_bag_state(profile_id=1)
            self.assertIsNotNone(bag)
            self.assertEqual(bag["unknown_occluded"], 1)
            self.assertFalse(bag["cells"][0].get("restored_from_clean", False))
            self.assertIsNone(mirror.get_live_bag_state(profile_id=2))

        # Stock sync holds occluded decrease & over-cap stack qty, and merges single-cell un-scrolled refresh
        self.store.put("ID_Junk_A", "stash", 16)
        prev_occ = build_stock_sync_preview(
            self.store,
            [(GridRowCell(0, False, False, "ID_Junk_A", False, 0.98, "v2_template", 10, ""),
              GridRowCell(1, False, True, None, True, 0.0, "", None, ""))],
        )
        self.assertEqual(len(prev_occ.candidates), 0)
        self.assertEqual(self.store.count("ID_Junk_A", "stash"), 16)

        prev_cap = build_stock_sync_preview(
            self.store,
            [(GridRowCell(0, False, False, "ID_Junk_A", False, 0.98, "v2_template", 99, ""),)],
        )
        self.assertEqual(len(prev_cap.candidates), 0)

        old_rows = [tuple(GridRowCell(j, False, False, "ID_Junk_A", False, 0.99, "v2_template", 1, "") for j in range(5)) for _ in range(4)]
        new_rows = list(old_rows)
        new_rows[0] = (GridRowCell(0, False, False, "ID_Junk_A", False, 0.99, "v2_template", 9, ""), *new_rows[0][1:])
        ok_m, merged, _ = merge_scrolled_rows(old_rows, new_rows)
        self.assertTrue(ok_m)
        self.assertEqual(merged[0][0].qty, 9)

    def test_map_single_pin_override_compass_expiry_bookmark_id_delete_and_0pt_mastery(self) -> None:
        nav = bookmarks.SessionMapNavigationState()
        svc = AssistantAPIService(
            self.store,
            samples_dir=Path(self.tmp.name) / "s2",
            launcher_config_path=Path(self.tmp.name) / "h2.json",
            session_nav=nav,
        )
        self.addCleanup(svc.close)

        # 1. Calibrating Watchtower #1 keeps Watchtowers #2-#4 untouched
        qid = "[탐험] 레이노 · 감시탑을 따라"
        with self.store.db:
            self.store.db.execute(
                "INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id,quest_id,status,manual_confirmed) "
                "VALUES(?,?,'in_progress',1)",
                (self.store.active_profile_id, qid),
            )
        self.store.invalidate_caches()
        before = svc.get_map_pins("sombre_forest")["pins"]
        w_before = [p for p in before if p["quest_id"] == qid]
        self.assertEqual(len(w_before), 4)
        after = svc.save_map_pin_override(
            {"map_id": "sombre_forest", "quest_id": qid, "nx": 0.2, "ny": 0.3, "label": w_before[0]["title_ko"]}
        )["map"]["pins"]
        w_after = [p for p in after if p["quest_id"] == qid]
        self.assertEqual((w_after[0]["nx"], w_after[0]["ny"]), (0.2, 0.3))
        self.assertEqual(
            [(p["nx"], p["ny"]) for p in w_after[1:]],
            [(p["nx"], p["ny"]) for p in w_before[1:]],
        )

        # 2. Web temp bookmark on another map does not clobber active in-game map
        nav.set_player_position("jacques_bridge", 0.40, 0.50, confidence=0.95)
        nav.add_temp_bookmark(map_id="jacques_bridge", nx=0.50, ny=0.50)
        bm_a = bookmarks.save_permanent_bookmark(
            self.store, map_id="jacques_bridge", nx=0.45, ny=0.50, label="A", session_nav=nav
        )
        self.assertEqual(bm_a.bearing_deg, 90)
        svc.save_map_temp_bookmark({"map_id": "sarlat_farm", "nx": 0.6, "ny": 0.5})
        self.assertEqual(nav.active_map_id, "jacques_bridge")

        # 3. Compass black-strip frames expire hold cleanly after 1.80s
        with patch.object(compass, "ArgbOverlaySurface"):
            c = compass.CompassHudController(None, self.store, session_nav=nav)
            c.surface.visible = True
            c.surface.hide.side_effect = lambda: setattr(c.surface, "visible", False)
            c._last_good_at = 100.0
            c._last_reading = compass.CompassReading(90, "동", 0.95, 52, 2.77, "ko", 0.0)
            c._target_heading = 90
            c._ensure_worker_thread = lambda: None
            c._capture_fn = lambda rect, **_kw: np.zeros((rect[3], rect[2], 3), dtype=np.uint8)
            events = Counter()
            for i in range(1, 30):
                c._now_fn = lambda i=i: 100.0 + i * 0.135
                c._submit_capture(1, (0, 0, 1920, 1080))
                c._work_queue.put(None)
                c._worker_loop()
                ev = c._queue.get_nowait()
                events[ev[0]] += 1
                c._queue.put(ev)
                c._drain_queue()
            self.assertFalse(c.visible)
            self.assertEqual(events["same"], 0)

        # 4. ID-based permanent bookmark deletion survives external deletion of earlier item
        bm_b = bookmarks.save_permanent_bookmark(self.store, map_id="jacques_bridge", nx=0.6, ny=0.5, label="B")
        bm_c = bookmarks.save_permanent_bookmark(self.store, map_id="jacques_bridge", nx=0.7, ny=0.5, label="C")
        displayed = [bm_a, bm_b, bm_c]
        win = maps.MapQuestOverlayWindow.__new__(maps.MapQuestOverlayWindow)
        win._bookmarks = displayed
        win._visible = True
        win._viewport = (0, 0, 1, 1)
        win._bm_coords = [(100, 100), (200, 200), (300, 300)]
        win._temp_coords, win._pin_coords = [], []
        win._hovered_temp_idx = win._hovered_bm_idx = win._hovered_idx = None
        win._redraw_hover_only = win._redraw = win._recompute_projected_coords = lambda: None
        win.update_viewport = lambda *_a, **_kw: None
        mc = maps.MapQuestOverlayController(NS(root=None, s=self.store), lambda *_: None, lambda *a, **k: None, session_nav=nav)
        mc._map_id = "jacques_bridge"
        mc.overlay = win
        bookmarks.delete_permanent_bookmark(self.store, bm_a.bookmark_id)
        mc.delete_hovered_bookmark((200, 200))
        rem_labels = [x.label for x in bookmarks.list_permanent_bookmarks(self.store, "jacques_bridge")]
        self.assertEqual(rem_labels, ["C"])
        self.assertEqual(bm_c.label, "C")

        # 5. Non-duplicate F4 hotkey HUD & Lv.1 0pt mastery / key-carry briefing
        entries = hud.build_hotkey_hud_entries(radial_short="F4", overlay_on=True)
        self.assertEqual(len([e for e in entries if e.key == "F4"]), 1)

        rm = build_full_mastery_roadmap(self.store)
        self.assertEqual(rm.remaining_points, 0)
        self.assertTrue(all(not st.prereq_met for st in rm.stages))

        self.store.put("ID_Key_Silver", "stash", 1)
        self.store.put("ID_Key_Silver", "bag", 0)
        ks = _lookup_key_status(self.store, "Silver Key", "풍차")
        self.assertTrue(ks["in_stash"])
        self.assertFalse(ks["ready"])

    def test_wcag_aa_button_contrast_responsive_nav_and_policy_wording(self) -> None:
        root_dir = Path(__file__).resolve().parent
        css = (root_dir / "web_ui" / "styles.css").read_text(encoding="utf-8")
        m_btn = re.search(r"\.btn-primary\s*\{[^}]*linear-gradient\([^,]+,\s*(#[0-9a-fA-F]{6}),\s*(#[0-9a-fA-F]{6})\)", css)
        self.assertIsNotNone(m_btn)
        white_lum = _rel_luminance("#ffffff")
        for stop_hex in (m_btn.group(1), m_btn.group(2)):
            bg_lum = _rel_luminance(stop_hex)
            ratio = (white_lum + 0.05) / (bg_lum + 0.05)
            self.assertGreaterEqual(ratio, 4.5, f"{stop_hex} fails WCAG AA 4.5:1 against white ({ratio:.2f}:1)")

        m_media = re.search(r"@media\s*\(max-width:\s*860px\)\s*\{([\s\S]*?)\n\}", css)
        self.assertIsNotNone(m_media)
        self.assertNotIn(".sidebar {\n    display: none;", m_media.group(1))

        spec_txt = (root_dir / "games" / "hunger" / "game_spec.json").read_text(encoding="utf-8")
        hub_txt = (root_dir / "core" / "launch_hub_tk.py").read_text(encoding="utf-8")
        self.assertNotIn("프레임 저하 0%", spec_txt)
        self.assertNotIn("점유 0%", hub_txt)

    def test_dual_argb_map_hud_batch_matching_zero_write_looting_and_raid_settle(self) -> None:
        import sys
        import tkinter as tk
        from auto_stock_sync import undo_last_stock_sync
        from core.ai_commander import build_external_ai_prompt, build_tactical_advisory
        from core.triage import settle_raid_outcome
        import hotkey_hud as hud
        import map_overlay as maps
        from quest_map_guide import resolve_map_quest_pins
        from stash_planner import get_stash_config, record_observed_capacities
        from vision_v2.matcher import IconLibrary

        # 1. Batch slot identification produces identical matches to per-slot identify
        rng = np.random.default_rng(902)
        lib = IconLibrary()
        samples: list[np.ndarray] = []
        for idx in range(12):
            img = np.full((80, 80, 3), 20, dtype=np.uint8)
            cv2.circle(img, (24 + idx * 2, 40), 14, (60 + idx * 12, 180 - idx * 8, 90 + idx * 9), -1)
            lib.learn_template(f"ITEM_{idx}", img, persist=False)
            samples.append(img)
        unrec = rng.integers(30, 200, size=(80, 80, 3), dtype=np.uint8)
        shifted = np.pad(samples[3], ((2, 2), (2, 2), (0, 0)), mode="edge")[4:84, 2:82]
        queries = [samples[0], unrec, shifted, samples[7]]
        single_out = [lib.identify(q, is_hover=False).item_id for q in queries]
        batch_out = [m.item_id for m in lib.identify_batch(queries, grid_aligned=True)]
        self.assertEqual(batch_out, single_out)
        self.assertEqual(batch_out[0], "ITEM_0")
        self.assertIsNone(batch_out[1])
        self.assertEqual(batch_out[2], "ITEM_3")

        # 2. Passive looting bag_used updates memory with ZERO SQLite writes (total_changes unchanged!)
        before_changes = self.store.db.total_changes
        record_observed_capacities(self.store, bag_used=9, persist_used=False)
        self.assertEqual(self.store.db.total_changes, before_changes)
        self.assertEqual(get_stash_config(self.store)["bag_observed_used"], 9)

        # 3. Safe-pocket raid settlement: death preserves safe_pocket -> stash, clears bag, and 1-click Undo restores!
        self.store.put("ID_Egg", "stash", 2)
        self.store.put("ID_Egg", "bag", 4)
        self.store.put("ID_Egg", "safe_pocket", 3)
        hold_res = settle_raid_outcome(self.store, outcome="중단", record_analytics=False)
        self.assertTrue(hold_res["held"])
        self.assertEqual(self.store.count("ID_Egg", "bag"), 4)
        self.assertEqual(self.store.count("ID_Egg", "safe_pocket"), 3)

        died_res = settle_raid_outcome(self.store, outcome="사망", area="사를라 농장", record_analytics=True)
        self.assertEqual(died_res["safe_pocket_preserved_units"], 3)
        self.assertEqual(died_res["lost_bag_units"], 4)
        self.assertEqual(self.store.count("ID_Egg", "stash"), 5)  # 2 + 3 preserved from safe pocket!
        self.assertEqual(self.store.count("ID_Egg", "bag"), 0)
        self.assertEqual(self.store.count("ID_Egg", "safe_pocket"), 0)
        # Paired batch undo restores stash (5 -> 2), lost bag (0 -> 4), AND safe_pocket (0 -> 3) cleanly!
        place, restored = undo_last_stock_sync(self.store)
        self.assertGreaterEqual(restored, 1)
        self.assertEqual(self.store.count("ID_Egg", "stash"), 2)
        self.assertEqual(self.store.count("ID_Egg", "bag"), 4)
        self.assertEqual(self.store.count("ID_Egg", "safe_pocket"), 3)

        # 4. External AI prompt anonymizes personal profile nicknames by default & advisory handles 0 quests cleanly
        p2 = self.store.profiles.create("비공개개인닉네임", character_key="hugo", activate=False)
        ext = build_external_ai_prompt(self.store, "운반 빌드 추천해줘")
        self.assertNotIn("비공개개인닉네임", ext["prompt"])
        self.assertNotIn("[등록된 프로필]", ext["prompt"])
        self.assertIn("char=", ext["prompt"])
        _title, adv_lines, _acts = build_tactical_advisory(self.store, "출격 브리핑")
        self.assertTrue(any("선택 대기" in ln for ln in adv_lines))
        self.assertEqual(p2.character_key, "hugo")

        # 5. Dual-surface Native ARGB Map HUD & F6 master hide on HotkeyHudController
        if sys.platform == "win32":
            root = tk.Tk()
            root.withdraw()
            try:
                ov = maps.MapQuestOverlayWindow(root)
                self.assertTrue(ov._use_argb)
                self.assertIsNone(ov.win)  # Zero LWA_COLORKEY Tkinter Toplevel!
                pins, others = resolve_map_quest_pins(self.store, "jacques_bridge")
                ov.show_map_pins("jacques_bridge", (100, 80, 900, 900), pins, others)
                self.assertTrue(ov.visible)
                base_hash_before = ov._base_surface._last_bgra_hash
                px, py = ov._pin_coords[0]
                self.assertEqual(ov.update_hover_point((px, py)), 0)
                self.assertTrue(ov.canvas.find_withtag("card_bg"))
                # Base 1920x1080/900x900 pins surface was NOT re-uploaded on pin hover!
                self.assertEqual(ov._base_surface._last_bgra_hash, base_hash_before)
                ov.hide()
                ov.destroy()

                hctrl = hud.HotkeyHudController(
                    root,
                    enabled=True,
                    radial_short_provider=lambda: "\\",
                    overlay_on_provider=lambda: False,
                    window_provider=lambda _t: (777, (0, 0, 1920, 1080)),
                )
                self.assertTrue(hctrl.refresh_now())
                hctrl.set_master_hidden(True)
                self.assertFalse(hctrl.refresh_now())
                self.assertFalse(hctrl.visible)
                hctrl.destroy()
            finally:
                root.destroy()

    def test_safe_pocket_visual_grid_sync_mirror_and_hover_protection(self) -> None:
        from auto_stock_sync import (
            StashPageAccumulator,
            commit_stock_sync,
            extract_inventory_capacities,
        )
        from core.inventory_mirror import locate_slot_in_live_safe_pocket
        from vision_v2.engine import VisionV2Engine
        from vision_v2.landmarks import _bag_icon_template, analyze_layout

        def _paint_slot_border(canvas: np.ndarray, x: int, y: int, sw: int, sh: int, *, padlock: bool = False) -> None:
            canvas[y : y + sh, x : x + sw] = 12
            canvas[y, x : x + sw] = 76
            canvas[y + sh - 1, x : x + sw] = 52
            canvas[y : y + sh, x] = 68
            canvas[y : y + sh, x + sw - 1] = 62
            if padlock:
                cx = x + sw // 2
                by = y + sh - 1
                canvas[by - 10 : by + 7, cx - 8 : cx + 8] = 24
                cv2.circle(canvas, (cx, by - 5), 5, (195, 195, 195), 2)
                cv2.rectangle(canvas, (cx - 6, by - 3), (cx + 6, by + 6), (205, 205, 205), -1)

        # Build realistic 1920x1080 standalone inventory frame with landmark + 2x10 bag + 1x2 wide weapon row
        frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)
        tmpl = np.clip(_bag_icon_template(1.0), 0, 255).astype(np.uint8)
        th, tw = tmpl.shape[:2]
        lm_x, lm_y = 80, 139
        frame[lm_y - th // 2 : lm_y - th // 2 + th, lm_x - tw // 2 : lm_x - tw // 2 + tw] = np.repeat(
            tmpl[:, :, None], 3, axis=2
        )
        for r, cols_r in ((0, 12), (1, 10)):
            for c in range(cols_r):
                _paint_slot_border(frame, 80 + c * 84, 168 + r * 84, 80, 80)
        # 2:1 wide '보관 무기' row at y=420 (164x80) — must NEVER be misclassified as safe_pocket!
        for c in range(2):
            _paint_slot_border(frame, 80 + c * 168, 420, 164, 80)

        st0, _geom0, grids0, _lm0, _tip0 = analyze_layout(frame)
        self.assertEqual(st0, "standalone_inventory")
        self.assertEqual(len([g for g in grids0 if g.region == "safe_pocket"]), 0)

        # Add padlock-badged 80x80 '금고' slot at (80, 588) — empty first
        frame_safe_empty = frame.copy()
        _paint_slot_border(frame_safe_empty, 80, 588, 80, 80, padlock=True)
        eng = VisionV2Engine(self.store, allow_ocr_fallback=False)
        art_cup = np.full((80, 80, 3), 20, dtype=np.uint8)
        cv2.circle(art_cup, (40, 36), 17, (70, 190, 240), -1)
        cv2.rectangle(art_cup, (28, 46), (52, 56), (40, 140, 210), -1)
        ok_learn, _ = eng.library.learn_template("ID_Val_Cup", art_cup, persist=True)
        self.assertTrue(ok_learn)

        an_empty = eng.analyze_screen(frame_safe_empty, use_cache=False)
        safe_gs = [g for g in an_empty.grids if g.region == "safe_pocket"]
        self.assertEqual(len(safe_gs), 1)
        self.assertEqual(safe_gs[0].origin[0], 80)
        self.assertLessEqual(abs(safe_gs[0].origin[1] - 588), 1)
        self.assertEqual((safe_gs[0].rows, safe_gs[0].cols), (1, 1))
        self.assertTrue(safe_gs[0].cells[0].empty)
        caps_empty = extract_inventory_capacities(frame_safe_empty, an_empty, run_header_ocr=False)
        self.assertEqual(caps_empty["bag_capacity"], 22)
        self.assertEqual(caps_empty["safe_pocket_capacity"], 1)
        self.assertEqual(caps_empty["safe_pocket_used"], 0)

        # Place learned high-value item ('ID_Val_Cup', max_stack=1) inside safe_pocket (80, 588) keeping padlock emblem
        frame_safe_item = frame_safe_empty.copy()
        frame_safe_item[588 + 5 : 588 + 66, 80 + 5 : 80 + 75] = art_cup[5:66, 5:75]
        an_item = eng.analyze_screen(frame_safe_item, use_cache=False)
        safe_ids = [s for s in an_item.identified if s.region == "safe_pocket"]
        self.assertEqual(len(safe_ids), 1)
        self.assertEqual(safe_ids[0].match.item_id, "ID_Val_Cup")
        caps_item = extract_inventory_capacities(frame_safe_item, an_item, run_header_ocr=False)
        self.assertEqual(caps_item["safe_pocket_used"], 1)

        # F4 / Web stock sync separates bag vs safe_pocket, preserves occluded safe_pocket, and supports 1-click Undo
        acc = StashPageAccumulator("bag")
        ok_add, add_msg = acc.add_analysis(an_item)
        self.assertTrue(ok_add)
        self.assertIn("금고 1칸", add_msg)
        prev1 = build_stock_sync_preview(
            self.store,
            acc.rows,
            place="bag",
            pages_merged=acc.pages,
            safe_pocket_rows=acc.safe_pocket_rows,
        )
        self.assertEqual(len(prev1.candidates), 0)
        self.assertEqual(len(prev1.safe_pocket_candidates), 1)
        self.assertEqual(prev1.safe_pocket_candidates[0].item_id, "ID_Val_Cup")
        self.assertEqual(prev1.safe_pocket_candidates[0].observed_qty, 1)
        self.assertEqual(commit_stock_sync(self.store, prev1), 1)
        self.assertEqual(self.store.count("ID_Val_Cup", "safe_pocket"), 1)
        self.assertIsNone(self.store.count("ID_Val_Cup", "bag"))

        # Occluded safe_pocket NEVER zeros existing safe_pocket stock
        prev_occ_safe = build_stock_sync_preview(
            self.store,
            acc.rows,
            place="bag",
            safe_pocket_rows=[(GridRowCell(0, False, True, None, True, 0.0, "unknown", None, ""),)],
        )
        self.assertEqual(len(prev_occ_safe.safe_pocket_candidates), 0)
        self.assertEqual(self.store.count("ID_Val_Cup", "safe_pocket"), 1)

        # Clean unobstructed empty safe_pocket transitions safe_pocket stock 1 -> 0, and Undo restores 0 -> 1!
        acc.add_analysis(an_empty)
        prev_clear = build_stock_sync_preview(
            self.store,
            acc.rows,
            place="bag",
            safe_pocket_rows=acc.safe_pocket_rows,
        )
        self.assertEqual(len(prev_clear.safe_pocket_candidates), 1)
        self.assertEqual(prev_clear.safe_pocket_candidates[0].observed_qty, 0)
        self.assertEqual(commit_stock_sync(self.store, prev_clear), 1)
        self.assertIsNone(self.store.count("ID_Val_Cup", "safe_pocket"))
        u_place, u_restored = undo_last_stock_sync(self.store)
        self.assertEqual(u_place, "safe_pocket")
        self.assertEqual(u_restored, 1)
        self.assertEqual(self.store.count("ID_Val_Cup", "safe_pocket"), 1)

        # Mirror board & hover swap protection: safe_pocket items are protected; empty safe_pocket advises direct safe storage
        mirror = SharedInventoryMirror()
        mirror.record_analysis(an_item, profile_id=self.store.active_profile_id)
        board = mirror.build_board_payload(self.store)
        safe_board_g = next(g for g in board["grids"] if g["region"] == "safe_pocket")
        self.assertIn("금고", safe_board_g["region_ko"])
        self.assertIn("금고 보호", safe_board_g["cells"][0]["detail_line"])
        live_state = mirror.get_live_bag_state(profile_id=self.store.active_profile_id)
        in_safe, safe_rc = locate_slot_in_live_safe_pocket(live_state, (80, 588, 80, 80), (0, 0, 1920, 1080))
        self.assertTrue(in_safe)
        self.assertEqual(safe_rc, (0, 0))
        line_in_safe = full_bag_swap_line(
            self.store,
            "ID_Val_Cup",
            "화면 가방 20/20칸",
            1,
            live_bag_state=live_state,
            hovering_in_safe_pocket=True,
        )
        self.assertIn("금고 보호 슬롯", line_in_safe)

        # Full ordinary bag + 1 empty safe_pocket slot -> hovering external valuable item recommends safe pocket directly!
        full_bag_empty_safe = dict(live_state)
        full_bag_empty_safe["free_slots"] = 0
        full_bag_empty_safe["used_slots"] = 20
        full_bag_empty_safe["is_full"] = True
        full_bag_empty_safe["safe_pocket_free_slots"] = 1
        line_ext = full_bag_swap_line(
            self.store,
            "ID_Val_Cup",
            "화면 가방 20/20칸",
            1,
            live_bag_state=full_bag_empty_safe,
            hovering_in_bag=False,
        )
        self.assertIn("금고 빈칸 보관 가능", line_ext)

    def test_v340_reaudit_p0_p1_p2_end_to_end(self) -> None:
        import time as _time
        from auto_stock_sync import undo_last_stock_sync
        from compass_overlay import CompassHudController
        from core.ai_commander import build_external_ai_prompt
        from core.frame_broker import compute_fast_fingerprint
        from core.map_bookmarks import SessionMapNavigationState
        from core.mastery_roadmap import build_full_mastery_roadmap
        from core.profile_backup import export_personal_backup, import_personal_backup
        from core.raid_analytics import build_raid_analytics
        from core.triage import settle_raid_outcome
        from growth import GrowthGuide
        from quest_auto_sync import frame_fingerprint, frame_thumbnail_u8, is_thumbnail_visually_same
        from vision_v2.hover_bridge import OpenCVHoverWorker, WarmHoverBackend
        from vision_v2.matcher import IconLibrary

        # 1. HTTP 409 on stale-profile settle/deposit/raids + atomic stock+pref rollback + estimate draft isolation
        with tempfile.TemporaryDirectory() as tmp:
            svc = AssistantAPIService(
                self.store,
                samples_dir=Path(tmp) / "empty",
                launcher_config_path=Path(tmp) / "hub.json",
            )
            server = create_local_api_server(svc, port=0)
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            port = server.server_port
            try:
                prof_a = self.store.active_profile_id
                prof_b = svc.create_profile({"profile_name": "비공개활성닉B", "activate": True})["profile"]["profile_id"]
                svc.update_item_stock("ID_Junk_A", stash=0, bag=3, safe_pocket=0)

                # Estimate draft clicks do NOT inflate escaped runs or survival_pct
                for _ in range(2):
                    st_est, est_res = _http_json(
                        port,
                        "POST",
                        "/api/economy/raids",
                        {
                            "area": "미확인",
                            "outcome": "견적",
                            "is_estimate_draft": True,
                            "revenue": 300,
                            "dedup_key": "draft:sig1",
                            "expected_profile_id": prof_b,
                        },
                    )
                    self.assertIn(st_est, (200, 201))
                self.assertEqual(est_res["analytics"]["summary"]["total_runs"], 0)
                self.assertIsNone(est_res["analytics"]["summary"]["survival_pct"])
                self.assertEqual(est_res["analytics"]["estimate_draft"]["revenue"], 300)

                # Concurrent partial stock edit preserves bag & safe_pocket; invalid target rolls back stash atomically
                svc.update_item_stock("ID_Junk_A", stash=2, bag=8, safe_pocket=2, target=3)
                st_part, _ = _http_json(
                    port,
                    "PATCH",
                    "/api/items/ID_Junk_A/stock",
                    {"stash": 4, "expected_profile_id": prof_b},
                )
                self.assertEqual(st_part, 200)
                self.assertEqual(
                    (
                        self.store.count("ID_Junk_A", "stash"),
                        self.store.count("ID_Junk_A", "bag"),
                        self.store.count("ID_Junk_A", "safe_pocket"),
                    ),
                    (4, 8, 2),
                )
                st_bad, _ = _http_json(
                    port,
                    "PATCH",
                    "/api/items/ID_Junk_A/stock",
                    {"stash": 12, "target": -1, "expected_profile_id": prof_b},
                )
                self.assertEqual(st_bad, 400)
                self.assertEqual(self.store.count("ID_Junk_A", "stash"), 4)

                # Switch server to Profile A while UI thinks it is still Profile B -> settle & deposit reject with 409!
                svc.switch_profile(prof_a)
                svc.update_item_stock("ID_Junk_A", stash=2, bag=7, safe_pocket=1)
                st_settle, err_settle = _http_json(
                    port,
                    "POST",
                    "/api/triage/settle",
                    {"outcome": "사망", "area": "자크 다리", "record_analytics": True, "expected_profile_id": prof_b},
                )
                self.assertEqual(st_settle, 409)
                self.assertEqual(err_settle.get("code"), "profile_conflict")
                st_dep, _ = _http_json(
                    port,
                    "POST",
                    "/api/triage/deposit",
                    {"keep_only": False, "expected_profile_id": prof_b},
                )
                self.assertEqual(st_dep, 409)
                self.assertEqual(
                    (
                        self.store.count("ID_Junk_A", "stash"),
                        self.store.count("ID_Junk_A", "bag"),
                        self.store.count("ID_Junk_A", "safe_pocket"),
                    ),
                    (2, 7, 1),
                )
                self.assertEqual(build_raid_analytics(self.store)["summary"]["total_runs"], 0)

                # 5,001-item catalog SQL pagination keeps total=5001 and Weapons filter finds item #5001
                base_count = self.store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0]
                needed = 5001 - int(base_count)
                with self.store.db:
                    self.store.db.executemany(
                        "INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests,active) "
                        "VALUES(?,?,?,?,?,?,1,'[]',1)",
                        [
                            (
                                f"mega{k:04d}",
                                f"mega{k:04d}",
                                f"대량{k:04d}",
                                f"대량{k:04d}",
                                "Weapons" if k == needed else "Generic",
                                3500 if k == needed else 10,
                            )
                            for k in range(1, needed + 1)
                        ],
                    )
                self.store.invalidate_caches()
                paged_all = svc.list_items(limit=180, offset=0)
                self.assertEqual(paged_all["total"], 5001)
                self.assertEqual(len(paged_all["items"]), 180)
                self.assertEqual(svc.list_items(category="Weapons")["total"], 1)

                # Legacy v3.3 quest-level override reset cleans up old user_calibrated row
                qid = "[탐험] 레이노 · 감시탑을 따라"
                self.store.db.execute(
                    "INSERT INTO HA_MapBookmark(profile_id, map_key, floor_level, category, label, color_hex, "
                    "pos_x, pos_y, related_quest_id, memo, source) "
                    "VALUES(?, 'Sombre Forest', 0, 'quest', '', '#53F291', 0.2, 0.3, ?, '구버전보정', 'user_calibrated')",
                    (self.store.active_profile_id, qid),
                )
                self.store.db.commit()
                self.store.invalidate_caches()
                p0 = next(p for p in svc.get_map_pins("sombre_forest")["pins"] if p["quest_id"] == qid)
                rst = svc.reset_map_pin_override({"map_id": "sombre_forest", "quest_id": qid, "pin_id": p0["pin_id"]})
                self.assertGreaterEqual(rst["deleted"], 1)
            finally:
                server.shutdown()
                server.server_close()
                svc.close()

        # 2. Cross-PC personal backup remaps safe_pocket per character without collisions
        s_src = Store(":memory:")
        s_dst = Store(":memory:")
        try:
            for st_db in (s_src, s_dst):
                st_db.db.execute(
                    "INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests,active) "
                    "VALUES('SafeItem','SafeItem','금고검증','금고검증','Generic',500,10,'[]',1)"
                )
                st_db.db.commit()
            px = s_src.profiles.create("캐릭터X", character_key="gabriel", activate=True).profile_id
            s_src.put("SafeItem", "stash", 4)
            s_src.put("SafeItem", "bag", 1)
            s_src.put("SafeItem", "safe_pocket", 2)
            py = s_dst.profiles.create("캐릭터Y", character_key="hugo", activate=True).profile_id
            s_dst.put("SafeItem", "stash", 9)
            s_dst.put("SafeItem", "bag", 1)
            s_dst.put("SafeItem", "safe_pocket", 7)
            bundle = export_personal_backup(s_src)
            import_personal_backup(s_dst, bundle, mode="merge")
            s_dst.profiles.switch(py)
            self.assertEqual(
                (s_dst.count("SafeItem", "stash"), s_dst.count("SafeItem", "bag"), s_dst.count("SafeItem", "safe_pocket")),
                (9, 1, 7),
            )
            px_imported = next(p.profile_id for p in s_dst.profiles.list_profiles() if p.profile_name == "캐릭터X")
            s_dst.profiles.switch(px_imported)
            self.assertEqual(
                (s_dst.count("SafeItem", "stash"), s_dst.count("SafeItem", "bag"), s_dst.count("SafeItem", "safe_pocket")),
                (4, 1, 2),
            )
        finally:
            s_src.db.close()
            s_dst.db.close()

        # 3. Bag -> safe_pocket move avoids double counting, and active+inactive profile names are scrubbed in external AI
        s_clean = Store(":memory:")
        try:
            s_clean.db.execute(
                "INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests,active) "
                "VALUES('Gem','Gem','보석','보석','Generic',800,10,'[]',1)"
            )
            s_clean.db.commit()
            s_clean.profiles.create("활성비밀닉A", character_key="gabriel", activate=True)
            s_clean.profiles.create("비활성비밀닉B", character_key="hugo", activate=False)
            active_p = next(p for p in s_clean.profiles.list_profiles() if p.profile_name == "활성비밀닉A")
            s_clean.profiles.switch(active_p.profile_id)
            ext_p = build_external_ai_prompt(s_clean, "창고 정리 및 출격 방향 요약")
            self.assertNotIn("활성비밀닉A", ext_p["prompt"])
            self.assertNotIn("비활성비밀닉B", ext_p["prompt"])

            s_clean.put("Gem", "stash", 5)
            s_clean.put("Gem", "bag", 1)
            prev_mv = build_stock_sync_preview(
                s_clean,
                [tuple(GridRowCell(c, True, False, None, False, 0.99, "screen", None, "") for c in range(4))],
                place="bag",
                safe_pocket_rows=[(GridRowCell(0, False, False, "Gem", False, 0.99, "screen", 1, ""),)],
            )
            commit_stock_sync(s_clean, prev_mv)
            settle_raid_outcome(s_clean, outcome="탈출", record_analytics=False)
            self.assertEqual(
                (s_clean.count("Gem", "stash"), s_clean.count("Gem", "bag"), s_clean.count("Gem", "safe_pocket")),
                (6, 0, 0),
            )
            undo_last_stock_sync(s_clean)
            self.assertEqual(
                (s_clean.count("Gem", "stash"), s_clean.count("Gem", "bag"), s_clean.count("Gem", "safe_pocket")),
                (5, 0, 1),
            )

            # 4. 60pt off-build investment strictly respects 91pt Lv.100 mastery budget cap
            gg = GrowthGuide(s_clean)
            s_clean.profiles.update(s_clean.active_profile_id, character_level=100, mastery_points=31)
            for nm in (
                "phys_endurance", "phys_iron_spine", "phys_rest", "phys_catching_breath",
                "phys_leap", "phys_oxygenation", "phys_desperation", "surv_quaffing",
                "surv_surgeon", "surv_detect_trap", "surv_clever_hands", "surv_quick_draw",
            ):
                gg.set_user_skill_rank(f"mastery_{nm}", 5)
            rm = build_full_mastery_roadmap(s_clean, build_id="preset_farming_efficiency")
            self.assertLessEqual(rm.stages[-1].total_cum_points, 91)

            # 5. Live V2 hover highlight path (no AttributeError), 1->2 digit change detection, and 45s compass cache refresh
            hi_frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)
            cv2.rectangle(hi_frame, (400, 300), (480, 380), (210, 210, 210), 2)
            warm = WarmHoverBackend(s_clean)
            worker = OpenCVHoverWorker(s_clean, read_bag=False, warm_backend=warm)
            try:
                with (
                    patch("vision_v2.hover_bridge.capture_window_region_bgr_fast", return_value=hi_frame),
                    patch.object(worker, "_cursor_still_near", return_value=True),
                ):
                    det_res = worker.read((0, 0, 1920, 1080), point=(440, 340), bounds=(0, 0, 1920, 1080), hwnd=123)
                    self.assertIsNone(det_res)
                    self.assertEqual(worker.last_reason, "panel")
            finally:
                worker.close()
                warm.shutdown()

            f1 = np.full((1080, 1920, 3), 20, dtype=np.uint8)
            f2 = f1.copy()
            cv2.rectangle(f1, (145, 224), (147, 238), (245, 245, 245), -1)
            cv2.rectangle(f2, (141, 224), (149, 226), (245, 245, 245), -1)
            cv2.rectangle(f2, (147, 226), (149, 231), (245, 245, 245), -1)
            cv2.rectangle(f2, (141, 231), (149, 233), (245, 245, 245), -1)
            cv2.rectangle(f2, (141, 233), (143, 236), (245, 245, 245), -1)
            cv2.rectangle(f2, (141, 236), (149, 238), (245, 245, 245), -1)
            self.assertFalse(is_thumbnail_visually_same(frame_thumbnail_u8(f1), frame_thumbnail_u8(f2)))
            self.assertNotEqual(frame_fingerprint(f1), frame_fingerprint(f2))
            self.assertNotEqual(compute_fast_fingerprint(f1), compute_fast_fingerprint(f2))

            lib_a = IconLibrary(s_clean)
            art = np.full((80, 80, 3), 22, dtype=np.uint8)
            cv2.circle(art, (40, 40), 16, (80, 175, 235), -1)
            s_clean.db.execute(
                "INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests,active) "
                "VALUES('AltGem','AltGem','대체보석','대체보석','Generic',900,10,'[]',1)"
            )
            s_clean.db.commit()
            lib_a.learn_template("Gem", art, persist=True)
            self.assertEqual(lib_a.identify(art).item_id, "Gem")
            from core.icon_override import reassign_item_templates

            reassign_item_templates(s_clean, "Gem", "AltGem")
            self.assertEqual(lib_a.identify(art).item_id, "AltGem")

            nav = SessionMapNavigationState()
            nav.set_player_position("jacques_bridge", 0.40, 0.50, confidence=0.95)
            nav.add_temp_bookmark(map_id="jacques_bridge", nx=0.50, ny=0.50, label="임시T")
            c_ctrl = CompassHudController(None, s_clean, session_nav=nav)
            t_fresh = c_ctrl._refresh_targets_if_needed()
            self.assertEqual(t_fresh[0].distance_text, "100m")
            old_p = nav.get_player_position("jacques_bridge")
            nav._player_by_map["jacques_bridge"] = type(old_p)(
                map_id=old_p.map_id,
                nx=old_p.nx,
                ny=old_p.ny,
                confidence=old_p.confidence,
                updated_ts=_time.time() - 60.0,
            )
            t_stale = c_ctrl._refresh_targets_if_needed()
            self.assertIn("(지도 재확인)", t_stale[0].distance_text)
        finally:
            s_clean.db.close()


if __name__ == "__main__":
    unittest.main()
