"""v1.0.2 regression tests:
  1. Weapon Locker wide (164x80 = 52480-byte) hover patch streaming fix in hover_ocr.py
     + E2E real Steam screenshot hover learning -> clean Weapon Locker match & stock sync.
  2. Unified '[' Character Growth Sync across all 4 tabs:
     - Abilities ('능력'): all 6 Living characters (fixes KeyError on non-Gabriel & 'label_ko'),
       character-specific & profession-specific non-combat priority guide + Prestige cross-ability priority.
     - Mastery Branch Sub-Tree ('숙련' 세부): real Steam screenshot 20261216235006_1.jpg
       ('생존' + '함정 탐지' + right-panel '숙련 포인트 3') & right-bottom non-overlapping overlay placement.
     - XP ('경험치'): level, current/next XP bar, XP %, Prestige level synced via '[' & REST API.
     - Professions ('직업'): 2-slot Gathering+Crafting sync with exact Korean patch names
       ('수집가', '박물학자', '보존가', '복식 제작자', '장인', '야금술사', '총기 장인' without '총기 장인'->'장인' collision).
  3. Migration v6 non-destructive catalog refresh (preserves all personal tables & user ranks).
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import threading
import tkinter as tk
import unittest
from urllib.request import Request, urlopen

from auto_stock_sync import StashPageAccumulator, build_stock_sync_preview
from core.api_service import APP_VERSION
from economy import Economy
from growth import GrowthGuide, scan_growth_screen_bgr
from growth_scan_overlay import GrowthScanOverlayWindow
from growth_seed import LIVING_CHARACTERS
from hover_ocr import HoverOCR
from local_api import create_local_api_server
from migrations import check_integrity
from store import Store
from vision_v2 import HAS_OPENCV

if HAS_OPENCV:
    import cv2
    import numpy as np
    from hover_target import Sample, capture_box
    from vision_v2.engine import VisionV2Engine
    from vision_v2.hover_bridge import OpenCVHoverWorker
    from vision_v2.matcher import WIDE_TEMPLATES_V2_KEY


STEAM_DIR = Path(r"D:\Steam\userdata\33304713\760\remote\1752080\screenshots")
REAL_WL_CLEAN = STEAM_DIR / "20261216224843_1.jpg"
REAL_WL_HOVER_LION = STEAM_DIR / "20261216235559_1.jpg"
REAL_WL_HOVER_BOLANG = STEAM_DIR / "20261216235657_1.jpg"
REAL_SURV_SUBTREE = STEAM_DIR / "20261216235006_1.jpg"


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class _DummyProc:
    def __init__(self, payload: dict, raw_bytes: bytes):
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self.stdout = io.BytesIO(line + raw_bytes)
        self.stdin = io.BytesIO()
        self.stderr = io.BytesIO()
        self.returncode = 0

    def kill(self):
        self.returncode = 1

    def poll(self):
        return None


class TestV102WeaponLockerHoverStreaming(unittest.TestCase):
    def test_hover_worker_accepts_164x80_wide_patch_and_rejects_invalid_size(self):
        """Regression test for hover_ocr.py:375 wide weapon patch_bytes validation."""
        w = HoverOCR(want_patch=True)
        wide_bytes = bytes([42]) * (4 * 164 * 80)
        hdr = {
            "ok": True,
            "stage": "ok",
            "title_lines": ["리온"],
            "slot": [50, 206, 164, 80],
            "patch_bytes": len(wide_bytes),
        }
        w._process = _DummyProc(hdr, wide_bytes)
        w._reap = lambda: None
        data, _pix, patch_bgra, _frm = w._exchange({"region": [0, 0, 1920, 1080], "cursor": [132, 246]})
        self.assertTrue(data["ok"])
        self.assertEqual(len(patch_bgra), 4 * 164 * 80)
        self.assertEqual(data["slot"], [50, 206, 164, 80])

        # Standard 80x80 square patch continues to work
        sq_bytes = bytes([17]) * (4 * 80 * 80)
        hdr_sq = {
            "ok": True,
            "stage": "ok",
            "title_lines": ["축축한 헝겊"],
            "slot": [100, 200, 80, 80],
            "patch_bytes": len(sq_bytes),
        }
        w._process = _DummyProc(hdr_sq, sq_bytes)
        data_sq, _pix, patch_sq, _frm = w._exchange({"region": [0, 0, 1920, 1080], "cursor": [140, 240]})
        self.assertTrue(data_sq["ok"])
        self.assertEqual(len(patch_sq), 4 * 80 * 80)

        # Corrupted / unexpected byte count is still rejected cleanly
        bad_hdr = {
            "ok": True,
            "stage": "ok",
            "title_lines": ["bad"],
            "slot": [0, 0, 10, 10],
            "patch_bytes": 1234,
        }
        w._process = _DummyProc(bad_hdr, bytes(1234))
        with self.assertRaises(RuntimeError):
            w._exchange({"region": [0, 0, 1920, 1080], "cursor": [10, 10]})

    @unittest.skipUnless(
        HAS_OPENCV and REAL_WL_CLEAN.is_file() and REAL_WL_HOVER_LION.is_file() and REAL_WL_HOVER_BOLANG.is_file(),
        "Real Steam Weapon Locker hover screenshots not present locally",
    )
    def test_real_steam_weapon_hover_learn_then_match_and_sync(self):
        """E2E regression on user's actual Steam Weapon Locker screenshots (리온 + 볼랑)."""
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "wl_real.sqlite3")
            try:
                with store.db:
                    store.db.execute(
                        """INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                           VALUES('ID_Weap_Rifle_Epic01', 'Lion', '리온', '리온', 'Weapons', 'Epic', 2400, 1, '', '[]', 1)"""
                    )
                    store.db.execute(
                        """INSERT INTO items(id, en, ko, base_ko, category, rarity, price, stack, tier, quests, active)
                           VALUES('ID_Weap_Rifle_Uncommon02', 'Volant', '볼랑', '볼랑', 'Weapons', 'Uncommon', 900, 1, '', '[]', 1)"""
                    )
                store.invalidate_caches()

                img_clean = cv2.imdecode(np.fromfile(str(REAL_WL_CLEAN), dtype=np.uint8), cv2.IMREAD_COLOR)

                # Run FULL real PowerShell HoverOCR -> OpenCVHoverWorker -> learn_confirmed on real Steam hover shots!
                worker = OpenCVHoverWorker(store, read_bag=False)
                try:
                    s1 = Sample(0, (0, 0, 1920, 1080), (132, 246))
                    lines1, _sig1, slot1 = worker.read(
                        capture_box(s1, retry=False), hwnd=0, point=s1.point, retry=False, path=REAL_WL_HOVER_LION
                    )
                    self.assertEqual((slot1[2], slot1[3]), (164, 80))
                    self.assertTrue(any("리온" in ln for ln in lines1))
                    ok1, st1 = worker.learn_confirmed("ID_Weap_Rifle_Epic01")
                    self.assertEqual((ok1, st1), (True, "learned"))

                    s2 = Sample(0, (0, 0, 1920, 1080), (132, 498))
                    lines2, _sig2, slot2 = worker.read(
                        capture_box(s2, retry=False), hwnd=0, point=s2.point, retry=False, path=REAL_WL_HOVER_BOLANG
                    )
                    self.assertEqual((slot2[2], slot2[3]), (164, 80))
                    self.assertTrue(any("볼랑" in ln for ln in lines2))
                    ok2, st2 = worker.learn_confirmed("ID_Weap_Rifle_Uncommon02")
                    self.assertEqual((ok2, st2), (True, "learned"))
                finally:
                    worker.close()
                self.assertTrue(store.get(WIDE_TEMPLATES_V2_KEY, ""))

                # Fresh engine loads persisted wide templates and matches clean Weapon Locker cleanly
                eng = VisionV2Engine(store)
                res = eng.analyze_screen(img_clean, evaluate_hints=False, use_cache=False)
                self.assertEqual(res.screen_type, "weapon_locker")
                acc = StashPageAccumulator("stash")
                ok_add, _ = acc.add_analysis(res)
                self.assertTrue(ok_add)
                prev = build_stock_sync_preview(store, acc.rows, place="stash", pages_merged=acc.pages)
                by_id = {c.item_id: c.observed_qty for c in prev.candidates}
                self.assertEqual(by_id.get("ID_Weap_Rifle_Epic01"), 1)
                self.assertEqual(by_id.get("ID_Weap_Rifle_Uncommon02"), 3)
            finally:
                store.db.close()


