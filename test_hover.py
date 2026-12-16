"""Deterministic cursor events, no OS input and no desktop capture."""

from dataclasses import replace
import gc
import json
from pathlib import Path
import tempfile
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from hover import Session, VISIBLE
from hover_target import Sample, Target, WindowsTarget, bag_box, capture_box, contains, standalone_bag_box
import hover_ui
from slot_scan import ICONS, decode_icons
from store import Store
from tooltip_icons import identify, learn_hover, resolve_hover, TOOLTIPS


SAMPLE = Sample(44, (-1920, 0, 1920, 1080), (-1500, 370))
SLOT = (-1540, 330, 80, 80)
ART = bytes([10, 14, 8, 25, 18] * 15)
MATCH = (["밀랍"], ART, SLOT)


class TargetTests(unittest.TestCase):
    """Simulate the desktop API without opening a handle to a running application."""

    def setUp(self):
        self.target = WindowsTarget.__new__(WindowsTarget)
        self.target.target = None
        u = self.target.u = Mock()
        u.GetForegroundWindow.return_value = SAMPLE.hwnd
        u.GetAncestor.return_value = SAMPLE.hwnd
        u.IsIconic.return_value = False
        u.GetClassNameW.side_effect = lambda _, name, size: setattr(name, "value", "UnrealWindow")
        self.target._window = Mock(return_value=Target(44, 999, "HUNGER"))

        def pointer(info):
            info._obj.flags = 1
            info._obj.pos.x, info._obj.pos.y = SAMPLE.point
            return True

        def client(_, rect):
            rect._obj.right, rect._obj.bottom = SAMPLE.bounds[2:]
            return True

        def origin(_, point):
            point._obj.x, point._obj.y = SAMPLE.bounds[:2]
            return True

        u.GetCursorInfo.side_effect = pointer
        u.GetClientRect.side_effect = client
        u.ClientToScreen.side_effect = origin

    def test_foreground_only_and_window_reuse(self):
        self.assertEqual(self.target(), SAMPLE)
        self.target.u.GetForegroundWindow.return_value = 101
        self.assertIsNone(self.target())
        self.target.u.GetForegroundWindow.return_value = 44
        self.target._window.return_value = Target(44, 777, "HUNGER")
        with self.assertRaises(ValueError):
            self.target()

    def test_auto_ignores_similarly_titled_windows(self):
        self.target.u.GetClassNameW.side_effect = lambda _, buf, size: setattr(buf, "value", "Other")
        self.assertIsNone(self.target())
        self.assertIsNone(self.target.target)
        self.target.u.GetCursorInfo.assert_not_called()

    def test_overlay_or_hidden_cursor_or_minimize_suspends(self):
        self.target.u.IsIconic.return_value = True
        self.assertIsNone(self.target())
        self.target.u.IsIconic.return_value = False
        self.target.u.GetAncestor.return_value = 111
        self.assertIsNone(self.target())
        self.target.u.GetAncestor.return_value = 44
        self.target.u.GetCursorInfo.side_effect = None
        self.assertIsNone(self.target())


class HoverTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,price,quests) VALUES(?,?,?,'',1200,'[]')",
                [("wax", "밀랍", "Wax"), ("a", "초", "Candle"), ("b", "초", "Another Candle")]
            )
        self.target = Mock(return_value=SAMPLE, reason="paused")
        self.worker, self.border, self.status = Mock(), Mock(), Mock()
        self.worker.bag_note = self.worker.last_reason = self.worker.alternative = ""
        self.worker.stack_qty = None
        self.worker.read.return_value = MATCH
        self.factory = Mock(return_value=self.worker)
        self.session = Session(self.store, self.target, self.factory, self.border, 1000, self.status)
        self.addCleanup(self.session.close)

    def settle(self, now):
        self.session.tick(now)
        end = time.monotonic() + 3
        while self.session.pending:
            if time.monotonic() > end:
                self.fail("pending hover read")
            time.sleep(0.001)
            self.session.tick(now)

    def test_cropped_capture_at_both_monitor_edges(self):
        sample = replace(SAMPLE, point=(-1920, 0))
        self.assertEqual(capture_box(sample), (-1920, 0, 620, 100))
        self.assertEqual(capture_box(replace(sample, point=(-1, 1079))), (-621, 669, 621, 411))
        self.assertEqual(capture_box(replace(sample, point=(-1, 1079)), True), (-851, 359, 851, 721))
        self.assertEqual(bag_box(SAMPLE.bounds), (-1176, 340, 1176, 646))
        self.assertEqual(standalone_bag_box(SAMPLE.bounds), (-1902, 38, 1206, 580))
        # Field container bag header (824, 506) and first slot (837, 548) on 1919x1079 must lie inside bag_box.
        fb_box = bag_box((0, 0, 1919, 1079))
        self.assertTrue(contains(fb_box, (824, 506)))
        self.assertTrue(contains(fb_box, (837, 548)))
        self.assertIsNone(bag_box((0, 0, 600, 400)))
        self.assertIsNone(standalone_bag_box((0, 0, 600, 400)))
        self.assertFalse(contains(SAMPLE.bounds, (0, 0)))

    def test_inactive_and_closed_never_read_pixels(self):
        self.target.return_value = None
        self.settle(0)
        self.settle(100)
        self.session.close()
        self.target.return_value = SAMPLE
        self.settle(101)
        self.factory.assert_not_called()
        self.worker.read.assert_not_called()

    def test_dwell_once_remembers_next_match_and_leaves_stock_unchanged(self):
        self.store.put("wax", "stash", 2)
        self.settle(0)
        self.settle(0.25)
        self.worker.read.assert_not_called()
        self.settle(0.33)
        self.worker.read.assert_called_once_with(capture_box(SAMPLE), hwnd=44, point=SAMPLE.point,
                                                 bounds=SAMPLE.bounds, retry=False)
        slot, hint, bounds = self.border.show.call_args.args
        self.assertEqual((slot, bounds), (SLOT, SAMPLE.bounds))
        self.assertEqual(hint.kind, "valuable")
        self.assertIn("창고 2", hint.detail)
        self.assertEqual(VISIBLE, 10.0)
        self.target.return_value = replace(SAMPLE, point=(-1470, 360))
        self.settle(1)
        self.settle(4)
        self.settle(9.5)
        self.border.hide.assert_not_called()
        self.settle(10.5)
        self.border.hide.assert_called_once()
        self.settle(60)
        self.worker.read.assert_called_once()
        self.assertEqual(self.store.count("wax", "stash"), 2)
        self.assertIsNone(self.store.count("wax", "bag"))
        group = SimpleNamespace(key=bytes(n - 2 for n in ART))
        hints = decode_icons(self.store.get(TOOLTIPS))
        self.assertEqual(identify([group], {"wax"}, {}, hints, {}), ({0: "wax"}, {0: "툴팁"}))

    def test_move_debounces_and_retries_only_once_on_missing_panel(self):
        self.worker.read.return_value = None
        self.worker.last_reason = "slot"
        self.settle(0)
        for i in range(1, 6):
            self.target.return_value = replace(SAMPLE, point=(-1500 + i * 9, 370))
            self.settle(i / 4)
        self.worker.read.assert_not_called()
        self.settle(1.6)
        self.settle(1.8)
        self.worker.read.assert_called_once()
        self.settle(2)
        self.settle(90)
        self.assertEqual(self.worker.read.call_count, 2)
        self.assertIn("강조 칸", self.status.call_args.args[0])
        self.assertTrue(self.worker.read.call_args.kwargs["retry"])
        self.border.show.assert_not_called()
        self.target.return_value = None
        self.settle(91)
        self.assertIn("강조 칸", self.status.call_args.args[0])
        self.assertEqual(self.worker.read.call_count, 2)

    def test_two_scales_may_rescue_a_title_but_must_not_disagree(self):
        self.assertEqual(resolve_hover(self.store, ART, ["밀랍"], "Candle"), (None, "ambiguous"))
        self.assertFalse(self.store.get(TOOLTIPS))
        self.assertEqual(resolve_hover(self.store, ART, ["밀람"], "밀랍"), ("wax", ""))
        self.assertEqual(resolve_hover(self.store, ART, ["밀랍"], "밀람"), ("wax", ""))
        self.assertEqual(decode_icons(self.store.get(TOOLTIPS)), {ART: "wax"})

    def test_read_again_with_larger_crop_after_unknown_name(self):
        self.worker.read.side_effect = [(["밀람"], ART, SLOT), MATCH]
        self.settle(0)
        self.settle(0.4)
        self.border.show.assert_not_called()
        self.assertFalse(self.store.get(TOOLTIPS))
        self.settle(0.8)
        self.assertEqual(self.worker.read.call_args.args[0], capture_box(SAMPLE, retry=True))
        self.border.show.assert_called_once()
        self.assertEqual(decode_icons(self.store.get(TOOLTIPS)), {ART: "wax"})

    def test_dim_art_and_visible_bag_are_read_only(self):
        self.worker.read.return_value = (["밀랍"], None, SLOT)
        self.worker.bag_note = "화면 가방 1/18칸"
        self.settle(0)
        self.settle(0.4)
        hint = self.border.show.call_args.args[1]
        self.assertIn("화면 가방 1/18칸", hint.detail)
        self.assertIn("가방 미등록", hint.detail)
        self.assertIn("그림 기억 보류", self.status.call_args.args[0])
        self.assertIsNone(self.store.count("wax", "bag"))
        self.assertFalse(self.store.get(TOOLTIPS))

    def test_basic_ampoule_spelling_is_preview_only(self):
        key = "ID_Med_Ampoule_Uncommon"
        crude = "ID_Med_Ampoule_Common"
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,quests) VALUES(?,?,?,'','[]')",
                [(key, "기본 앰풀", "Basic Ampoule"), (crude, "조악한 앰풀", "Crude Ampoule")],
            )
        self.worker.read.return_value = (["기본앰플"], ART, SLOT)
        self.settle(0)
        self.settle(0.4)
        hint = self.border.show.call_args.args[1]
        self.assertIn("기본 앰풀", hint.title)
        self.assertIn("표기 추정", hint.title)
        self.assertFalse(self.store.get(TOOLTIPS))
        self.assertEqual(resolve_hover(self.store, ART, ["조악한 앰플"]), (crude, "spelling"))
        self.assertFalse(self.store.get(TOOLTIPS))
        self.assertEqual(learn_hover(self.store, ART, ["기본 앰풀"]), key)

    def test_tutorial_disambiguation_recipe_bullet_zwsp_and_retry_jamo_preview(self):
        from locres import clean_text, norm

        # Zero-width spaces & trailing padding stripped cleanly
        self.assertEqual(clean_text("침흘리개의 턱\u200b\u200b  "), "침흘리개의 턱")
        self.assertEqual(norm("골탄\u200b "), "골탄")

        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,quests) VALUES(?,?,?,'','[]')",
                [
                    ("ID_Ammunition_03_Heavy", "대구경 탄약", "Heavy Ammunition"),
                    ("Tutorial_ID_Ammunition_03_Heavy", "대구경 탄약", "Heavy Ammunition"),
                    ("ID_Rec_Food_Soup", "요리사의 조리법 - 양배추 수프", "Cook Recipe - Cabbage Soup"),
                    ("ID_Rare_Shellac", "셸락", "Shellac"),
                    ("ID_PairA", "바늘", "Needle A"),
                    ("ID_PairB", "바늘대", "Needle B"),
                    ("ID_Amb1", "사과", "Apple 1"),
                    ("ID_Amb2", "사가", "Apple 2"),
                ],
            )

        # 1. Tutorial_ duplicate resolves uniquely to the real playable item!
        self.assertEqual(resolve_hover(self.store, ART, ["대구경 탄약"]), ("ID_Ammunition_03_Heavy", ""))
        # 2. Genuine non-tutorial duplicates remain strictly ambiguous!
        self.assertEqual(resolve_hover(self.store, ART, ["초"]), (None, "ambiguous"))
        # 3. Bullet/dot OCR substitution on recipe hyphen resolves exact!
        self.assertEqual(
            resolve_hover(self.store, None, ["요리사의 조리법 • 양배추 수프"]),
            ("ID_Rec_Food_Soup", "dim"),
        )
        # 4. 1-Jamo preview requires retry (allow_fuzzy=True) AND never teaches an icon!
        art_shellac = bytes([22, 11, 31, 14, 43] * 15)
        self.assertEqual(resolve_hover(self.store, art_shellac, ["셀락"], allow_fuzzy=False), (None, "name"))
        before_tips = self.store.get(TOOLTIPS)
        self.assertEqual(
            resolve_hover(self.store, art_shellac, ["셀락"], allow_fuzzy=True),
            ("ID_Rare_Shellac", "spelling"),
        )
        self.assertEqual(self.store.get(TOOLTIPS), before_tips)
        # Reusing an icon already taught to Heavy Ammunition must return conflict!
        self.assertEqual(resolve_hover(self.store, ART, ["셀락"], allow_fuzzy=True), (None, "conflict"))
        # 5. Ambiguous 1-Jamo query (matches both '사과' and '사가' via 1 Jamo) abstains!
        self.assertEqual(resolve_hover(self.store, art_shellac, ["사거"], allow_fuzzy=True), (None, "name"))

    def test_wide_slot_stack_badge_and_diagnostics(self):
        wide_slot = (-1580, 330, 164, 80)
        self.worker.read.return_value = (["밀랍"], None, wide_slot)
        self.worker.bag_note = "화면 가방 1/18칸"
        self.worker.stack_qty = 5
        self.settle(0)
        self.settle(0.4)
        slot, hint, _ = self.border.show.call_args.args
        self.assertEqual(slot, wide_slot)
        self.assertIn("화면 가방 1/18칸 · 현재 묶음 ×5 (기준가 6,000동)", hint.detail)
        self.assertIn("넓은 칸", self.status.call_args.args[0])
        self.assertFalse(self.store.get(TOOLTIPS))
        self.assertIsNone(self.store.count("wax", "bag"))
        self.assertEqual(self.session.last_diag["item_id"], "wax")
        self.assertEqual(self.session.last_diag["stack_qty"], 5)
        self.assertEqual(self.session.last_diag["slot"], list(wide_slot))
        self.assertEqual(self.session.last_diag["visible_sec"], 10.0)

        # Unknown OCR text is surfaced in the final failure message and diagnostics.
        self.target.return_value = replace(SAMPLE, point=(-1300, 370))
        self.worker.read.return_value = (["알수없는이름"], ART, (-1340, 330, 80, 80))
        self.worker.stack_qty = None
        self.settle(1.0)
        self.settle(1.4)
        self.settle(1.8)
        self.assertIn("알수없는이름", self.status.call_args.args[0])
        self.assertFalse(self.session.last_diag["ok"])
        self.assertEqual(self.session.last_diag["reason"], "name")
        self.assertEqual(self.session.last_diag["lines"], ["알수없는이름"])

    def probe(self, now):
        calls = self.worker.probe_slot.call_count
        self.session.tick(now)
        end = time.monotonic() + 2
        while self.session.probe_pending:
            if time.monotonic() > end:
                self.fail("pending slot probe")
            time.sleep(0.001)
            self.session.tick(now)
        self.assertEqual(self.worker.probe_slot.call_count, calls + 1)

    def test_stationary_noise_does_not_blink_or_extend_the_ten_second_hold(self):
        self.worker.can_probe = True
        self.worker.probe_slot.side_effect = [False, True, False, None, False, True, OSError(), True] * 3
        self.settle(0)
        self.settle(0.4)
        for step in range(1, 20):
            self.probe(0.4 + step * 0.5)
            self.border.hide.assert_not_called()
        self.assertEqual(self.session.until, 10.4)
        self.settle(10.41)
        self.settle(12)
        self.worker.read.assert_called_once()
        self.border.show.assert_called_once()
        self.border.hide.assert_called_once()
        self.assertEqual(self.worker.probe_slot.call_count, 19)
        stats = self.session.last_diag["session_probes"]
        self.assertEqual(stats["checks"], 19)
        self.assertGreater(stats["unavailable"], 0)
        self.assertEqual(stats["refreshes"], 0)

    def test_suspect_change_never_delays_focus_loss_or_slot_exit(self):
        self.worker.can_probe = True
        self.worker.probe_slot.return_value = False
        self.settle(0)
        self.settle(0.4)
        self.probe(1)
        self.border.hide.assert_not_called()
        self.target.return_value = replace(SAMPLE, point=(-1459, 370))
        self.settle(1.01)
        self.border.hide.assert_called_once()
        self.target.return_value = None
        self.settle(2)
        self.settle(12)
        self.worker.probe_slot.assert_called_once()
        self.worker.read.assert_called_once()

    def test_focus_loss_during_confirmation_cancels_without_another_probe(self):
        self.worker.can_probe = True
        self.worker.probe_slot.return_value = False
        self.settle(0)
        self.settle(0.4)
        self.probe(1)
        self.target.return_value = None
        self.settle(1.01)
        self.border.hide.assert_called_once()
        self.worker.close.assert_called_once()
        self.settle(1.2)
        self.worker.probe_slot.assert_called_once()
        self.worker.read.assert_called_once()

    def test_stationary_item_change_refreshes_after_short_confirmation(self):
        self.worker.can_probe = True
        self.worker.qty_sig = (0, 0, 0, 0, 10, 5, 12, 8, 14, 4, 10, 6, 0, 0, 0, 0)
        self.worker.probe_slot.return_value = True
        self.settle(0)
        self.settle(0.4)
        self.assertEqual(self.border.show.call_count, 1)
        # Same item and quantity at t=1.0 -> stays visible up to 10s, passing qty_sig to probe_slot.
        self.probe(1.0)
        self.border.hide.assert_not_called()
        self.assertEqual(self.worker.probe_slot.call_args.kwargs["qty_sig"], self.worker.qty_sig)
        # Confirm in-place changes before withdrawing the existing card.
        self.worker.probe_slot.return_value = False
        self.probe(1.6)
        self.border.hide.assert_not_called()
        self.probe(1.75)
        self.border.hide.assert_called_once()
        self.settle(2.0)
        self.assertEqual(self.worker.read.call_count, 2)
        self.assertEqual(self.border.show.call_count, 2)
        self.assertEqual(self.session.last_diag["session_probes"]["refreshes"], 1)

    def test_ambiguous_name_never_guesses_or_retries(self):
        self.worker.read.return_value = (["초"], ART, SLOT)
        self.settle(0)
        self.settle(0.4)
        self.settle(20)
        self.worker.read.assert_called_once()
        self.assertIn("여럿", self.status.call_args.args[0])
        self.border.show.assert_not_called()
        self.assertFalse(self.store.get(TOOLTIPS))

    def test_reject_ambiguous_or_conflicting_title_and_wrong_square(self):
        self.assertIsNone(learn_hover(self.store, ART, ["초"]))
        self.assertIsNone(learn_hover(self.store, ART, ["Wax", "밀랍"]))
        self.assertIsNone(learn_hover(self.store, ART, ["Waxx"]))
        with self.store.db:
            self.store.set(ICONS, json.dumps({ART.hex(): "b"}))
        self.assertIsNone(learn_hover(self.store, ART, ["Wax"]))
        with self.store.db:
            self.store.set(ICONS, "{}")
        self.worker.read.return_value = (["Wax"], ART, (-1460, 330, 80, 80))
        self.settle(0)
        self.settle(1)
        self.assertFalse(self.store.get(TOOLTIPS))
        self.border.show.assert_not_called()

    def test_leave_slot_then_lose_focus_stops_and_releases_worker(self):
        self.settle(0)
        self.settle(1)
        self.target.return_value = replace(SAMPLE, point=(-1459, 370))
        self.settle(1.1)
        self.border.hide.assert_called_once()
        self.target.return_value = None
        self.settle(2)
        self.settle(9)
        self.worker.read.assert_called_once()
        self.worker.close.assert_called_once()

    def delay_read(self):
        started, release, done = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def delayed(*args, **kwargs):
            started.set()
            release.wait(3)
            done.set()
            return MATCH
        self.worker.read.side_effect = delayed
        self.settle(0)
        self.session.tick(0.4)
        self.assertTrue(started.wait(2))
        return release, done

    def test_late_response_after_move_does_not_teach_or_flash(self):
        release, done = self.delay_read()
        self.target.return_value = replace(SAMPLE, point=(-1416, 370))
        self.session.tick(0.45)
        self.target.return_value = SAMPLE
        release.set()
        self.assertTrue(done.wait(2))
        self.settle(0.61)
        self.assertFalse(self.store.get(TOOLTIPS))
        self.border.show.assert_not_called()
        self.settle(1)
        self.border.show.assert_called_once()

    def test_cancel_on_focus_loss_discards_pending_results(self):
        release, done = self.delay_read()
        self.target.return_value = None
        self.session.tick(0.5)
        self.worker.close.assert_called_once()
        release.set()
        self.assertTrue(done.wait(2))
        self.settle(1)
        self.assertFalse(self.store.get(TOOLTIPS))
        self.border.show.assert_not_called()

    def test_changed_client_drops_results_for_old_coordinates(self):
        release, done = self.delay_read()
        self.target.return_value = replace(SAMPLE, bounds=(-1920, 5, 1920, 1080))
        self.session.tick(0.5)
        release.set()
        self.assertTrue(done.wait(2))
        self.settle(0.6)
        self.assertFalse(self.store.get(TOOLTIPS))
        self.border.show.assert_not_called()


