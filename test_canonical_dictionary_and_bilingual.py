"""Automated regression tests for `HA_CanonicalDictionary`, UE5 `StrCrc32`, Compact v1 `LocRes`
serialization, EAC-safe offline bilingual builder, and bilingual/re-translation OCR matching.

Never touches personal user databases or game installation directories.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from core.canonical_dictionary import (
    rejoin_wrapped_bilingual_lines,
    resolve_canonical_entity,
    split_bilingual_smart,
    sync_canonical_dictionary,
    ue_str_crc32,
)
from games.hunger.cosmetic_craft_ocr import (
    _detect_profession_from_text,
    parse_cosmetic_ingredient_lines,
    parse_crafting_material_lines,
    resolve_item_name_for_scan,
)
from games.hunger.growth_ocr import scan_growth_screen_bgr
import locres
from quest_map_guide import identify_map_id_from_text
from quest_ocr import ObservedQuest, match_quest_observation, parse_objective_line
from recognition import parse_lines
from store import Store
from tools.locres_bilingual_builder import build_extended_bilingual_locres
from tooltip_icons import resolve_hover


class CanonicalDictionaryAndBilingualTests(unittest.TestCase):
    def test_ue5_str_crc32_matches_verified_locres_hashes_bit_exact(self):
        verified = [
            ("Discerning", 2882879174),
            ("Endurance", 41042171),
            ("Cunning", 1506237688),
            ("Jacques Bridge", 1456682194),
            ("Sarlat Farm", 3224004082),
            ("Metallurgist", 2454141011),
            ("Basic Ampoule", 1969847435),
            ("Damp Rag", 398042526),
        ]
        for text, expected in verified:
            with self.subTest(text=text):
                self.assertEqual(ue_str_crc32(text), expected)

    def test_locres_compact_v1_serialize_roundtrip_and_eac_export_guard(self):
        records = {
            ("", "K_ITEM_1"): (ue_str_crc32("Basic Ampoule"), "기본 앰풀"),
            ("Herbs", "K_ITEM_1"): (ue_str_crc32("Basic Ampoule"), "기본 앰풀"),
            ("", "K_SKILL_1"): (ue_str_crc32("Discerning"), "안목"),
            ("", "K_PLACE_1"): (ue_str_crc32("Jacques Bridge"), "자크 다리"),
            ("", "K_PROF_1"): (ue_str_crc32("Conservator"), "보존 관리인"),
            ("NPCDialogues", "K_DLG_1"): (ue_str_crc32("What brings you here?"), "무슨 일로 왔소?"),
            ("UI", "K_EMPTY"): (0, ""),
        }
        raw = locres.serialize(records)
        self.assertEqual(locres.parse(raw), records)

        with tempfile.TemporaryDirectory() as td:
            src_locres = Path(td) / "Game.locres"
            src_locres.write_bytes(raw)

            # Hard-block any path resembling Steam / game Paks directory (`AGENTS.md` Rule 2)
            forbidden_dir = Path(td) / "steamapps" / "common" / "Hunger" / "Content" / "Paks"
            with self.assertRaises(PermissionError):
                build_extended_bilingual_locres(src_locres, out_dir=forbidden_dir)

            safe_export = Path(td) / "offline_preview"
            report = build_extended_bilingual_locres(src_locres, out_dir=safe_export)
            self.assertEqual(report["total_entries"], len(records))
            out_parsed = locres.parse((safe_export / "Game.locres").read_bytes())
            self.assertEqual(out_parsed[("", "K_SKILL_1")][1], "안목 (Discerning)")
            self.assertEqual(out_parsed[("", "K_PLACE_1")][1], "자크 다리 (Jacques Bridge)")
            self.assertEqual(out_parsed[("", "K_PROF_1")][1], "보존 관리인 (Conservator)")
            # Dialogue remains untouched in pure Korean!
            self.assertEqual(out_parsed[("NPCDialogues", "K_DLG_1")][1], "무슨 일로 왔소?")

    def test_split_bilingual_smart_and_wrapped_line_rejoin(self):
        self.assertEqual(
            split_bilingual_smart("기본 앰풀 (Basic Ampoule)"),
            ("기본 앰풀", "Basic Ampoule", True),
        )
        self.assertEqual(
            split_bilingual_smart("기본 앰풀 [Basic Ampoule]"),
            ("기본 앰풀", "Basic Ampoule", True),
        )
        # Unclosed 1st-line wrapped tooltip title
        self.assertEqual(
            split_bilingual_smart("장인의 제작법 - 녹슨 집게 (Artificer"),
            ("장인의 제작법 - 녹슨 집게", "Artificer", False),
        )
        self.assertEqual(
            rejoin_wrapped_bilingual_lines(["장인의 제작법 - 녹슨 집게 (Artificer", "Recipe - Rusty Tongs)"]),
            ["장인의 제작법 - 녹슨 집게 (Artificer Recipe - Rusty Tongs)"],
        )

    def test_future_korean_patch_retranslation_preserves_personal_data_and_resolves_all_domains(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.sqlite3"
            store = Store(str(db_path))
            self.addCleanup(store.db.close)

            items_json = Path(td) / "items_db.json"
            items_json.write_text(
                """{
                  "items": [
                    {"id": "ID_Med_Ampoule_Uncommon", "en": "Basic Ampoule", "ko": "기본 앰풀", "category": "Medicine", "base_price": 158, "max_stack": 5},
                    {"id": "ID_Rec_RustyTongs", "en": "Artificer Recipe - Rusty Tongs", "ko": "장인의 제작법 - 녹슨 집게", "category": "Recipes", "base_price": 750, "max_stack": 1},
                    {"id": "ID_Common_Trousers", "en": "Dirty Trousers", "ko": "더러운 바지", "category": "Generic", "base_price": 60, "max_stack": 1},
                    {"id": "ID_Common_Saltpetre", "en": "Saltpetre", "ko": "초석", "category": "Generic", "base_price": 12, "max_stack": 20, "quests": ["[메인] 엘루아즈 · 최소한의 생필품 ×20"]}
                  ]
                }""",
                encoding="utf-8",
            )
            store.import_items(items_json)
            store.put("ID_Med_Ampoule_Uncommon", "stash", 11)
            store.save_pref("ID_Med_Ampoule_Uncommon", 15, True, False)

            # Simulate a future standalone pure-Korean Game.locres that changes terminology across
            # items ('기본 앰풀' -> '초급 앰플'), skills ('안목' -> '식별력', '망막 내성' -> '강인한 망막'),
            # professions ('보존가' -> '보존 관리인', '장인' -> '기술공'), and places ('자크 다리' -> '자크교')!
            future_locres_bytes = locres.serialize(
                {
                    ("", "K1"): (ue_str_crc32("Basic Ampoule"), "초급 앰플"),
                    ("", "K2"): (ue_str_crc32("Artificer Recipe - Rusty Tongs"), "기술공 제작법 - 녹슨 집게"),
                    ("", "K3"): (ue_str_crc32("Dirty Trousers"), "더러운 바지"),
                    ("", "K4"): (ue_str_crc32("Saltpetre"), "초석"),
                    ("", "S1"): (ue_str_crc32("Discerning"), "식별력"),
                    ("", "S2"): (ue_str_crc32("Retinal Fortitude"), "강인한 망막"),
                    ("", "P1"): (ue_str_crc32("Conservator"), "보존 관리인"),
                    ("", "P2"): (ue_str_crc32("Artificer"), "기술공"),
                    ("", "M1"): (ue_str_crc32("Jacques Bridge"), "자크교"),
                    ("", "Q1"): (ue_str_crc32("The Bare Necessities"), "필수 생필품"),
                }
            )
            future_locres_path = Path(td) / "Game.locres"
            future_locres_path.write_bytes(future_locres_bytes)
            res = store.import_patch(future_locres_path)
            self.assertEqual(res["matched"], 4)

            # 1. Personal stash & lock state strictly preserved (`AGENTS.md` Rule 3)!
            self.assertEqual(store.count("ID_Med_Ampoule_Uncommon", "stash"), 11)
            self.assertEqual(store.pref("ID_Med_Ampoule_Uncommon")["locked"], 1)

            # 2. Item recognition works on new Korean, old Korean, bilingual, brand-new unimported Korean+(English), AND 1st-line unclosed wrap!
            self.assertTrue(parse_lines(store, ["초급 앰플 ×5"])[0].exact)
            self.assertEqual(parse_lines(store, ["초급 앰플 (Basic Ampoule) ×5"])[0].candidates, ("ID_Med_Ampoule_Uncommon",))
            # Even if an even newer Korean patch wasn't imported yet, canonical `(Basic Ampoule)` resolves exact=True!
            r_unimported = parse_lines(store, ["미등록신규번역앰플 (Basic Ampoule) ×3"])[0]
            self.assertTrue(r_unimported.exact)
            self.assertEqual(r_unimported.candidates, ("ID_Med_Ampoule_Uncommon",))
            self.assertEqual(r_unimported.qty, 3)

            # Unclosed wrapped line-1 tooltip resolves cleanly via stripped Korean prefix!
            iid_wrap, reason_wrap = resolve_hover(store, None, ["기술공 제작법 - 녹슨 집게 (Artificer"])
            self.assertEqual(iid_wrap, "ID_Rec_RustyTongs")
            self.assertEqual(reason_wrap, "dim")

            # 3. Cosmetic & Château Crafting scanner handles bilingual ingredient lines cleanly!
            self.assertEqual(
                resolve_item_name_for_scan(store, "더러운 바지 (Dirty Trousers)"),
                ("ID_Common_Trousers", "더러운 바지"),
            )
            ings_cos = parse_cosmetic_ingredient_lines(["더러운 바지 (Dirty Trousers) ×2"], store)
            self.assertEqual(len(ings_cos), 1)
            self.assertEqual(ings_cos[0]["item_id"], "ID_Common_Trousers")
            self.assertEqual(ings_cos[0]["required_qty"], 2)

            ings_craft = parse_crafting_material_lines(["필요 재료", "초석 (Saltpetre) 4 / 10"], store)
            self.assertEqual(len(ings_craft), 1)
            self.assertEqual(ings_craft[0]["item_id"], "ID_Common_Saltpetre")
            self.assertEqual(ings_craft[0]["required_qty"], 10)
            self.assertEqual(_detect_profession_from_text("보존 관리인 (Conservator)", store), "conservator")
            self.assertEqual(_detect_profession_from_text("기술공 (Artificer)", store), "artificer")

            # 4. Canonical Dictionary resolves renamed skills, professions, and places!
            self.assertEqual(resolve_canonical_entity(store.db, "skill", "식별력")[0], "mastery_cunning_discerning")
            self.assertEqual(resolve_canonical_entity(store.db, "skill", "안목")[0], "mastery_cunning_discerning")
            self.assertEqual(resolve_canonical_entity(store.db, "skill", "강인한 망막")[0], "mastery_phys_retinal_fortitude")
            self.assertEqual(identify_map_id_from_text("자크 다리 (Jacques Bridge)", store), "jacques_bridge")
            self.assertEqual(identify_map_id_from_text("자크교", store), "jacques_bridge")

            # 5. Quest OCR matches bilingual title + bilingual objective item (`초석 (Saltpetre) 20개를 찾으세요.`)!
            obs = ObservedQuest(
                source="tracker_ocr",
                title_raw="필수 생필품 (the bare necessities)",
                giver_raw="엘로이즈",
                pinned=True,
                objectives=(parse_objective_line("엘로이즈를 위해 초석 (Saltpetre) 20개를 찾으세요."),),
            )
            m_q = match_quest_observation(store, obs)
            self.assertEqual(m_q.confidence, "confirmed")
            self.assertEqual(m_q.matched_quest_id, "[메인] 엘루아즈 · 최소한의 생필품")

            # 6. Growth `[` scanner matches bilingual Mastery overview & bilingual/renamed Professions!
            ov_res = scan_growth_screen_bgr(
                None,
                store,
                persist_scan=False,
                ocr_boxes_override=[
                    {"text": "숙련", "x": 450, "y": 30, "w": 60, "h": 24},
                    {"text": "기교 (Cunning)", "x": 880, "y": 190, "w": 160, "h": 28},
                    {"text": "신체 (Physiology)", "x": 650, "y": 470, "w": 180, "h": 28},
                    {"text": "생존 (Survival)", "x": 1120, "y": 470, "w": 170, "h": 28},
                    {"text": "숙련 포인트", "x": 1480, "y": 480, "w": 120, "h": 26},
                    {"text": "3", "x": 1520, "y": 525, "w": 30, "h": 36},
                ],
            )
            self.assertEqual(ov_res.screen_kind, "mastery_overview")
            self.assertEqual(ov_res.remaining_points, 3)

            prof_res = scan_growth_screen_bgr(
                None,
                store,
                persist_scan=False,
                ocr_boxes_override=[
                    {"text": "직업", "x": 580, "y": 30, "w": 60, "h": 24},
                    {"text": "채집 직업", "x": 300, "y": 150, "w": 100, "h": 24},
                    {"text": "보존 관리인 (Conservator)", "x": 300, "y": 210, "w": 240, "h": 28},
                    {"text": "75 / 300", "x": 300, "y": 250, "w": 90, "h": 24},
                    {"text": "제작 직업", "x": 980, "y": 150, "w": 100, "h": 24},
                    {"text": "기술공 (Artificer)", "x": 980, "y": 210, "w": 200, "h": 28},
                    {"text": "150 / 300", "x": 980, "y": 250, "w": 95, "h": 24},
                ],
            )
            self.assertEqual(prof_res.screen_kind, "profession")
            self.assertEqual(dict(prof_res.scanned_professions), {"conservator": 75, "artificer": 150})
            store.db.close()


if __name__ == "__main__":
    unittest.main()
