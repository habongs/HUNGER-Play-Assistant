"""Comprehensive v1.0.0 tests for:
  1. Weapon Locker ('무기 보관함') wide 2:1 slot detection, masked 72x36 template learning,
     full-slot overlay marks, and multi-tab stash stock sync (synthetic + real Steam screenshot).
  2. '[' Character Growth Scanner (Abilities, Professions, Mastery Skull Overview, Branch Sub-Tree)
     & Dynamic Mastery Category/Sub-Skill Priority Ranker (including mis-allocated skill adaptation,
     strict combat branch exclusion, real Skull screenshot regression, and Tk overlay smoke test).
  3. Sprint 4 Economy & UX: real trader buy quotes (HA_quotes), value-per-slot (동/칸),
     profession crafting material detection & opt-in protection, onboarding toggle, and HTTP API.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import tkinter as tk
import unittest
from urllib.request import Request, urlopen

from auto_stock_sync import StashPageAccumulator, build_stock_sync_preview
from core.api_service import APP_VERSION
from full_slot_overlay import build_slot_marks
from growth import GrowthGuide, mastery_plan_to_dict, scan_growth_screen_bgr
from growth_scan_overlay import GrowthScanOverlayWindow
from local_api import create_local_api_server
from recommendation import evaluate_item
from stash_planner import plan_stash_cleanup
from store import Store
from vision_v2 import HAS_OPENCV

if HAS_OPENCV:
    import numpy as np
    from core import vision_ops as cv2
    from vision_v2.engine import VisionV2Engine
    from vision_v2.matcher import WIDE_TEMPLATES_V2_KEY


REAL_WEAPON_LOCKER = Path(r"D:\Steam\userdata\33304713\760\remote\1752080\screenshots\20261216224843_1.jpg")
REAL_MASTERY_SKULL = Path(r"C:\Users\gasig\AppData\Local\Temp\codex-clipboard-fbe5a041-f927-473c-bf77-38010be0df92.png")


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _seed_store(store: Store) -> None:
    items = [
        {
            "id": "ID_Weapon_Mace_Uncommon",
            "en": "Iron Mace",
            "ko": "철퇴",
            "category": "Weapons",
            "rarity": "Uncommon",
            "price": 1200,
            "stack": 1,
            "tier": "",
            "quests": [],
        },
        {
            "id": "ID_Weapon_Musket_Uncommon",
            "en": "Flintlock Musket",
            "ko": "부싯돌 머스킷",
            "category": "Weapons",
            "rarity": "Uncommon",
            "price": 1600,
            "stack": 1,
            "tier": "",
            "quests": [],
        },
        {
            "id": "ID_Herb_Sage",
            "en": "Wild Sage Herb",
            "ko": "야생 세이지 약초",
            "category": "Herbal",
            "rarity": "Common",
            "price": 120,
            "stack": 10,
            "tier": "",
            "quests": [],
        },
        {
            "id": "ID_Junk_Brass",
            "en": "Tarnished Brass Cup",
            "ko": "변색된 황동 컵",
            "category": "Generic",
            "rarity": "Common",
            "price": 200,
            "stack": 5,
            "tier": "",
            "quests": [],
        },
        {
            "id": "ID_Quest_Cloth",
            "en": "Damp Rag",
            "ko": "축축한 헝겊",
            "category": "Generic",
            "rarity": "Common",
            "price": 150,
            "stack": 10,
            "tier": "",
            "quests": ["[메인] Eloise · 꼭 필요한 것들 ×5"],
        },
    ]
    with store.db:
        for it in items:
            store.db.execute(
                """INSERT OR REPLACE INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    it["id"], it["en"], it["ko"], it["ko"], it["category"],
                    it["rarity"], it["price"], it["stack"], it["tier"],
                    json.dumps(it["quests"], ensure_ascii=False),
                ),
            )
    store.invalidate_caches()


