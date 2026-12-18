"""v2.9.0 Comprehensive Tests — Domain-Sandboxed AI Tactical Copilot:
  1. Strict 3-Way Domain & Safety Guardrail (`code_or_system`, `combat_policy`, `off_topic`)
     blocking source code edits, SQL/shell/cheat/macros, combat calculators, and non-game queries
     across Local (Tier 0), Bridge (Tier 1), and BYOK (Tier 2 — 0 network calls made when blocked!).
  2. Self-Service Unregistered Item & OCR Alias Registration (`upsert_custom_item`, `add_item_alias`,
     `HA_CustomItem`), immediate `evaluate_item` recommendation & hover alias resolution,
     and full survival across external `store.import_items()` catalog refreshes.
  3. Batch Category/Profession Item Updates, Quest Status, Permanent Map Bookmarks,
     and Multi-Angle Tactical Direction Advisor (raid map/keys, stash cleanup, triage, profession/skin shortages).
  4. Reversible Execution & 1-Click LIFO Undo (`HA_AiActionLog`, `/api/ai/history`, `/api/ai/undo`,
     `auto_apply_single` config, and `companion_runtime` `/?ai=1` URL whitelist).
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import companion_runtime
from core.ai_commander import (
    apply_command_plan,
    build_external_ai_prompt,
    call_byok_llm,
    evaluate_prompt_guardrail,
    list_ai_action_history,
    parse_ai_json_response,
    parse_local_command,
    save_ai_config,
    undo_last_ai_command,
)
from core.api_service import APP_VERSION, AssistantAPIService
from core.map_bookmarks import list_permanent_bookmarks
from local_api import create_local_api_server
from recommendation import evaluate_item
from store import Store


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _seed_test_store(folder: str) -> Store:
    st = Store(Path(folder) / "v290.sqlite3", check_same_thread=False)
    items = [
        {
            "id": "ID_Med_Ampoule_Common",
            "en": "Crude Ampoule",
            "ko": "조잡한 앰풀",
            "base_price": 180,
            "max_stack": 5,
            "category": "Medical",
            "rarity": "Common",
            "quests": [],
        },
        {
            "id": "ID_Herb_Sage",
            "en": "Wild Sage",
            "ko": "야생 세이지",
            "base_price": 120,
            "max_stack": 10,
            "category": "Herbal",
            "rarity": "Common",
            "quests": [],
        },
        {
            "id": "ID_Herb_Mint",
            "en": "Forest Mint",
            "ko": "숲 박하",
            "base_price": 140,
            "max_stack": 10,
            "category": "Herbal",
            "rarity": "Common",
            "quests": [],
        },
        {
            "id": "ID_Junk_Cup",
            "en": "Brass Cup",
            "ko": "황동 컵",
            "base_price": 160,
            "max_stack": 5,
            "category": "Generic",
            "rarity": "Common",
            "quests": [],
        },
        {
            "id": "ID_Quest_Rag",
            "en": "Damp Rag",
            "ko": "축축한 헝겊",
            "base_price": 100,
            "max_stack": 10,
            "category": "Generic",
            "rarity": "Common",
            "quests": ["[메인] Eloise · 꼭 필요한 것들 ×5"],
        },
    ]
    cat_path = Path(folder) / "items_db.json"
    cat_path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
    st.import_items(cat_path)
    return st


class TestV290AiTacticalCopilot(unittest.TestCase):
    def test_version_and_companion_ai_query_url_whitelist(self):
        ver = tuple(int(p) for p in APP_VERSION.split(".")[:3])
        self.assertGreaterEqual(ver, (2, 9, 0))
        with patch("companion_runtime.os.name", "posix"), patch("companion_runtime.webbrowser.open", return_value=True) as wb:
            self.assertTrue(companion_runtime.open_browser("http://127.0.0.1:4173/?ai=1"))
            self.assertTrue(companion_runtime.open_browser("http://127.0.0.1:4173/?hub=1"))
            self.assertFalse(companion_runtime.open_browser("http://127.0.0.1:4173/?evil=1"))
            self.assertEqual(wb.call_count, 2)

    def test_three_way_guardrail_blocks_code_combat_and_off_topic_with_zero_llm_calls(self):
        with tempfile.TemporaryDirectory() as td:
            st = _seed_test_store(td)
            try:
                save_ai_config(st, {"provider": "gemini", "api_key": "AIzaSy-GUARD-KEY-1234"})

                # 1. Source code / file / SQL / cheat / macro tampering -> code_or_system
                for bad_code in (
                    "app.py 소스코드 수정해서 자동 클릭 넣어줘",
                    "DROP TABLE HA_StashInventory 실행해줘",
                    "치트엔진으로 게임 메모리 읽기 해줘",
                    "파이썬 스크립트 짜줘",
                ):
                    g = evaluate_prompt_guardrail(st, bad_code)
                    self.assertIsNotNone(g, msg=bad_code)
                    self.assertEqual(g[0], "code_or_system")
                    p_loc = parse_local_command(st, bad_code)
                    self.assertFalse(p_loc.ok)
                    self.assertEqual(p_loc.blocked_reason, "code_or_system")
                    with self.assertRaises(ValueError):
                        build_external_ai_prompt(st, bad_code)
                    called = []
                    p_byok = call_byok_llm(st, bad_code, http_post_fn=lambda *a: called.append(a) or {})
                    self.assertFalse(p_byok.ok)
                    self.assertEqual(p_byok.blocked_reason, "code_or_system")
                    self.assertEqual(len(called), 0)

                # 2. Pure combat calculators / parry / footsteps / aim -> combat_policy
                for bad_combat in (
                    "무기 데미지 계산기 만들어서 타격 횟수 비교해줘",
                    "실시간 패링 타이밍 알림 켜줘",
                    "발소리 방향 시각화 켜줘",
                ):
                    p_c = parse_local_command(st, bad_combat)
                    self.assertFalse(p_c.ok, msg=bad_combat)
                    self.assertEqual(p_c.blocked_reason, "combat_policy")

                # 3. Non-game off-topic requests -> off_topic
                for off_topic in (
                    "오늘 서울 날씨랑 미세먼지 어때?",
                    "삼성전자 주가 전망이랑 비트코인 시세 알려줘",
                    "오늘 저녁 메뉴 마라탕이랑 치킨 중에 골라줘",
                    "자기소개서 첨삭 좀 부탁해",
                ):
                    p_off = parse_local_command(st, off_topic)
                    self.assertFalse(p_off.ok, msg=off_topic)
                    self.assertEqual(p_off.blocked_reason, "off_topic")
                    called = []
                    p_byok_off = call_byok_llm(st, off_topic, http_post_fn=lambda *a: called.append(a) or {})
                    self.assertFalse(p_byok_off.ok)
                    self.assertEqual(p_byok_off.blocked_reason, "off_topic")
                    self.assertEqual(len(called), 0)
            finally:
                st.db.close()

    def test_unregistered_custom_item_ocr_alias_reimport_survival_and_lifo_undo(self):
        with tempfile.TemporaryDirectory() as td:
            st = _seed_test_store(td)
            try:
                svc = AssistantAPIService(st)

                # 1. Register a brand-new item not in items_db via natural Korean prompt
                plan_new = parse_local_command(
                    st,
                    "미등록 아이템 '은도금 성배' 영문 Silver Chalice 기준가 1800동 1스택 귀중품 목표 2개 보호 추가해줘",
                )
                self.assertTrue(plan_new.ok, msg=plan_new.error)
                self.assertEqual(len(plan_new.actions), 1)
                act = plan_new.actions[0]
                self.assertEqual(act["type"], "upsert_custom_item")
                self.assertEqual(act["item_id"], "ID_Custom_Silver_Chalice")
                self.assertEqual(act["category"], "Valuables")
                self.assertEqual(act["price"], 1800)
                self.assertEqual(act["target"], 2)
                self.assertTrue(act["locked"])

                res_new = apply_command_plan(svc, list(plan_new.actions), prompt_text="은도금 성배 등록", summary=plan_new.summary)
                self.assertTrue(res_new["ok"])
                self.assertTrue(res_new["can_undo"])

                # Verify immediate search + recommendation evaluation
                hits = st.search("은도금 성배")
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0]["id"], "ID_Custom_Silver_Chalice")
                dec = evaluate_item(st, "ID_Custom_Silver_Chalice", 1000)
                self.assertIn(dec.kind, ("essential", "valuable"))
                self.assertTrue(st.pref("ID_Custom_Silver_Chalice")["locked"])
                self.assertEqual(st.pref("ID_Custom_Silver_Chalice")["target"], 2)

                # 2. Implicit missing-item promotion when setting target on a quoted unknown item
                plan_imp = parse_local_command(st, "'심연의 호박석' 4개 목표로 잡아줘")
                self.assertTrue(plan_imp.ok)
                self.assertEqual(plan_imp.actions[0]["type"], "upsert_custom_item")
                self.assertEqual(plan_imp.actions[0]["target"], 4)
                apply_command_plan(svc, list(plan_imp.actions), prompt_text="심연의 호박석 목표")

                # 3. Bind an unrecognized OCR string ('0법풀') as an alias to '조잡한 앰풀'
                plan_al = parse_local_command(st, "OCR '0법풀' 뜨면 '조잡한 앰풀' 별칭으로 연결해줘")
                self.assertTrue(plan_al.ok, msg=plan_al.error)
                self.assertEqual(plan_al.actions[0]["type"], "add_item_alias")
                self.assertEqual(plan_al.actions[0]["item_id"], "ID_Med_Ampoule_Common")
                apply_command_plan(svc, list(plan_al.actions), prompt_text="0법풀 별칭")

                # 4. Re-importing external items_db.json MUST preserve both custom items and custom OCR aliases!
                st.import_items(Path(td) / "items_db.json")
                row_chalice = st.db.execute(
                    "SELECT active, price FROM items WHERE id='ID_Custom_Silver_Chalice'"
                ).fetchone()
                self.assertIsNotNone(row_chalice)
                self.assertEqual(int(row_chalice["active"]), 1)
                self.assertEqual(int(row_chalice["price"]), 1800)
                al_row = st.db.execute(
                    "SELECT id FROM aliases WHERE id='ID_Med_Ampoule_Common' AND name='0법풀'"
                ).fetchone()
                self.assertIsNotNone(al_row)

                # 5. Undo LIFO: undo alias -> undo '심연의 호박석' -> undo '은도금 성배'
                u1 = undo_last_ai_command(svc)
                self.assertTrue(u1["ok"])
                self.assertIsNone(
                    st.db.execute("SELECT 1 FROM aliases WHERE id='ID_Med_Ampoule_Common' AND name='0법풀'").fetchone()
                )
                u2 = undo_last_ai_command(svc)
                self.assertTrue(u2["ok"])
                self.assertEqual(len(st.search("심연의 호박석")), 0)
                u3 = undo_last_ai_command(svc)
                self.assertTrue(u3["ok"])
                self.assertEqual(len(st.search("은도금 성배")), 0)
                self.assertIsNone(st.pref("ID_Custom_Silver_Chalice"))
            finally:
                st.db.close()

    def test_tactical_advisory_batch_update_quest_bookmark_and_rest_api_undo(self):
        with tempfile.TemporaryDirectory() as td:
            st = _seed_test_store(td)
            try:
                st.put("ID_Junk_Cup", "stash", 25)  # 5 stacks of surplus junk
                st.put("ID_Junk_Cup", "bag", 5)
                st.put("ID_Quest_Rag", "stash", 1)
                st.planner.set_state("[메인] Eloise · 꼭 필요한 것들", "in_progress")

                svc = AssistantAPIService(st)
                svc.save_profession_entry({"professions": [{"name": "naturalist", "level": 40}, {"name": "physician", "level": 25}]})

                # 1. Multi-angle tactical direction advisory (raid map + stash cleanup + triage + professions)
                adv_plan = parse_local_command(
                    st,
                    "지금 내 창고랑 퀘스트 보고 이번 판 어디 가서 뭐부터 파밍하고 창고 정리는 뭐부터 팔지 추천해줘",
                )
                self.assertTrue(adv_plan.ok)
                self.assertTrue(len(adv_plan.advisory_lines) >= 2)
                joined_adv = "\n".join(adv_plan.advisory_lines)
                self.assertIn("출격·파밍 방향", joined_adv)
                self.assertIn("창고·처분 방향", joined_adv)
                self.assertIn("황동 컵", joined_adv)

                # 2. Money-run setup recommendation returns both advisory AND suggested 1-click actions
                money_plan = parse_local_command(st, "솔로 돈벌이 세팅 추천해줘")
                self.assertTrue(money_plan.ok)
                self.assertGreaterEqual(len(money_plan.advisory_lines), 1)
                self.assertGreaterEqual(len(money_plan.actions), 1)

                # 3. Batch category lock + Quest status + Map bookmark + HTTP API Undo E2E
                srv = create_local_api_server(svc, host="127.0.0.1", port=0)
                port = srv.server_address[1]
                th = threading.Thread(target=srv.serve_forever, daemon=True)
                th.start()
                base = f"http://127.0.0.1:{port}"
                try:
                    # Save auto_apply_single flag
                    code, cfg_res = _http_json(f"{base}/api/ai/config", "POST", {"auto_apply_single": True})
                    self.assertEqual(code, 200)
                    self.assertTrue(cfg_res["config"]["auto_apply_single"])

                    # Batch lock all Herbal items (Wild Sage + Forest Mint)
                    code, b_plan = _http_json(
                        f"{base}/api/ai/plan", "POST", {"prompt": "약초 분류 전부 보호 잠금 걸어줘", "mode": "local"}
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(b_plan["ok"])
                    self.assertEqual(b_plan["actions"][0]["type"], "batch_update_items")
                    code, b_app = _http_json(
                        f"{base}/api/ai/apply",
                        "POST",
                        {"actions": b_plan["actions"], "prompt": "약초 일괄 보호", "summary": b_plan["summary"]},
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(st.pref("ID_Herb_Sage")["locked"])
                    self.assertTrue(st.pref("ID_Herb_Mint")["locked"])

                    # Add map bookmark via AI prompt
                    code, bm_plan = _http_json(
                        f"{base}/api/ai/plan",
                        "POST",
                        {"prompt": "사를라 농장 0.52, 0.61 위치에 '지하 열쇠방' 열쇠 북마크 추가해줘", "mode": "local"},
                    )
                    self.assertEqual(code, 200)
                    self.assertTrue(bm_plan["ok"])
                    self.assertEqual(bm_plan["actions"][0]["type"], "upsert_map_bookmark")
                    _http_json(f"{base}/api/ai/apply", "POST", {"actions": bm_plan["actions"], "summary": bm_plan["summary"]})
                    self.assertEqual(len(list_permanent_bookmarks(st, "sarlat_farm")), 1)

                    # Check /api/ai/history and undo both via /api/ai/undo
                    code, hist = _http_json(f"{base}/api/ai/history")
                    self.assertEqual(code, 200)
                    self.assertTrue(hist["can_undo"])
                    self.assertEqual(len(hist["history"]), 2)

                    code, u_bm = _http_json(f"{base}/api/ai/undo", "POST", {})
                    self.assertEqual(code, 200)
                    self.assertTrue(u_bm["ok"])
                    self.assertEqual(len(list_permanent_bookmarks(st, "sarlat_farm")), 0)

                    code, u_herb = _http_json(f"{base}/api/ai/undo", "POST", {})
                    self.assertEqual(code, 200)
                    self.assertTrue(u_herb["ok"])
                    self.assertIsNone(st.pref("ID_Herb_Sage"))
                    self.assertIsNone(st.pref("ID_Herb_Mint"))

                    # Bridge/BYOK JSON advisory-only & blocked_reason parsing
                    adv_only = parse_ai_json_response(
                        st,
                        json.dumps(
                            {
                                "summary": "이번 판 전략 제안",
                                "advisory_title": "사를라 농장 빠른 루트",
                                "advisory_lines": ["예배당 남쪽 수색 후 즉시 남서쪽 탈출구 이동"],
                                "actions": [],
                            },
                            ensure_ascii=False,
                        ),
                    )
                    self.assertTrue(adv_only.ok)
                    self.assertEqual(len(adv_only.actions), 0)
                    self.assertEqual(len(adv_only.advisory_lines), 1)
                finally:
                    srv.shutdown()
                    srv.server_close()
                    svc.close()
            finally:
                st.db.close()


if __name__ == "__main__":
    unittest.main()
