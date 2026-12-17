"""Comprehensive v2.3.0 regression & feature tests:
  1. Bugfix #1: SharedFrameBroker + GDISrccopyCaptureBackend forward `expected_hwnd` cleanly
     to `capture_window_region_bgr_fast`, restoring FullSlotOverlaySession & future-quest ('미') borders.
  2. F4 Stash Scan hotkey plumbing & Auto-Collapsing Bottom-Right Hotkey HUD -> 1-line whisper pill.
  3. Full Lv.10->Lv.100 (91pt) Staged Mastery Roadmap, category-switch directives, branch sub-tree
     frame highlights + directional arrows overlay, and ranked surplus sub-recommendations.
  4. 3-Tier Hybrid AI Command Assistant (Tier 0 Local Korean Parser, Tier 1 Free Web Prompt Bridge,
     Tier 2 Mocked Gemini/OpenAI/Ollama BYOK + API key masking + non-combat safety allow-list).
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

from core.ai_commander import (
    apply_command_plan,
    build_external_ai_prompt,
    call_byok_llm,
    get_ai_config,
    parse_ai_json_response,
    parse_local_command,
    save_ai_config,
)
from core.api_service import APP_VERSION, AssistantAPIService
from core.capture_backends import DXGIDxcamCaptureBackend, GDISrccopyCaptureBackend
from core.desktop_launcher import (
    create_desktop_shortcut,
    request_graceful_shutdown,
    should_replace_running_instance,
    verify_runtime_integrity,
)
from core.frame_broker import SharedFrameBroker
from core.mastery_roadmap import MAX_MASTERY_POINTS, build_full_mastery_roadmap
from full_slot_overlay import FullSlotOverlaySession
from growth import GrowthGuide, scan_growth_screen_bgr
from growth_scan_overlay import GrowthScanOverlayWindow
from hotkey_hud import (
    DEFAULT_HOTKEY_HUD_AUTO_COLLAPSE_SEC,
    DEFAULT_HOTKEY_HUD_CORNER,
    HotkeyHudController,
    build_collapsed_whisper_text,
    build_hotkey_hud_entries,
    compute_corner_geometry,
)
from local_api import create_local_api_server
from store import Store
from vision_v2.engine import IdentifiedSlot, ScreenAnalysis
from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry
from vision_v2.matcher import MatchResult


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _make_seeded_store(td: str) -> Store:
    items_path = Path(td) / "items_db.json"
    items_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "items": [
                    {
                        "id": "ID_Future_Charcoal",
                        "en": "Charcoal",
                        "ko": "목탄",
                        "category": "Generic",
                        "rarity": "Common",
                        "base_price": 120,
                        "max_stack": 20,
                        "tier": "I",
                        "quests": ["[메인] 엘로이즈 · 꼭 필요한 것들 (×5)"],
                    },
                    {
                        "id": "ID_Valuable_Gem",
                        "en": "Jade Stone",
                        "ko": "비취 원석",
                        "category": "Valuables",
                        "rarity": "Rare",
                        "base_price": 2500,
                        "max_stack": 5,
                        "tier": "II",
                        "quests": [],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    st = Store(Path(td) / "v230.sqlite3", check_same_thread=False)
    st.import_items(items_path)
    return st


class _DummyTargetSample:
    def __init__(self, hwnd: int, bounds: tuple[int, int, int, int]):
        self.hwnd = hwnd
        self.bounds = bounds


class _DummyFullOverlay:
    def __init__(self):
        self.visible = False
        self.future_alpha = 179
        self.last_marks = ()
        self.show_calls = 0

    def show(self, marks, _bounds):
        self.visible = True
        self.last_marks = marks
        self.show_calls += 1

    def hide(self):
        self.visible = False


class _DummyVisionEngine:
    class _Lib:
        def reload(self):
            pass

    def __init__(self, analysis: ScreenAnalysis):
        self.library = self._Lib()
        self._analysis = analysis

    def analyze_screen(self, _bgr, **_kw):
        return self._analysis


class TestV230FutureFixRoadmapHudAndAI(unittest.TestCase):
    def test_shared_frame_broker_forwards_expected_hwnd_and_emits_future_quest_marks(self):
        # 1. GDISrccopyCaptureBackend & SharedFrameBroker forward expected_hwnd cleanly (and support 1-arg mocks)
        received_hwnds: list[int | None] = []

        def fake_gdi_with_hwnd(bounds, *, expected_hwnd=None):
            received_hwnds.append(expected_hwnd)
            return np.full((120, 200, 3), 32, dtype=np.uint8)

        gdi = GDISrccopyCaptureBackend(capture_fn=fake_gdi_with_hwnd)
        broker = SharedFrameBroker(gdi, ttl_sec=0.02)
        snap = broker.get_frame(98765, (0, 0, 200, 120))
        self.assertIsNotNone(snap)
        self.assertEqual(received_hwnds, [98765])

        # Legacy 1-arg mock backend still works without TypeError
        legacy_broker = SharedFrameBroker(lambda _b: np.zeros((32, 32, 3), dtype=np.uint8))
        self.assertIsNotNone(legacy_broker.get_frame(111, (0, 0, 32, 32)))

        # DXGIDxcam fallback forwards expected_hwnd when dxcam is unavailable
        dx = DXGIDxcamCaptureBackend(fallback=gdi)
        dx._failed_init = True
        dx.capture((0, 0, 200, 120), expected_hwnd=54321)
        self.assertEqual(received_hwnds[-1], 54321)

        # 2. End-to-end FullSlotOverlaySession via SharedFrameBroker emits future quest ('미', #FBBF24) marks
        with tempfile.TemporaryDirectory() as td:
            st = _make_seeded_store(td)
            try:
                # Ensure Charcoal is a future main quest (reference_candidate, not active)
                cell = DetectedCell(
                    x=40, y=140, w=80, h=80, row=0, col=0,
                    empty=False, blocked=False, highlighted=False,
                    border_contrast=25.0, interior_std=30.0, occluded=False, qty=2,
                )
                ident = IdentifiedSlot(
                    cell=cell,
                    region="stash",
                    match=MatchResult(item_id="ID_Future_Charcoal", score=0.95, margin=0.25, source="v2_template", uncertain=False),
                    hint=None,
                )
                geom = GridGeometry(pitch=84, slot_size=80, gutter=4, scale=1.0, confidence=0.95)
                analysis = ScreenAnalysis(
                    screen_type="stash_split",
                    geometry=geom,
                    landmark=None,
                    grids=(DetectedGrid(cells=(cell,), origin=(40, 140), rows=1, cols=1, cell_w=80, cell_h=80, pitch=84, region="stash"),),
                    identified=(ident,),
                    tooltip=None,
                    elapsed_ms=12.0,
                    total_slots=1,
                    occluded_slots=0,
                )
                overlay = _DummyFullOverlay()
                statuses: list[str] = []
                sess = FullSlotOverlaySession(
                    st,
                    lambda: _DummyTargetSample(98765, (0, 0, 1920, 1080)),
                    overlay,
                    1000,
                    statuses.append,
                    engine=_DummyVisionEngine(analysis),
                    frame_broker=SharedFrameBroker(GDISrccopyCaptureBackend(capture_fn=fake_gdi_with_hwnd)),
                )
                try:
                    t0 = 100.0
                    sess.tick(t0)
                    # Wait briefly for worker thread to push result
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline and overlay.show_calls == 0:
                        time.sleep(0.02)
                        sess.tick(t0 + 0.05)
                    self.assertEqual(overlay.show_calls, 1)
                    self.assertEqual(len(overlay.last_marks), 1)
                    self.assertEqual(overlay.last_marks[0].tag, "미")
                    self.assertEqual(overlay.last_marks[0].color, "#FBBF24")
                    self.assertFalse(any("오류" in s for s in statuses))
                finally:
                    sess.close()
            finally:
                st.db.close()

    def test_hotkey_hud_auto_collapse_whisper_pill_and_f4_stash_mirror(self):
        rows = build_hotkey_hud_entries(radial_short="마우스 뒤로", overlay_on=False, context="inventory")
        keys = [r.key for r in rows]
        self.assertIn("F4", keys)
        f4_row = next(r for r in rows if r.key == "F4")
        self.assertTrue(f4_row.active)
        self.assertIn("창고", f4_row.label)

        whisper_off = build_collapsed_whisper_text(radial_short="마우스 뒤로", overlay_on=False)
        self.assertIn("F6", whisper_off)
        self.assertIn("오버레이 펼치기", whisper_off)
        self.assertIn("F4", whisper_off)

        root = tk.Tk()
        root.withdraw()
        try:
            now = [100.0]
            ov_on = [False]
            ctx = ["default"]
            ctrl = HotkeyHudController(
                root,
                enabled=True,
                alpha_pct=60,
                auto_collapse_sec=7,
                radial_short_provider=lambda: "\\",
                overlay_on_provider=lambda: ov_on[0],
                window_provider=lambda _t: (777, (0, 0, 1920, 1080)),
                context_provider=lambda: ctx[0],
                now_provider=lambda: now[0],
            )
            try:
                # Initially expanded
                self.assertTrue(ctrl.refresh_now())
                self.assertFalse(ctrl.collapsed)

                # Still expanded at +6.5s
                now[0] = 106.5
                ctrl.refresh_now()
                self.assertFalse(ctrl.collapsed)

                # Auto-collapses to 1-line whisper pill at +7.1s!
                now[0] = 107.1
                ctrl.refresh_now()
                self.assertTrue(ctrl.collapsed)

                # Context or overlay change immediately re-expands for another 7s!
                ov_on[0] = True
                now[0] = 108.0
                ctrl.refresh_now()
                self.assertFalse(ctrl.collapsed)

                # Collapses again after another 7s
                now[0] = 115.5
                ctrl.refresh_now()
                self.assertTrue(ctrl.collapsed)

                # Setting auto_collapse_sec=0 keeps it permanently expanded
                ctrl.configure(auto_collapse_sec=0)
                now[0] = 999.0
                ctrl.refresh_now()
                self.assertFalse(ctrl.collapsed)
            finally:
                ctrl.destroy()
        finally:
            root.destroy()

    def test_lv100_mastery_roadmap_category_switch_surplus_and_branch_overlay(self):
        with tempfile.TemporaryDirectory() as td:
            st = _make_seeded_store(td)
            try:
                guide = GrowthGuide(st)
                # Use gather_craft build (alternates cunning -> physiology -> cunning -> physiology -> survival!)
                guide.set_active_build("preset_gather_craft")
                st.profiles.update(st.active_profile_id, character_level=20, mastery_points=5)

                rm0 = build_full_mastery_roadmap(st)
                self.assertEqual(rm0.max_mastery_points, MAX_MASTERY_POINTS)
                self.assertIsNotNone(rm0.active_stage)
                self.assertEqual(rm0.active_stage.branch, "cunning")
                self.assertEqual(rm0.active_stage.skill_id, "mastery_cunning_discerning")
                self.assertGreater(rm0.surplus_points_at_100, 0)
                self.assertGreaterEqual(len(rm0.surplus_recommendations), 3)
                # Check explicit category switch transitions exist in stages
                switches = [s for s in rm0.stages if s.branch_switch_from is not None]
                self.assertGreaterEqual(len(switches), 2)

                # Now complete Stage 1 (Discerning 5/5) -> active stage MUST shift to physiology (Iron Spine)!
                guide.set_user_skill_rank("mastery_cunning_discerning", 5)
                rm1 = build_full_mastery_roadmap(st)
                self.assertEqual(rm1.active_stage.branch, "physiology")
                self.assertEqual(rm1.active_stage.skill_id, "mastery_phys_iron_spine")
                # Viewing Cunning branch now MUST display a prominent category-switch banner directing to Physiology!
                cunning_bg = rm1.branch_guides["cunning"]
                self.assertFalse(cunning_bg.is_active_branch)
                self.assertIn("신체", cunning_bg.switch_banner)
                self.assertIn("무쇠 척추", cunning_bg.switch_banner)

                # Smoke-test GrowthScanOverlayWindow rendering branch frames + directional arrows + switch banner
                fake_bgr = np.full((1080, 1920, 3), 20, dtype=np.uint8)
                ocr_boxes = [
                    {"text": "기교", "x": 120, "y": 110, "w": 60, "h": 28},
                    {"text": "안목", "x": 220, "y": 240, "w": 90, "h": 28},
                    {"text": "대체 탈출로", "x": 420, "y": 240, "w": 110, "h": 28},
                    {"text": "살금살금", "x": 220, "y": 380, "w": 100, "h": 28},
                    {"text": "티어 1", "x": 80, "y": 240, "w": 60, "h": 24},
                    {"text": "숙련 포인트", "x": 1520, "y": 540, "w": 120, "h": 28},
                ]
                scan_res = scan_growth_screen_bgr(fake_bgr, st, persist_scan=False, ocr_boxes_override=ocr_boxes)
                self.assertEqual(scan_res.screen_kind, "mastery_branch")
                self.assertEqual(scan_res.detected_branch, "cunning")
                self.assertGreaterEqual(len(scan_res.node_boxes), 2)

                root = tk.Tk()
                root.withdraw()
                try:
                    ov = GrowthScanOverlayWindow(root)
                    try:
                        ov.show(scan_res, (0, 0, 1920, 1080), roadmap=rm1)
                        self.assertTrue(ov.visible)
                        # Verify canvas rendered items including banner, frames, and directional arrows!
                        items = ov.canvas.find_all()
                        self.assertGreater(len(items), 12)
                        lines_with_arrow = [
                            i for i in items
                            if ov.canvas.type(i) == "line" and ov.canvas.itemcget(i, "arrow") == "last"
                        ]
                        self.assertGreaterEqual(len(lines_with_arrow), 1)
                    finally:
                        ov.destroy()
                finally:
                    root.destroy()
            finally:
                st.db.close()

    def test_three_tier_ai_commander_local_bridge_byok_and_rest_api(self):
        with tempfile.TemporaryDirectory() as td:
            st = _make_seeded_store(td)
            try:
                svc = AssistantAPIService(st)

                # 1. Tier 0 Local Korean multi-intent command: Hugo + carry build + 2 professions
                plan0 = parse_local_command(
                    st, "휴고 새로 키우고 보관·운반형으로 설정하고 수집가 50 야금술사 30으로 맞춰줘"
                )
                self.assertTrue(plan0.ok)
                self.assertEqual(plan0.tier, "local")
                atypes = [a["type"] for a in plan0.actions]
                self.assertIn("create_profile", atypes)
                self.assertIn("set_active_build", atypes)
                self.assertIn("set_professions", atypes)

                applied = apply_command_plan(svc, list(plan0.actions))
                self.assertTrue(applied["ok"])
                self.assertEqual(st.profiles.active().character_key, "hugo")
                self.assertEqual(GrowthGuide(st).active_build()["build_id"], "preset_carry_storage")
                profs = {p["name"]: p["level"] for p in svc.list_professions()["professions"]}
                self.assertEqual(profs.get("scavenger"), 50)
                self.assertEqual(profs.get("metallurgist"), 30)

                # 2. Tier 0 Combat-focused prompt -> emits non-combat safety warning & builds safe alternative
                plan_combat = parse_local_command(st, "에바 새로 키우고 전투 집중형으로 키우고 싶어 레벨 15")
                self.assertTrue(plan_combat.ok)
                self.assertTrue(any("비전투" in w for w in plan_combat.warnings))

                # 3. Tier 0 Custom skill-order build + item target + overlay settings
                plan_custom = parse_local_command(
                    st,
                    "스킬 순서 안목 5 무쇠 척추 5 지구력 5 커스텀 빌드 만들어줘 고가 기준 1800동 단축키 HUD 12초 후 자동 접기 목탄 15개 목표로",
                )
                self.assertTrue(plan_custom.ok)
                custom_types = {a["type"] for a in plan_custom.actions}
                self.assertIn("create_custom_build", custom_types)
                self.assertIn("update_overlay_settings", custom_types)
                self.assertIn("set_item_target", custom_types)
                apply_command_plan(svc, list(plan_custom.actions))
                self.assertEqual(svc.get_overlay_settings()["high_price"], 1800)
                self.assertEqual(svc.get_overlay_settings()["hotkey_hud_auto_collapse_sec"], 12)
                self.assertEqual(st.pref("ID_Future_Charcoal")["target"], 15)

                # 4. Tier 1 Free Web AI Prompt Bridge + strict allow-list & combat rejection
                bridge = build_external_ai_prompt(st, "휴고 솔로 운반 최적화 짜줘")
                self.assertTrue(bridge["ok"])
                self.assertIn("mastery_phys_iron_spine", bridge["prompt"])
                self.assertIn("근접 전투/총기술", bridge["prompt"])

                malicious_reply = """```json
                {
                  "summary": "테스트 계획",
                  "actions": [
                    {"type": "run_shell", "cmd": "whoami"},
                    {"type": "create_custom_build", "name": "혼합 테스트", "color_hex": "#A855F7", "steps": [
                      {"skill_id": "mastery_arms_parry_cheat", "target_rank": 5},
                      {"skill_id": "mastery_phys_iron_spine", "target_rank": 5, "reason": "가방 +5"}
                    ]}
                  ]
                }
                ```"""
                parsed = parse_ai_json_response(st, malicious_reply)
                self.assertTrue(parsed.ok)
                self.assertEqual(len(parsed.actions), 1)
                self.assertEqual(parsed.actions[0]["type"], "create_custom_build")
                self.assertEqual(len(parsed.actions[0]["steps"]), 1)
                self.assertEqual(parsed.actions[0]["steps"][0]["skill_id"], "mastery_phys_iron_spine")
                self.assertTrue(any("차단됨" in w for w in parsed.warnings))
                self.assertTrue(any("제외됨" in w for w in parsed.warnings))

                # 5. Tier 2 BYOK Config masking + Mocked Gemini & Ollama responses (ZERO real HTTP!)
                save_ai_config(st, {"provider": "gemini", "api_key": "AIzaSy-SECRET-TEST-KEY-9876"})
                cfg = get_ai_config(st)
                self.assertTrue(cfg["has_api_key"])
                self.assertNotIn("SECRET", cfg["api_key_masked"])
                self.assertTrue(cfg["api_key_masked"].endswith("9876"))

                def fake_gemini_post(url, payload, headers, _timeout):
                    self.assertIn("generateContent", url)
                    self.assertEqual(headers.get("x-goog-api-key"), "AIzaSy-SECRET-TEST-KEY-9876")
                    return {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {
                                                    "summary": "Gemini 제안",
                                                    "actions": [{"type": "set_active_build", "build_id": "preset_farming_efficiency"}],
                                                }
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    }

                byok_plan = call_byok_llm(st, "파밍 효율형으로 바꿔줘", http_post_fn=fake_gemini_post)
                self.assertTrue(byok_plan.ok)
                self.assertEqual(byok_plan.tier, "byok")
                self.assertEqual(byok_plan.actions[0]["build_id"], "preset_farming_efficiency")

                # Local Ollama requires ZERO API key
                save_ai_config(st, {"provider": "ollama", "clear_api_key": True})
                self.assertFalse(get_ai_config(st)["has_api_key"])

                def fake_ollama_post(url, payload, headers, _timeout):
                    self.assertTrue(url.endswith("/api/chat"))
                    self.assertEqual(headers, {})
                    return {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Ollama 제안",
                                    "actions": [{"type": "update_overlay_settings", "hotkey_hud_auto_collapse_sec": 5}],
                                }
                            )
                        }
                    }

                ol_plan = call_byok_llm(st, "HUD 5초 후 접기", http_post_fn=fake_ollama_post)
                self.assertTrue(ol_plan.ok)
                self.assertEqual(ol_plan.actions[0]["hotkey_hud_auto_collapse_sec"], 5)

                # 6. End-to-End Local HTTP REST API & static ES module serving
                srv = create_local_api_server(svc, host="127.0.0.1", port=0)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    code, h = _http_json(f"{base}/api/health")
                    self.assertEqual(code, 200)
                    self.assertEqual(h["version"], APP_VERSION)
                    self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+")

                    code, rm_json = _http_json(f"{base}/api/growth/roadmap")
                    self.assertEqual(code, 200)
                    self.assertEqual(rm_json["max_mastery_points"], 91)
                    self.assertIn("surplus_recommendations", rm_json)

                    code, ov_set = _http_json(f"{base}/api/settings/overlay")
                    self.assertEqual(code, 200)
                    self.assertIn("hotkey_hud_auto_collapse_sec", ov_set)
                    with self.assertRaises(HTTPError) as err_ctx:
                        _http_json(f"{base}/api/settings/overlay", "POST", {"hotkey_hud_auto_collapse_sec": 99})
                    self.assertEqual(err_ctx.exception.code, 400)

                    # F4 live stash preview mirror endpoint
                    code, sync_empty = _http_json(f"{base}/api/stash/sync-preview")
                    self.assertEqual(code, 200)
                    self.assertIsNone(sync_empty["preview"])

                    # AI endpoints
                    code, ai_cfg = _http_json(f"{base}/api/ai/config")
                    self.assertEqual(code, 200)
                    self.assertEqual(ai_cfg["provider"], "ollama")

                    code, ai_plan = _http_json(
                        f"{base}/api/ai/plan", "POST", {"prompt": "고가 기준 2200동으로 바꿔줘", "mode": "local"}
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(ai_plan["ok"])
                    code, ai_res = _http_json(f"{base}/api/ai/apply", "POST", {"actions": ai_plan["actions"]})
                    self.assertEqual(code, 200)
                    self.assertEqual(ai_res["applied_count"], 1)
                    self.assertEqual(svc.get_overlay_settings()["high_price"], 2200)

                    with urlopen(f"{base}/ai_command_modal.js", timeout=5) as r:
                        self.assertEqual(r.status, 200)
                        self.assertIn("javascript", r.headers.get("Content-Type", "").lower())
                finally:
                    srv.shutdown()
                    srv.server_close()
                    svc.close()
            finally:
                st.db.close()

    def test_v231_top_left_hud_corner_graceful_shutdown_and_desktop_shortcut(self):
        # 1. Default Hotkey HUD corner is unobstructed top_left; all 4 corners compute accurately
        self.assertEqual(DEFAULT_HOTKEY_HUD_CORNER, "top_left")
        self.assertEqual(compute_corner_geometry((0, 0, 1920, 1080), 216, 140), (18, 14))
        self.assertEqual(compute_corner_geometry((0, 0, 1920, 1080), 216, 140, corner="top_right"), (1920 - 216 - 18, 14))
        self.assertEqual(compute_corner_geometry((0, 0, 1920, 1080), 216, 140, corner="bottom_left"), (18, 1080 - 140 - 62))
        self.assertEqual(compute_corner_geometry((0, 0, 1920, 1080), 216, 140, corner="bottom_right"), (1920 - 216 - 18, 1080 - 140 - 62))

        # 2. Startup integrity check & version replacement policy
        integ = verify_runtime_integrity()
        self.assertTrue(integ["ok"])
        self.assertEqual(integ["version"], APP_VERSION)
        self.assertEqual(integ["vision_backend"], "native_simd")
        self.assertTrue(
            should_replace_running_instance(
                {"version": "2.2.0", "game_id": "hunger"}, current_version=APP_VERSION, target_game_id="hunger"
            )
        )
        self.assertFalse(
            should_replace_running_instance(
                {"version": APP_VERSION, "game_id": "hunger"}, current_version=APP_VERSION, target_game_id="hunger"
            )
        )
        self.assertTrue(
            should_replace_running_instance(
                {"version": APP_VERSION, "game_id": "tarkov"}, current_version=APP_VERSION, target_game_id="hunger"
            )
        )

        # 3. Real Desktop shortcut creation in a temporary folder + graceful HTTP shutdown E2E
        with tempfile.TemporaryDirectory() as td:
            sc = create_desktop_shortcut(desktop_dir=Path(td), shortcut_name="Play Assistant Test")
            self.assertTrue(sc["ok"])
            self.assertTrue(Path(sc["shortcut_path"]).is_file())
            self.assertTrue(Path(sc["icon_path"]).is_file())

            st = _make_seeded_store(td)
            try:
                svc = AssistantAPIService(st)
                srv = create_local_api_server(svc, host="127.0.0.1", port=0)
                port = srv.server_address[1]
                shutdown_reasons: list[str] = []

                def _on_shut(reason: str) -> None:
                    shutdown_reasons.append(reason)
                    threading.Thread(target=srv.shutdown, daemon=True).start()

                svc.set_shutdown_callback(_on_shut)
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    # Corner setting round-trip + invalid rejection
                    code, ov0 = _http_json(f"{base}/api/settings/overlay")
                    self.assertEqual(code, 200)
                    self.assertEqual(ov0["hotkey_hud_corner"], "top_left")
                    code, ov1 = _http_json(f"{base}/api/settings/overlay", "POST", {"hotkey_hud_corner": "top_right"})
                    self.assertEqual(code, 200)
                    self.assertEqual(ov1["settings"]["hotkey_hud_corner"], "top_right")
                    with self.assertRaises(HTTPError) as err_ctx:
                        _http_json(f"{base}/api/settings/overlay", "POST", {"hotkey_hud_corner": "center"})
                    self.assertEqual(err_ctx.exception.code, 400)

                    # Graceful shutdown via loopback HTTP releases server cleanly
                    ok_down = request_graceful_shutdown(port, reason="upgrade_test", wait_sec=3.0)
                    self.assertTrue(ok_down)
                    self.assertEqual(shutdown_reasons, ["upgrade_test"])
                finally:
                    srv.shutdown()
                    srv.server_close()
                    svc.close()
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
