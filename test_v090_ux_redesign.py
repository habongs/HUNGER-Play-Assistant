"""End-to-end tests for v0.9.0 Gamer UX Redesign & Unified Launch (Sprints 1-3):
- Sprint 1: CompanionRuntime integrated HTTP lifecycle (`integrated=True`), port fallback,
  App unified single-launch mode with sleek MiniControlBar + hidden legacy window + clean shutdown.
- Sprint 2: Raid Briefing engine (`raid_briefing.py`) with key ownership checks & recommended map,
  Map Pin Calibration (`POST /api/maps/pin-override` & `pin-reset`) reflected immediately in `]` pins,
  Map image whitelist, and Live Overlay Settings (`GET/POST /api/settings/overlay`).
- Sprint 3: 0.8s Verdict-First Compact Hover Card (`Border.compact`), Full-Bag Live Swap Advice
  (`loot_hint.full_bag_swap_line`), and radial Map Pin Overlap De-cluttering (`declutter_pin_positions`).
"""

from __future__ import annotations

from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

from companion_runtime import CompanionRuntime, running_url
from core.api_service import AssistantAPIService
from hover_border import Border
from local_api import create_local_api_server
from loot_hint import full_bag_swap_line
from map_overlay import declutter_pin_positions
from quest_map_guide import resolve_map_quest_pins
from raid_briefing import build_raid_briefing
from recommendation import sync_catalog_objectives
from store import Store


def _seed_v090_store(db_path: Path) -> Store:
    s = Store(db_path, check_same_thread=True)
    rows = [
        ("ID_Mat_Rag", "Damp Rag", "축축한 헝겊", "축축한 헝겊", "Materials", "Common", 60, 10, "C",
         json.dumps(["[메인] 엘루아즈 · 최소한의 생필품 ×5"], ensure_ascii=False), 1),
        ("ID_Mat_Flour", "Flour", "밀가루", "밀가루", "Materials", "Common", 30, 10, "C",
         json.dumps(["[메인] 엘루아즈 · 반죽 만들기 ×10"], ensure_ascii=False), 1),
        ("ID_Key_Undercroft", "Undercroft Key", "지하 납골당 열쇠", "지하 납골당 열쇠", "Keys", "Epic", 800, 1, "S", "[]", 1),
        ("ID_Quest_Preserved", "Preserved Hand", "보존된 손", "보존된 손", "Quest", "Rare", 100, 1, "B",
         json.dumps(["[메인] 피로 · 옛 시대의 보존물 ×1"], ensure_ascii=False), 1),
        ("ID_Junk_Stone", "Pebble", "자갈", "자갈", "Generic", "Common", 20, 5, "D", "[]", 1),
        ("ID_Val_Goblet", "Silver Goblet", "은잔", "은잔", "Trophies", "Rare", 1500, 1, "S", "[]", 1),
    ]
    with s.db:
        s.db.executemany(
            "INSERT INTO items(id,en,ko,base_ko,category,rarity,price,stack,tier,quests,active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        for iid, en, ko, *_ in rows:
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, en, en.lower()))
            s.db.execute("INSERT OR IGNORE INTO aliases(id,name,normalized) VALUES(?,?,?)", (iid, ko, ko))
        sync_catalog_objectives(s)
    s.invalidate_caches()
    return s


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


