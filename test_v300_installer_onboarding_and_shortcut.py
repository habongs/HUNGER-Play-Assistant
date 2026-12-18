"""End-to-end verification for v3.0.0:
  - Tcl/Tk WindowsApps shim resolver (`core/tcl_env.py`) & 1-click Desktop shortcut (`core/desktop_launcher.py`)
  - First-run data onboarding: built-in starter seed (`games/hunger/data/starter_items.json`),
    nested ZIP `items_db.json`, read-only Steam `Game.locres` detection, and browser base64 upload
    (`core/onboarding.py`, `/api/onboarding/*`)
  - Single-file distributable installer builder & privacy filter (`build_tools/build_installer.py`)
    + real native `.exe` compilation (`csc.exe`), `--self-test`, silent install, and silent uninstall
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
import zipfile

from build_tools.build_installer import (
    build_distributable_installer,
    find_csc_compiler,
    is_allowed_payload_file,
)
from core.api_service import APP_VERSION, AssistantAPIService
from core.desktop_launcher import create_desktop_shortcut
from core.onboarding import (
    auto_onboard_local_data,
    detect_local_data_candidates,
    detect_steam_hunger_locres,
    import_uploaded_file_base64,
)
from core.tcl_env import ensure_tcl_tk_environment, resolve_real_python_executable
from local_api import create_local_api_server
import locres
from store import Store


class TestV300InstallerOnboardingAndShortcut(unittest.TestCase):
    def test_tcl_env_and_desktop_shortcut_in_isolated_dir(self) -> None:
        env_info = ensure_tcl_tk_environment()
        real_py = resolve_real_python_executable()
        self.assertTrue(real_py.is_file(), f"Expected real python executable: {real_py}")
        if sys.platform == "win32":
            self.assertNotIn("windowsapps", str(real_py).lower())
            self.assertIn("TCL_LIBRARY", env_info)
            self.assertIn("TK_LIBRARY", env_info)

            with tempfile.TemporaryDirectory() as td:
                fake_desktop = Path(td) / "Desktop"
                res = create_desktop_shortcut(desktop_dir=fake_desktop, shortcut_name="Play Assistant Test")
                self.assertTrue(res["ok"])
                self.assertTrue(Path(res["shortcut_path"]).is_file())

    def test_onboarding_starter_seed_nested_zip_steam_locres_and_rest_upload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "test_v300.sqlite3"
            store = Store(db_path, check_same_thread=False)
            try:
                # 1. Empty dir + fallback_starter=True -> loads games/hunger/data/starter_items.json
                empty_dl = root / "empty_downloads"
                empty_dl.mkdir()
                res1 = auto_onboard_local_data(
                    store,
                    search_dirs=[empty_dl],
                    extra_steam_dirs=[],
                    fallback_starter=True,
                )
                self.assertTrue(res1["ok"])
                self.assertGreaterEqual(res1["active_item_count"], 20)
                self.assertIn("starter_items.json", res1["items_source"])

                # 2. Read-only Steam Game.locres header detection (valid magic vs non-locres)
                fake_hunger = root / "SteamLibrary" / "steamapps" / "common" / "HUNGER"
                loc_dir = fake_hunger / "Hunger" / "Content" / "Localization" / "Game" / "ko"
                loc_dir.mkdir(parents=True)
                fake_locres = loc_dir / "Game.locres"
                fake_locres.write_bytes(locres.MAGIC + b"\x01" + (b"\x00" * 32))
                found_steam = detect_steam_hunger_locres(extra_game_dirs=[fake_hunger])
                self.assertEqual(len(found_steam), 1)
                self.assertEqual(found_steam[0]["locale_dir"], "ko")

                # 3. Nested items_db.json inside a subfolder ZIP + REST upload endpoint
                nested_zip = root / "assistant_bundle.zip"
                sample_catalog = {
                    "items": [
                        {
                            "id": "ID_Test_ImperialCoin",
                            "en": "Imperial Gold Coin",
                            "ko": "제국 금화",
                            "category": "Valuables",
                            "rarity": "Epic",
                            "base_price": 1950,
                            "max_stack": 5,
                            "tier": "S",
                            "quests": [],
                        }
                    ]
                }
                with zipfile.ZipFile(nested_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr(
                        "HUNGER_Assistant_Subfolder/items_db.json",
                        json.dumps(sample_catalog, ensure_ascii=False),
                    )

                det = detect_local_data_candidates(search_dirs=[root], extra_steam_dirs=[fake_hunger])
                self.assertEqual(len(det["items_candidates"]), 1)
                self.assertEqual(det["items_candidates"][0]["kind"], "zip")

                # Test HTTP /api/onboarding/status and /api/onboarding/upload
                service = AssistantAPIService(store, samples_dir=root / "samples")
                server = create_local_api_server(service, host="127.0.0.1", port=0)
                port = server.server_address[1]
                th = threading.Thread(target=server.serve_forever, daemon=True)
                th.start()
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/onboarding/status", timeout=5) as resp:
                        st = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(st["has_starter_catalog"])
                    self.assertGreaterEqual(st["active_item_count"], 20)

                    b64 = base64.b64encode(nested_zip.read_bytes()).decode("ascii")
                    req_body = json.dumps(
                        {
                            "filename": "assistant_bundle.zip",
                            "content_base64": f"data:application/zip;base64,{b64}",
                            "kind": "items",
                        }
                    ).encode("utf-8")
                    req = Request(
                        f"http://127.0.0.1:{port}/api/onboarding/upload",
                        data=req_body,
                        method="POST",
                        headers={"Content-Type": "application/json"},
                    )
                    with urlopen(req, timeout=5) as resp:
                        up = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(up["ok"])
                    self.assertEqual(up["imported_items"], 1)
                    rows = store.search("제국 금화")
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]["id"], "ID_Test_ImperialCoin")
                finally:
                    server.shutdown()
                    server.server_close()
                    service.close()
            finally:
                store.db.close()

    def test_installer_privacy_filter_and_single_exe_silent_install_uninstall(self) -> None:
        # 1. Strict privacy / third-party file filter (AGENTS.md Rule #4)
        self.assertTrue(is_allowed_payload_file(Path("PlayAssistant.exe")))
        self.assertTrue(is_allowed_payload_file(Path("_internal/web_ui/index.html")))
        self.assertTrue(is_allowed_payload_file(Path("_internal/games/hunger/data/starter_items.json")))
        self.assertFalse(is_allowed_payload_file(Path("hunger.sqlite3")))
        self.assertFalse(is_allowed_payload_file(Path("data/user.db")))
        self.assertFalse(is_allowed_payload_file(Path(".env")))
        self.assertFalse(is_allowed_payload_file(Path("Game.locres")))
        self.assertFalse(is_allowed_payload_file(Path("patch.pak")))
        self.assertFalse(is_allowed_payload_file(Path("items_db.json")))
        self.assertFalse(is_allowed_payload_file(Path("samples/hunger/cap1.png")))

        if sys.platform != "win32":
            return

        csc = find_csc_compiler()
        self.assertTrue(csc.is_file())

        # 2. Build a synthetic minimal app folder -> compile real single-file Setup EXE -> test install & uninstall
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            fake_app_dir = work / "src_app"
            (fake_app_dir / "_internal" / "web_ui").mkdir(parents=True)
            (fake_app_dir / "PlayAssistant.exe").write_bytes(b"MZ" + b"\x00" * 128)
            (fake_app_dir / "VERSION.txt").write_text(f"{APP_VERSION}\n", encoding="utf-8")
            (fake_app_dir / "_internal" / "web_ui" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
            # Forbidden files placed in source dir must be automatically stripped from payload
            (fake_app_dir / "secret.sqlite3").write_bytes(b"secret")
            (fake_app_dir / "Game.locres").write_bytes(b"locres")

            out_dist = work / "out_dist"
            out_build = work / "out_build"
            manifest = build_distributable_installer(
                skip_pyinstaller=True,
                dist_dir=out_dist,
                build_dir=out_build,
                source_app_dir=fake_app_dir,
            )
            setup_exe = Path(manifest["installer_exe"])
            self.assertTrue(setup_exe.is_file())
            self.assertTrue(manifest["self_test"]["ok"])
            self.assertTrue(manifest["self_test"]["has_main_exe"])
            self.assertTrue(manifest["self_test"]["has_uninstaller"])
            self.assertEqual(manifest["payload_stats"]["skipped_count"], 2)

            # Silent install into isolated temp target dir (touching zero real shortcuts or registry!)
            install_target = work / "installed_target"
            inst_proc = subprocess.run(
                [
                    str(setup_exe),
                    "--silent",
                    "--no-launch",
                    "--no-desktop-shortcut",
                    "--no-start-menu",
                    "--skip-ocr-install",
                    "--install-dir",
                    str(install_target),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(inst_proc.returncode, 0, inst_proc.stderr or inst_proc.stdout)
            inst_json = json.loads((inst_proc.stdout or "{}").strip())
            self.assertTrue(inst_json["ok"])
            self.assertTrue((install_target / "PlayAssistant.exe").is_file())
            self.assertTrue((install_target / "Uninstall_PlayAssistant.exe").is_file())
            self.assertTrue((install_target / "_internal" / "web_ui" / "index.html").is_file())
            self.assertFalse((install_target / "secret.sqlite3").exists())
            self.assertFalse((install_target / "Game.locres").exists())

            # Silent uninstall via setup_exe --uninstall --silent --install-dir <install_target>
            uninst_proc = subprocess.run(
                [
                    str(setup_exe),
                    "--uninstall",
                    "--silent",
                    "--install-dir",
                    str(install_target),
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(uninst_proc.returncode, 0, uninst_proc.stderr or uninst_proc.stdout)
            self.assertFalse(install_target.exists())


if __name__ == "__main__":
    unittest.main()
