"""Regression tests for v4.8.0: 4-language UI/HUD/Installer (KO/EN/ZH/JA), Port 39421 & Feedback modal."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import core.game_pack as game_pack
from core.api_service import (
    APP_VERSION,
    AssistantAPIService,
    FEEDBACK_DISCORD,
    FEEDBACK_EMAIL,
)
from store import Store

REPO_ROOT = Path(__file__).resolve().parent


class V480I18nPortAndFeedbackTests(unittest.TestCase):
    def test_version_and_default_port_39421(self) -> None:
        self.assertEqual((REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip(), "4.8.32")
        self.assertEqual(APP_VERSION, "4.8.32")
        self.assertEqual(game_pack.DEFAULT_PORT, 39421)
        self.assertEqual(game_pack.LEGACY_DEFAULT_PORT, 4173)
        self.assertEqual(FEEDBACK_EMAIL, "gasigogi14@gmail.com")
        self.assertEqual(FEEDBACK_DISCORD, "thirty30.")

        spec_txt = (REPO_ROOT / "games" / "hunger" / "game_spec.json").read_text(encoding="utf-8")
        self.assertIn("39421", spec_txt)
        self.assertNotIn("4173", spec_txt)

        bat = (REPO_ROOT / "START_WEB.bat").read_text(encoding="utf-8")
        self.assertIn("39421", bat)
        self.assertNotIn("4173", bat)

    def test_launcher_config_auto_migrates_legacy_4173_and_normalizes_language(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "launcher_config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "active_game_id": "hunger",
                        "port": 4173,
                        "ui_language": "zh-CN",
                        "skip_hub_on_startup": True,
                    }
                ),
                encoding="utf-8",
            )
            cfg = game_pack.load_launcher_config(cfg_path)
            self.assertEqual(cfg.port, 39421)
            self.assertEqual(cfg.ui_language, "zh")

            saved = game_pack.save_launcher_config(ui_language="ja-JP", config_path=cfg_path)
            self.assertEqual(saved.port, 39421)
            self.assertEqual(saved.ui_language, "ja")
            persisted = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(persisted["port"], 39421)
            self.assertEqual(persisted["ui_language"], "ja")

        self.assertEqual(game_pack.normalize_ui_language("en-US"), "en")
        self.assertEqual(game_pack.normalize_ui_language("ja-JP"), "ja")
        self.assertEqual(game_pack.normalize_ui_language("jp"), "ja")
        self.assertEqual(game_pack.normalize_ui_language("zh-Hans"), "zh")
        self.assertEqual(game_pack.normalize_ui_language("unknown"), "ko")

    def test_service_health_and_overlay_language_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test_v480.sqlite3"
            cfg_path = Path(td) / "launcher_config.json"
            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                store = Store(str(db_path))
                try:
                    svc = AssistantAPIService(store, launcher_config_path=cfg_path)
                    h = svc.health()
                    self.assertEqual(h["version"], "4.8.32")
                    self.assertEqual(h["product"], "play_assistant")
                    self.assertEqual(h["port"], 39421)
                    self.assertEqual(h["ui_language"], "ko")
                    self.assertEqual(h["feedback"]["email"], "gasigogi14@gmail.com")
                    self.assertEqual(h["feedback"]["discord"], "thirty30.")

                    ov0 = svc.get_overlay_settings()
                    self.assertEqual(ov0["ui_language"], "ko")
                    self.assertEqual([x["key"] for x in ov0["ui_language_options"]], ["ko", "en", "zh", "ja"])
                    # v4.8.2: compass defaults cleanly to pings-only and round-trips presets & custom mixes
                    self.assertEqual(ov0["compass_filter_mode"], "pings")
                    self.assertTrue(ov0["compass_show_pings"])
                    self.assertFalse(ov0["compass_show_story"])
                    self.assertFalse(ov0["compass_show_daily"])
                    self.assertFalse(ov0["compass_show_quests"])

                    r_all = svc.update_overlay_settings({"compass_filter_mode": "all_split"})
                    self.assertEqual(r_all["settings"]["compass_filter_mode"], "all_split")
                    self.assertTrue(r_all["settings"]["compass_show_pings"])
                    self.assertTrue(r_all["settings"]["compass_show_story"])
                    self.assertTrue(r_all["settings"]["compass_show_daily"])
                    self.assertTrue(r_all["settings"]["compass_show_quests"])

                    r_custom = svc.update_overlay_settings(
                        {"compass_show_pings": True, "compass_show_story": True, "compass_show_daily": False}
                    )
                    self.assertEqual(r_custom["settings"]["compass_filter_mode"], "custom")
                    self.assertTrue(r_custom["settings"]["compass_show_story"])
                    self.assertFalse(r_custom["settings"]["compass_show_daily"])

                    for code in ("en", "zh", "ja", "ko"):
                        ov = svc.update_overlay_settings({"ui_language": code})
                        self.assertTrue(ov["ok"])
                        self.assertEqual(ov["settings"]["ui_language"], code)
                        self.assertEqual(svc.health()["ui_language"], code)
                        persisted = json.loads(cfg_path.read_text(encoding="utf-8"))
                        self.assertEqual(persisted["ui_language"], code)
                finally:
                    store.db.close()

    def test_web_ui_i18n_feedback_and_briefing_assets(self) -> None:
        i18n_js = (REPO_ROOT / "web_ui" / "i18n.js").read_text(encoding="utf-8")
        fb_js = (REPO_ROOT / "web_ui" / "feedback_modal.js").read_text(encoding="utf-8")
        brief_js = (REPO_ROOT / "web_ui" / "views" / "briefing_view.js").read_text(encoding="utf-8")
        settings_js = (REPO_ROOT / "web_ui" / "settings_drawer.js").read_text(encoding="utf-8")
        index_html = (REPO_ROOT / "web_ui" / "index.html").read_text(encoding="utf-8")

        for lang in ('"ko"', '"en"', '"zh"', '"ja"'):
            self.assertIn(lang, i18n_js)
        self.assertIn("localizedBadge", i18n_js)
        self.assertIn("formatCurrencyLang", i18n_js)
        self.assertIn("gasigogi14@gmail.com", fb_js)
        self.assertIn("thirty30.", fb_js)
        self.assertIn("data-brief-lang", brief_js)
        self.assertIn("39421", brief_js)
        self.assertIn("data-set-lang", settings_js)
        self.assertIn("btn-set-open-feedback", settings_js)
        self.assertIn("topbar-lang-select", index_html)
        self.assertIn("btn-open-feedback", index_html)

    def test_rust_sources_have_v480_constants_and_i18n_hud(self) -> None:
        gp_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-db" / "src" / "game_pack.rs").read_text(encoding="utf-8")
        rec_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-db" / "src" / "recommend.rs").read_text(encoding="utf-8")
        st_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-db" / "src" / "store.rs").read_text(encoding="utf-8")
        main_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-app" / "src" / "main.rs").read_text(encoding="utf-8")
        ov_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-app" / "src" / "overlay_runtime.rs").read_text(encoding="utf-8")

        self.assertIn("pub const DEFAULT_PORT: u16 = 39421;", gp_rs)
        self.assertIn("pub const LEGACY_DEFAULT_PORT: u16 = 4173;", gp_rs)
        self.assertIn("pub fn normalize_ui_language", gp_rs)
        self.assertIn("pub fn format_currency_lang", gp_rs)
        self.assertIn("pub fn localize_tier_badge", rec_rs)
        self.assertIn("pub fn localize_hover_verdict", rec_rs)
        self.assertIn("pub fn evaluate_full_bag_swap_lang", rec_rs)
        self.assertIn('pub const ENGINE_VERSION: &str = env!("PA_ENGINE_VERSION");', st_rs)
        self.assertIn('pub const ROOT_VERSION: &str = env!("PA_ROOT_VERSION");', st_rs)
        self.assertIn('pub fn release_build_id()', st_rs)
        db_build_rs = (REPO_ROOT / "native_engine" / "crates" / "pa-db" / "build.rs").read_text(encoding="utf-8")
        self.assertIn("PA_ENGINE_VERSION", db_build_rs)
        self.assertIn("PA_RELEASE_BUILD_ID", db_build_rs)
        self.assertIn('pub const FEEDBACK_EMAIL: &str = "gasigogi14@gmail.com";', st_rs)
        self.assertIn('pub const FEEDBACK_DISCORD: &str = "thirty30.";', st_rs)
        self.assertIn('"--lang"', main_rs)
        self.assertIn("fn tr_hud", ov_rs)
        self.assertIn("fn heading_to_cardinal_i18n", ov_rs)

    def test_csharp_installer_compiles_and_passes_self_test(self) -> None:
        csc = Path(r"C:\WINDOWS\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
        if not csc.is_file():
            self.skipTest("csc.exe not installed on this machine")

        src = REPO_ROOT / "build_tools" / "installer_bootstrap.cs"
        with tempfile.TemporaryDirectory() as td:
            payload_zip = Path(td) / "PlayAssistantPayload.zip"
            with zipfile.ZipFile(payload_zip, "w") as zf:
                zf.writestr("PlayAssistant.exe", b"MZ_STUB_MAIN")
                zf.writestr("Uninstall_PlayAssistant.exe", b"MZ_STUB_UNINST")
            setup_exe = Path(td) / "SetupTest.exe"
            uninst_exe = Path(td) / "UninstTest.exe"
            for out_exe, extra_flags in (
                (setup_exe, [f"/resource:{payload_zip},PlayAssistantPayload.zip"]),
                (uninst_exe, ["/define:UNINSTALLER_ONLY"]),
            ):
                cmd = [
                    str(csc),
                    "/nologo",
                    "/target:winexe",
                    "/optimize+",
                    "/r:System.dll",
                    "/r:System.Drawing.dll",
                    "/r:System.Windows.Forms.dll",
                    "/r:System.IO.Compression.dll",
                    "/r:System.IO.Compression.FileSystem.dll",
                    *extra_flags,
                    f"/out:{out_exe}",
                    str(src),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                self.assertEqual(res.returncode, 0, f"csc failed: {res.stdout}\n{res.stderr}")
                self.assertTrue(out_exe.is_file())

            st_res = subprocess.run([str(setup_exe), "--self-test"], capture_output=True, text=True, timeout=20)
            self.assertEqual(st_res.returncode, 0, f"stdout={st_res.stdout} stderr={st_res.stderr}")
            payload = json.loads(st_res.stdout.strip())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["version"], "4.8.32")
            self.assertTrue(payload["atomic_rollback_self_test"])
            self.assertEqual(payload["port"], 39421)
            self.assertEqual(payload["languages"], ["ko", "en", "zh", "ja"])
            self.assertTrue(payload["has_main_exe"])
            self.assertTrue(payload["has_uninstaller"])
            # v4.8.10 regression guard: Windows OCR check MUST NEVER block installation,
            # AutoInstallOcr defaults to False, Korean Windows without en-US OCR is treated as Ready,
            # and High-DPI scaling keeps [Install & Launch] button strictly inside ClientSize!
            self.assertFalse(payload["auto_install_ocr_default"])
            self.assertTrue(payload["ko_without_en_ready"])
            self.assertTrue(payload["dpi_scale_bounds_ok"])
            cs_text = src.read_text(encoding="utf-8")
            self.assertNotIn("Windows OCR 미설치 감지", cs_text)
            self.assertNotIn("WaitForExit(120000)", cs_text)

            # P0-1 Audit Regression:
            # (a) Unverified folder containing PlayAssistant.exe + UninstTest.exe + user_notes.txt MUST BE REJECTED!
            unverified = Path(td) / "UnverifiedDownloadsLike"
            unverified.mkdir()
            shutil.copy2(uninst_exe, unverified / "Uninstall_PlayAssistant.exe")
            (unverified / "PlayAssistant.exe").write_bytes(b"MZ_PORTABLE")
            (unverified / "user_notes.txt").write_text("KEEP_ME", encoding="utf-8")
            dr_bad = subprocess.run(
                [str(unverified / "Uninstall_PlayAssistant.exe"), "--uninstall-dry-run", "--install-dir", str(unverified)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(dr_bad.returncode, 0, "Unverified directory must fail dry-run!")
            bad_plan = json.loads(dr_bad.stdout.strip())
            self.assertFalse(bad_plan["ok"])
            self.assertEqual(bad_plan["files_to_delete"], [])
            self.assertTrue((unverified / "user_notes.txt").is_file())

            # (b) Verified managed install dir with valid INSTALL_MANIFEST.json targets ONLY manifest-listed
            #     `owned_files` (NEVER merging unrelated `VERSION.txt`, `PlayAssistant.ico`, `BUILD_TRUST_MANIFEST.json`!),
            #     and rejects `moved` (install_dir mismatch) and `no-list` (missing owned_files) manifests!
            managed = Path(td) / "Programs" / "PlayAssistant"
            managed.mkdir(parents=True)
            shutil.copy2(uninst_exe, managed / "Uninstall_PlayAssistant.exe")
            (managed / "PlayAssistant.exe").write_bytes(b"MZ_MANAGED")
            (managed / "user_notes.txt").write_text("NEVER_DELETE_USER_DATA", encoding="utf-8")
            for extra_same_name in ("VERSION.txt", "PlayAssistant.ico", "BUILD_TRUST_MANIFEST.json"):
                (managed / extra_same_name).write_text("KEEP_UNRELATED_FILE", encoding="utf-8")
            (managed / "INSTALL_MANIFEST.json").write_text(
                json.dumps(
                    {
                        "schema": "play_assistant.install_manifest.v1",
                        "managed_by": "PlayAssistant_Native_Setup",
                        "version": "4.8.11",
                        "install_dir": str(managed.resolve()),
                        "owned_files": [
                            "PlayAssistant.exe",
                            "Uninstall_PlayAssistant.exe",
                            "INSTALL_MANIFEST.json",
                        ],
                    }
                ),
                encoding="utf-8",
            )
            dr_ok = subprocess.run(
                [str(managed / "Uninstall_PlayAssistant.exe"), "--uninstall-dry-run", "--install-dir", str(managed)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(dr_ok.returncode, 0, f"stdout={dr_ok.stdout} stderr={dr_ok.stderr}")
            ok_plan = json.loads(dr_ok.stdout.strip())
            self.assertTrue(ok_plan["ok"])
            planned_names = sorted(Path(p).name for p in ok_plan["files_to_delete"])
            self.assertEqual(
                planned_names,
                ["INSTALL_MANIFEST.json", "PlayAssistant.exe", "Uninstall_PlayAssistant.exe"],
            )

            # (c) `moved` manifest (install_dir points elsewhere) MUST be rejected!
            moved = Path(td) / "MovedDir"
            moved.mkdir()
            shutil.copy2(uninst_exe, moved / "Uninstall_PlayAssistant.exe")
            (moved / "PlayAssistant.exe").write_bytes(b"MZ_MOVED")
            (moved / "INSTALL_MANIFEST.json").write_text(
                json.dumps(
                    {
                        "managed_by": "PlayAssistant_Native_Setup",
                        "version": "4.8.11",
                        "install_dir": str((Path(td) / "OtherInstall").resolve()),
                        "owned_files": ["PlayAssistant.exe", "Uninstall_PlayAssistant.exe", "INSTALL_MANIFEST.json"],
                    }
                ),
                encoding="utf-8",
            )
            dr_moved = subprocess.run(
                [str(moved / "Uninstall_PlayAssistant.exe"), "--uninstall-dry-run", "--install-dir", str(moved)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(dr_moved.returncode, 0)
            self.assertFalse(json.loads(dr_moved.stdout.strip())["ok"])

            # (d) `no-list` manifest (missing owned_files) MUST be rejected!
            nolist = Path(td) / "NoListDir"
            nolist.mkdir()
            shutil.copy2(uninst_exe, nolist / "Uninstall_PlayAssistant.exe")
            (nolist / "PlayAssistant.exe").write_bytes(b"MZ_NOLIST")
            (nolist / "INSTALL_MANIFEST.json").write_text(
                json.dumps(
                    {
                        "managed_by": "PlayAssistant_Native_Setup",
                        "version": "4.8.11",
                        "install_dir": str(nolist.resolve()),
                    }
                ),
                encoding="utf-8",
            )
            dr_nolist = subprocess.run(
                [str(nolist / "Uninstall_PlayAssistant.exe"), "--uninstall-dry-run", "--install-dir", str(nolist)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(dr_nolist.returncode, 0)
            self.assertFalse(json.loads(dr_nolist.stdout.strip())["ok"])

            # (e) Live silent uninstall with a transiently locked PlayAssistant.exe + owned subdir:
            #     Verifies synchronous/delayed retry loop deletes locked binary & empty owned subdir
            #     while preserving unrelated user files!
            live_dir = Path(td) / "LiveLockedUninstall"
            (live_dir / "sub").mkdir(parents=True)
            shutil.copy2(uninst_exe, live_dir / "Uninstall_PlayAssistant.exe")
            locked_main = live_dir / "PlayAssistant.exe"
            locked_main.write_bytes(b"MZ_LOCKED_MAIN")
            (live_dir / "sub" / "owned_asset.dat").write_bytes(b"OWNED")
            (live_dir / "user_notes.txt").write_text("KEEP_USER_NOTES", encoding="utf-8")
            (live_dir / "INSTALL_MANIFEST.json").write_text(
                json.dumps(
                    {
                        "schema": "play_assistant.install_manifest.v1",
                        "managed_by": "PlayAssistant_Native_Setup",
                        "version": "4.8.13",
                        "install_dir": str(live_dir.resolve()),
                        "owned_files": [
                            "PlayAssistant.exe",
                            "Uninstall_PlayAssistant.exe",
                            "sub/owned_asset.dat",
                            "INSTALL_MANIFEST.json",
                        ],
                    }
                ),
                encoding="utf-8",
            )
            # Hold an exclusive Windows file lock (no FILE_SHARE_DELETE) on PlayAssistant.exe for ~900ms
            locker_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "import ctypes, sys, time; "
                    "h = ctypes.windll.kernel32.CreateFileW(sys.argv[1], 0x80000000, 0, None, 3, 0, None); "
                    "time.sleep(0.9); "
                    "ctypes.windll.kernel32.CloseHandle(h)",
                    str(locked_main),
                ]
            )
            try:
                time.sleep(0.15)
                un_live = subprocess.run(
                    [
                        str(live_dir / "Uninstall_PlayAssistant.exe"),
                        "--uninstall",
                        "--silent",
                        "--install-dir",
                        str(live_dir),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(un_live.returncode, 0, f"stdout={un_live.stdout} stderr={un_live.stderr}")
            finally:
                locker_proc.wait(timeout=5)

            deadline = time.time() + 6.5
            while time.time() < deadline and (
                locked_main.exists()
                or (live_dir / "Uninstall_PlayAssistant.exe").exists()
                or (live_dir / "sub").exists()
            ):
                time.sleep(0.25)
            self.assertFalse(locked_main.exists(), "Locked PlayAssistant.exe must be removed by retry loop")
            self.assertFalse((live_dir / "INSTALL_MANIFEST.json").exists())
            self.assertFalse((live_dir / "sub").exists(), "Empty owned subdir must be pruned")
            self.assertTrue((live_dir / "user_notes.txt").is_file(), "User file must remain untouched")

    def test_v4812_profession_ui_strict_level_and_partial_legacy_merge(self) -> None:
        growth_js = (REPO_ROOT / "web_ui" / "views" / "growth_view.js").read_text(encoding="utf-8")
        settings_js = (REPO_ROOT / "web_ui" / "settings_drawer.js").read_text(encoding="utf-8")
        stash_js = (REPO_ROOT / "web_ui" / "views" / "stash_view.js").read_text(encoding="utf-8")
        self.assertIn("parseStrictInt", growth_js)
        self.assertIn("parseStrictProfLevel", growth_js)
        self.assertNotIn("Number(val || 1)", growth_js)
        self.assertNotIn('Number(document.getElementById("xp-lvl-in").value || 1)', growth_js)
        self.assertNotIn('Number(document.getElementById("xp-prest-in").value || 0)', growth_js)
        self.assertNotIn('Number(document.getElementById("np-lvl").value || 1)', settings_js)
        self.assertIn("parseCapInt", stash_js)

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test_v4813_prof.sqlite3"
            cfg_path = Path(td) / "launcher_config.json"
            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                store = Store(str(db_path))
                try:
                    svc = AssistantAPIService(store, launcher_config_path=cfg_path)
                    svc.save_profession_entry(
                        {
                            "professions": [
                                {"name": "scavenger", "level": 40},
                                {"name": "outfitter", "level": 72},
                            ],
                            "replace_slots": True,
                        }
                    )
                    # Partial legacy update MUST preserve primary slot ("scavenger", 40)!
                    svc.save_profession_entry({"secondary_profession": "outfitter", "secondary_prof_level": 73})
                    act = store.profiles.active()
                    self.assertEqual(act.primary_profession, "scavenger")
                    self.assertEqual(act.primary_prof_level, 40)
                    self.assertEqual(act.secondary_profession, "outfitter")
                    self.assertEqual(act.secondary_prof_level, 73)

                    # Invalid / unknown / alias-duplicate / contradictory clear_all requests MUST raise ValueError!
                    for bad in (
                        {},
                        {"professions": []},
                        {"professions": [{"name": "scavenger", "level": 0}]},
                        {"professions": [{"name": "blacksmith", "level": 25}]},
                        {"professions": [{"name": "scavenger"}, {"name": "수색꾼"}]},
                        {"professions": [{"name": "scavenger", "level": 10}], "clear_all": True},
                        {"clear_all": True, "primary_prof_level": 45},
                        {"secondary_profession": "scavenger", "secondary_prof_level": 50},
                        {"primary_profession": "", "secondary_profession": ""},
                    ):
                        with self.assertRaises(ValueError, msg=f"Expected ValueError for {bad}"):
                            svc.save_profession_entry(bad)
                    act2 = store.profiles.active()
                    self.assertEqual((act2.primary_profession, act2.primary_prof_level), ("scavenger", 40))
                    self.assertEqual((act2.secondary_profession, act2.secondary_prof_level), ("outfitter", 73))

                    # XP boundary validation parity
                    for bad_xp in (
                        {},
                        {"level": 0},
                        {"level": 101},
                        {"prestige_level": -1},
                        {"xp_pct": 120},
                    ):
                        with self.assertRaises(ValueError, msg=f"Expected ValueError for XP {bad_xp}"):
                            svc.save_xp_entry(bad_xp)
                finally:
                    store.db.close()

    def test_v4817_ux_presets_non_destructive_migration_and_neutral_badge_cleanup(self) -> None:
        # 1) Fresh DB -> defaults to `smart` preset with no migration prompt
        with tempfile.TemporaryDirectory() as td:
            fresh_db = Path(td) / "fresh_v4817.sqlite3"
            cfg_path = Path(td) / "launcher_config.json"
            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                st_fresh = Store(str(fresh_db))
                try:
                    svc = AssistantAPIService(st_fresh, launcher_config_path=cfg_path)
                    ov = svc.get_overlay_settings()
                    self.assertEqual(ov["ux_preset"], "smart")
                    self.assertEqual(ov["slot_display_mode"], "context")
                    self.assertEqual(ov["hover_density"], "smart")
                    self.assertTrue(ov["focus_mode_enabled"])
                    self.assertFalse(ov["hotkey_hud_enabled"])
                    self.assertFalse(ov["compass_show_bookmarks"])
                    self.assertFalse(ov["smart_migration_prompt"])

                    r_min = svc.update_overlay_settings({"apply_preset": "minimal"})
                    self.assertEqual(r_min["settings"]["ux_preset"], "minimal")
                    self.assertEqual(r_min["settings"]["hover_density"], "minimal")

                    r_ov = svc.update_overlay_settings({"track_prof_slots": True})
                    self.assertTrue(r_ov["settings"]["track_prof_slots"])
                finally:
                    st_fresh.db.close()

            # 2) Existing user DB -> preserves existing custom settings untouched & flags 1-click opt-in prompt
            leg_db = Path(td) / "legacy_v4817.sqlite3"
            st_leg_seed = Store(str(leg_db))
            with st_leg_seed.db:
                st_leg_seed.set("overlay.hotkey_hud_enabled.v1", "1")
                st_leg_seed.set("overlay.hover_skin.v1", "tactical")
            st_leg_seed.db.close()

            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                st_leg = Store(str(leg_db))
                try:
                    svc_leg = AssistantAPIService(st_leg, launcher_config_path=cfg_path)
                    ov_leg = svc_leg.get_overlay_settings()
                    self.assertEqual(ov_leg["ux_preset"], "detailed")
                    self.assertTrue(ov_leg["hotkey_hud_enabled"])
                    self.assertEqual(ov_leg["hover_skin"], "tactical")
                    self.assertTrue(ov_leg["smart_migration_prompt"])

                    dismissed = svc_leg.update_overlay_settings({"dismiss_smart_prompt": True})
                    self.assertFalse(dismissed["settings"]["smart_migration_prompt"])
                finally:
                    st_leg.db.close()

        # 3) Verify `web_ui/i18n.js` localizedBadge suppresses raw `"neutral"` / `"일반"` across all 4 languages
        node_bin = shutil.which("node")
        if node_bin:
            i18n_url = (REPO_ROOT / "web_ui" / "i18n.js").resolve().as_uri()
            js_code = (
                f'import("{i18n_url}").then(m => {{'
                '  for (const l of ["ko","en","zh","ja"]) {'
                '    if (m.localizedBadge("neutral", l) !== "" || m.localizedBadge("일반", l) !== "") process.exit(2);'
                '    if (!m.localizedBadge("Q!", l)) process.exit(3);'
                '  }'
                '});'
            )
            res = subprocess.run([node_bin, "--input-type=module", "-e", js_code], capture_output=True, text=True, timeout=15)
            self.assertEqual(res.returncode, 0, f"i18n localizedBadge check failed: {res.stdout} {res.stderr}")

    def test_v4819_hub_sizing_and_quick_setup_selected_file_visibility(self) -> None:
        css = (REPO_ROOT / "web_ui" / "styles.css").read_text(encoding="utf-8")
        brief_js = (REPO_ROOT / "web_ui" / "views" / "briefing_view.js").read_text(encoding="utf-8")
        tk_hub = (REPO_ROOT / "core" / "launch_hub_tk.py").read_text(encoding="utf-8")
        cs_inst = (REPO_ROOT / "build_tools" / "installer_bootstrap.cs").read_text(encoding="utf-8")

        # 1) Hub & Setup sizing guarantees (zero bottom button clipping)
        self.assertIn("width: min(940px, 94vw);", css)
        self.assertIn("max-height: min(880px, calc(100vh - 32px));", css)
        self.assertIn("BaseCanvasWidth = 660", cs_inst)
        self.assertIn("BaseCanvasHeight = 624", cs_inst)
        self.assertLess(
            tk_hub.index('footer.pack(fill="x", side="bottom")'),
            tk_hub.index('body.pack(side="top", fill="both", expand=True)'),
            "Tkinter launch hub must pack bottom footer BEFORE expandable body so bottom buttons never clip!",
        )

        # 2) Quick Setup selected file display & 1-click file switching controls
        self.assertIn("onboard-selected-file-box", brief_js)
        self.assertIn("sel-onboard-candidate", brief_js)
        self.assertIn("btn-onboard-apply-candidate", brief_js)
        self.assertIn("btn-reopen-onboarding", brief_js)
        self.assertIn("선택된 파일:", brief_js)

        # 3) Python onboarding status & overlay settings expose selected file metadata
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "v4819_onboard.sqlite3"
            cfg_path = Path(td) / "launcher_config.json"
            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                st = Store(str(db_path))
                try:
                    svc = AssistantAPIService(st, launcher_config_path=cfg_path)
                    ob0 = svc.get_onboarding_status(include_ocr_check=False)
                    self.assertFalse(ob0["loc_connected"])
                    st.set("loc_source", r"C:\Users\tester\Downloads\Sample_Patch.zip")
                    st.set("loc_selected_path", r"C:\Users\tester\Downloads\Sample_Patch.zip")
                    st.set("loc_selected_name", "Sample_Patch.zip")
                    st.set("loc_last_summary", "908종 매칭 · 890종 명칭 갱신")
                    ob1 = svc.get_onboarding_status(include_ocr_check=False)
                    self.assertTrue(ob1["loc_connected"])
                    self.assertEqual(ob1["loc_selected_name"], "Sample_Patch.zip")
                    self.assertEqual(ob1["loc_selected_path"], r"C:\Users\tester\Downloads\Sample_Patch.zip")
                    ov1 = svc.get_overlay_settings()
                    self.assertTrue(ov1["loc_connected"])
                    self.assertEqual(ov1["loc_selected_name"], "Sample_Patch.zip")
                finally:
                    st.db.close()

    def test_v4821_hud_score_pairs_and_analyze_tools(self) -> None:
        score_script = REPO_ROOT / "tools" / "score_pairs.py"
        analyze_script = REPO_ROOT / "tools" / "analyze.py"
        record_script = REPO_ROOT / "tools" / "record_hud.py"
        self.assertTrue(score_script.is_file())
        self.assertTrue(analyze_script.is_file())
        self.assertTrue(record_script.is_file())

        def make_capframex_json(path: Path, dt_ms: float, spike_ms: list[float] | None = None) -> None:
            times: list[float] = []
            intervals: list[float] = []
            t = 0.0
            spikes = list(spike_ms or [])
            while t < 45.0:
                cur_ms = dt_ms
                if t >= 15.0 and spikes:
                    cur_ms = spikes.pop(0)
                t += cur_ms / 1000.0
                times.append(round(t, 6))
                intervals.append(cur_ms)
            api = [1.2 for _ in intervals]
            cpu = [round(v - 1.2, 6) for v in intervals]
            payload = {
                "Info": {
                    "ProcessName": "HUNGER-Win64-Shipping.exe",
                    "PresentationMode": "Composed: Flip",
                    "Comment": path.stem,
                },
                "Runs": [
                    {
                        "CaptureData": {
                            "TimeInSeconds": times,
                            "MsBetweenPresents": intervals,
                            "CpuActive": cpu,
                            "GpuActive": [round(v * 0.85, 3) for v in intervals],
                            "MsInPresentAPI": api,
                            "MsBetweenDisplayChange": list(intervals),
                            "MsUntilDisplayed": [round(v * 0.9, 3) for v in intervals],
                            "PresentMode": [4 for _ in intervals],
                            "Dropped": [0 for _ in intervals],
                        }
                    }
                ],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            offs = [td_p / f"off{i}.json" for i in (1, 2, 3)]
            ons_ok = [td_p / f"on{i}.json" for i in (1, 2, 3)]
            for i in range(3):
                make_capframex_json(offs[i], 11.1 + i * 0.02)
                make_capframex_json(ons_ok[i], 11.3 + i * 0.02)

            # 1) Passing 3-pair run -> exit code 0
            csv_out = td_p / "scores.csv"
            r_pass = subprocess.run(
                [
                    sys.executable,
                    str(score_script),
                    str(offs[0]),
                    str(ons_ok[0]),
                    str(offs[1]),
                    str(ons_ok[1]),
                    str(offs[2]),
                    str(ons_ok[2]),
                    "--csv",
                    str(csv_out),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(r_pass.returncode, 0, f"stdout={r_pass.stdout} stderr={r_pass.stderr}")
            self.assertIn("'avg': True", r_pass.stdout)
            self.assertIn("'ge50': True", r_pass.stdout)
            self.assertTrue(csv_out.is_file())

            # 2) Duplicate file input -> exit code 2
            r_dup = subprocess.run(
                [
                    sys.executable,
                    str(score_script),
                    str(offs[0]),
                    str(ons_ok[0]),
                    str(offs[0]),
                    str(ons_ok[1]),
                    str(offs[2]),
                    str(ons_ok[2]),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(r_dup.returncode, 2)

            # 3) Degraded ON runs (32.5ms frames + >50ms spikes) -> exit code 1
            ons_bad = [td_p / f"on_bad{i}.json" for i in (1, 2, 3)]
            for i in range(3):
                make_capframex_json(ons_bad[i], 32.5 + i * 0.05, spike_ms=[85.0, 92.0, 74.0])
            r_fail = subprocess.run(
                [
                    sys.executable,
                    str(score_script),
                    str(offs[0]),
                    str(ons_bad[0]),
                    str(offs[1]),
                    str(ons_bad[1]),
                    str(offs[2]),
                    str(ons_bad[2]),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(r_fail.returncode, 1, f"stdout={r_fail.stdout} stderr={r_fail.stderr}")
            self.assertIn("False", r_fail.stdout)

            # 4) `tools/analyze.py` generates runs.csv, metrics.csv, per-second.csv, delays-50ms.csv
            ana_dir = td_p / "ana_out"
            r_ana = subprocess.run(
                [sys.executable, str(analyze_script), str(ana_dir), str(offs[0]), str(ons_bad[0])],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(r_ana.returncode, 0, f"stdout={r_ana.stdout} stderr={r_ana.stderr}")
            for fname in ("runs.csv", "metrics.csv", "per-second.csv", "delays-50ms.csv"):
                self.assertTrue((ana_dir / fname).is_file(), f"Missing analyze.py output {fname}")

    def test_v4829_four_lang_canonical_dictionary_quest_requirements_and_word_boundaries(self) -> None:
        import re

        hangul_re = re.compile(r"[\uAC00-\uD7A3]")
        data_dir = REPO_ROOT / "games" / "hunger" / "data"

        # 1) Canonical 4-language dictionary integrity (`i18n_dictionary.json`)
        i18n_dict = json.loads((data_dir / "i18n_dictionary.json").read_text(encoding="utf-8"))
        entries = i18n_dict["entries"]
        self.assertGreaterEqual(len(entries), 1650)
        for ent in entries:
            for col in ("en", "zh", "ja"):
                val = str(ent.get(col) or "").strip()
                self.assertTrue(val, f"Empty {col} in {ent.get('entity_type')}:{ent.get('canonical_id')}")
                self.assertIsNone(
                    hangul_re.search(val),
                    f"Hangul leak in {col} of {ent.get('canonical_id')}: {val!r}",
                )

        # 2) Starter items (908 items), quest tips (65 tips), dungeon floors & tactical pins
        starter = json.loads((data_dir / "starter_items.json").read_text(encoding="utf-8"))
        items_list = starter["items"] if isinstance(starter, dict) else starter
        self.assertGreaterEqual(len(items_list), 900)
        by_id = {it["id"]: it for it in items_list}
        for must_id in (
            "ID_Uncommon_LouisFathersRing",
            "ID_Lore_Epic_Note08_U",
            "ID_Uncommon_FantinesHandkerchief",
            "ID_Uncommon_BloodSample01",
        ):
            self.assertIn(must_id, by_id)
            for col in ("ko", "en", "zh", "ja"):
                self.assertTrue(str(by_id[must_id].get(col) or "").strip(), f"Missing {col} on {must_id}")

        tips_doc = json.loads((data_dir / "quest_tips.json").read_text(encoding="utf-8"))
        for qk, tip_obj in tips_doc.get("quest_tips", {}).items():
            if isinstance(tip_obj, dict):
                for col in ("en", "zh", "ja"):
                    tval = str(tip_obj.get(col) or "").strip()
                    self.assertTrue(tval, f"Empty {col} tip on {qk}")
                    self.assertIsNone(hangul_re.search(tval), f"Hangul leak in {col} tip on {qk}: {tval!r}")

        # 3) Python API parity: `list_quests()` never emits raw `ID_*` as display name
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "v4829_q.sqlite3"
            cfg_path = Path(td) / "launcher_config.json"
            with mock.patch.object(game_pack, "default_launcher_config_path", return_value=cfg_path):
                st = Store(str(db_path))
                try:
                    st.import_items(str(data_dir / "starter_items.json"))
                    svc = AssistantAPIService(st, launcher_config_path=cfg_path)
                    q_payload = svc.list_quests()
                    self.assertGreater(q_payload["total"], 50)
                    checked_reqs = 0
                    for q in q_payload["quests"]:
                        for r in q.get("requirements", []):
                            checked_reqs += 1
                            disp = r.get("name") or r.get("ko") or ""
                            self.assertFalse(
                                disp.startswith("ID_"),
                                f"Quest {q['key']} emitted raw item_id {disp!r} in requirements",
                            )
                    self.assertGreater(checked_reqs, 30)
                finally:
                    st.db.close()

        # 4) Web UI `i18n.js` Hangul word-boundary guard (`Save고` / `Locked문` regression prevention)
        i18n_src = (REPO_ROOT / "web_ui" / "i18n.js").read_text(encoding="utf-8")
        self.assertIn("(?<![\\\\uAC00-\\\\uD7A3])", i18n_src)
        self.assertIn("(?![\\\\uAC00-\\\\uD7A3])", i18n_src)
        self.assertIn("COMPILED_PHRASES", i18n_src)
        self.assertIn("PATTERN_RULES", i18n_src)
        self.assertIn("pickLangField", i18n_src)

        # Parse PHRASE_MAP rows directly from `web_ui/i18n.js` and simulate Hangul-boundary replacement
        phrase_rows = re.findall(
            r'^\s*\["([^"]+)",\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)"\],',
            i18n_src,
            flags=re.MULTILINE,
        )
        self.assertGreater(len(phrase_rows), 200)
        sorted_rows = sorted(phrase_rows, key=lambda r: len(r[0]), reverse=True)
        compiled = []
        for row in sorted_rows:
            src_k = row[0]
            pre = r"(?<![\uAC00-\uD7A3])" if ("\uac00" <= src_k[0] <= "\ud7a3") else ""
            post = r"(?![\uAC00-\uD7A3])" if ("\uac00" <= src_k[-1] <= "\ud7a3") else ""
            compiled.append((src_k, re.compile(f"{pre}{re.escape(src_k)}{post}"), row))

        def sim_translate(text: str, col: int) -> str:
            out = text
            for src_k, rgx, row in compiled:
                if src_k in out:
                    out = rgx.sub(row[col], out)
            return out

        self.assertNotIn("Save고", sim_translate("숨겨진 저장고", 1))
        self.assertEqual(sim_translate("🔒 잠금문 (19)", 1), "🔒 Locked Door (19)")
        self.assertEqual(sim_translate("🚪 입구 (1)", 1), "🚪 Entrance (1)")
        self.assertEqual(sim_translate("🚪 입구 (1)", 2), "🚪 入口 (1)")
        self.assertEqual(sim_translate("🚪 입구 (1)", 3), "🚪 入口 (1)")


if __name__ == "__main__":
    unittest.main()