class TestV090UnifiedRuntimeAndAPIs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "v090.sqlite3"
        self.store = _seed_v090_store(self.db_path)
        self.addCleanup(self.store.db.close)

    def test_sprint1_companion_runtime_integrated_health_and_clean_shutdown(self):
        with CompanionRuntime(self.db_path, port=0) as rt:
            self.assertTrue(rt.url.startswith("http://127.0.0.1:"))
            port = int(urlparse(rt.url).port)
            self.assertEqual(running_url(port), rt.url)
            status, health = _http_json(port, "GET", "/api/health")
            self.assertEqual(status, 200)
            self.assertTrue(health["integrated"])
            from core.api_service import APP_VERSION
            self.assertEqual(health["version"], APP_VERSION)
        # After exit, server must be shut down cleanly
        self.assertIsNone(running_url(port))

    def test_sprint1_unified_app_launches_mini_bar_hides_legacy_root_and_closes_cleanly(self):
        import app as app_mod

        root = tk.Tk()
        with patch.object(app_mod, "DB", self.db_path):
            # Force ephemeral port=0 so test never collides with a running instance on 4173
            orig_init = CompanionRuntime.__init__

            def _init_port0(self_rt, db_p, port=4173):
                orig_init(self_rt, db_p, port=0)

            with patch.object(CompanionRuntime, "__init__", _init_port0):
                a = app_mod.App(root, start_companion=True, open_dashboard=False)
                try:
                    root.update()
                    self.assertIsNotNone(a.companion)
                    self.assertIsNotNone(a.mini_bar)
                    self.assertTrue(a.companion.url.startswith("http://127.0.0.1:"))
                    # Legacy root starts hidden while MiniControlBar keeps host active
                    self.assertFalse(a.root.winfo_viewable())
                    self.assertTrue(a.is_host_active())
                    # Opening and hiding advanced window preserves companion & mini bar
                    a.show_advanced_window()
                    root.update()
                    self.assertTrue(a.root.winfo_viewable())
                    a.hide_advanced_window()
                    root.update()
                    self.assertFalse(a.root.winfo_viewable())
                    self.assertTrue(a.is_host_active())
                finally:
                    port = int(urlparse(a.companion.url).port) if a.companion and a.companion.url else 0
                    a.close()
                    if port:
                        self.assertIsNone(running_url(port))

    def test_sprint2_raid_briefing_map_calibration_and_overlay_settings_http_e2e(self):
        # Active quests: Sarlat (Preserves of Old -> needs Undercroft Key) + Jacques Bridge (Bare Necessities)
        self.store.planner.set_state("[메인] 엘루아즈 · 최소한의 생필품", "pinned", manual_confirmed=True)
        self.store.planner.set_state("[메인] 피로 · 옛 시대의 보존물", "in_progress", manual_confirmed=True)
        self.store.put("ID_Key_Undercroft", "stash", 1)

        brief = build_raid_briefing(self.store)
        sarlat = next(m for m in brief["maps"] if m["map_id"] == "sarlat_farm")
        self.assertEqual(sarlat["active_quest_count"], 1)
        self.assertEqual(len(sarlat["keys"]), 1)
        self.assertEqual(sarlat["keys"][0]["item_id"], "ID_Key_Undercroft")
        self.assertTrue(sarlat["keys"][0]["in_stash"])
        self.assertFalse(sarlat["keys"][0]["ready"])
        self.store.put("ID_Key_Undercroft", "bag", 1)
        brief_carried = build_raid_briefing(self.store)
        sarlat_carried = next(m for m in brief_carried["maps"] if m["map_id"] == "sarlat_farm")
        self.assertTrue(sarlat_carried["keys"][0]["ready"])

        # Start loopback API server on ephemeral port and verify all v0.9.0 endpoints
        srv = create_local_api_server(Store(self.db_path, check_same_thread=False), port=0, integrated=True)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_port
            st, bdata = _http_json(port, "GET", "/api/briefing")
            self.assertEqual(st, 200)
            self.assertEqual(len(bdata["maps"]), 3)

            # Pin calibration override + immediate visibility in resolve_map_quest_pins + reset
            st, cal = _http_json(
                port,
                "POST",
                "/api/maps/pin-override",
                {
                    "map_id": "sarlat_farm",
                    "quest_id": "[메인] 피로 · 옛 시대의 보존물",
                    "nx": 0.777,
                    "ny": 0.888,
                    "label": "납골당 보정",
                },
            )
            self.assertEqual(st, 200)
            self.assertTrue(cal["ok"])
            pins, _ = resolve_map_quest_pins(self.store, "sarlat_farm")
            self.assertEqual(len(pins), 1)
            self.assertAlmostEqual(pins[0].nx, 0.777, places=3)
            self.assertAlmostEqual(pins[0].ny, 0.888, places=3)
            self.assertEqual(pins[0].precision, "user_bookmark")

            st, rst = _http_json(
                port,
                "POST",
                "/api/maps/pin-reset",
                {"map_id": "sarlat_farm", "quest_id": "[메인] 피로 · 옛 시대의 보존물"},
            )
            self.assertEqual(st, 200)
            self.assertEqual(rst["deleted"], 1)
            pins2, _ = resolve_map_quest_pins(self.store, "sarlat_farm")
            self.assertAlmostEqual(pins2[0].nx, 0.695, places=3)

            # Strict whitelist rejects unknown map IDs / path traversal
            st_bad, _ = _http_json(port, "GET", "/api/maps/unknown_map/pins")
            self.assertEqual(st_bad, 404)

            # Live overlay settings round-trip
            st, ov0 = _http_json(port, "GET", "/api/settings/overlay")
            self.assertEqual(st, 200)
            self.assertEqual(ov0["future_alpha_pct"], 70)
            self.assertTrue(ov0["hover_compact"])

            st, ov1 = _http_json(
                port,
                "POST",
                "/api/settings/overlay",
                {"high_price": 1200, "future_alpha_pct": 85, "hover_compact": False},
            )
            self.assertEqual(st, 200)
            self.assertEqual(ov1["settings"]["high_price"], 1200)
            self.assertEqual(ov1["settings"]["future_alpha_pct"], 85)
            self.assertFalse(ov1["settings"]["hover_compact"])
        finally:
            srv.shutdown()
            srv.server_close()
            srv.assistant_service.close()
            srv.assistant_service.store.db.close()

    def test_sprint3_compact_verdict_card_full_bag_swap_hint_and_pin_declutter(self):
        # 1. Full-bag live swap advice: bag has Pebble (20 copper x 1), hovering Silver Goblet (1500 copper)
        self.store.put("ID_Junk_Stone", "stash", 0)
        self.store.put("ID_Junk_Stone", "bag", 1)
        self.store.put("ID_Val_Goblet", "stash", 0)
        self.store.put("ID_Val_Goblet", "bag", 0)

        # Not full -> silent!
        self.assertEqual(full_bag_swap_line(self.store, "ID_Val_Goblet", "화면 가방 17/18칸", 1), "")
        # Full (18/18) -> concise 1-line safe copper-gain swap suggestion!
        line = full_bag_swap_line(self.store, "ID_Val_Goblet", "화면 가방 18/18칸", 1)
        self.assertIn("교체 추천", line)
        self.assertIn("자갈", line)
        self.assertIn("+1,480동", line)

        # 2. Compact Verdict Card selects <= 3 high-signal lines & strips repetitive [profile] prefix
        root = tk.Tk()
        root.withdraw()
        try:
            b = Border(root, compact=True)
            verbose_detail = "\n".join([
                "교체 추천: [자갈 ×1] 비우고 획득 (+1,480동)",
                "화면 가방 18/18칸 · 현재 묶음 ×1",
                "[가브리엘 Lv.24] 창고 0 · 가방 0 · 기준가 1,500동",
                "퀘스트: 꼭 필요한 것들 · 추가 2개 필요",
                "진행 중인 퀘스트 참고 문구",
            ])
            compact_lines = b._select_lines(verbose_detail)
            self.assertEqual(len(compact_lines), 3)
            self.assertTrue(compact_lines[0].startswith("교체 추천"))
            self.assertTrue(compact_lines[1].startswith("퀘스트:"))
            self.assertTrue(compact_lines[2].startswith("창고 0"))
            self.assertNotIn("[가브리엘", compact_lines[2])

            b.compact = False
            self.assertEqual(len(b._select_lines(verbose_detail)), 5)
            b.destroy()
        finally:
            root.destroy()

        # 3. Radial pin overlap de-cluttering separates same-building pins while keeping distant pins intact
        raw = [(500, 500), (502, 501), (200, 200)]
        spread = declutter_pin_positions(raw, (0, 0, 1024, 1024), min_dist=28, spread_radius=18)
        d01 = ((spread[0][0] - spread[1][0]) ** 2 + (spread[0][1] - spread[1][1]) ** 2) ** 0.5
        self.assertGreaterEqual(d01, 28.0)
        self.assertEqual(spread[2], (200, 200))


if __name__ == "__main__":
    unittest.main()
