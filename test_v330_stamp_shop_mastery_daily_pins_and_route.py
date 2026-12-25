"""End-to-end verification suite for v3.2+ UX & Data Audit upgrades:
1. Mastery remaining point budget/post-allocation math, LWA_ALPHA translucency, far-left `[강화]`-safe card, & recording capture toggle.
2. 100% (65/65) catalog quest map coverage including `[일간]`/`[주간]`/`[월간]` & audited `Game.locres` landmark coordinates.
3. Ultra-slim 1~2 line `In-Tooltip Stamp` hover skin (`overlay.hover_skin.v1`).
4. Zero-action passive Shop multiplier & restock countdown tracker (`core/shop_passive_reader.py`) + 3-min high-rate alert + `/api/economy/shop-status`.
5. Top Compass HUD `내 핑만 보기` (`Alt+C`) 1-key toggle & numbered tactical waypoint route (`① → ② → ③`, `Alt+N`).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest

import numpy as np

from compass_overlay import (
    CompassHudController,
    CompassReading,
    build_compass_targets,
    render_compass_hud_rgba,
)
from core.api_service import AssistantAPIService
from core.map_bookmarks import SessionMapNavigationState, waypoint_order_badge
from core.overlay_engine import (
    is_overlay_capture_visible,
    set_overlay_capture_visible,
)
from core.shop_passive_reader import (
    ShopPassiveTracker,
    detect_coin_strip_presence_and_tone,
    normalize_observed_unit_price,
    parse_restock_timer_seconds,
    parse_shop_header_lines,
    parse_slot_coin_price,
)
from growth import GrowthGuide, GrowthScanResult, mastery_plan_to_dict
from growth_scan_overlay import (
    DEFAULT_MASTERY_OVERLAY_ALPHA_PCT,
    GrowthScanOverlayWindow,
    clamp_mastery_alpha_pct,
)
from hover_border import Border, build_stamp_summary, normalize_hover_skin
from store import Store
from quest_map_guide import QUEST_MAP_PINS, resolve_map_quest_pins
from recommendation import parse_quest_tag


def _create_seeded_store(db_path: Path) -> Store:
    store = Store(db_path, check_same_thread=False)
    sample_items = [
        {
            "id": "ID_ArmorPatch_Common",
            "en": "Cloth Armour Plate",
            "ko": "천 방어판",
            "category": "Tools",
            "rarity": "Common",
            "price": 55,
            "stack": 5,
            "tier": "C",
            "quests": ["[일간] 피로 · 구두장이의 부탁 ×3"],
        },
        {
            "id": "ID_Mat_Bezoar",
            "en": "Bezoar",
            "ko": "위석",
            "category": "Valuables",
            "rarity": "Rare",
            "price": 1200,
            "stack": 3,
            "tier": "A",
            "quests": ["[메인] 피로 · 역병과 위석 ×3"],
        },
        {
            "id": "ID_Mat_Pebble",
            "en": "Pebble",
            "ko": "자갈",
            "category": "Materials",
            "rarity": "Common",
            "price": 20,
            "stack": 10,
            "tier": "D",
            "quests": [],
        },
    ]
    p = db_path.parent / "seed_items.json"
    p.write_text(json.dumps({"items": sample_items}, ensure_ascii=False), encoding="utf-8")
    try:
        store.import_items(p)
    except Exception:
        store.db.close()
        raise
    return store


class TestMasteryBudgetTranslucencyAndCaptureToggle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _create_seeded_store(Path(self.tmp.name) / "mastery.sqlite3")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.store.db.close)
        self.addCleanup(lambda: set_overlay_capture_visible(False))

    def test_mastery_budget_and_post_allocation_remainder_math(self):
        guide = GrowthGuide(self.store)
        prof = self.store.profiles.active()
        self.store.profiles.update(prof.profile_id, character_level=24, mastery_points=6)
        cunning_skills = [r["skill_id"] for r in self.store.db.execute(
            "SELECT skill_id FROM HA_Skill WHERE branch='cunning' AND max_rank >= 5 ORDER BY tier ASC, skill_id ASC LIMIT 3"
        ).fetchall()]
        self.assertGreaterEqual(len(cunning_skills), 3)
        guide.set_user_skill_rank(cunning_skills[0], 5)  # 5pt
        guide.set_user_skill_rank(cunning_skills[1], 1)  # 1pt
        guide.set_user_skill_rank(cunning_skills[2], 1)  # 1pt (total synced = 7pt; Lv.24 earned = 15pt -> 2pt unaccounted)

        plan = guide.compute_mastery_priority_plan()
        d = mastery_plan_to_dict(plan)
        self.assertEqual(d["remaining_points"], 6)
        self.assertEqual(d["earned_points_by_level"], 15)  # Lv.24 - 9 = 15pt
        self.assertEqual(d["invested_points_total"], 7)
        self.assertEqual(d["unaccounted_points"], 2)       # 15 - (7 + 6) = 2pt
        self.assertGreaterEqual(d["post_allocation_remaining"], 0)
        self.assertLessEqual(d["post_allocation_remaining"], 6)
        self.assertIn("보유 잔여 6pt", d["budget_summary_note"])
        self.assertIn("Lv.24 누적 15pt", d["budget_summary_note"])
        self.assertIn("투자 후 잔여", d["spend_plan_note"])

    @unittest.skipUnless(sys.platform == "win32", "Windows Win32 layered window test")
    def test_mastery_overlay_translucency_left_safe_placement_and_capture_toggle(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)

        ov = GrowthScanOverlayWindow(root)
        ov.set_alpha_pct(DEFAULT_MASTERY_OVERLAY_ALPHA_PCT)
        self.addCleanup(ov.destroy)
        self.assertEqual(clamp_mastery_alpha_pct(74), 74)
        self.assertEqual(clamp_mastery_alpha_pct(10), 35)
        self.assertEqual(clamp_mastery_alpha_pct(99), 95)

        guide = GrowthGuide(self.store)
        prof = self.store.profiles.active()
        self.store.profiles.update(prof.profile_id, character_level=24, mastery_points=6)
        plan = guide.compute_mastery_priority_plan()

        # Simulate sub-branch screen ('기교' / Cunning) at 2560x1440 offscreen bounds
        bounds = (-24000, -24000, 2560, 1440)
        cunning_ids = [r["skill_id"] for r in self.store.db.execute(
            "SELECT skill_id FROM HA_Skill WHERE branch='cunning' ORDER BY tier ASC LIMIT 2"
        ).fetchall()]
        scan_res = GrowthScanResult(
            screen_kind="mastery_branch",
            detected_branch="cunning",
            branch_boxes={},
            node_boxes={
                cunning_ids[0]: (1180, 360, 110, 110),
                cunning_ids[1]: (1360, 520, 110, 110),
            },
            remaining_points=6,
            scanned_character_key="gabriel",
            scanned_level=24,
            scanned_professions=(),
            scanned_skill_ranks={cunning_ids[0]: 5, cunning_ids[1]: 0},
            updates_applied=(),
            plan=plan,
            summary_lines=("동기화 완료",),
            status_message="동기화 완료",
        )
        ov.show(scan_res, bounds)
        root.update()

        # 1. Verify card is strictly on the LEFT safe margin (x < 45% of client width) and NEVER covers right-side [강화] button (x > 72%)
        card_bbox = ov.canvas.bbox("branch_card")
        self.assertIsNotNone(card_bbox)
        cx1, _cy1, cx2, _cy2 = card_bbox
        self.assertLess(cx1, 80)
        self.assertLess(cx2, int(2560 * 0.45), "Mastery card must never reach right-side 숙련 포인트 / [강화] panel!")

        # 2. Verify LWA_COLORKEY | LWA_ALPHA (0x01 | 0x02 == 0x03) translucency is active on HWND
        hwnd = ov.api.GetAncestor(ov.win.winfo_id(), 2)
        ov.api.GetLayeredWindowAttributes.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.COLORREF),
            ctypes.POINTER(wintypes.BYTE),
            ctypes.POINTER(wintypes.DWORD),
        ]
        key = wintypes.COLORREF()
        alpha = wintypes.BYTE()
        flags = wintypes.DWORD()
        self.assertTrue(
            ov.api.GetLayeredWindowAttributes(hwnd, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags))
        )
        self.assertEqual(flags.value & 0x03, 0x03)
        self.assertLess(alpha.value, 235)

        # 3. Verify live recording capture visibility toggle (`WDA_EXCLUDEFROMCAPTURE 0x11` <-> `WDA_NONE 0x00`)
        aff = wintypes.DWORD()
        self.assertFalse(is_overlay_capture_visible())
        set_overlay_capture_visible(True)
        self.assertTrue(is_overlay_capture_visible())
        if ov.api.GetWindowDisplayAffinity(hwnd, ctypes.byref(aff)):
            self.assertEqual(aff.value, 0x00)
        set_overlay_capture_visible(False)
        if ov.api.GetWindowDisplayAffinity(hwnd, ctypes.byref(aff)):
            self.assertEqual(aff.value, 0x11)


class TestDailyQuestsAndFullMapPinAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _create_seeded_store(Path(self.tmp.name) / "pins.sqlite3")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.store.db.close)

    def test_full_catalog_quest_coverage_and_audited_landmarks(self):
        all_pins = QUEST_MAP_PINS
        self.assertGreaterEqual(len(all_pins), 145)

        # Verify every quest in games/hunger/data/map_guides.json has valid bounds & non-empty landmark
        for p in all_pins:
            self.assertIn(p.map_id, ("jacques_bridge", "sarlat_farm", "sombre_forest"))
            self.assertGreaterEqual(p.nx, 0.02)
            self.assertLessEqual(p.nx, 0.98)
            self.assertGreaterEqual(p.ny, 0.02)
            self.assertLessEqual(p.ny, 0.98)
            self.assertTrue(p.landmark_ko.strip())

        # Verify 100% of quests referenced across real catalog items have map pins (including [일간]/[주간]/[월간])
        loc_db_candidates = []
        import os

        live_db = Path(os.path.expandvars(r"%LOCALAPPDATA%\HungerLocalAssistant\hunger.sqlite3"))
        if live_db.is_file():
            import shutil
            import sqlite3

            ro_copy = Path(self.tmp.name) / "ro_catalog.sqlite3"
            shutil.copy2(live_db, ro_copy)
            conn = sqlite3.connect(ro_copy)
            try:
                for (qjson,) in conn.execute("SELECT quests FROM items WHERE active=1").fetchall():
                    for tag in json.loads(qjson or "[]"):
                        pq = parse_quest_tag(tag)
                        if pq:
                            loc_db_candidates.append(pq[0] if isinstance(pq, tuple) else pq.quest_id)
            finally:
                conn.close()

        pin_qids = {p.quest_id for p in all_pins}
        for qid in set(loc_db_candidates):
            self.assertIn(qid, pin_qids, f"Missing map guide pin for catalog quest: {qid}")

        # Verify key audited lore & MetaForge 4096x4096 building-exact corrections
        pit_pins = [p for p in all_pins if "투기장 챔피언" in p.quest_id]
        self.assertTrue(pit_pins)
        self.assertTrue(all(p.map_id == "jacques_bridge" for p in pit_pins))
        self.assertAlmostEqual(pit_pins[0].nx, 0.529, places=2)
        self.assertAlmostEqual(pit_pins[0].ny, 0.108, places=2)

        embers = [p for p in all_pins if "마지막 불씨" in p.quest_id and p.map_id == "sombre_forest"]
        self.assertTrue(embers)
        self.assertAlmostEqual(embers[0].nx, 0.532, places=2)
        self.assertAlmostEqual(embers[0].ny, 0.508, places=2)

        sweet_diary = [
            p for p in all_pins
            if ("달콤한 비밀" in p.quest_id or "일기 챙기기" in p.quest_id or "달콤한 비밀" in p.aliases)
            and p.map_id == "sarlat_farm"
        ]
        self.assertTrue(sweet_diary)
        self.assertAlmostEqual(sweet_diary[0].nx, 0.329, places=2)
        self.assertAlmostEqual(sweet_diary[0].ny, 0.802, places=2)

        basin = [p for p in all_pins if p.title_en == "Patrol The Basin" and p.map_id == "sombre_forest"]
        self.assertEqual(len(basin), 3)

    def test_daily_and_exploration_quests_resolve_when_active_and_stay_clean_when_inactive(self):
        # When inactive, daily quests must NOT clutter reference pins
        ref_only, _ = resolve_map_quest_pins(self.store, "jacques_bridge", include_reference_when_empty=True)
        self.assertFalse(any("구두장이의 부탁" in p.quest_id for p in ref_only))

        # Activate a daily quest, a new main quest, and OCR-synced [탐험] non-item quests in HA_UserQuestProgress
        self.store.planner.set_state("[일간] 피로 · 구두장이의 부탁", "in_progress")
        self.store.planner.set_state("[메인] 피로 · 역병과 위석", "in_progress")
        pid = self.store.active_profile_id
        with self.store.db:
            for exp_q in ("[탐험] 레이노 · 목초지 깨우기", "[탐험] 스위트 씨 · 일기 챙기기"):
                self.store.db.execute(
                    """INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed)
                       VALUES(?, ?, 'in_progress', 1)""",
                    (pid, exp_q),
                )
        self.store.invalidate_caches()

        jb_pins, _ = resolve_map_quest_pins(self.store, "jacques_bridge")
        jb_titles = [p.title_ko for p in jb_pins if p.is_active]
        self.assertTrue(any("구두장이의 부탁" in t for t in jb_titles))
        self.assertTrue(any("역병과 위석" in t for t in jb_titles))
        daily_pin = next(p for p in jb_pins if "구두장이의 부탁" in p.title_ko)
        self.assertEqual(daily_pin.cadence, "일간")

        sf_pins, _ = resolve_map_quest_pins(self.store, "sarlat_farm")
        sf_titles = [p.title_ko for p in sf_pins if p.is_active]
        self.assertTrue(any("목초지 깨우기" in t for t in sf_titles))
        self.assertTrue(any("달콤한 비밀" in t or "일기 챙기기" in t for t in sf_titles))


class TestStampSkinPassiveShopAndRouteCompass(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = _create_seeded_store(Path(self.tmp.name) / "ux.sqlite3")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.store.db.close)

    def test_in_tooltip_stamp_summary_and_window_height(self):
        self.assertEqual(normalize_hover_skin(None, hover_compact=True), "stamp")
        self.assertEqual(normalize_hover_skin(None, hover_compact=False), "full")
        self.assertEqual(normalize_hover_skin("compact"), "compact")

        normal_hint = SimpleNamespace(
            title="천 방어판 · 퀘스트 ×2 부족",
            color="#53F291",
            detail="상점 매입: 최고가 피로 62동 (1.13× · 갱신 4분)\n[본캐 Lv.24] 창고 1 · 가방 0 · 기준가 55동\n퀘스트: 구두장이의 부탁 · 추가 2개 필요",
        )
        name_p, badge_p, meta_p, sub_p = build_stamp_summary(normal_hint)
        self.assertEqual(name_p, "천 방어판")
        self.assertEqual(badge_p, "퀘스트 ×2 부족")
        self.assertIn("창고 1", meta_p)
        self.assertEqual(sub_p, "")  # Single ultra-slim line when no bag-full swap conflict!

        swap_hint = SimpleNamespace(
            title="위석 · 퀘스트 ×3 부족",
            color="#53F291",
            detail="교체 추천: [자갈 ×1] 비우고 획득 (+1,180동)\n[본캐 Lv.24] 창고 0 · 가방 0 · 기준가 1,200동",
        )
        _, _, _, sub_swap = build_stamp_summary(swap_hint)
        self.assertTrue(sub_swap.startswith("교체 추천:"))

        if sys.platform == "win32":
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            b_stamp = Border(root, skin="stamp")
            self.addCleanup(b_stamp.destroy)
            bounds = (-22000, -22000, 1920, 1080)
            b_stamp.show((-21500, -21500, 80, 80), normal_hint, bounds)
            root.update()
            bx1, by1, bx2, by2 = b_stamp.canvas.bbox("card")
            stamp_h = by2 - by1
            self.assertLessEqual(stamp_h, 38, f"1-line stamp should be ultra-slim (<=38px), got {stamp_h}px")

    def test_passive_shop_parsers_tracker_quotes_and_3min_alert(self):
        # 1. Real WinRT OCR serif quirk '0尺간4분 25초' + standard formats
        self.assertEqual(parse_restock_timer_seconds("새 물품 입고... 0尺간4분 25초"), 265)
        self.assertEqual(parse_restock_timer_seconds("새 물품 입고... 1시간 12분 05초"), 4325)
        self.assertEqual(parse_restock_timer_seconds("New Wares... 0h 3m 10s"), 190)

        vendor, sec, is_shop = parse_shop_header_lines(["아이템 선택 후 F6", "피로", "평판 중립", "새 물품 입고... 0尺간4분 25초"])
        self.assertTrue(is_shop)
        self.assertEqual(vendor, "피로")
        self.assertEqual(sec, 265)

        # 2. Coin price strip digits -> copper
        self.assertEqual(parse_slot_coin_price("2 90"), 290)
        self.assertEqual(parse_slot_coin_price("5 55"), 555)
        self.assertEqual(parse_slot_coin_price("1 05 50"), 10550)
        self.assertEqual(parse_slot_coin_price("12", dominant_tone="silver"), 1200)

        # Synthetic dark coin strip with copper-orange ink passes <0.2ms visual gate
        strip = np.full((28, 84, 3), 14, dtype=np.uint8)
        strip[8:18, 30:46] = (75, 122, 201)  # BGR copper-orange digits
        has_coins, tone = detect_coin_strip_presence_and_tone(strip)
        self.assertTrue(has_coins)
        self.assertEqual(tone, "copper")

        # 3. Unit vs stack normalization & outlier rejection
        self.assertEqual(normalize_observed_unit_price(62, 55, stack_qty=1), (62, 1.13))
        self.assertEqual(normalize_observed_unit_price(310, 55, stack_qty=5), (62, 1.13))
        self.assertIsNone(normalize_observed_unit_price(290, 55, stack_qty=1))  # 5.27x merchant sell markup rejected!

        # 4. Tracker records into HA_quotes, formats badge, and fires 1-time 3-minute high-rate alert
        tracker = ShopPassiveTracker()
        tracker.record_observation(
            self.store,
            vendor_name="피로",
            restock_sec=240,
            item_id="ID_ArmorPatch_Common",
            unit_price=62,
            base_price=55,
            now=1000.0,
        )
        line = tracker.format_item_shop_line(self.store, "ID_ArmorPatch_Common", 55, now=1020.0)
        self.assertIn("최고가 피로 62동", line)
        self.assertIn("1.13×", line)
        self.assertIn("갱신 3분", line)

        # At t=1020 (220s left > 180s) -> 0 alerts
        self.assertEqual(tracker.check_due_restock_alerts(now=1020.0), [])
        # At t=1070 (170s left <= 180s) -> fires 1-time alert!
        alerts = tracker.check_due_restock_alerts(now=1070.0)
        self.assertEqual(len(alerts), 1)
        self.assertIn("피로", alerts[0])
        self.assertIn("1.13×", alerts[0])
        # Second check in same cycle -> silent
        self.assertEqual(tracker.check_due_restock_alerts(now=1080.0), [])
        # New 30-min restock cycle re-arms alert
        tracker.record_observation(self.store, vendor_name="피로", restock_sec=1800, now=1300.0)
        self.assertFalse(tracker.to_api_dict(now=1300.0)["vendors"][0]["alerted_for_cycle"])

    def test_pings_only_toggle_and_numbered_waypoint_route_cycle(self):
        nav = SessionMapNavigationState()
        nav.set_player_position("sombre_forest", 0.50, 0.50)
        w1 = nav.add_temp_bookmark(map_id="sombre_forest", nx=0.55, ny=0.40, label="벌목꾼")
        w2 = nav.add_temp_bookmark(map_id="sombre_forest", nx=0.65, ny=0.32, label="예배당")
        w3 = nav.add_temp_bookmark(map_id="sombre_forest", nx=0.74, ny=0.25, label="탈출구")
        self.assertEqual([w.order_num for w in nav.list_temp_bookmarks("sombre_forest")], [1, 2, 3])
        self.assertEqual(waypoint_order_badge(1), "①")
        self.assertTrue(nav.list_temp_bookmarks("sombre_forest")[0].is_primary)

        # Activate an OCR-synced quest on Sombre Forest
        with self.store.db:
            self.store.db.execute(
                """INSERT OR REPLACE INTO HA_UserQuestProgress(profile_id, quest_id, status, manual_confirmed)
                   VALUES(?, ?, 'in_progress', 1)""",
                (self.store.active_profile_id, "[탐험] 레이노 · 분지 순찰"),
            )
        self.store.invalidate_caches()

        targets_all = build_compass_targets(self.store, nav, show_quests=True)
        self.assertTrue(any(t.kind == "quest" for t in targets_all))
        temp_targets = [t for t in targets_all if t.kind == "temp"]
        self.assertEqual([t.symbol for t in temp_targets], ["◈①", "◈②", "◈③"])
        self.assertTrue(temp_targets[0].is_primary_route)

        # Cycle active primary waypoint ① -> ② -> ③ -> ① (Alt+N)
        nxt = nav.advance_primary_temp_bookmark("sombre_forest")
        self.assertEqual(nxt.temp_id, w2.temp_id)
        self.assertEqual(nxt.order_num, 2)
        self.assertTrue(nxt.is_primary)

        targets_after_cycle = build_compass_targets(self.store, nav, show_quests=True)
        self.assertEqual(targets_after_cycle[0].symbol, "◈②")
        self.assertTrue(targets_after_cycle[0].is_primary_route)

        # Render compass RGBA with multiple numbered waypoints cleanly
        reading = CompassReading(45.0, "북동", 0.72, 62, 2.77, "ko", 1.1)
        rendered = render_compass_hud_rgba(reading, targets_after_cycle, full_w=1920, full_h=1080)
        self.assertIsNotNone(rendered)

        # 1-key Pings-Only toggle (`Alt+C`) on CompassHudController
        ctrl = CompassHudController(None, self.store, session_nav=nav)
        self.addCleanup(ctrl.destroy)
        pings_only = ctrl.toggle_pings_only_mode()
        self.assertTrue(pings_only)
        self.assertFalse(ctrl.show_quests)
        targets_pings_only = build_compass_targets(self.store, nav, show_quests=ctrl.show_quests)
        self.assertFalse(any(t.kind == "quest" for t in targets_pings_only))
        self.assertEqual(len(targets_pings_only), 3)

        # Deleting waypoint ① renumbers remaining route cleanly to ①, ②
        nav.delete_temp_bookmark(w1.temp_id, map_id="sombre_forest")
        rem_wps = nav.list_temp_bookmarks("sombre_forest")
        self.assertEqual([w.order_num for w in rem_wps], [1, 2])
        self.assertTrue(rem_wps[0].is_primary)

        # API overlay settings round-trip for hover_skin, mastery_alpha_pct, capture_visible
        svc = AssistantAPIService(self.store, session_nav=nav)
        self.addCleanup(svc.close)
        self.addCleanup(lambda: set_overlay_capture_visible(False))
        ov0 = svc.get_overlay_settings()
        self.assertEqual(ov0["hover_skin"], "stamp")
        self.assertEqual(ov0["mastery_alpha_pct"], 74)
        self.assertFalse(ov0["capture_visible"])

        res = svc.update_overlay_settings(
            {"hover_skin": "compact", "mastery_alpha_pct": 65, "capture_visible": True}
        )
        self.assertEqual(res["settings"]["hover_skin"], "compact")
        self.assertEqual(res["settings"]["mastery_alpha_pct"], 65)
        self.assertTrue(res["settings"]["capture_visible"])
        svc.update_overlay_settings({"capture_visible": False})


if __name__ == "__main__":
    unittest.main()