@unittest.skipUnless(HAS_OPENCV, "OpenCV + NumPy required for Weapon Locker vision tests")
class TestV100WeaponLocker(unittest.TestCase):
    def _draw_bag_icon(self, bgr, slot0_x, slot0_y):
        ox, oy = slot0_x - 13, slot0_y - 42
        for r, c in ((0, 0), (0, 1), (0, 2), (1, 1), (2, 0)):
            cv2.rectangle(bgr, (ox + c * 9, oy + r * 9), (ox + c * 9 + 7, oy + r * 9 + 7), (225, 225, 225), -1)

    def _draw_wide_weapon_slot(self, bgr, x, y, *, art_kind: str | None = None, border=(62, 118, 72)):
        w, h = 164, 80
        cv2.rectangle(bgr, (x, y), (x + w - 1, y + h - 1), border, 1)
        cv2.rectangle(bgr, (x + 1, y + 1), (x + w - 2, y + h - 2), (14, 18, 15), -1)
        if art_kind == "mace":
            cv2.line(bgr, (x + 24, y + 40), (x + 142, y + 44), (175, 165, 155), 5)
            cv2.circle(bgr, (x + 42, y + 40), 16, (205, 200, 190), -1)
        elif art_kind == "musket":
            cv2.rectangle(bgr, (x + 22, y + 36), (x + 146, y + 46), (110, 130, 185), -1)
            cv2.rectangle(bgr, (x + 28, y + 46), (x + 70, y + 58), (80, 95, 135), -1)
            # Simulated ammo readout '0/110' in bottom-right (must be masked & never treated as stack qty)
            cv2.putText(bgr, "0/110", (x + 112, y + 73), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (235, 235, 235), 1)

    def _draw_sq_slot(self, bgr, x, y, *, border=(74, 74, 74)):
        cv2.rectangle(bgr, (x, y), (x + 79, y + 79), border, 1)
        cv2.rectangle(bgr, (x + 1, y + 1), (x + 78, y + 78), (12, 12, 12), -1)

    def test_synthetic_weapon_locker_detect_learn_match_overlay_and_stock_sync(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "wl.sqlite3")
            try:
                _seed_store(store)
                bgr = np.full((1080, 1920, 3), 10, dtype=np.uint8)
                # Right-side ordinary bag (10x2 = 20 empty square slots) with landmark
                self._draw_bag_icon(bgr, 1017, 530)
                for r in range(2):
                    for c in range(10):
                        self._draw_sq_slot(bgr, 1017 + c * 84, 530 + r * 84)
                # Left-side Weapon Locker: 5 cols x 4 rows = 20 wide slots (3 maces, 2 muskets, 15 empty)
                art_map = {
                    (0, 0): "mace", (0, 1): "mace", (0, 2): "mace",
                    (1, 0): "musket", (1, 1): "musket",
                }
                for r in range(4):
                    for c in range(5):
                        self._draw_wide_weapon_slot(bgr, 50 + c * 168, 206 + r * 84, art_kind=art_map.get((r, c)))

                eng = VisionV2Engine(store)
                res1 = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False)
                self.assertEqual(res1.screen_type, "weapon_locker")
                wl_grids = [g for g in res1.grids if g.region == "weapon_locker"]
                self.assertEqual(len(wl_grids), 1)
                wl = wl_grids[0]
                self.assertEqual((wl.rows, wl.cols), (4, 5))
                self.assertEqual((wl.cell_w, wl.cell_h), (164, 80))
                occ_cells = [c for c in wl.cells if not c.empty and not c.blocked]
                self.assertEqual(len(occ_cells), 5)
                # Ammo text must NEVER be read as stack count; every weapon slot is qty=1
                for c in occ_cells:
                    self.assertEqual(c.qty, 1)

                # Learn 1 mace + 1 musket as persisted wide OpenCV templates
                by_rc = {(c.row, c.col): c for c in wl.cells}
                mace_c = by_rc[(0, 0)]
                musket_c = by_rc[(1, 0)]
                ok1, st1 = eng.library.learn_template(
                    "ID_Weapon_Mace_Uncommon",
                    bgr[mace_c.y:mace_c.y + mace_c.h, mace_c.x:mace_c.x + mace_c.w],
                    persist=True,
                )
                self.assertTrue(ok1)
                self.assertEqual(st1, "learned")
                # Duplicate check & cross-item conflict check
                ok_dup, st_dup = eng.library.learn_template(
                    "ID_Weapon_Mace_Uncommon",
                    bgr[mace_c.y:mace_c.y + mace_c.h, mace_c.x:mace_c.x + mace_c.w],
                    persist=True,
                )
                self.assertFalse(ok_dup)
                self.assertEqual(st_dup, "duplicate")
                ok_conf, st_conf = eng.library.learn_template(
                    "ID_Weapon_Musket_Uncommon",
                    bgr[mace_c.y:mace_c.y + mace_c.h, mace_c.x:mace_c.x + mace_c.w],
                    persist=True,
                )
                self.assertFalse(ok_conf)
                self.assertEqual(st_conf, "conflict_template")

                ok2, st2 = eng.library.learn_template(
                    "ID_Weapon_Musket_Uncommon",
                    bgr[musket_c.y:musket_c.y + musket_c.h, musket_c.x:musket_c.x + musket_c.w],
                    persist=True,
                )
                self.assertTrue(ok2)
                self.assertEqual(st2, "learned")
                self.assertTrue(store.get(WIDE_TEMPLATES_V2_KEY, ""))

                # Reload a fresh engine from DB and verify all 5 weapons match + overlay + stock sync!
                eng2 = VisionV2Engine(store)
                res2 = eng2.analyze_screen(bgr, evaluate_hints=True, use_cache=False)
                marks = build_slot_marks(store, res2, (0, 0, 1920, 1080), high_price=1000)
                self.assertEqual(len(marks), 5)
                self.assertTrue(all(m.region == "weapon_locker" and m.tag == "₩" for m in marks))

                acc = StashPageAccumulator("stash")
                ok_add, msg_add = acc.add_analysis(res2)
                self.assertTrue(ok_add)
                self.assertIn("무기 보관함", msg_add)
                prev = build_stock_sync_preview(store, acc.rows, place="stash", pages_merged=acc.pages)
                by_id = {c.item_id: c.observed_qty for c in prev.candidates}
                self.assertEqual(by_id.get("ID_Weapon_Mace_Uncommon"), 3)
                self.assertEqual(by_id.get("ID_Weapon_Musket_Uncommon"), 2)
            finally:
                store.db.close()

    @unittest.skipUnless(REAL_WEAPON_LOCKER.is_file(), "Local Steam Weapon Locker screenshot not present")
    def test_real_steam_weapon_locker_screenshot_regression(self):
        bgr = cv2.imdecode(np.fromfile(str(REAL_WEAPON_LOCKER), dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(bgr)
        eng = VisionV2Engine()
        res = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=True)
        self.assertEqual(res.screen_type, "weapon_locker")
        wl = next(g for g in res.grids if g.region == "weapon_locker")
        self.assertEqual((wl.rows, wl.cols), (6, 5))
        self.assertEqual(sum(1 for c in wl.cells if not c.empty and not c.blocked), 24)
        self.assertEqual(sum(1 for c in wl.cells if c.empty and not c.blocked), 6)
        bag = next(g for g in res.grids if g.region == "bag")
        self.assertEqual(len(bag.cells), 22)

        # Learn 1 mace & 1 wheel-gun and verify exact cluster matching
        by_rc = {(c.row, c.col): c for c in wl.cells}
        c_mace = by_rc[(1, 3)]
        c_wheel = by_rc[(2, 4)]
        self.assertEqual(eng.library.learn_template("MACE", bgr[c_mace.y:c_mace.y + c_mace.h, c_mace.x:c_mace.x + c_mace.w])[1], "learned")
        self.assertEqual(eng.library.learn_template("WHEEL", bgr[c_wheel.y:c_wheel.y + c_wheel.h, c_wheel.x:c_wheel.x + c_wheel.w])[1], "learned")
        res2 = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=False)
        counts: dict[str, int] = {}
        for sl in res2.identified:
            if sl.region == "weapon_locker" and sl.match.item_id:
                counts[sl.match.item_id] = counts.get(sl.match.item_id, 0) + 1
        self.assertEqual(counts.get("MACE"), 6)
        self.assertEqual(counts.get("WHEEL"), 3)