class TestV102GrowthXpTwoProfessionsAndAbilities(unittest.TestCase):
    def test_korean_patch_2_professions_sync_and_gunsmith_artificer_collision_guard(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "prof2.sqlite3")
            try:
                # Official Korean patch names: 수집가 (Scavenger) + 복식 제작자 (Outfitter)
                boxes = [
                    {"text": "직업", "x": 1013, "y": 28, "w": 36, "h": 20},
                    {"text": "채집 직업", "x": 180, "y": 190, "w": 90, "h": 22},
                    {"text": "수집가", "x": 180, "y": 240, "w": 75, "h": 24},
                    {"text": "85 / 300", "x": 300, "y": 242, "w": 76, "h": 20},
                    {"text": "제작 직업", "x": 180, "y": 340, "w": 90, "h": 22},
                    {"text": "복식 제작자", "x": 180, "y": 390, "w": 115, "h": 24},
                    {"text": "Lv. 60", "x": 320, "y": 392, "w": 60, "h": 20},
                ]
                res = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=boxes)
                self.assertEqual(res.screen_kind, "profession")
                self.assertEqual(dict(res.scanned_professions), {"scavenger": 85, "outfitter": 60})
                prof = store.profiles.active()
                self.assertEqual((prof.primary_profession, prof.primary_prof_level), ("scavenger", 85))
                self.assertEqual((prof.secondary_profession, prof.secondary_prof_level), ("outfitter", 60))

                # Ensure '총기 장인' NEVER triggers false '장인' (artificer) match!
                boxes_gun = [
                    {"text": "직업", "x": 1013, "y": 28, "w": 36, "h": 20},
                    {"text": "보존가", "x": 180, "y": 240, "w": 75, "h": 24},
                    {"text": "120 / 300", "x": 300, "y": 242, "w": 82, "h": 20},
                    {"text": "총기 장인", "x": 180, "y": 390, "w": 95, "h": 24},
                    {"text": "75 / 300", "x": 300, "y": 392, "w": 76, "h": 20},
                ]
                res2 = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=boxes_gun)
                self.assertEqual(res2.screen_kind, "profession")
                self.assertEqual(dict(res2.scanned_professions), {"conservator": 120, "gunsmith": 75})
                self.assertNotIn("artificer", dict(res2.scanned_professions))
                prof2 = store.profiles.active()
                self.assertEqual(prof2.primary_profession, "conservator")
                self.assertEqual(prof2.secondary_profession, "gunsmith")
                econ = Economy(store)
                self.assertEqual(
                    {r["name"].lower(): int(r["level"]) for r in econ.professions()},
                    {"conservator": 120, "gunsmith": 75},
                )
            finally:
                store.db.close()

    def test_xp_tab_scan_persists_level_xp_bar_and_prestige_without_ability_hijack(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "xp.sqlite3")
            try:
                xp_boxes = [
                    {"text": "경험치", "x": 892, "y": 28, "w": 56, "h": 20},
                    {"text": "경험치 진행도", "x": 220, "y": 190, "w": 130, "h": 24},
                    {"text": "레벨 28", "x": 220, "y": 240, "w": 80, "h": 26},
                    {"text": "14,200 / 20,000", "x": 220, "y": 280, "w": 150, "h": 22},
                    {"text": "프레스티지 1", "x": 220, "y": 340, "w": 110, "h": 22},
                ]
                res = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=xp_boxes)
                self.assertEqual(res.screen_kind, "xp")
                self.assertEqual(res.scanned_level, 28)
                self.assertEqual(store.profiles.active().character_level, 28)
                snap = GrowthGuide(store).get_xp_snapshot()
                self.assertEqual(snap["level"], 28)
                self.assertEqual(snap["current_xp"], 14200)
                self.assertEqual(snap["next_xp"], 20000)
                self.assertAlmostEqual(snap["xp_pct"], 71.0, places=1)
                self.assertEqual(snap["prestige_level"], 1)
                self.assertEqual(snap["next_milestone"]["level"], 45)
            finally:
                store.db.close()

    def test_ability_scan_all_6_living_characters_and_character_profession_guides(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "ab.sqlite3")
            try:
                # Regression test: scanning non-Gabriel Living ('에바') on an 'other' profile must NOT raise KeyError
                p_other = store.profiles.create("미정 캐릭터", "other", 1, activate=True)
                ab_boxes = [
                    {"text": "능력", "x": 660, "y": 28, "w": 45, "h": 20},
                    {"text": "에바", "x": 220, "y": 210, "w": 60, "h": 26},
                    {"text": "Lv. 7", "x": 220, "y": 250, "w": 60, "h": 22},
                    {"text": "패시브 · Marathon", "x": 220, "y": 330, "w": 160, "h": 22},
                ]
                res = scan_growth_screen_bgr(None, store, persist_scan=True, ocr_boxes_override=ab_boxes)
                self.assertEqual(res.screen_kind, "ability")
                self.assertEqual(res.scanned_character_key, "eva")
                updated = store.profiles.get(p_other.profile_id)
                self.assertEqual(updated.character_key, "eva")
                self.assertEqual(updated.character_level, 7)

                # Every single one of the 6 Living characters returns a complete non-combat guide
                guide = GrowthGuide(store)
                Economy(store).set_equipped_professions([("scavenger", 80), ("outfitter", 50)])
                for ch in LIVING_CHARACTERS:
                    store.profiles.update(p_other.profile_id, character_key=ch["character_key"], character_level=12)
                    ag = guide.ability_and_profession_guide(p_other.profile_id)
                    self.assertEqual(ag["character_key"], ch["character_key"])
                    self.assertEqual(len(ag["unlocks"]), 3)
                    self.assertTrue(all(u["unlocked"] for u in ag["unlocks"]))
                    self.assertGreaterEqual(len(ag["recommended_prof_pairs"]), 2)
                    self.assertTrue(ag["prestige_cross_passive"])
                    self.assertTrue(ag["prestige_cross_tactical"])
                    self.assertEqual(len(ag["equipped_profession_tips"]), 2)
            finally:
                store.db.close()

    @unittest.skipUnless(HAS_OPENCV and REAL_SURV_SUBTREE.is_file(), "Real Steam Survival sub-tree screenshot not present")
    def test_real_steam_mastery_subtree_reads_survival_and_3_points(self):
        bgr = cv2.imdecode(np.fromfile(str(REAL_SURV_SUBTREE), dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(bgr)
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "surv_sub.sqlite3")
            try:
                res = scan_growth_screen_bgr(bgr, store, persist_scan=True)
                self.assertEqual(res.screen_kind, "mastery_branch")
                self.assertEqual(res.detected_branch, "survival")
                self.assertEqual(res.remaining_points, 3)
                self.assertEqual(store.profiles.active().mastery_points, 3)
                self.assertIn("mastery_surv_detect_trap", res.node_boxes)

                # Smoke test branch overlay renders cleanly without error
                root = tk.Tk()
                root.withdraw()
                try:
                    win = GrowthScanOverlayWindow(root)
                    win.show(res, (0, 0, 1920, 1080))
                    self.assertTrue(win.visible)
                    win.hide()
                    win.destroy()
                finally:
                    root.destroy()
            finally:
                store.db.close()

    def test_rest_api_v102_xp_two_professions_and_ability_guide(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "api102.sqlite3", check_same_thread=False)
            try:
                server = create_local_api_server(store, host="127.0.0.1", port=0)
                port = server.server_address[1]
                th = threading.Thread(target=server.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    st, h = _http_json(f"{base}/api/health")
                    self.assertEqual(st, 200)
                    self.assertEqual(h["version"], "1.0.2")
                    self.assertEqual(APP_VERSION, "1.0.2")

                    # Save 2 professions simultaneously via POST /api/professions
                    st, pr = _http_json(
                        f"{base}/api/professions",
                        "POST",
                        {
                            "professions": [
                                {"name": "outfitter", "level": 55},
                                {"name": "scavenger", "level": 90},
                            ]
                        },
                    )
                    self.assertEqual(st, 200)
                    g = pr["growth"]
                    # Gathering ordered first in profile slots
                    self.assertEqual(g["profile"]["primary_profession"], "scavenger")
                    self.assertEqual(g["profile"]["secondary_profession"], "outfitter")
                    self.assertEqual(len(g["professions"]), 2)
                    self.assertIn("ability_guide", g)
                    self.assertTrue(g["ability_guide"]["recommended_prof_pairs"][0]["matches_current"])

                    # Save XP + Prestige via POST /api/growth/xp
                    st, xr = _http_json(
                        f"{base}/api/growth/xp",
                        "POST",
                        {"level": 33, "current_xp": 8000, "next_xp": 16000, "prestige_level": 2},
                    )
                    self.assertEqual(st, 200)
                    xp = xr["growth"]["xp_snapshot"]
                    self.assertEqual(xp["level"], 33)
                    self.assertAlmostEqual(xp["xp_pct"], 50.0, places=1)
                    self.assertEqual(xp["prestige_level"], 2)
                finally:
                    server.shutdown()
                    server.server_close()
            finally:
                store.db.close()

    def test_migration_v6_preserves_user_data_and_updates_korean_catalog(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "mig6.sqlite3"
            s1 = Store(db_path)
            guide1 = GrowthGuide(s1)
            guide1.set_user_skill_rank("mastery_cunning_discerning", 4)
            s1.put("ID_Test", "stash", 12)
            # Simulate an older v5 DB before v6 migration
            with s1.db:
                s1.db.execute("UPDATE HA_Skill SET name_ko='비상 탈출구 (Alternate Escape)' WHERE skill_id='mastery_cunning_alternate_escape'")
                s1.db.execute("DELETE FROM HA_SchemaMigration WHERE version >= 6")
            s1.db.close()

            s2 = Store(db_path)
            try:
                ok, detail = check_integrity(s2.db)
                self.assertTrue(ok, detail)
                # Catalog refreshed to exact Korean patch name + Tier 2 Detect Trap max_rank=5
                alt = s2.db.execute("SELECT name_ko FROM HA_Skill WHERE skill_id='mastery_cunning_alternate_escape'").fetchone()
                self.assertIn("대체 탈출로", alt["name_ko"])
                trap = s2.db.execute("SELECT tier, max_rank FROM HA_Skill WHERE skill_id='mastery_surv_detect_trap'").fetchone()
                self.assertEqual((trap["tier"], trap["max_rank"]), (2, 5))
                # User skill rank & stash stock 100% preserved!
                self.assertEqual(GrowthGuide(s2).user_skill_ranks().get("mastery_cunning_discerning"), 4)
                self.assertEqual(s2.db.execute("SELECT owned_qty FROM HA_StashInventory WHERE item_id='ID_Test'").fetchone()[0], 12)
            finally:
                s2.db.close()


if __name__ == "__main__":
    unittest.main()
