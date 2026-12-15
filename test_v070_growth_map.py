"""v0.7.0 automated tests: character/build growth guide, prerequisites, 0-point mastery overview,
interactive map (layers, zoom, quest/item focus, JSON import/export), and inactive capture halt.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import tempfile
import tkinter as tk
from types import SimpleNamespace
import unittest
import zlib

from farming_map import FarmingMap, MapWindow
from growth import GrowthGuide, analyze_mastery_screen
from hover import Session
from loot_hint import COLORS as QUEST_COLORS
from store import Store


TEMP_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp"
ORIG_MASTERY = TEMP_DIR / "codex-clipboard-fbe5a041-f927-473c-bf77-38010be0df92.png"


def _sample_png(w=256, h=256, color=20):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    pixels = (b"\0" + bytes([color]) * w) * h
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(pixels))
        + chunk(b"IEND", b"")
    )


class GrowthGuideTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        self.guide = GrowthGuide(self.s)
        self.s.profiles.update(self.s.active_profile_id, character_level=22, mastery_points=0)

    def test_zero_points_prerequisites_and_skipping_completed_steps(self):
        # Points = 0 -> '다음 포인트 획득 시 1순위' for Tier 1 Discerning
        evals = self.guide.evaluate_build("preset_farming_efficiency")
        by_id = {e.skill_id: e for e in evals}
        self.assertEqual(by_id["mastery_cunning_discerning"].priority_rank, 1)
        self.assertIn("다음 포인트 획득 시", by_id["mastery_cunning_discerning"].action_label)

        # Hidden Sherpa MUST NOT be first pick when Cunning < 35pt and Lv < 45!
        sherpa = by_id["mastery_cunning_hidden_sherpa"]
        self.assertFalse(sherpa.prereq_met)
        self.assertEqual(sherpa.action_label, "선행 미충족")
        self.assertTrue(any("35pt" in r for r in sherpa.unmet_reasons))

        # Completing Discerning (5/5) + giving 2 mastery points skips Discerning and promotes Alternate Escape!
        self.guide.set_user_skill_rank("mastery_cunning_discerning", 5)
        self.s.profiles.update(self.s.active_profile_id, mastery_points=2)
        evals2 = {e.skill_id: e for e in self.guide.evaluate_build("preset_farming_efficiency")}
        self.assertTrue(evals2["mastery_cunning_discerning"].completed)
        self.assertEqual(evals2["mastery_cunning_alternate_escape"].priority_rank, 1)
        self.assertEqual(evals2["mastery_cunning_alternate_escape"].action_label, "다음 투자 1순위")
        # Softly Softly (Tier 2, 5pt Cunning) is NOW unlocked!
        self.assertTrue(evals2["mastery_cunning_softly_softly"].prereq_met)

    def test_steel_spine_requires_iron_spine_rank_5_and_20_phys_points(self):
        self.s.profiles.update(self.s.active_profile_id, character_level=35, mastery_points=3)
        evals = {e.skill_id: e for e in self.guide.evaluate_build("preset_carry_storage")}
        steel = evals["mastery_phys_steel_spine"]
        self.assertFalse(steel.prereq_met)
        self.assertTrue(any("Iron Spine" in r for r in steel.unmet_reasons))

    def test_build_switching_custom_edit_colors_and_compare_badges(self):
        # Verify preset build colors are distinct from quest highlight colors
        builds = self.guide.list_builds()
        quest_cols = {c.upper() for c in QUEST_COLORS.values()}
        for b in builds:
            self.assertNotIn(b["color_hex"].upper(), quest_cols)

        # Edit active build name/color/order (clones preset into profile-owned custom build)
        new_bid = self.guide.update_build(
            "preset_farming_efficiency",
            name="내 파밍 커스텀",
            color_hex="#14B8A6",
            steps=[
                ("mastery_cunning_alternate_escape", 1, "비밀 탈출 우선"),
                ("mastery_cunning_discerning", 5, "수색 속도"),
            ],
        )
        self.assertNotEqual(new_bid, "preset_farming_efficiency")
        self.assertEqual(self.guide.active_build()["name"], "내 파밍 커스텀")

        # Hover card: compare_mode=False hides other builds; compare_mode=True shows enabled compare build badges
        self.guide.set_compare_visible("preset_carry_storage", True)
        c_off = self.guide.hover_card_for_skill("mastery_cunning_discerning", compare_mode=False)
        self.assertEqual(c_off.menu_only, "growth")
        self.assertEqual(c_off.compare_badges, ())
        c_on = self.guide.hover_card_for_skill("mastery_cunning_discerning", compare_mode=True)
        self.assertEqual(len(c_on.compare_badges), 1)
        self.assertEqual(c_on.compare_badges[0][0], "보관·운반형")
        self.assertEqual(c_on.compare_badges[0][1], "#A855F7")

    def test_non_allocatable_menu_guidance_ability_xp_profession(self):
        self.s.profiles.update(
            self.s.active_profile_id,
            character_key="gabriel",
            character_level=7,
            primary_profession="scavenger",
            primary_prof_level=40,
            secondary_profession="outfitter",
            secondary_prof_level=10,
        )
        ab = self.guide.menu_guidance("ability")
        self.assertFalse(ab["allocatable"])
        self.assertIn("자동 해금", ab["summary"])
        xp = self.guide.menu_guidance("xp_unlock")
        self.assertIn("Lv.9", xp["summary"])
        pr = self.guide.menu_guidance("profession")
        self.assertTrue(any("Journeyman" in ln and "Lv.75" in ln for ln in pr["items"]))

    def test_inactive_hover_session_halts_all_capture(self):
        calls = {"target": 0, "read": 0}

        def target():
            calls["target"] += 1
            return None

        class NeverWorker:
            def prepare(self):
                pass
            def read(self, *_a, **_kw):
                calls["read"] += 1
            def close(self):
                pass

        sess = Session(self.s, target, NeverWorker, SimpleNamespace(show=lambda *a: None, hide=lambda: None), 1000, lambda _m: None)
        sess.close()
        sess.tick(1.0)
        sess.tick(2.0)
        self.assertEqual(calls, {"target": 0, "read": 0})

    @unittest.skipUnless(ORIG_MASTERY.is_file(), "Original Temp Mastery Overview PNG not present")
    def test_original_mastery_overview_png_reads_zero_points_and_never_guesses_nodes(self):
        res = analyze_mastery_screen(ORIG_MASTERY, self.s)
        self.assertEqual(res.screen_kind, "mastery_overview")
        self.assertEqual(len(res.detected_branches), 5)
        self.assertEqual(res.remaining_points, 0)
        self.assertFalse(res.can_match_nodes)
        self.assertIn("다음 포인트 획득 시 추천", res.status_message)


class InteractiveMapTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.db.close)
        with self.s.db:
            self.s.db.execute(
                "INSERT INTO items VALUES('ID_Branch','Thick Branch','굵은 나뭇가지','굵은 나뭇가지','Generic','',18,10,'C',?,1)",
                (json.dumps(["[메인] 루이 · 아이 장난 ×2"], ensure_ascii=False),),
            )
            self.s.db.execute(
                "INSERT INTO items VALUES('ID_Key','Bronze Key','청동 열쇠','청동 열쇠','Keys','',50,1,'B','[]',1)"
            )
        self.s.planner.set_state("[메인] 루이 · 아이 장난", "in_progress")
        self.s.put("ID_Branch", "stash", 0)
        self.s.put("ID_Branch", "bag", 0)
        self.fmap = FarmingMap(self.s, _sample_png(), map_name="Sombre Forest")

    def test_layers_floors_quest_focus_profile_isolation_and_json_roundtrip(self):
        self.fmap.add_marker(
            60, 80, "불쏘시개 더미 (Kindling Pile)",
            category="container", floor_level=0,
            related_item_id="ID_Branch", related_quest_id="[메인] 루이 · 아이 장난",
            memo="애들 장난 굵은 나뭇가지 파밍",
        )
        self.fmap.add_marker(120, 140, "지하 잠긴 문", category="key", floor_level=-1, related_item_id="ID_Key")
        self.fmap.add_marker(200, 40, "열기구 탈출구", category="extract", floor_level=0)

        # Layer & floor filtering
        self.assertEqual(len(self.fmap.all_markers(categories={"extract"})), 1)
        self.assertEqual(len(self.fmap.all_markers(floor_level=-1)), 1)
        # Quest deep-link filter returns active quest deficit = 2
        q_markers = self.fmap.all_markers(quest_id="[메인] 루이 · 아이 장난")
        self.assertEqual(len(q_markers), 1)
        self.assertEqual(q_markers[0]["deficit"], 2)
        self.assertTrue(q_markers[0]["is_active_quest"])

        # JSON export & import into a second profile
        with tempfile.TemporaryDirectory() as td:
            jp = Path(td) / "pins.json"
            self.assertEqual(self.fmap.export_markers_json(jp), 3)
            prof2 = self.s.profiles.create("부캐", "eva", 10, activate=True)
            self.assertEqual(self.fmap.all_markers(), [])  # Profile isolated!
            self.assertEqual(self.fmap.import_markers_json(jp), 3)
            # In profile 2, quest is NOT accepted -> deficit is 0 and not active quest!
            q2 = self.fmap.all_markers(quest_id="[메인] 루이 · 아이 장난")
            self.assertEqual(len(q2), 1)
            self.assertEqual(q2[0]["deficit"], 0)
            self.assertFalse(q2[0]["is_active_quest"])
            self.assertEqual(self.s.active_profile_id, prof2.profile_id)

    def test_interactive_map_window_zoom_and_focus_smoke(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        app = SimpleNamespace(root=root, s=self.s, selected="ID_Branch", _skip_autoload_map=True)
        win = MapWindow(app)
        win.win.attributes("-alpha", 0)
        win.win.update()
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "sombre.png"
            png.write_bytes(_sample_png())
            win.open_map(png)
            win.map.add_marker(
                64, 64, "불쏘시개 더미", category="quest",
                related_item_id="ID_Branch", related_quest_id="[메인] 루이 · 아이 장난",
            )
            win.set_zoom(1.5)
            self.assertEqual(win.zoom_var.get(), "150%")
            win.focus_target(quest_id="[메인] 루이 · 아이 장난", item_id="ID_Branch")
            self.assertIn("굵은 나뭇가지", win.focus_info_var.get())
            self.assertEqual(len(win.tree.get_children()), 1)
        win.win.destroy()


if __name__ == "__main__":
    unittest.main()