class TestV100GrowthScanAndPriority(unittest.TestCase):
    def test_dynamic_priority_adapts_to_misallocated_skills_and_excludes_combat(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "growth.sqlite3")
            try:
                prof = store.profiles.active()
                store.profiles.update(prof.profile_id, character_level=24, mastery_points=2)
                guide = GrowthGuide(store)
                # Active preset is '파밍 효율형' (Cunning focus).
                # Simulate player already maxed Discerning (5/5) AND accidentally spent 3 pts in Endurance (off-build).
                guide.set_user_skill_rank("mastery_cunning_discerning", 5)
                guide.set_user_skill_rank("mastery_phys_endurance", 3)

                plan = guide.compute_mastery_priority_plan()
                self.assertEqual(plan.off_build_points, 3)
                self.assertIn("3pt", plan.off_build_note)

                by_br = {b.branch: b for b in plan.branches}
                # Combat branches strictly excluded (AGENTS.md Rule #2)
                self.assertTrue(by_br["arms"].excluded_combat)
                self.assertIsNone(by_br["arms"].rank)
                self.assertTrue(by_br["martial"].excluded_combat)
                self.assertIsNone(by_br["martial"].rank)

                # Non-combat branches ranked 1, 2, 3
                ranks = sorted(b.rank for b in plan.branches if not b.excluded_combat)
                self.assertEqual(ranks, [1, 2, 3])
                self.assertEqual(by_br["cunning"].rank, 1)
                self.assertEqual(by_br["cunning"].invested_points, 5)
                # Completed Discerning skipped; Alternate Escape is now sub_rank #1; Tier-2 Softly Softly unlocked (5pt met)!
                cunning_by_id = {s.skill_id: s for s in by_br["cunning"].skills}
                self.assertTrue(cunning_by_id["mastery_cunning_discerning"].completed)
                self.assertIsNone(cunning_by_id["mastery_cunning_discerning"].sub_rank)
                self.assertEqual(cunning_by_id["mastery_cunning_alternate_escape"].sub_rank, 1)
                self.assertTrue(cunning_by_id["mastery_cunning_softly_softly"].prereq_met)
                # Physiology: off-build 3pt counted in branch invested_points; Iron Spine ranks #1
                self.assertEqual(by_br["physiology"].invested_points, 3)
                self.assertEqual(by_br["physiology"].top_skill.skill_id, "mastery_phys_iron_spine")

                # JSON serialization works cleanly
                js = mastery_plan_to_dict(plan)
                self.assertEqual(len(js["branches"]), 5)
            finally:
                store.db.close()

    def test_scan_ability_profession_skull_and_branch_via_ocr_boxes(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "scan.sqlite3")
            try:
                # 1. Abilities screen scan updates level & character
                ab_boxes = [
                    {"text": "능력", "x": 660, "y": 28, "w": 45, "h": 20},
                    {"text": "가브리엘", "x": 220, "y": 220, "w": 90, "h": 28},
                    {"text": "Lv. 26", "x": 220, "y": 260, "w": 65, "h": 24},
                    {"text": "패시브 능력", "x": 220, "y": 360, "w": 120, "h": 22},
                ]
                res_ab = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=ab_boxes)
                self.assertEqual(res_ab.screen_kind, "ability")
                self.assertEqual(res_ab.scanned_level, 26)
                self.assertEqual(store.profiles.active().character_level, 26)

                # 2. Professions screen scan persists to HA_professions + HA_UserProfile
                pr_boxes = [
                    {"text": "직업", "x": 980, "y": 28, "w": 45, "h": 20},
                    {"text": "채집 직업", "x": 180, "y": 190, "w": 90, "h": 22},
                    {"text": "스캐빈저", "x": 180, "y": 240, "w": 85, "h": 24},
                    {"text": "85 / 300", "x": 300, "y": 242, "w": 72, "h": 20},
                    {"text": "제작 직업", "x": 180, "y": 340, "w": 90, "h": 22},
                    {"text": "장비 제작자", "x": 180, "y": 390, "w": 110, "h": 24},
                    {"text": "Lv.42", "x": 310, "y": 392, "w": 55, "h": 20},
                ]
                res_pr = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=pr_boxes)
                self.assertEqual(res_pr.screen_kind, "profession")
                self.assertEqual(dict(res_pr.scanned_professions), {"scavenger": 85, "outfitter": 42})
                self.assertEqual(store.profiles.active().primary_profession, "scavenger")
                self.assertEqual(store.profiles.active().primary_prof_level, 85)

                # 3. Mastery Skull overview scan detects all 5 boxes + remaining points
                sk_boxes = [
                    {"text": "기교", "x": 1004, "y": 184, "w": 48, "h": 25},
                    {"text": "신체", "x": 1050, "y": 322, "w": 46, "h": 25},
                    {"text": "생존", "x": 1082, "y": 474, "w": 48, "h": 24},
                    {"text": "근접 전투", "x": 715, "y": 598, "w": 109, "h": 25},
                    {"text": "총기술", "x": 1127, "y": 718, "w": 75, "h": 25},
                    {"text": "숙련 포인트", "x": 1553, "y": 656, "w": 115, "h": 18},
                    {"text": "3", "x": 1610, "y": 700, "w": 24, "h": 36},
                ]
                res_sk = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=sk_boxes)
                self.assertEqual(res_sk.screen_kind, "mastery_overview")
                self.assertEqual(res_sk.remaining_points, 3)
                self.assertEqual(len(res_sk.branch_boxes), 5)
                self.assertEqual(store.profiles.active().mastery_points, 3)

                # 4. Mastery branch sub-tree scan updates observed X/Y rank
                br_boxes = [
                    {"text": "기교", "x": 200, "y": 120, "w": 50, "h": 26},
                    {"text": "숙련 티어 1", "x": 200, "y": 170, "w": 90, "h": 20},
                    {"text": "안목", "x": 400, "y": 260, "w": 48, "h": 22},
                    {"text": "2/5", "x": 408, "y": 290, "w": 36, "h": 18},
                ]
                res_br = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=br_boxes)
                self.assertEqual(res_br.screen_kind, "mastery_branch")
                self.assertEqual(res_br.detected_branch, "cunning")
                self.assertEqual(res_br.scanned_skill_ranks.get("mastery_cunning_discerning"), 2)
                self.assertEqual(GrowthGuide(store).user_skill_ranks().get("mastery_cunning_discerning"), 2)

                # 5. Overlay window show/hover/hide smoke test (when Tcl/Tk runtime is present)
                try:
                    root = tk.Tk()
                except tk.TclError:
                    root = None
                if root is not None:
                    root.withdraw()
                    try:
                        win = GrowthScanOverlayWindow(root)
                        win.show(res_sk, (0, 0, 1920, 1080))
                        self.assertTrue(win.visible)
                        win.update_hover_cursor((1020, 196))
                        self.assertEqual(win._hover_branch, "cunning")
                        win.hide()
                        self.assertFalse(win.visible)
                        win.destroy()
                    finally:
                        root.destroy()
            finally:
                store.db.close()

    @unittest.skipUnless(HAS_OPENCV and REAL_MASTERY_SKULL.is_file(), "Real Mastery Skull PNG not present")
    def test_real_mastery_skull_screenshot_boxes_and_zero_points(self):
        bgr = cv2.imdecode(np.fromfile(str(REAL_MASTERY_SKULL), dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(bgr)
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "real_skull.sqlite3")
            try:
                res = scan_growth_screen_bgr(bgr, store, persist_scan=True)
                self.assertEqual(res.screen_kind, "mastery_overview")
                self.assertEqual(res.remaining_points, 0)
                self.assertEqual(set(res.branch_boxes.keys()), {"cunning", "physiology", "survival", "arms", "martial"})
                self.assertIn("다음 포인트", res.plan.point_status_label)
            finally:
                store.db.close()


class TestV100Sprint4EconomyAndAPI(unittest.TestCase):
    def test_trader_quotes_value_per_slot_profession_protection_and_rest_api(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "s4.sqlite3", check_same_thread=False)
            try:
                _seed_store(store)
                store.put("ID_Herb_Sage", "stash", 10)
                store.put("ID_Herb_Sage", "bag", 0)
                store.put("ID_Junk_Brass", "stash", 5)
                store.put("ID_Junk_Brass", "bag", 0)
                store.put("ID_Quest_Cloth", "stash", 1)
                store.put("ID_Quest_Cloth", "bag", 0)
                store.planner.set_state("[메인] Eloise · 꼭 필요한 것들", "in_progress")

                server = create_local_api_server(store, host="127.0.0.1", port=0)
                port = server.server_address[1]
                th = threading.Thread(target=server.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    # 1. Version check
                    st, h = _http_json(f"{base}/api/health")
                    self.assertEqual(st, 200)
                    self.assertEqual(h["version"], APP_VERSION)

                    # 2. Record trader quote exceeding high_price -> promotes Brass Cup to valuable & updates 동/칸
                    st, qres = _http_json(
                        f"{base}/api/economy/quotes",
                        "POST",
                        {"item_id": "ID_Junk_Brass", "trader": "루이", "price": 1250},
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(qres["item"]["best_trader"], "루이")
                    self.assertEqual(qres["item"]["best_trader_price"], 1250)
                    self.assertEqual(qres["item"]["value_per_slot"], 6250)  # 1250 * stack 5
                    self.assertEqual(qres["item"]["decision"]["kind"], "valuable")

                    # Even a massive trader quote NEVER overrides an active quest Q! shortage
                    _http_json(
                        f"{base}/api/economy/quotes",
                        "POST",
                        {"item_id": "ID_Quest_Cloth", "trader": "루이", "price": 9999},
                    )
                    dec_q = evaluate_item(store, "ID_Quest_Cloth", high_price=1000)
                    self.assertEqual(dec_q.kind, "essential")
                    self.assertIn("Q!", dec_q.badge)
                    self.assertEqual(dec_q.best_trader, "루이")

                    # 3. Save Naturalist profession -> Sage Herb flagged as profession material
                    st, pres = _http_json(
                        f"{base}/api/professions",
                        "POST",
                        {"name": "naturalist", "level": 90},
                    )
                    self.assertEqual(st, 200)
                    dec_h0 = evaluate_item(store, "ID_Herb_Sage")
                    self.assertTrue(dec_h0.profession_material)
                    self.assertIn("박물학자", dec_h0.profession_note)
                    # With opt-in protection OFF, Sage Herb is still cleanable
                    plan0 = plan_stash_cleanup(store, capacity=10, target_free=9)
                    self.assertIn("ID_Herb_Sage", [c.item_id for c in plan0.all_candidates])

                    # Enable opt-in profession material protection via API -> protected in recommendation & cleanup!
                    st, sres = _http_json(
                        f"{base}/api/settings/overlay",
                        "POST",
                        {"protect_prof_mats": True, "onboarding_dismissed": True},
                    )
                    self.assertEqual(st, 200)
                    self.assertTrue(sres["settings"]["protect_prof_mats"])
                    self.assertTrue(sres["settings"]["onboarding_dismissed"])

                    dec_h1 = evaluate_item(store, "ID_Herb_Sage")
                    self.assertEqual(dec_h1.kind, "essential")
                    self.assertTrue(dec_h1.do_not_dispose)
                    plan1 = plan_stash_cleanup(store, capacity=10, target_free=9)
                    self.assertNotIn("ID_Herb_Sage", [c.item_id for c in plan1.all_candidates])
                    self.assertIn("ID_Herb_Sage", [p.item_id for p in plan1.protected_items])

                    # 4. Mastery priority plan endpoint
                    st, mp = _http_json(f"{base}/api/growth/mastery-plan")
                    self.assertEqual(st, 200)
                    self.assertEqual(len(mp["branches"]), 5)
                    self.assertIn("박물학자", mp["profession_synergy_note"])
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
