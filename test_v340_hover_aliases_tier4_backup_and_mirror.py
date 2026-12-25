"""v3.3.0 Comprehensive Test Suite:
  1. Real-Gameplay Hover OCR Noise Stripping & Aliases (`tooltip_icons.py`)
     - Leading '!' / '|', trailing '1' / 'I' / '|' / ']' (without breaking '납골당 I'),
       Korean possessive '의' ('숫양의 뿔' -> '숫양 뿔'), '!' + zero-split ('! 조잡한 0법풀' -> '조잡한 앰풀'),
       and curated live OCR preview aliases ('화려한 은피1' -> '화려한 은패', '마대 잡당' -> '마대 잡낭', etc.).
  2. Mastery Rapid-Click Monotonic Rank Guard & Fade Points Fallback (`games/hunger/growth_ocr.py`)
  3. Mastery Tier IV ~ VIII Official Seed Catalog, Roadmap & Scrolled Dynamic Recognition
  4. Cross-PC Personal Data 1-Click JSON Backup & Restore (`core/profile_backup.py` & `/api/backup/*`)
  5. Secondary-Monitor 2D Inventory Grid Mirror Board (`core/inventory_mirror.py` & `/api/mirror/*`)
  6. Post-Raid Live `F4` Bag Triage Summary & Cosmetic Ingredient Protection (`core/triage.py`)
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from core.api_service import AssistantAPIService
from core.inventory_mirror import SHARED_INVENTORY_MIRROR, SharedInventoryMirror
from core.mastery_roadmap import build_full_mastery_roadmap
from core.profile_backup import BACKUP_SCHEMA_ID, export_personal_backup, import_personal_backup
from core.triage import build_post_raid_triage, summarize_live_bag_triage
from games.hunger.growth_ocr import _scan_mastery_tile_grid_dynamic, scan_growth_screen_bgr
from growth import GrowthGuide
from store import Store
from tooltip_icons import TOOLTIPS, resolve_hover


def _draw_test_tile(frame: np.ndarray, x: int, y: int, size: int = 96, *, maxed_gold: bool = False) -> None:
    border = (45, 195, 235) if maxed_gold else (95, 95, 95)
    inner = (35, 110, 140) if maxed_gold else (42, 42, 42)
    frame[y : y + size, x : x + size] = inner
    bw = 6
    frame[y : y + bw, x : x + size] = border
    frame[y + size - bw : y + size, x : x + size] = border
    frame[y : y + size, x : x + bw] = border
    frame[y : y + size, x + size - bw : x + size] = border


class TestV330Features(unittest.TestCase):
    def test_hover_edge_noise_possessive_and_live_ocr_aliases(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        art = bytes([15, 22, 19, 31, 27] * 15)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,price,quests) VALUES(?,?,?,'',500,'[]')",
                [
                    ("ID_Map_M01_Dungeon_01a", "납골당 I", "Undercroft I"),
                    ("ID_Key_U_Undercroft", "납골당 열쇠", "Undercroft Key"),
                    ("ID_Spice_01_SourGarlic", "시큼한 마늘", "Sour Garlic"),
                    ("ID_Epic_FancySilverPlaque", "화려한 은패", "Fancy Silver Plaque"),
                    ("ID_BackBag_Uncommon01", "마대 잡낭", "Burlap Haversack"),
                    ("ID_Uncommon_RamsHorn", "숫양 뿔", "Ram's Horn"),
                    ("ID_Trophy_Shambler", "비틀거리는 자의 손", "Shambler Hand"),
                    ("ID_Tools_Common_Repair01", "녹슨 집게", "Rusty Tongs"),
                    ("ID_Med_Ampoule_Common", "조잡한 앰풀", "Crude Ampoule"),
                    ("ID_HipBag_Uncommon02", "타작 바구니", "Threshing Basket"),
                    ("ID_Trophy_Bloat", "부푼 자의 척추", "Bloat Spine"),
                    ("ID_Food_Uncommon04", "신선한 바게트", "Fresh Baguette"),
                ],
            )

        # Genuine Roman numeral item & pipe-stripped exact item
        self.assertEqual(resolve_hover(store, art, ["납골당 I"]), ("ID_Map_M01_Dungeon_01a", ""))
        pipe_art = bytes([18, 29, 41, 14, 23] * 15)
        self.assertEqual(resolve_hover(store, pipe_art, ["부푼 자의 척추 |"]), ("ID_Trophy_Bloat", ""))

        # Leading '!' + trailing '1' / 'I' + possessive '의' + live OCR aliases (all preview-only 'spelling')
        cases = [
            (["! 시큼한 마늘"], "ID_Spice_01_SourGarlic"),
            (["납골당 열쇠 1"], "ID_Key_U_Undercroft"),
            (["타작 바구니 1"], "ID_HipBag_Uncommon02"),
            (["신선한바게트 I"], "ID_Food_Uncommon04"),
            (["화려한 은피1"], "ID_Epic_FancySilverPlaque"),
            (["마대 잡당"], "ID_BackBag_Uncommon01"),
            (["숫양의 뿔"], "ID_Uncommon_RamsHorn"),
            (["비를거리는 자의 손"], "ID_Trophy_Shambler"),
            (["슨집게"], "ID_Tools_Common_Repair01"),
            (["! 조잡한 0법풀"], "ID_Med_Ampoule_Common"),
        ]
        other_art = bytes([40, 12, 33, 18, 25] * 15)
        for lines, expected_id in cases:
            iid, reason = resolve_hover(store, other_art, lines)
            self.assertEqual((iid, reason), (expected_id, "spelling"), f"failed on {lines!r}")
        # Preview-only spelling matches never overwrite other_art in TOOLTIPS
        self.assertNotIn(other_art.hex(), store.get(TOOLTIPS, ""))

    def test_mastery_monotonic_click_guard_and_fallback_points(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        guide = GrowthGuide(store)
        guide.set_user_skill_rank("mastery_cunning_discerning", 5)

        boxes = [
            {"text": "기교", "x": 80, "y": 130, "w": 60, "h": 30},
            {"text": "숙련 포인트", "x": 1400, "y": 240, "w": 120, "h": 28},
            {"text": "안목", "x": 420, "y": 260, "w": 60, "h": 26},
            {"text": "2/5", "x": 450, "y": 290, "w": 40, "h": 24},
        ]
        # Auto-click rescan with monotonic_ranks=True & missing points_hint must NOT downgrade 5 -> 2 and keeps fallback 7pt
        res_mono = scan_growth_screen_bgr(
            None,
            store,
            persist_scan=True,
            ocr_boxes_override=boxes,
            monotonic_ranks=True,
            fallback_points=7,
        )
        self.assertEqual(res_mono.screen_kind, "mastery_branch")
        self.assertEqual(res_mono.scanned_skill_ranks["mastery_cunning_discerning"], 5)
        self.assertEqual(guide.user_skill_ranks()["mastery_cunning_discerning"], 5)
        self.assertEqual(res_mono.remaining_points, 7)

        # Manual '[' scan (monotonic_ranks=False) allows downward overwrite after a reset
        res_manual = scan_growth_screen_bgr(
            None,
            store,
            persist_scan=True,
            ocr_boxes_override=boxes,
            monotonic_ranks=False,
        )
        self.assertEqual(res_manual.scanned_skill_ranks["mastery_cunning_discerning"], 2)
        self.assertEqual(guide.user_skill_ranks()["mastery_cunning_discerning"], 2)

    def test_tier4_to_8_mastery_catalog_roadmap_and_scrolled_capstone_scan(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        guide = GrowthGuide(store)
        skills = {s["skill_id"]: s for s in guide.list_skills("mastery") if int(s["allocatable"])}
        self.assertGreaterEqual(len(skills), 65)
        for sid, exp_tier in (
            ("mastery_cunning_lockpick", 4),
            ("mastery_cunning_goldfingers", 5),
            ("mastery_cunning_improved_smell", 6),
            ("mastery_cunning_master_gatherer", 7),
            ("mastery_cunning_arms_dealer", 8),
            ("mastery_phys_oxygenation", 4),
            ("mastery_phys_pumping_blood", 5),
            ("mastery_phys_steady_landing", 6),
            ("mastery_phys_clever_packing", 7),
            ("mastery_phys_tank", 8),
            ("mastery_surv_operation", 4),
            ("mastery_surv_anastasis", 5),
            ("mastery_surv_break_mechanism", 6),
            ("mastery_surv_full_recovery", 7),
            ("mastery_surv_second_chance", 8),
        ):
            self.assertIn(sid, skills)
            self.assertEqual(int(skills[sid]["tier"]), exp_tier)

        roadmap = build_full_mastery_roadmap(store, remaining_points_override=12)
        self.assertGreaterEqual(len(roadmap.stages), 10)
        self.assertGreaterEqual(len(roadmap.surplus_recommendations), 5)

        # Scrolled Tier VII-VIII Physiology frame: single-tile Tier VIII row maps unambiguously to 'mastery_phys_tank'
        frame = np.full((1080, 1920, 3), 18, dtype=np.uint8)
        _draw_test_tile(frame, 480, 260, 96, maxed_gold=False)
        _draw_test_tile(frame, 680, 260, 96, maxed_gold=False)
        _draw_test_tile(frame, 580, 520, 96, maxed_gold=True)  # Single Tier VIII Capstone tile!
        scrolled_boxes = [
            {"text": "VII", "x": 110, "y": 295, "w": 36, "h": 28},
            {"text": "VIII", "x": 110, "y": 555, "w": 42, "h": 28},
        ]
        nboxes, ranks, _hov = _scan_mastery_tile_grid_dynamic(
            frame,
            "physiology",
            list(skills.values()),
            scrolled_boxes,
            "VII VIII",
            allow_badge_ocr=False,
        )
        self.assertIn("mastery_phys_tank", nboxes)
        self.assertEqual(ranks.get("mastery_phys_tank"), 1)

    def test_personal_backup_export_and_merge_replace_restore(self):
        with tempfile.TemporaryDirectory() as td:
            src_db = Path(td) / "pc_design.sqlite3"
            dst_db = Path(td) / "pc_gaming.sqlite3"
            s_src = Store(src_db)
            s_dst = Store(dst_db)
            svc = None
            try:
                seed_item = ("ID_Common_Burlap", "삼베", "Burlap")
                for st in (s_src, s_dst):
                    with st.db:
                        st.db.execute(
                            "INSERT INTO items(id,ko,en,base_ko,price,quests) VALUES(?,?,?,'',120,'[]')",
                            seed_item,
                        )

                # Populate personal data + secret key (secret MUST NEVER be exported!)
                s_src.put("ID_Common_Burlap", "stash", 17)
                s_src.save_pref("ID_Common_Burlap", 25, True, False)
                GrowthGuide(s_src).set_user_skill_rank("mastery_cunning_discerning", 4)
                with s_src.db:
                    s_src.set("ai.api_key", "sk-secret-do-not-export")
                    s_src.set("slot.icons.v1", '{"aa": "ID_Common_Burlap"}')
                    s_src.db.execute(
                        "INSERT INTO HA_MapBookmark(profile_id, map_key, floor_level, category, label, pos_x, pos_y) "
                        "VALUES(?, 'sarlat_farms', 0, 'bookmark', '철광석 루트', 0.42, 0.61)",
                        (s_src.active_profile_id,),
                    )

                with s_dst.db:
                    s_dst.set("slot.icons.v1", '{"bb": "ID_Other"}')

                payload = export_personal_backup(s_src)
                self.assertEqual(payload["schema"], BACKUP_SCHEMA_ID)
                self.assertNotIn("ai.api_key", payload["settings"])
                self.assertNotIn("items", payload["tables"])

                # Merge import onto Gaming PC combines learned icon templates & creates .bak file
                res_merge = import_personal_backup(s_dst, payload, mode="merge")
                self.assertTrue(res_merge["ok"])
                self.assertTrue(Path(res_merge["pre_restore_backup_path"]).is_file())
                self.assertEqual(s_dst.count("ID_Common_Burlap", "stash"), 17)
                self.assertTrue(bool(s_dst.pref("ID_Common_Burlap")["locked"]))
                self.assertEqual(GrowthGuide(s_dst).user_skill_ranks().get("mastery_cunning_discerning"), 4)
                self.assertIn('"aa"', s_dst.get("slot.icons.v1"))
                self.assertIn('"bb"', s_dst.get("slot.icons.v1"))

                # Replace mode overwrites cleanly via AssistantAPIService
                svc = AssistantAPIService(s_dst)
                exported_api = svc.export_personal_data_backup()
                res_rep = svc.import_personal_data_backup({"mode": "replace", "backup": exported_api})
                self.assertTrue(res_rep["ok"])
                self.assertEqual(s_dst.count("ID_Common_Burlap", "stash"), 17)
            finally:
                if svc is not None:
                    svc.close()
                s_src.db.close()
                s_dst.db.close()

    def test_inventory_mirror_board_and_live_bag_triage_cosmetic_protection(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,category,price,quests) VALUES(?,?,?,'',?,?,?)",
                [
                    ("ID_Valuable_Cup", "은잔", "Silver Cup", "Valuables", 3500, "[]"),
                    ("ID_Cosmetic_Mat", "쐐기풀 천", "Nettle Cloth", "Textiles", 150, "[]"),
                ],
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, status) "
                "VALUES('test:skin', 'all', 'outfit', '테스트 외형', 'discovered')"
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty) "
                "VALUES('test:skin', 'ID_Cosmetic_Mat', 2, 0)"
            )
        store.invalidate_caches()

        # 1. Cosmetic ingredient MUST be protected in keep_store during both live F4 triage and DB triage!
        live_tr = summarize_live_bag_triage(
            store,
            {"ID_Valuable_Cup": 1, "ID_Cosmetic_Mat": 1},
            high_price=1000,
        )
        self.assertEqual(live_tr["counts"]["keep_store"], 1)
        self.assertEqual(live_tr["counts"]["safe_sell"], 1)
        self.assertEqual(live_tr["safe_sell_total_value"], 3500)

        store.put("ID_Cosmetic_Mat", "bag", 1)
        db_tr = build_post_raid_triage(store, high_price=1000)
        self.assertEqual(db_tr["counts"]["keep_store"], 1)
        self.assertEqual(db_tr["counts"]["safe_sell"], 0)

        # 2. Secondary-Monitor 2D Mirror Board snapshot & live lock update
        mirror = SharedInventoryMirror()
        c0 = SimpleNamespace(
            row=0, col=0, w=64, h=64, empty=False, blocked=False, occluded=False, highlighted=False, qty=2,
        )
        c1 = SimpleNamespace(
            row=0, col=1, w=64, h=64, empty=False, blocked=False, occluded=False, highlighted=False, qty=1,
        )
        c2 = SimpleNamespace(
            row=0, col=2, w=64, h=64, empty=True, blocked=False, occluded=False, highlighted=False, qty=None,
        )
        grid = SimpleNamespace(region="bag", rows=1, cols=3, cell_w=64, cell_h=64, cells=(c0, c1, c2))
        id0 = SimpleNamespace(cell=c0, region="bag", match=SimpleNamespace(item_id="ID_Cosmetic_Mat", uncertain=False, score=0.96))
        id1 = SimpleNamespace(cell=c1, region="bag", match=SimpleNamespace(item_id="ID_Valuable_Cup", uncertain=False, score=0.94))
        fake_analysis = SimpleNamespace(screen_type="standalone_inventory", grids=(grid,), identified=(id0, id1), elapsed_ms=18.4)

        seq = mirror.record_analysis(fake_analysis, profile_id=store.active_profile_id, source="f4_scan")
        self.assertGreaterEqual(seq, 1)
        board = mirror.build_board_payload(store, high_price=1000)
        self.assertTrue(board["has_snapshot"])
        cells = board["grids"][0]["cells"]
        self.assertEqual(cells[0]["tag"], "스")
        self.assertEqual(cells[1]["tag"], "₩")
        self.assertEqual(cells[2]["state"], "empty")

        # Locking ID_Valuable_Cup immediately updates tag to '보' without re-capturing a frame!
        store.save_pref("ID_Valuable_Cup", None, True, False)
        board2 = mirror.build_board_payload(store, high_price=1000)
        self.assertEqual(board2["grids"][0]["cells"][1]["tag"], "보")
        self.assertTrue(board2["grids"][0]["cells"][1]["locked"])

        # API roundtrip check on global SHARED_INVENTORY_MIRROR
        self.addCleanup(SHARED_INVENTORY_MIRROR.clear)
        SHARED_INVENTORY_MIRROR.record_analysis(fake_analysis, profile_id=store.active_profile_id, source="f4_scan")
        svc = AssistantAPIService(store)
        self.addCleanup(svc.close)
        api_board = svc.get_mirror_board(high_price=1000)
        self.assertTrue(api_board["has_snapshot"])
        off_board = svc.configure_mirror_board({"enabled": False})
        self.assertFalse(off_board["enabled"])
        on_board = svc.configure_mirror_board({"enabled": True})
        self.assertTrue(on_board["enabled"])

    def test_compass_hud_no_center_degree_pill_and_live_raid_bag_swap_advisor(self):
        import numpy as np
        from compass_overlay import CompassReading, CompassTargetPin, render_compass_hud_rgba
        from core.inventory_mirror import locate_slot_in_live_bag
        from hover_border import build_stamp_summary
        from loot_hint import Hint, full_bag_swap_line

        # 1. Top Compass HUD must NOT draw any distracting center '225° 남서' pill under '^'
        reading = CompassReading(
            heading_deg=225.0,
            cardinal_ko="남서",
            px_per_deg=2.77,
            baseline_y=62,
            confidence=0.95,
            language="ko",
            elapsed_ms=1.2,
        )
        off_center_pin = CompassTargetPin(
            pin_id="t1",
            kind="temp",
            priority=0,
            label="탈출구",
            symbol="◆",
            color_hex="#FB7185",
            nx=0.40,
            ny=0.40,
            bearing_deg=270.0,  # +45 deg to the right -> ~125px away from center
            bearing_ko="서",
            meters=180,
            distance_text="180m",
        )
        rendered = render_compass_hud_rgba(reading, [off_center_pin], full_w=1920, full_h=1080)
        self.assertIsNotNone(rendered)
        rgba_img, (_rx, _ry, sw, sh) = rendered
        self.assertLessEqual(sh, 46)
        alpha_arr = np.asarray(rgba_img)[:, :, 3]
        cx = sw // 2
        # Center column band under '^' caret has 0 opaque pixels when pin is 45° off-center!
        self.assertEqual(int((alpha_arr[:, cx - 18 : cx + 18] > 0).sum()), 0)
        self.assertGreater(int((alpha_arr > 0).sum()), 250)

        # 2. Live Raid Full-Bag Swap / Merge / Pass / Drop-Priority when SQLite `bag` is 100% empty!
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) VALUES(?,?,?,'',?,?,?,?)",
                [
                    ("ID_Pebble", "자갈", "Pebble", "Generic", 20, 5, "[]"),
                    ("ID_Scrap", "썩은 천", "Rotten Cloth", "Generic", 15, 5, "[]"),
                    ("ID_Vase", "은화병", "Silver Vase", "Artwork", 500, 1, "[]"),
                    ("ID_Goblet", "은잔", "Silver Goblet", "Valuables", 3500, 1, "[]"),
                    ("ID_Rifle", "장총", "Long Rifle", "Weapons", 800, 1, "[]"),
                    ("ID_SkinCloth", "쐐기풀 천", "Nettle Cloth", "Textiles", 10, 5, "[]"),
                    ("ID_QuestOre", "비소", "Arsenic", "Herbal", 30, 3, '["[메인] 피로 · 역병과 위석 ×1"]'),
                ],
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, status) "
                "VALUES('test:skin2', 'all', 'outfit', '사냥꾼 외투', 'discovered')"
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty) "
                "VALUES('test:skin2', 'ID_SkinCloth', 2, 0)"
            )
        store.planner.set_state("[메인] 피로 · 역병과 위석", "in_progress")
        store.invalidate_caches()

        # Verify SQLite `bag` is completely empty (0 rows), mirroring real un-synced raid gameplay
        bag_rows = store.db.execute("SELECT COUNT(*) FROM HA_StashInventory WHERE location='bag'").fetchone()[0]
        self.assertEqual(bag_rows, 0)

        mirror = SharedInventoryMirror()
        # 4-slot live bag at x=1200..1520, y=300..380:
        # (0,0) SkinCloth x1 (10동, PROTECTED cosmetic '스')
        # (0,1) Pebble x2 (40동, cheapest safe drop!)
        # (0,2) Vase x1 (500동, safe drop #2)
        # (0,3) QuestOre x0 -> let's put another Vase x1 (500동) so QuestOre is still needed!
        cells = (
            SimpleNamespace(row=0, col=0, x=1200, y=300, w=80, h=80, empty=False, blocked=False, occluded=False, highlighted=False, qty=1),
            SimpleNamespace(row=0, col=1, x=1284, y=300, w=80, h=80, empty=False, blocked=False, occluded=False, highlighted=False, qty=2),
            SimpleNamespace(row=0, col=2, x=1368, y=300, w=80, h=80, empty=False, blocked=False, occluded=False, highlighted=False, qty=1),
            SimpleNamespace(row=0, col=3, x=1452, y=300, w=80, h=80, empty=False, blocked=False, occluded=False, highlighted=False, qty=1),
        )
        bag_grid = SimpleNamespace(
            region="bag", rows=1, cols=4, cell_w=80, cell_h=80,
            bounds=(1200, 300, 332, 80), cells=cells,
        )
        ids = (
            SimpleNamespace(cell=cells[0], region="bag", match=SimpleNamespace(item_id="ID_SkinCloth", uncertain=False, score=0.95)),
            SimpleNamespace(cell=cells[1], region="bag", match=SimpleNamespace(item_id="ID_Pebble", uncertain=False, score=0.95)),
            SimpleNamespace(cell=cells[2], region="bag", match=SimpleNamespace(item_id="ID_Vase", uncertain=False, score=0.95)),
            SimpleNamespace(cell=cells[3], region="bag", match=SimpleNamespace(item_id="ID_Vase", uncertain=False, score=0.95)),
        )
        mirror.record_analysis(
            SimpleNamespace(screen_type="field_container", grids=(bag_grid,), identified=ids, tooltip=None, elapsed_ms=12.0),
            profile_id=store.active_profile_id,
        )

        # Frame 2: Hover tooltip covers cell (0,1) Pebble! Clean-cell cache MUST restore Pebble & full 4/4 state!
        occ_c1 = SimpleNamespace(row=0, col=1, x=1284, y=300, w=80, h=80, empty=False, blocked=True, occluded=True, highlighted=False, qty=None)
        bag_grid_occ = SimpleNamespace(
            region="bag", rows=1, cols=4, cell_w=80, cell_h=80,
            bounds=(1200, 300, 332, 80), cells=(cells[0], occ_c1, cells[2], cells[3]),
        )
        tip = SimpleNamespace(panel_rect=(1270, 280, 220, 140))
        mirror.record_analysis(
            SimpleNamespace(screen_type="field_container", grids=(bag_grid_occ,), identified=(ids[0], ids[2], ids[3]), tooltip=tip, elapsed_ms=9.0),
            profile_id=store.active_profile_id,
        )
        live_bag = mirror.get_live_bag_state(profile_id=store.active_profile_id)
        self.assertIsNotNone(live_bag)
        self.assertTrue(live_bag["is_full"])
        self.assertEqual((live_bag["used_slots"], live_bag["total_slots"]), (4, 4))

        # A. Hovering chest Goblet (3500동) -> must protect SkinCloth (10동 '스') and recommend dropping Pebble x2 (40동) -> +3,460동!
        l_goblet = full_bag_swap_line(store, "ID_Goblet", "", 1, live_bag_state=live_bag, hovering_in_bag=False)
        self.assertIn("교체 추천: [자갈 ×2] 비우고 획득 (+3,460동)", l_goblet)
        self.assertNotIn("쐐기풀 천", l_goblet)

        # B. Hovering chest Rotten Cloth x1 (15동 < Pebble x2 40동) -> Pass advice!
        l_scrap = full_bag_swap_line(store, "ID_Scrap", "", 1, live_bag_state=live_bag, hovering_in_bag=False)
        self.assertIn("패스 권장: 가방 최저가 [자갈 ×2 (40동)] 이하", l_scrap)
        _, _, _, sub_line = build_stamp_summary(Hint("#94A3B8", "썩은 천 · 일반", l_scrap, "neutral"))
        self.assertEqual(sub_line, l_scrap)

        # C. Hovering chest Pebble x2 (can merge into existing Pebble x2/5 in bag!) -> Stack merge advice!
        l_merge = full_bag_swap_line(store, "ID_Pebble", "", 2, live_bag_state=live_bag, hovering_in_bag=False)
        self.assertIn("묶음 합치기 가능", l_merge)

        # D. Hovering chest Urgent Quest item Arsenic x1 (30동 < 40동, but Q!) -> Quest swap advice!
        l_quest = full_bag_swap_line(store, "ID_QuestOre", "", 1, live_bag_state=live_bag, hovering_in_bag=False)
        self.assertIn("교체 추천(퀘스트): [자갈 ×2] 비우고 확보", l_quest)

        # E. Hovering chest 2x1 wide Long Rifle (800동 vs 2 slots: Pebble 40동 + Vase 500동 = 540동 -> +260동)!
        l_wide = full_bag_swap_line(
            store, "ID_Rifle", "", 1, live_bag_state=live_bag, hovering_in_bag=False, hover_is_wide=True
        )
        self.assertIn("교체 추천: [자갈 ×2 + 은화병 ×1] 비우고 획득 (+260동)", l_wide)

        # F. Hovering INSIDE the full bag: Pebble cell -> '버리기 1순위', Vase cell -> '버리기 보류'
        in_b1, rc1 = locate_slot_in_live_bag(live_bag, (1284, 300, 80, 80), (0, 0, 1920, 1080))
        self.assertTrue(in_b1)
        self.assertEqual(rc1, (0, 1))
        l_drop1 = full_bag_swap_line(
            store, "ID_Pebble", "", 2, live_bag_state=live_bag, hovering_in_bag=in_b1, hovered_bag_rc=rc1
        )
        self.assertIn("버리기 1순위", l_drop1)

        in_b2, rc2 = locate_slot_in_live_bag(live_bag, (1368, 300, 80, 80), (0, 0, 1920, 1080))
        self.assertTrue(in_b2)
        l_hold = full_bag_swap_line(
            store, "ID_Vase", "", 1, live_bag_state=live_bag, hovering_in_bag=in_b2, hovered_bag_rc=rc2
        )
        self.assertIn("버리기 보류: 최저가 [자갈 ×2 (40동)] 먼저 비우기", l_hold)

    @unittest.skipUnless(__import__("sys").platform == "win32", "Windows Win32 overlay toggle test")
    def test_f6_master_overlay_toggle_not_inverted_by_compass_or_map_and_persists(self):
        import tkinter as tk
        from hover_ui import HoverBar, OVERLAY_ENABLED_KEY

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) "
                "VALUES('ID_Test','테스트','Test','','Generic',50,1,'[]')"
            )

        dummy_app = SimpleNamespace(
            root=root,
            s=store,
            game_spec=None,
            pending=False,
            mini_bar=None,
            hud_button=SimpleNamespace(configure=lambda **_kw: None),
            is_host_active=lambda: True,
            sync_mini_bar=lambda: None,
            hide_hud=lambda: None,
            tool=lambda _name: None,
            stock_changed=lambda: None,
        )
        bar = HoverBar(dummy_app)
        self.addCleanup(bar.close)

        # Simulate passive Compass HUD already visible while F6 item/slot sessions are OFF:
        # Pressing F6 (`toggle_master_overlay`) MUST turn session & full_session ON (NOT invert into hide_hud)!
        bar.compass_ctrl._visible = True
        self.assertFalse(bar.is_master_overlay_on())
        turned_on = bar.toggle_master_overlay(announce_toast=False)
        self.assertTrue(turned_on)
        self.assertIsNotNone(bar.session)
        self.assertIsNotNone(bar.full_session)
        self.assertEqual(store.get(OVERLAY_ENABLED_KEY), "1")

        # Pressing F6 again turns ALL overlays OFF and persists '0'
        turned_off = bar.toggle_master_overlay(announce_toast=False)
        self.assertFalse(turned_off)
        self.assertIsNone(bar.session)
        self.assertIsNone(bar.full_session)
        self.assertTrue(bar.compass_ctrl.muted)
        self.assertTrue(bar.map_ctrl.muted)
        self.assertEqual(store.get(OVERLAY_ENABLED_KEY), "0")

    @unittest.skipUnless(__import__("sys").platform == "win32", "Windows Win32 OCR & Hotkey test")
    def test_xp_timeline_diamond_level_sync_and_foreground_scoped_hotkeys(self):
        import ctypes
        import time
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from games.hunger.growth_ocr import scan_growth_screen_bgr

        # 1. Synthesize HUNGER 1920x1080 XP ('경험치') timeline screen: <39> <40> (gold) | spark | <41> <42> (grey)
        im = Image.new("RGB", (1920, 1080), (14, 14, 16))
        dr = ImageDraw.Draw(im)
        try:
            f_tab = ImageFont.truetype("malgunbd.ttf", 19)
            f_num = ImageFont.truetype("arialbd.ttf", 18)
            f_xp = ImageFont.truetype("arialbd.ttf", 15)
        except Exception:
            f_tab = f_num = f_xp = ImageFont.load_default()

        dr.text((892, 26), "경험치", fill=(245, 245, 250), font=f_tab)
        dr.line([(885, 52), (955, 52)], fill=(255, 255, 255), width=2)
        dr.text((556, 155), "가브리엘", fill=(235, 235, 240), font=f_tab)

        yc, rd = 303, 22
        dr.line([(40, yc), (959, yc)], fill=(230, 145, 70), width=2)
        dr.line([(960, yc), (1880, yc)], fill=(45, 45, 50), width=1)
        # White progress spark at x=959
        dr.line([(959, yc - 14), (959, yc + 14)], fill=(250, 250, 255), width=2)
        dr.text((902, 365), "5,150", fill=(245, 245, 248), font=f_xp)
        dr.text((958, 365), "/ 13,345", fill=(115, 118, 124), font=f_xp)

        for idx, (cx, lvl, reached) in enumerate(((351, 39, True), (791, 40, True), (1231, 41, False), (1671, 42, False))):
            pts = [(cx, yc - rd), (cx + rd, yc), (cx, yc + rd), (cx - rd, yc)]
            dr.polygon(pts, fill=(14, 14, 16))
            col = (238, 165, 72) if reached else (185, 190, 198)
            dr.line([pts[0], pts[1], pts[2], pts[3], pts[0]], fill=col, width=2)
            dr.text((cx - 10, yc - 10), str(lvl), fill=(242, 242, 246), font=f_num)
            dr.text((cx - 48, 505), "Mastery Point", fill=(215, 215, 222), font=f_xp)

        bgr = np.asarray(im, dtype=np.uint8)[:, :, ::-1].copy()
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        res = scan_growth_screen_bgr(bgr, store, persist_scan=True)
        self.assertEqual(res.screen_kind, "xp")
        self.assertEqual(res.scanned_level, 40)
        self.assertEqual(store.profiles.active().character_level, 40)
        self.assertEqual(store.profiles.active().character_key, "gabriel")
        self.assertIsNotNone(res.scanned_xp)
        self.assertEqual(res.scanned_xp["current_xp"], 5150)
        self.assertEqual(res.scanned_xp["next_xp"], 13345)

        # 2. Foreground-scoped dynamic global hotkeys: '[' and '{' free outside game, armed inside game!
        import tkinter as tk
        from unittest.mock import MagicMock, patch
        import app as app_mod

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        game_fg = [False]

        # Isolate Win32 RegisterHotKey/UnregisterHotKey from any concurrently running live PlayAssistant session
        real_windll = ctypes.WinDLL
        fake_u32 = MagicMock()
        real_u32 = real_windll("user32", use_last_error=True)
        fake_u32.PeekMessageW.side_effect = real_u32.PeekMessageW
        fake_u32.GetMessageW.side_effect = real_u32.GetMessageW
        fake_u32.RegisterHotKey.return_value = 1
        fake_u32.UnregisterHotKey.return_value = 1

        def _patched_windll(name, *a, **kw):
            if str(name).lower() == "user32":
                return fake_u32
            return real_windll(name, *a, **kw)

        orig_store = app_mod.Store
        app_mod.Store = lambda *_a, **_kw: store
        try:
            with patch.object(app_mod.ctypes, "WinDLL", side_effect=_patched_windll):
                inst = app_mod.App(root, start_companion=False, open_dashboard=False, enable_tray=False)
                self.addCleanup(inst.hover.close)
                self.addCleanup(
                    lambda: (
                        ctypes.windll.user32.PostThreadMessageW(inst.hot_thread_id, 0x12, 0, 0)
                        if inst.hot_thread_id
                        else None
                    )
                )

                inst._should_arm_global_hotkeys = lambda: game_fg[0]
                deadline = time.monotonic() + 2.0
                while inst.hot_thread_id is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIsNotNone(inst.hot_thread_id)

                # Disarm when outside game -> `[` (0xDB) and `{` (Shift+0xDB) must NOT be held in inst.hotkeys!
                ctypes.windll.user32.PostThreadMessageW(inst.hot_thread_id, 0x8003, 0, 0)
                deadline = time.monotonic() + 1.5
                while inst.hotkeys and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(inst.hotkeys, [])

                # Arm when entering game -> both `[` (605) and `{` (611) register cleanly!
                ctypes.windll.user32.PostThreadMessageW(inst.hot_thread_id, 0x8003, 1, 0)
                deadline = time.monotonic() + 1.5
                while 611 not in inst.hotkeys and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIn(605, inst.hotkeys)
                self.assertIn(611, inst.hotkeys)

                # Disarm again on Alt-Tab to chat -> freed immediately!
                ctypes.windll.user32.PostThreadMessageW(inst.hot_thread_id, 0x8003, 0, 0)
                deadline = time.monotonic() + 1.5
                while inst.hotkeys and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(inst.hotkeys, [])
        finally:
            app_mod.Store = orig_store

    def test_companion_cosmetics_html_importer_preserves_personal_crafted_and_submitted_qty(self):
        from tools.sync_companion_cosmetics import (
            CatalogItemResolver,
            merge_with_existing_seed,
            parse_saved_html_auto,
            upsert_cosmetics_into_sqlite,
        )

        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) VALUES(?,?,?,'',?,?,?,?)",
                [
                    ("ID_Rare_LeatherTrimmings", "가죽 자투리", "Leather Trimmings", "Textiles", 180, 5, "[]"),
                    ("ID_Uncommon_TannedHide", "무두질한 가죽", "Tanned Hide", "Textiles", 95, 5, "[]"),
                    ("ID_Common_Brassplate", "황동판", "Brass Plate", "Metals", 60, 5, "[]"),
                ],
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticSchema(schema_id, character_key, slot_type, name_ko, status, unlock_level) "
                "VALUES('gabriel:outfit:clever_traveller', 'gabriel', 'outfit', '영리한 여행자', 'discovered', 40)"
            )
            store.db.execute(
                "INSERT OR REPLACE INTO HA_CosmeticRequirement(schema_id, item_id, required_qty, submitted_qty) "
                "VALUES('gabriel:outfit:clever_traveller', 'ID_Common_Brassplate', NULL, 1)"
            )

        sample_html = """
        <html><head><link rel="canonical" href="https://hunger-companion.com/ko/characters/gabriel"></head><body>
        <article class="chx r-rare" id="outfits-clever-traveller" data-grp="level">
          <div class="chx-b"><h3>영리한 여행자</h3><div class="chx-m"><span class="chx-tag">Lv. 40</span></div>
          <ul class="chx-mats">
            <li><a href="/ko/items/leather-trimmings"><img src="/media/items/T_UI_Item_LeatherTrimmings.png"><span class="chx-mn">가죽 자투리</span><b>×7</b></a></li>
            <li><a href="/ko/items/tanned-hide"><img src="/media/items/T_UI_Item_TannedHide.png"><span class="chx-mn">무두질한 가죽</span><b>×5</b></a></li>
            <li><a href="/ko/items/brass-plate"><img src="/media/items/T_UI_Item_Brassplate.png"><span class="chx-mn">황동판</span><b>×1</b></a></li>
          </ul></div>
        </article></body></html>
        """
        resolver = CatalogItemResolver(store.db)
        unmapped: list[str] = []
        parsed = parse_saved_html_auto(sample_html, "gabriel.html", resolver, unmapped)
        self.assertEqual(unmapped, [])
        self.assertEqual(len(parsed), 1)
        self.assertEqual(len(parsed[0]["ingredients"]), 3)

        merged, _st = merge_with_existing_seed([], parsed)
        upsert_cosmetics_into_sqlite(store.db, merged)

        # User's personal 'discovered' status and submitted_qty=1 MUST remain intact while required_qty fills in!
        row_s = store.db.execute(
            "SELECT status FROM HA_CosmeticSchema WHERE schema_id='gabriel:outfit:clever_traveller'"
        ).fetchone()
        self.assertEqual(row_s["status"], "discovered")
        reqs = {
            r["item_id"]: (r["required_qty"], r["submitted_qty"])
            for r in store.db.execute(
                "SELECT item_id, required_qty, submitted_qty FROM HA_CosmeticRequirement WHERE schema_id='gabriel:outfit:clever_traveller'"
            ).fetchall()
        }
        self.assertEqual(reqs["ID_Rare_LeatherTrimmings"], (7, 0))
        self.assertEqual(reqs["ID_Uncommon_TannedHide"], (5, 0))
        self.assertEqual(reqs["ID_Common_Brassplate"], (1, 1))

    @unittest.skipUnless(__import__("sys").platform == "win32", "Windows Win32 overlay lifecycle test")
    def test_transient_worker_errors_and_mini_bar_escape_never_kill_master_overlay(self):
        import tkinter as tk
        from types import SimpleNamespace
        from hover_ui import HoverBar
        from mini_bar import MiniControlBar

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) "
                "VALUES('ID_Test','테스트','Test','','Generic',50,1,'[]')"
            )

        dummy_app = SimpleNamespace(
            root=root,
            s=store,
            game_spec=None,
            pending=False,
            mini_bar=None,
            companion=None,
            hud_button=SimpleNamespace(configure=lambda **_kw: None),
            is_host_active=lambda: True,
            sync_mini_bar=lambda: None,
            hide_hud=lambda: None,
            tool=lambda _name: None,
            stock_changed=lambda: None,
            close=lambda: None,
        )
        bar = HoverBar(dummy_app)
        dummy_app.hover = bar
        mb = MiniControlBar(dummy_app)
        dummy_app.mini_bar = mb
        self.addCleanup(mb.destroy)
        self.addCleanup(bar.close)

        self.assertTrue(bar.set_master_overlay(True, persist=False, announce_toast=False))
        self.assertTrue(bar.is_master_overlay_on())
        self.assertIsNotNone(bar.session)
        self.assertIsNotNone(bar.full_session)

        # 1. Transient RuntimeError / ValueError in AUTO mode inside HoverBar.poll() MUST auto-recover without killing overlay!
        orig_tick = bar.session.tick
        calls = [0]

        def _flaky_tick(now):
            calls[0] += 1
            if calls[0] == 1:
                raise RuntimeError("마우스 툴팁 OCR 작업이 중단되었습니다.")
            if calls[0] == 2:
                bar.session.target.target = "stale_target"
                raise ValueError("대상 창 정보가 바뀌어 인식을 중지했습니다.")
            return orig_tick(now)

        bar.session.tick = _flaky_tick
        bar.poll()
        self.assertTrue(bar.is_master_overlay_on())
        self.assertIsNotNone(bar.session)
        self.assertIsNotNone(bar.full_session)
        self.assertFalse(bar.compass_ctrl.muted)
        self.assertFalse(bar.map_ctrl.muted)

        bar.poll()
        self.assertTrue(bar.is_master_overlay_on())
        self.assertIsNone(bar.session.target.target)

        # 2. Transient exception inside _poll_full_slot() MUST keep full_session alive!
        orig_full_tick = bar.full_session.tick
        full_calls = [0]

        def _flaky_full_tick(now):
            full_calls[0] += 1
            if full_calls[0] == 1:
                raise RuntimeError("transient capture blip")
            return orig_full_tick(now)

        bar.full_session.tick = _flaky_full_tick
        bar._poll_full_slot()
        self.assertIsNotNone(bar.full_session)
        self.assertTrue(bar.is_master_overlay_on())

        # 3. Pressing Escape on MiniControlBar or root (in unified companion mode) MUST NOT turn F6 master overlay OFF!
        mb._on_escape()
        bar._on_root_escape()
        self.assertTrue(bar.is_master_overlay_on())
        self.assertIsNotNone(bar.session)
        self.assertIsNotNone(bar.full_session)

        # 4. Explicit F6 toggle still cleanly turns ALL overlays OFF!
        self.assertFalse(bar.toggle_master_overlay(announce_toast=False))
        self.assertFalse(bar.is_master_overlay_on())
        self.assertTrue(bar.compass_ctrl.muted)
        self.assertTrue(bar.map_ctrl.muted)

    def test_tooltip_icons_compaction_never_raises_at_1500_limit_and_preserves_conflicts(self):
        import json as _json
        from slot_scan import decode_icons
        from tooltip_icons import LIMIT, TOOLTIPS, compact_tooltip_icons, resolve_hover

        store = Store(":memory:")
        self.addCleanup(store.db.close)
        items = [
            (f"ID_Item_{idx:03d}", f"아이템{idx:03d}", f"Item {idx:03d}")
            for idx in range(360)
        ]
        with store.db:
            store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) VALUES(?,?,?,'','Generic',50,5,'[]')",
                items,
            )
            # Pre-fill slot.tooltips.v1 to 1,500 entries (100% full, including bloated variants + 1 conflict tombstone)
            bloated: dict[str, str] = {}
            conflict_key = bytes([(99 + j) % 64 for j in range(75)])
            bloated[conflict_key.hex()] = ""
            for idx in range(1499):
                item_id = f"ID_Item_{idx % 250:03d}"
                key = bytes([
                    (idx // 4096) % 64,
                    (idx // 64) % 64,
                    idx % 64,
                    *(((j * 3 + (idx % 29)) % 64) for j in range(72)),
                ])
                bloated[key.hex()] = item_id
            self.assertEqual(len(bloated), LIMIT)
            store.set(TOOLTIPS, _json.dumps(bloated))

        # 1. Hovering a brand-new 1,501st observation MUST NOT raise ValueError("툴팁 기록 한도에 도달했습니다...")!
        fresh_icon = bytes([(17 + j * 7) % 64 for j in range(75)])
        matched_id, reason = resolve_hover(store, fresh_icon, ["아이템310"])
        self.assertEqual(matched_id, "ID_Item_310")
        self.assertEqual(reason, "")

        saved = decode_icons(store.get(TOOLTIPS, "{}"))
        self.assertLessEqual(len(saved), LIMIT)
        self.assertLess(len(saved), 1100)  # Per-item variant cap compacted the 1,499 bloated entries cleanly!
        self.assertEqual(saved.get(fresh_icon), "ID_Item_310")
        self.assertEqual(saved.get(conflict_key), "")

        # 2. Near-duplicate hover shimmer of the exact same item skips redundant SQLite writes!
        ver_before = store.icon_template_version
        shimmer_icon = bytes([fresh_icon[0] + (1 if fresh_icon[0] < 63 else -1), *fresh_icon[1:]])
        matched2, reason2 = resolve_hover(store, shimmer_icon, ["아이템310"])
        self.assertEqual(matched2, "ID_Item_310")
        self.assertEqual(reason2, "")
        self.assertEqual(store.icon_template_version, ver_before)

        # 3. Conflict tombstone still rejects conflicting item assignment!
        bad_id, bad_reason = resolve_hover(store, conflict_key, ["아이템310"])
        self.assertIsNone(bad_id)
        self.assertEqual(bad_reason, "conflict")

        # 4. Hard limit FIFO eviction when >1,500 distinct single-entry items exist
        huge = {
            bytes([((i // 4096) % 64), ((i // 64) % 64), (i % 64), *([12] * 72)]): f"U_{i}"
            for i in range(1620)
        }
        compacted_huge = compact_tooltip_icons(huge, limit=LIMIT)
        self.assertEqual(len(compacted_huge), LIMIT)
        self.assertIn("U_1619", compacted_huge.values())

    def test_warm_hover_backend_reuses_ocr_and_library_without_spurious_reloads(self):
        from unittest.mock import MagicMock, patch
        from vision_v2 import hover_bridge

        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute(
                "INSERT INTO items(id,ko,en,base_ko,category,price,stack,quests) "
                "VALUES('ID_Ammo','조잡한 탄약','Crude Ammunition','','Ammunition',15,30,'[]')"
            )

        spawned_inners: list[MagicMock] = []

        def _fake_hover_ocr(**kwargs):
            m = MagicMock()
            m._closed = __import__("threading").Event()
            m.close.side_effect = m._closed.set
            m.kwargs = kwargs
            spawned_inners.append(m)
            return m

        backend = hover_bridge.WarmHoverBackend(store)
        with patch.object(hover_bridge, "HoverOCR", side_effect=_fake_hover_ocr):
            w1 = hover_bridge.OpenCVHoverWorker(store, read_bag=True, warm_backend=backend)
            self.assertEqual(len(spawned_inners), 1)
            lib1 = w1._library
            assert lib1 is not None
            ver1 = lib1.version

            # Simulate closing chest #1 (`Tab` -> Session._reset() -> worker.close()) while idle:
            w1.close()
            self.assertTrue(w1._closed.is_set())
            # Underlying warm HoverOCR subprocess MUST stay alive!
            self.assertFalse(spawned_inners[0]._closed.is_set())

            # Simulate non-template SQLite writes (bag observed capacity, stash stock, quest progress):
            with store.db:
                store.set("stash.bag_observed_capacity", "29")
                store.set("stash.bag_observed_used", "18")
            store.put("ID_Ammo", "stash", 40)
            self.assertEqual(store.icon_template_version, 0)

            # Open chest #2 -> ZERO new HoverOCR subprocess spawns AND ZERO IconLibrary reloads!
            w2 = hover_bridge.OpenCVHoverWorker(store, read_bag=True, warm_backend=backend)
            self.assertEqual(len(spawned_inners), 1)
            self.assertIs(w2._library, lib1)
            self.assertEqual(w2._library.version, ver1)
            w2.close()
            self.assertFalse(spawned_inners[0]._closed.is_set())

            # Master F6 OFF (`backend.shutdown()`) cleanly terminates the warm HoverOCR subprocess!
            backend.shutdown()
            self.assertTrue(spawned_inners[0]._closed.is_set())

    def test_vision_engine_layout_cache_survives_tooltip_covering_bag_landmark_and_library_learn(self):
        import numpy as np
        from core import vision_ops as cv2
        from vision_v2.engine import VisionV2Engine
        from vision_v2.landmarks import _bag_icon_template

        # Build a deterministic 1920x1080 split stash+bag screen with crisp 80x80 grid cells + '아이템' landmark
        bgr = np.full((1080, 1920, 3), 14, dtype=np.uint8)
        pitch, sw = 86, 80
        # Left stash 6x4 grid (x=120..630, y=220..558) + Right bag 5x4 grid (x=1120..1544, y=548..886)
        for ox, oy, cols, rows in ((120, 220, 6, 4), (1120, 548, 5, 4)):
            for r in range(rows):
                for c in range(cols):
                    x, y = ox + c * pitch, oy + r * pitch
                    bgr[y:y + sw, x:x + sw] = (22, 22, 24)
                    cv2.rectangle(bgr, (x, y), (x + sw - 1, y + sw - 1), (62, 62, 66), 1)
        # Stamp the 3x3 mosaic '아이템' bag landmark above the right bag grid at (1134, 514)
        tmpl = np.clip(_bag_icon_template(1.0), 0, 255).astype(np.uint8)
        th, tw = tmpl.shape[:2]
        lx0, ly0 = 1134 - tw // 2, 514 - th // 2
        bgr[ly0:ly0 + th, lx0:lx0 + tw] = np.stack([tmpl, tmpl, tmpl], axis=-1)

        eng = VisionV2Engine(None)
        cold = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=True, read_qty=False)
        self.assertFalse(cold.cache_hit)
        self.assertIsNotNone(cold.landmark)
        assert cold.landmark is not None

        # 1. Warm frame with no changes -> instant cache_hit=True
        warm1 = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=True, read_qty=False)
        self.assertTrue(warm1.cache_hit)

        # 2. Hovering a slot whose dark tooltip extends right across the '아이템' landmark at (1134, 514)!
        bgr_tip = bgr.copy()
        hx, hy = 120 + 5 * pitch, 220 + 3 * pitch  # (550, 478)
        # Warm golden hover border on slot (hx, hy)
        cv2.rectangle(bgr_tip, (hx, hy), (hx + sw - 1, hy + sw - 1), (110, 215, 235), 2)
        # Dark HUNGER tooltip panel to the right of (hx, hy) covering (1134, 514) completely!
        tx0, ty0, tx1, ty1 = hx + sw + 10, 430, 1210, 720
        bgr_tip[ty0:ty1, tx0:tx1] = (16, 17, 19)
        cv2.rectangle(bgr_tip, (tx0, ty0), (tx1, ty1), (86, 84, 80), 1)

        warm_occluded = eng.analyze_screen(bgr_tip, evaluate_hints=False, use_cache=True, read_qty=False)
        self.assertTrue(
            warm_occluded.cache_hit,
            "Tooltip covering '아이템' landmark must NOT invalidate _LayoutCache into an 800ms cold re-analysis!",
        )

        # 3. Learning a new template (library.version bump) must keep grid layout cache_hit=True!
        eng.library.version += 1
        warm_after_learn = eng.analyze_screen(bgr, evaluate_hints=False, use_cache=True, read_qty=False)
        self.assertTrue(warm_after_learn.cache_hit)

    def test_compass_persistent_single_worker_thread_and_map_auto_watch_suppression(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from compass_overlay import CompassHudController
        from core.map_bookmarks import SessionMapNavigationState
        from map_overlay import MapQuestOverlayController

        store = Store(":memory:")
        self.addCleanup(store.db.close)
        nav = SessionMapNavigationState()

        # 1. CompassHudController reuses 1 persistent daemon thread instead of spawning 7.4 threads/sec
        ctrl = CompassHudController(None, store, session_nav=nav)
        self.addCleanup(ctrl.destroy)
        done_ev = __import__("threading").Event()
        seen_threads: set[int | None] = set()

        def _fast_cap(_rect, **_kw):
            seen_threads.add(__import__("threading").get_ident())
            done_ev.set()
            return None

        ctrl._capture_fn = _fast_cap
        for _ in range(4):
            done_ev.clear()
            ctrl._submit_capture(12345, (0, 0, 1920, 1080))
            self.assertTrue(done_ev.wait(1.5))
            ctrl._drain_queue()
        self.assertEqual(len(seen_threads), 1)

        # 2. MapQuestOverlayController skips periodic 160x160 BitBlt probes while full-slot/growth overlay is open
        probe_calls = [0]
        dummy_app = SimpleNamespace(root=None, s=store)
        mctrl = MapQuestOverlayController(
            dummy_app,
            status=lambda _s: None,
            toast=lambda *_a, **_kw: None,
            session_nav=nav,
            is_suppressed_fn=lambda: True,
        )
        mctrl._watch_api = SimpleNamespace(GetAsyncKeyState=lambda _vk: 0)
        mctrl._cursor_visible_fn = lambda _b=None: True
        mctrl._probe_and_auto_open = lambda *_a, **_kw: probe_calls.__setitem__(0, probe_calls[0] + 1)
        with patch("map_overlay.get_active_window_bounds", return_value=(12345, (0, 0, 1920, 1080))):
            for _ in range(6):
                mctrl._tick_auto_watch()
        self.assertEqual(probe_calls[0], 0)


if __name__ == "__main__":
    unittest.main()
