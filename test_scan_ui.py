"""Exercise Tk and SQLite with temporary data, mocked screen input and no OS hotkeys."""

import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import inventory
import scan_ui
import tooltip_icons
import win_ocr


class ScanIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = folder
        # app.py creates its database directory at import time.
        with patch.dict(os.environ, LOCALAPPDATA=str(folder)):
            app = runpy.run_path(str(Path(__file__).with_name("app.py")))
        self.assertTrue(app["DB"].is_relative_to(folder))
        self.enterContext(patch.object(app["App"], "register_hotkeys"))
        self.hotkey = self.enterContext(patch.object(app["App"], "arm_hotkey"))
        self.ocr = self.enterContext(patch.object(scan_ui, "recognize", return_value=[]))
        self.confirm = self.enterContext(patch.object(scan_ui.messagebox, "askyesno", return_value=True))
        self.error_dialog = self.enterContext(patch.object(scan_ui.messagebox, "showerror"))
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda _, exc, tb: self.errors.append(str(exc))
        self.root.tk.createcommand("bgerror", self.errors.append)
        self.app = app["App"](self.root)
        self.addCleanup(self.shutdown)
        self.s = self.app.s
        items = [
            {"id": "flour", "ko": "밀가루", "en": "Flour"},
            {"id": "egg", "ko": "달걀", "en": "Fresh Egg"},
            {"id": "red", "ko": "빨간 사과", "en": "Apple"},
            {"id": "green", "ko": "초록 사과", "en": "Apple"},
        ]
        path = folder / "catalog.json"
        path.write_text(json.dumps({"items": items}), encoding="utf-8")
        self.s.import_items(path)
        self.app.catalog_changed()
        self.app.open_scan()
        self.scan = self.app.tool("scan")
        self.scan.win.attributes("-alpha", 0)
        self.scan.win.geometry("1000x660+20000+20000")
        self.wait_until(self.scan.win.winfo_viewable)

    def shutdown(self):
        for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(job)
        self.app.close()
        self.assertFalse(self.errors, self.errors)

    def wait_until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while True:
            self.root.update()
            self.assertFalse(self.errors, self.errors)
            if predicate():
                return
            if time.monotonic() >= deadline:
                self.fail("Tk callback timed out: " + self.scan.status.get())
            time.sleep(0.01)

    def idle(self):
        deadline = time.monotonic() + 0.2
        self.wait_until(lambda: time.monotonic() >= deadline)

    def arm(self, mode="가방 총량"):
        self.scan.mode.set(mode)
        self.scan.reset()
        if not self.scan.tooltip:
            self.scan.automatic.invoke()
        self.scan.region = (20, 30, 150, 50)
        self.scan.armed.set(True)

    def test_idle_and_one_shot_tooltip(self):
        self.app.scan_once()
        self.arm("툴팁 조회")
        self.idle()
        self.ocr.assert_not_called()
        self.ocr.return_value = ["밀가루 x12"]
        self.app.scan_once()
        self.app.scan_once()  # Ignore another request while the first is pending.
        self.wait_until(lambda: self.scan.job is None)
        self.idle()
        self.assertEqual(self.app.selected, "flour")
        self.assertIn("밀가루", self.app.hudtext.cget("text"))
        self.assertFalse(inventory.last_batch(self.s))
        self.assertIsNone(self.s.count("flour", "stash"))
        self.scan.stop()
        self.app.scan_once()
        self.ocr.assert_called_once()
        self.assertEqual(self.ocr.call_args.kwargs["region"], self.scan.region)
        self.assertTrue(self.ocr.call_args.kwargs["tooltip"])
        self.hotkey.assert_called_with(False)

    @unittest.skipUnless(sys.platform == "win32", "Windows hover mode")
    def test_hover_switch_f6_pause_and_minimize_preserve_manual_form(self):
        from hover_target import Sample
        self.root.attributes("-alpha", 0)
        self.root.geometry("1120x760+20000+20000")
        self.root.deiconify()
        self.wait_until(self.root.winfo_viewable)
        self.app.display_item("egg")
        self.root.update()
        self.app.fields["stash"].set("123")
        self.arm("툴팁 조회")
        target = self.enterContext(patch("hover_ui.WindowsTarget")).return_value
        target.return_value = Sample(99, (-20000, -20000, 1920, 1080), (-19840, -19780))
        worker = self.enterContext(patch("hover_ui.HoverOCR")).return_value
        worker.bag_note = "화면 가방 1/18칸"
        worker.alternative = ""
        worker.read.return_value = (["밀가루"], bytes([7] * 75), (-19880, -19820, 80, 80))
        border = self.enterContext(patch("hover_ui.Border")).return_value
        bar = self.app.hover
        bar.price.set("500")
        bar.switch.invoke()
        self.assertFalse(self.scan.armed.get())
        self.wait_until(lambda: border.show.called)
        self.assertIn("화면 가방 1/18칸", bar.message.get())
        self.assertIn("disabled", bar.bag_toggle.state())
        self.assertEqual(self.s.get("hover.price.v1"), "500")
        self.assertIn("flour", self.s.get(tooltip_icons.TOOLTIPS))
        self.assertIsNone(self.s.count("flour", "stash"))
        self.assertEqual(self.app.selected, "egg")
        self.assertEqual(self.app.fields["stash"].get(), "123")
        self.app.hot_events.put(600)
        self.wait_until(lambda: bar.session is None)
        self.assertNotIn("disabled", bar.bag_toggle.state())
        border.hide.assert_called_once()
        worker.close.assert_called_once()
        self.assertIsNone(bar.timer)
        self.app.toggle_hud()
        self.assertIsNotNone(bar.session)
        self.root.withdraw()
        self.wait_until(lambda: bar.session is None)
        bar.switch.invoke()
        self.assertFalse(bar.mode.get())

    @unittest.skipUnless(sys.platform == "win32", "Windows hover mode")
    def test_invalid_hover_price_and_unavailable_target_stay_off(self):
        self.root.attributes("-alpha", 0)
        self.root.geometry("1120x760+20000+20000")
        self.root.deiconify()
        self.wait_until(self.root.winfo_viewable)
        bar = self.app.hover
        with patch("hover_ui.HoverOCR") as worker:
            bar.price.set("0")
            bar.switch.invoke()
            self.assertIn("고가 기준", bar.message.get())
            bar.price.set("1200")
            bar.combo.set("closed")
            self.app.toggle_hud()
            self.assertIsNone(bar.session)
            self.assertIn("다시 선택", bar.message.get())
            worker.assert_not_called()

    def test_single_stack_is_never_an_automatic_total(self):
        self.arm()
        self.ocr.return_value = ["밀가루 x12"]
        self.app.scan_once()
        self.wait_until(lambda: self.scan.job is None)
        self.assertTrue(self.ocr.call_args.kwargs["reject_tooltip"])
        self.assertIsNone(self.s.count("flour", "bag"))
        self.assertFalse(inventory.last_batch(self.s))
        self.assertIn("단일 행", self.scan.status.get())

    def test_tooltip_batch_remembers_only_clear_ids_never_stock(self):
        from slot_scan import decode_icons

        def read(path, icon_out, **options):
            if path == "broken.png":
                raise ValueError("invalid input")
            icon_out.append(bytes([len(path)]) * 75)
            return ["Apple"] if path == "ambiguous.png" else ["밀가루 x12"]

        self.ocr.side_effect = read
        self.scan.remember_icons.set(True)
        paths = ("ambiguous.png", "broken.png", "ok.png")
        with patch.object(scan_ui.filedialog, "askopenfilenames", return_value=paths):
            self.scan.file()
            self.wait_until(lambda: not self.scan.job)
        self.assertEqual(self.ocr.call_count, 3)
        self.assertEqual(decode_icons(self.s.get(tooltip_icons.TOOLTIPS)), {bytes([6]) * 75: "flour"})
        self.assertFalse(inventory.last_batch(self.s))
        self.assertIsNone(self.s.count("flour", "stash"))
        self.scan.forget_icons()
        self.assertEqual(self.s.get(tooltip_icons.TOOLTIPS), "{}")

    def test_cancelled_batch_discards_partial_results(self):
        entered, done = threading.Event(), threading.Event()

        def read(path, icon_out, cancel, **options):
            if path == "second.png":
                entered.set()
                cancel.wait(3)
                done.set()
            icon_out.append(bytes([3]) * 75)
            return ["밀가루"]

        self.scan.remember_icons.set(True)
        self.ocr.side_effect = read
        self.scan.start(batch=["first.png", "second.png", "third.png"])
        self.wait_until(entered.is_set)
        self.scan.stop()
        self.wait_until(done.is_set)
        self.idle()
        self.assertEqual(self.ocr.call_count, 2)
        self.assertFalse(self.s.get(tooltip_icons.TOOLTIPS))

    def test_one_shot_learning_is_opt_in_and_has_no_second_capture(self):
        def read(**options):
            if "icon_out" in options:
                options["icon_out"].append(bytes([3]) * 75)
            return ["밀가루 x5"]
        self.ocr.side_effect = read
        self.arm("툴팁 조회")
        self.app.scan_once()
        self.wait_until(lambda: not self.scan.job)
        self.assertNotIn("icon_out", self.ocr.call_args.kwargs)
        self.assertFalse(self.s.get(tooltip_icons.TOOLTIPS))
        self.scan.remember_icons.set(True)
        self.app.scan_once()
        self.wait_until(lambda: not self.scan.job)
        self.assertEqual(self.ocr.call_count, 2)
        self.assertIn("flour", self.s.get(tooltip_icons.TOOLTIPS))
        self.assertIsNone(self.s.count("flour", "bag"))

    def test_slot_review_rechecks_edited_total_and_allows_undo(self):
        from dataclasses import replace
        from test_slot_scan import cell
        import slot_ui

        self.app.open_slots()
        ui = self.app.tool("slots")
        ui.win.attributes("-alpha", 0)
        ui.win.geometry("990x720+20000+20000")
        self.wait_until(ui.win.winfo_viewable)
        image = b"P6\n80 80\n255\n" + b"\x80" * 19200
        cells = [replace(cell(1, qty=n), image=image) for n in (3, 4)]
        with patch.object(slot_ui, "read_view", return_value=cells), patch.object(slot_ui, "LOCAL", self.folder):
            ui.start(["a.png"], "stash")
            self.wait_until(lambda: ui.qty.get() == "7")
            self.assertFalse(ui.hints)
            ui.query.insert(0, "밀가루")
            ui.lookup()
            ui.confirm()
            self.assertIsNone(self.s.count("flour", "stash"))
            ui.qty.delete(0, "end")
            ui.qty.insert(0, "9")
            ui.commit()
            self.confirm.assert_not_called()
            ui.confirm()
            ui.commit()
            self.assertEqual(self.s.count("flour", "stash"), 9)
            self.assertIsNone(self.s.count("flour", "bag"))
            self.scan.undo()
            self.assertIsNone(self.s.count("flour", "stash"))
            ui.start(["a.png"], "stash")
            self.wait_until(lambda: bool(ui.hints))
            self.assertEqual(ui.hints[0], "flour")
            self.assertIsNone(self.s.count("flour", "stash"))

    def test_empty_bag_retains_known_stock(self):
        from test_slot_scan import cell
        import slot_ui
        self.s.put("egg", "bag", 5)
        self.app.open_slots()
        ui = self.app.tool("slots")
        ui.win.attributes("-alpha", 0)
        self.wait_until(ui.win.winfo_viewable)
        with patch.object(slot_ui, "read_view", return_value=[cell(0, empty=True)]):
            ui.start(["b.png"], "bag")
            self.wait_until(lambda: not ui.token)
        self.assertTrue(ui.save.instate(["disabled"]))
        self.assertEqual(self.s.count("egg", "bag"), 5)
        self.assertFalse(inventory.last_batch(self.s))

    def test_setup_refuses_existing_catalog_and_no_empty_hud(self):
        self.app.setup_downloads()
        self.confirm.assert_not_called()
        self.assertEqual(len(self.s.search()), 4)
        self.app.toggle_hud()
        self.assertFalse(self.app.hud_visible)

    def test_automatic_bag_totals_and_undo(self):
        self.s.put("flour", "stash", 5)
        self.s.put("egg", "bag", 0)
        self.arm()
        self.ocr.return_value = ["밀가루 x12", "Fresh Egg x9"]
        self.app.scan_once()
        self.wait_until(lambda: self.scan.job is None)
        self.assertEqual(self.s.count("flour", "bag"), 12)
        self.assertEqual(self.s.count("egg", "bag"), 9)
        self.assertEqual(self.s.count("flour", "stash"), 5)
        self.assertEqual([(r["source"], r["automatic"]) for r in inventory.last_batch(self.s)],
                         [("screen", 1), ("screen", 1)])
        self.confirm.assert_not_called()
        self.scan.undo()
        self.assertIsNone(self.s.count("flour", "bag"))
        self.assertEqual(self.s.count("egg", "bag"), 0)
        self.assertEqual(self.s.count("flour", "stash"), 5)

    def test_ambiguous_name_requires_id_and_review(self):
        self.arm("창고 총량")
        self.ocr.return_value = ["Apple x4", "밀가루 x8"]
        self.app.scan_once()
        self.wait_until(lambda: self.scan.job is None)
        self.assertTrue(self.scan.apply_button.instate(["disabled"]))
        self.assertIsNone(self.s.count("flour", "stash"))
        self.assertCountEqual(self.scan.keys, ["green", "red"])
        self.scan.names.current(self.scan.keys.index("red"))
        self.scan.correct()
        self.assertTrue(self.scan.apply_button.instate(["!disabled"]))
        self.scan.apply_button.invoke()
        self.confirm.assert_called_once()
        self.assertEqual(self.s.count("red", "stash"), 4)
        self.assertIsNone(self.s.count("green", "stash"))
        self.assertEqual(self.s.count("flour", "stash"), 8)

    def test_inventory_edit_during_ocr_prevents_stale_overwrite(self):
        self.arm()
        self.ocr.return_value = ["밀가루 x12"]
        self.app.scan_once()
        self.s.put("flour", "bag", 1)
        self.wait_until(lambda: self.scan.job is None)
        self.assertEqual(self.s.count("flour", "bag"), 1)
        self.assertFalse(inventory.last_batch(self.s))

    def manual_preview(self):
        self.scan.mode.set("창고 총량")
        self.scan.reset()
        self.scan.text.insert("1.0", "밀가루 x7")
        self.scan.parse_text()
        self.wait_until(lambda: self.scan.qty.get() == "7")
        self.assertTrue(self.scan.apply_button.instate(["!disabled"]))

    def test_edited_text_requires_reparse(self):
        self.manual_preview()
        self.scan.text.delete("1.0", "end")
        self.scan.text.insert("1.0", "Fresh Egg x3")
        self.scan.apply_button.invoke()
        self.confirm.assert_not_called()
        self.assertIsNone(self.s.count("flour", "stash"))
        self.assertIsNone(self.s.count("egg", "stash"))
        self.scan.parse_text()
        self.wait_until(lambda: self.scan.qty.get() == "3")
        self.scan.apply_button.invoke()
        self.assertIsNone(self.s.count("flour", "stash"))
        self.assertEqual(self.s.count("egg", "stash"), 3)

    def test_edited_quantity_requires_row_correction(self):
        self.manual_preview()
        self.scan.qty.delete(0, "end")
        self.scan.qty.insert(0, "6")
        self.scan.apply_button.invoke()
        self.confirm.assert_not_called()
        self.assertIsNone(self.s.count("flour", "stash"))
        self.scan.correct()
        self.root.update()
        self.scan.apply_button.invoke()
        self.assertEqual(self.s.count("flour", "stash"), 6)

    def test_filtered_out_main_selection_clears_form_and_hud(self):
        self.s.put("flour", "stash", 3)
        self.s.save_pref("flour", 7, True, True)
        self.app.display_item("flour")
        self.root.update()
        self.assertEqual(self.app.fields["stash"].get(), "3")
        self.app.q.set("Fresh Egg")
        self.wait_until(lambda: self.app.job is None)
        self.assertFalse(self.app.tree.exists("flour"))
        self.assertIsNone(self.app.selected)
        self.assertFalse(any(field.get() for field in self.app.fields.values()))
        self.assertFalse(self.app.lock.get() or self.app.known.get())
        self.assertNotIn("밀가루", self.app.hudtext.cget("text"))
        self.app.save()
        self.assertEqual(self.s.count("flour", "stash"), 3)
        self.assertTrue(self.s.pref("flour")["locked"])

    def test_lock_only_save_preserves_inventory_undo(self):
        self.s.put("flour", "stash", 2)
        self.app.display_item("flour")
        self.manual_preview()
        self.scan.apply_button.invoke()
        batch = inventory.last_batch(self.s)[0]["batch"]
        self.assertEqual(self.app.fields["stash"].get(), "7")
        self.app.lock.set(True)
        self.app.save()
        self.error_dialog.assert_not_called()
        self.assertEqual(inventory.undo(self.s, batch), 1)
        self.assertEqual(self.s.count("flour", "stash"), 2)
        self.assertTrue(self.s.pref("flour")["locked"])

    def test_manual_save_rejects_changed_stock_and_reloads(self):
        self.s.put("egg", "bag", 2)
        self.app.display_item("egg")
        self.root.update()
        self.app.fields["bag"].set("5")
        self.s.put("egg", "bag", 9)
        self.app.save()
        self.error_dialog.assert_called_once()
        self.assertEqual(self.s.count("egg", "bag"), 9)
        self.assertEqual(self.app.fields["bag"].get(), "9")

    def check_cancel(self, hide):
        entered, finished = threading.Event(), threading.Event()

        def delayed(**request):
            entered.set()
            request["cancel"].wait(3)
            finished.set()
            return ["밀가루 x12"]  # A late result must be discarded.

        self.arm()
        self.ocr.side_effect = delayed
        self.app.scan_once()
        self.wait_until(entered.is_set)
        cancel = self.scan.job
        hide()
        self.wait_until(lambda: cancel.is_set() and finished.is_set())
        self.assertFalse(self.scan.armed.get() or self.scan.auto.get())
        self.hotkey.assert_called_with(False)
        self.app.scan_once()
        self.idle()
        self.ocr.assert_called_once()
        self.assertIsNone(self.s.count("flour", "bag"))

    def test_withdraw_cancels_ocr(self):
        self.check_cancel(self.scan.win.withdraw)

    def test_close_pending_worker_without_tcl_errors(self):
        self.check_cancel(self.scan.close)
        self.assertIsNone(self.app.tool("scan"))

    def test_hide_hud_cancels_ocr(self):
        self.check_cancel(self.app.hide_hud)

    @unittest.skipUnless(sys.platform == "win32", "Windows minimize behavior")
    def test_minimize_cancels_ocr(self):
        self.check_cancel(self.scan.win.iconify)

    @unittest.skipUnless(sys.platform == "win32", "Windows OCR integration")
    def test_synthetic_korean_and_english_file_through_ui(self):
        from test_win_ocr import WindowsOcrTests

        class Label(WindowsOcrTests):
            pass

        self.addCleanup(Label.doClassCleanups)
        Label.setUpClass()

        def file_only(**request):
            if request.get("path") != Label.label:
                raise AssertionError("Only the synthetic fixture may reach Windows OCR")
            return win_ocr.recognize(**request)

        self.ocr.side_effect = file_only
        self.scan.mode.set("창고 총량")
        self.scan.reset()
        self.scan.automatic.invoke()
        for lang, region, key, qty in (
            ("한국어", (0, 0, 540, 62), "flour", 12),
            ("영어", (0, 60, 540, 72), "egg", 9),
        ):
            with self.subTest(language=lang):
                self.scan.lang.set(lang)
                self.scan.start(path=Label.label, region=region)
                self.wait_until(lambda: self.scan.job is None, timeout=25)
                if self.scan.status.get() == win_ocr._ERRORS[10]:
                    self.skipTest(self.scan.status.get())
                self.assertIsNone(self.s.count(key, "stash"))
                self.scan.apply_button.invoke()
                self.assertEqual(self.s.count(key, "stash"), qty, self.scan.status.get())
                self.assertEqual(inventory.last_batch(self.s)[0]["source"], "image")
                self.assertIsNone(self.s.count(key, "bag"))


if __name__ == "__main__":
    unittest.main()
