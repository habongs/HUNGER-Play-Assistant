"""End-to-end regression suite for v3.5.0:
  1. Clipped stash border recovery, 64-bit vhash scroll overlap merge, & thread-safe IconLibrary reload
  2. Native pure-ctypes DXGI Desktop Duplication & fixed-size hardware sprite Compass HUD (`DeferWindowPos`)
  3. Practical non-combat quest expedition tips (`quest_tips.json` -> pins, briefing, quests API)
  4. Item drop locations, container odds (`%` / `1/N`), map spawn coordinates, hotspots, & HTML importer
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.parse import quote
import urllib.request

import numpy as np

# Isolate all storage paths BEFORE importing app modules so real user DB is never touched
_TMP_OBJ = tempfile.TemporaryDirectory()
for _env_k in ("LOCALAPPDATA", "APPDATA", "USERPROFILE"):
    os.environ[_env_k] = _TMP_OBJ.name

from auto_stock_sync import GridRowCell, merge_scrolled_rows
from compass_overlay import CompassReading, CompassTargetPin, plan_compass_pin_sprites
from core.api_service import AssistantAPIService
from core.dxgi_capture import DxgiRegionCapturer
from core.item_locations import (
    ensure_item_locations_schema,
    get_item_drop_locations,
    get_map_item_spawns,
    search_items_with_locations,
)
from core.onboarding import import_starter_catalog_for_game
from core.overlay_engine import ArgbOverlaySurface, batch_reposition_surfaces
from local_api import create_local_api_server
from quest_map_guide import lookup_quest_tip, resolve_map_quest_pins
from raid_briefing import build_raid_briefing
from store import Store
from tools.sync_companion_cosmetics import CatalogItemResolver
from tools.sync_companion_item_locations import parse_companion_location_html
from vision_v2.geometry import detect_slot_grids
from vision_v2.matcher import IconLibrary


def _make_scrolled_stash_frame(
    row_patterns: list[list[int]],
    *,
    clip_top_px: int = 0,
    clip_bottom_px: int = 0,
) -> np.ndarray:
    img = np.full((1080, 1920, 3), 12, dtype=np.uint8)
    cw, ch = 80, 80
    px_step, py_step = 84, 84
    ox, base_oy = 80, 200
    vp_top = base_oy + clip_top_px
    vp_bot = base_oy + len(row_patterns) * py_step - clip_bottom_px
    for r_idx, row_kinds in enumerate(row_patterns):
        cy = base_oy + r_idx * py_step
        for c_idx, kind in enumerate(row_kinds):
            cx = ox + c_idx * px_step
            cell = np.full((ch, cw, 3), 18, dtype=np.uint8)
            if kind > 0:
                rng = np.random.RandomState(2000 + kind)
                blocks = rng.randint(45, 190, size=(6, 6, 3), dtype=np.uint8)
                cell[22:58, 22:58] = np.repeat(np.repeat(blocks, 6, axis=0), 6, axis=1)
            border_col = (68, 68, 68)
            cell[0, :] = border_col
            cell[-1, :] = border_col
            cell[:, 0] = border_col
            cell[:, -1] = border_col
            if kind > 0 and c_idx == 3:
                cell[0, 10:70] = cell[24, 24]  # Simulate bright artwork obscuring top border
            y0 = max(vp_top, cy)
            y1 = min(vp_bot, cy + ch)
            if y1 > y0:
                img[y0:y1, cx : cx + cw] = cell[(y0 - cy) : (y1 - cy), :]
    return img


class TestV350FeaturesAndFixes(unittest.TestCase):
    def test_1_clipped_stash_rows_vhash_scroll_merge_and_thread_safe_library(self) -> None:
        # 1a. Thread-safe IconLibrary._sync_from_store_if_stale() on file-backed Store
        db_file = Path(_TMP_OBJ.name) / "v350_thread_test.sqlite3"
        st = Store(str(db_file))
        self.addCleanup(st.db.close)
        import_starter_catalog_for_game(st, "hunger")
        lib = IconLibrary(st)
        lib.reload()
        sample_id = next(iter(lib.active))
        icon = np.zeros((80, 80, 3), dtype=np.uint8)
        icon[18:62, 18:62] = (45, 185, 225)
        lib.learn_template(sample_id, icon, persist=True)
        st.icon_template_version += 1

        worker_err: list[Exception] = []

        def _bg() -> None:
            try:
                m = lib.identify(icon)
                self.assertEqual(m.item_id, sample_id)
            except Exception as exc:  # pragma: no cover
                worker_err.append(exc)

        th = threading.Thread(target=_bg)
        th.start()
        th.join()
        self.assertEqual(worker_err, [])

        # 1b. Clipped boundary row recovery + 2-clipped-row & 1-row scroll overlap merge
        full_rows = [
            [1, 2, 3, 4, 0, 5, 6, 0, 7, 8],
            [9, 0, 10, 11, 12, 0, 13, 14, 0, 15],
            [16, 17, 0, 18, 19, 20, 0, 21, 22, 0],
            [23, 0, 24, 25, 0, 26, 27, 28, 0, 29],
            [30, 31, 32, 0, 33, 34, 0, 35, 36, 37],
            [38, 0, 39, 40, 41, 0, 0, 0, 0, 0],
        ]
        f1 = _make_scrolled_stash_frame(full_rows[0:4], clip_bottom_px=10)
        f2 = _make_scrolled_stash_frame(full_rows[2:6], clip_top_px=12)
        _, g1 = detect_slot_grids(f1)
        _, g2 = detect_slot_grids(f2)
        self.assertEqual(g1[0].rows, 4)
        self.assertEqual(len(g1[0].cells), 40)
        self.assertEqual(g2[0].rows, 4)
        self.assertEqual(len(g2[0].cells), 40)

        def _to_rows(grid) -> list[tuple[GridRowCell, ...]]:
            by_r: dict[int, list[GridRowCell]] = {}
            for c in grid.cells:
                by_r.setdefault(c.row, []).append(
                    GridRowCell(
                        col=c.col,
                        empty=c.empty,
                        item_id=None,
                        qty=c.qty,
                        uncertain=not c.empty,
                        score=0.0,
                        source="",
                        marker="",
                        occluded=c.occluded,
                        vhash=c.vhash,
                    )
                )
            return [tuple(by_r[r]) for r in sorted(by_r)]

        ok1, m1, _ = merge_scrolled_rows([], _to_rows(g1[0]))
        ok2, m2, msg2 = merge_scrolled_rows(m1, _to_rows(g2[0]))
        self.assertTrue(ok1)
        self.assertTrue(ok2, msg2)
        self.assertEqual(len(m2), 6)

        # Unambiguous 1-row overlap fallback
        f3 = _make_scrolled_stash_frame(full_rows[3:6])
        _, g3 = detect_slot_grids(f3)
        ok3, m3, msg3 = merge_scrolled_rows(m1, _to_rows(g3[0]))
        self.assertTrue(ok3, msg3)
        self.assertEqual(len(m3), 6)

    def test_2_dxgi_capturer_and_fixed_size_hardware_sprite_compass_hud(self) -> None:
        cap = DxgiRegionCapturer()
        try:
            bgr = cap.capture((120, 40, 320, 44))
            if bgr is not None:
                self.assertEqual(bgr.shape, (44, 320, 3))
                self.assertEqual(bgr.dtype, np.uint8)
        finally:
            cap.close()

        targets = [
            CompassTargetPin(
                pin_id="temp:1",
                kind="temp",
                priority=-1,
                symbol="◈①",
                label="임시 경유지",
                color_hex="#FB7185",
                nx=0.60,
                ny=0.42,
                bearing_ko="남서",
                bearing_deg=212.0,
                meters=165,
                distance_text="165m",
                order_num=1,
                is_primary_route=True,
            ),
            CompassTargetPin(
                pin_id="quest:1",
                kind="quest",
                priority=2,
                symbol="Q1",
                label="예배당",
                color_hex="#53F291",
                nx=0.74,
                ny=0.61,
                bearing_ko="남",
                bearing_deg=188.0,
                meters=290,
                distance_text="290m",
            ),
        ]
        sprites = [ArgbOverlaySurface(name=f"t350_sp_{i}", exclude_capture=False) for i in range(4)]
        try:
            dib_sizes: set[tuple[int, int]] = set()
            pure_moves_cnt = 0
            for idx in range(60):
                rd = CompassReading(
                    heading_deg=180.0 + idx * 0.5,
                    cardinal_ko="남서",
                    confidence=0.75,
                    baseline_y=76,
                    px_per_deg=2.7718,
                    language="ko",
                    elapsed_ms=0.7,
                )
                placements = plan_compass_pin_sprites(rd, targets, full_w=1920, full_h=1080)
                self.assertEqual(len(placements), 2)
                moves = []
                uploaded = False
                for s_i, (pre_bgra, rx, ry) in enumerate(placements):
                    sp = sprites[s_i]
                    _, sw, sh, h_val = pre_bgra
                    dib_sizes.add((sw, sh))
                    if sys.platform == "win32" and sp.visible and sp._dib_size == (sw, sh) and sp._uploaded_bgra_hash == h_val:
                        moves.append((sp, 50 + rx, 50 + ry))
                    else:
                        sp.present(pre_bgra, x=50 + rx, y=50 + ry, global_alpha=245)
                        uploaded = True
                if moves:
                    batch_reposition_surfaces(moves)
                if not uploaded:
                    pure_moves_cnt += 1
            self.assertEqual(len(dib_sizes), 1)
            if sys.platform == "win32":
                self.assertGreaterEqual(pure_moves_cnt, 52)
        finally:
            for sp in sprites:
                sp.destroy()

    def test_3_quest_tips_resolution_and_non_combat_hygiene(self) -> None:
        st = Store(":memory:")
        self.addCleanup(st.db.close)
        import_starter_catalog_for_game(st, "hunger")
        tip_sinai = lookup_quest_tip("[메인] 엘루아즈 · 시나이산에서 내려와")
        self.assertIn("은 열쇠", tip_sinai)
        self.assertIn("금고", tip_sinai)
        # Patch title alias lookup (`꼭 필요한 것들` -> `최소한의 생필품`)
        self.assertIn("초석 20개", lookup_quest_tip("[메인] 엘루아즈 · 꼭 필요한 것들"))

        pins, _ = resolve_map_quest_pins(st, "sarlat_farm", include_reference_when_empty=True)
        self.assertTrue(any(p.tip_ko for p in pins))

        svc = AssistantAPIService(st)
        q_payload = svc.list_quests()
        self.assertTrue(any(q.get("tip_ko") for q in q_payload["quests"]))
        m_payload = svc.get_map_pins("sarlat_farm")
        self.assertTrue(any(p.get("tip_ko") for p in m_payload["pins"]))

        active_qid = next(k for k in st.planner.journal() if lookup_quest_tip(k))
        st.planner.set_state(active_qid, "in_progress", manual_confirmed=True)
        br = build_raid_briefing(st)
        self.assertTrue(any(q.get("tip_ko") for mp in br["maps"] for q in mp["quests"]))

    def test_4_item_drop_locations_seed_html_parser_and_http_endpoints(self) -> None:
        st = Store(":memory:", check_same_thread=False)
        self.addCleanup(st.db.close)
        import_starter_catalog_for_game(st, "hunger")
        ensure_item_locations_schema(st.db, seed=True)

        # Verify seeded item drop locations & map spawns work out-of-the-box
        matched_items = search_items_with_locations(st, "", limit=20)
        self.assertGreaterEqual(len(matched_items), 5)
        first_id = matched_items[0]["item_id"]
        loc_info = get_item_drop_locations(st, first_id)
        self.assertTrue(loc_info["has_locations"])
        self.assertGreater(loc_info["total_sources"], 0)
        best_mid = loc_info["best_map_id"] or "sarlat_farm"
        spawns = get_map_item_spawns(st, best_mid, first_id)
        self.assertGreater(spawns["total_points"], 0)

        # Test offline Companion HTML parser (`vr` + `v` odds cards + `HUNGER_ITEM_MAP`)
        sample_row = st.db.execute("SELECT id, en, ko FROM items WHERE active=1 LIMIT 1").fetchone()
        slug_test = sample_row["en"].lower().replace(" ", "-").replace("'", "")
        fake_html = f"""
        <!DOCTYPE html><html lang="ko"><head><title>테스트 보관함 — HUNGER Companion</title>
        <link rel="canonical" href="https://hunger-companion.com/ko/containers/test-box"></head>
        <body>
        <div class="vr r-rare" data-name="{sample_row['ko']}">
          <a class="vr-a" href="/ko/items/{slug_test}"><span class="vr-n">{sample_row['ko']}</span></a>
          <span class="vr-f"><button type="button" class="odds b2" data-tip="드롭 확률: 17.45%">1/6</button></span>
        </div>
        <script>
        window.HUNGER_ITEM_MAP = {{"container":"test-box","maps":[{{"slug":"sarlat-farm","width":4096,"height":4096,"points":[{{"x":2048,"y":1024,"cl":"테스트 보관함","ns":"test-box","sc":75}},{{"x":2060,"y":1030,"cl":"테스트 보관함","ns":"test-box","sc":75}}]}}]}};
        </script></body></html>
        """
        resolver = CatalogItemResolver(st.db)
        kind, s_list, p_list = parse_companion_location_html(fake_html, resolver)
        self.assertEqual(kind, "container")
        self.assertEqual(len(s_list), 1)
        self.assertAlmostEqual(s_list[0]["drop_chance_pct"], 17.45, places=2)
        self.assertEqual(len(p_list), 2)

        # Test live loopback HTTP REST endpoints
        srv = create_local_api_server(st, host="127.0.0.1", port=0)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            req_imp = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/items/locations/import",
                data=json.dumps({"filename": "test-box.html", "html_text": fake_html}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_imp, timeout=5) as resp:
                imp_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(imp_res["ok"])
            self.assertEqual(imp_res["imported_points"], 2)

            enc_id = quote(sample_row["id"], safe="")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/items/{enc_id}", timeout=5) as resp:
                det = json.loads(resp.read().decode("utf-8"))
            self.assertIn("drop_locations", det["item"])
            self.assertTrue(det["item"]["drop_locations"]["has_locations"])

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/maps/sarlat_farm/item-spawns?item_id={enc_id}", timeout=5
            ) as resp:
                sp_api = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(sp_api["total_points"], 2)
            self.assertGreaterEqual(len(sp_api["hotspots"]), 1)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
