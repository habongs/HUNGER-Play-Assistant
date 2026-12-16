"""Unit & integration tests for Mode A (F10 hotkey) and Mode B (Steam F12 / folder watch) sample collectors."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core import (
    FolderWatchSampleCollector,
    capture_foreground_game_sample,
    encode_bgra_to_png,
    get_game_spec,
    import_folder_screenshots,
    list_samples,
    read_image_dimensions,
)
from local_api import create_local_api_server
from store import Store


def _sample_bgra(w: int = 16, h: int = 12, color: tuple[int, int, int, int] = (40, 180, 90, 255)) -> bytes:
    return bytes(color) * (w * h)


class SampleCollectorCoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.samples_dir = Path(self._tmp.name) / "samples" / "hunger"
        self.spec = get_game_spec("hunger")

    def tearDown(self):
        self._tmp.cleanup()

    def test_pure_png_encoder_and_dimension_reader(self):
        png = encode_bgra_to_png(_sample_bgra(20, 14), 20, 14)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(read_image_dimensions(png), (20, 14))
        # Minimal valid JPEG SOF0 header (1920x1080) works without Pillow
        import struct
        app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 1080, 1920, 1) + b"\x01\x11\x00"
        jpg = b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"
        self.assertEqual(read_image_dimensions(jpg, ".jpg"), (1920, 1080))

    def test_mode_a_foreground_guard_blocks_non_game_and_captures_game(self):
        # 1. Non-game window (Chrome) must be ignored completely
        non_game = capture_foreground_game_sample(
            samples_dir=self.samples_dir,
            spec=self.spec,
            tag="tooltip",
            provider=lambda: {
                "window_title": "Google Chrome",
                "window_class": "Chrome_WidgetWin_1",
                "width": 16,
                "height": 12,
                "bgra": _sample_bgra(16, 12),
            },
        )
        self.assertIsNone(non_game)
        self.assertEqual(list_samples(self.samples_dir), [])

        # 2. Matching HUNGER UnrealWindow captures PNG + DPI + relative cursor
        meta = capture_foreground_game_sample(
            samples_dir=self.samples_dir,
            spec=self.spec,
            tag="tooltip",
            source="hotkey_f10",
            provider=lambda: {
                "window_title": "HUNGER  ",
                "window_class": "UnrealWindow",
                "width": 16,
                "height": 12,
                "dpi": 120,
                "client_rect": (0, 0, 16, 12),
                "cursor_screen": (10, 6),
                "cursor_client": (10, 6),
                "bgra": _sample_bgra(16, 12),
            },
        )
        self.assertIsNotNone(meta)
        assert meta is not None
        self.assertEqual(meta.resolution, "16x12")
        self.assertAlmostEqual(meta.dpi_scale, 1.25)
        self.assertEqual(meta.cursor_client, [10, 6])
        self.assertEqual(meta.tag, "tooltip")
        items = list_samples(self.samples_dir)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["has_image"])

    def test_mode_b_folder_import_dedup_and_watcher(self):
        f12_dir = Path(self._tmp.name) / "steam_f12"
        f12_dir.mkdir()
        img1 = encode_bgra_to_png(_sample_bgra(16, 12, (10, 20, 30, 255)), 16, 12)
        (f12_dir / "shot_01.png").write_bytes(img1)

        res1 = import_folder_screenshots(f12_dir, samples_dir=self.samples_dir, spec=self.spec, tag="f12")
        self.assertEqual(res1["imported_count"], 1)
        self.assertEqual(res1["skipped_duplicates"], 0)

        # Re-importing same folder deduplicates by SHA-256
        res2 = import_folder_screenshots(f12_dir, samples_dir=self.samples_dir, spec=self.spec, tag="f12")
        self.assertEqual(res2["imported_count"], 0)
        self.assertEqual(res2["skipped_duplicates"], 1)

        # Background folder watcher picks up a brand-new screenshot automatically
        watcher = FolderWatchSampleCollector(self.samples_dir, spec=self.spec, poll_interval=0.25)
        try:
            watcher.start(f12_dir, tag="f12")
            img2 = encode_bgra_to_png(_sample_bgra(24, 18, (200, 100, 50, 255)), 24, 18)
            (f12_dir / "shot_02.png").write_bytes(img2)
            deadline = time.monotonic() + 3.0
            while watcher.imported_total < 1 and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertGreaterEqual(watcher.imported_total, 1)
            self.assertEqual(len(list_samples(self.samples_dir)), 2)
        finally:
            watcher.stop()
            self.assertFalse(watcher.running)


class SampleCollectorAPITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "api_test.sqlite3"
        self.samples_dir = Path(self._tmp.name) / "samples" / "hunger"
        self.f12_dir = Path(self._tmp.name) / "f12"
        self.f12_dir.mkdir()
        (self.f12_dir / "steam_shot.png").write_bytes(encode_bgra_to_png(_sample_bgra(32, 24), 32, 24))

        self.store = Store(self.db_path, check_same_thread=False)
        self.server = create_local_api_server(
            self.store,
            host="127.0.0.1",
            port=0,
            samples_dir=self.samples_dir,
        )
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self):
        self.server.assistant_service.close()
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def test_samples_api_import_preview_and_delete(self):
        status, _, raw = self._req("GET", "/api/samples")
        self.assertEqual(status, 200)
        overview = json.loads(raw.decode("utf-8"))
        self.assertEqual(overview["total"], 0)
        self.assertIn("F10", overview["available_hotkeys"])

        # Mode B folder import via API
        status, _, raw_imp = self._req(
            "POST",
            "/api/samples/import-folder",
            {"source_dir": str(self.f12_dir), "tag": "f12"},
        )
        self.assertEqual(status, 200)
        imp = json.loads(raw_imp.decode("utf-8"))
        self.assertEqual(imp["imported_count"], 1)
        sid = imp["imported"][0]["sample_id"]

        # Serve image preview bytes
        status, ctype, img_bytes = self._req("GET", f"/api/samples/{sid}/image")
        self.assertEqual(status, 200)
        self.assertIn("image/png", ctype)
        self.assertTrue(img_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # Delete sample via API
        status, _, raw_del = self._req("DELETE", f"/api/samples/{sid}")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw_del.decode("utf-8"))["ok"])

        # Path traversal attempt rejected
        with self.assertRaises(HTTPError) as ctx:
            self._req("DELETE", "/api/samples/..%2Fevil")
        self.assertIn(ctx.exception.code, (400, 404))


if __name__ == "__main__":
    unittest.main()