class HoverDiagExportTests(unittest.TestCase):
    def test_opt_in_diagnostic_export_writes_metadata_only(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        # Collect Tk reference cycles here, before subsequent tests launch workers.
        self.addCleanup(gc.collect)
        self.addCleanup(root.destroy)
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        app = SimpleNamespace(root=root, s=store, pending=False,
                              hud_button=Mock(), hide_hud=Mock(), tool=Mock(return_value=None))
        bar = hover_ui.HoverBar(app)
        with patch.object(hover_ui.filedialog, "asksaveasfilename") as ask:
            bar.save_diag()
            ask.assert_not_called()
        self.assertIn("진단 기록이 없습니다", bar.message.get())

        sample_diag = {
            "version": "0.5.2",
            "ok": False,
            "reason": "name",
            "lines": ["알수없는이름"],
            "point": [100, 100],
            "bounds": [0, 0, 1920, 1080],
        }
        bar.last_diag = sample_diag
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "diag.json"
            with patch.object(hover_ui.filedialog, "asksaveasfilename", return_value="") as ask_cancel:
                bar.save_diag()
                init_name = ask_cancel.call_args.kwargs.get("initialfile", "")
                self.assertRegex(init_name, r"^hover_diagnostic_\d{8}_\d{6}\.json$")
            self.assertFalse(out.exists())
            with patch.object(hover_ui.filedialog, "asksaveasfilename", return_value=str(out)):
                bar.save_diag()
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved, sample_diag)
            self.assertNotIn("pixels", saved)
            self.assertNotIn("stock", saved)

        # Engine selection persists to settings without touching inventory tables.
        bar.engine_var.set(hover_ui.ENGINE_LABELS["legacy"])
        bar.change_engine()
        self.assertEqual(store.get(hover_ui.ENGINE_KEY), "legacy")
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM stock").fetchone()[0], 0)
