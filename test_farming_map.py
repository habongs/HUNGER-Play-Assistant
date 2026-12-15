"""Synthetic PNGs and local fixtures for the personal bookmark planner."""
import struct
import tempfile
import tkinter as tk
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from farming_map import FarmingMap, MapWindow
from store import Store


def sample_png(color=0):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 128, 128, 8, 0, 0, 0, 0)
    pixels = (b"\0" + bytes([color]) * 128) * 128
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


class FarmingMapTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        self.s = Store(self.path)
        self.addCleanup(self.s.db.close)
        with self.s.db:
            self.s.db.executemany(
                "INSERT INTO items(id,ko,en,base_ko,quests) VALUES(?,?,'fruit','',?)",
                [("a", "사과", "[]"), ("b", "배", "[]"), ("c", "자두", "[]"),
                 ("d", "수박", "[]"), ("e", "참외", '["[메인] 수확"]')],
            )
        self.map = FarmingMap(self.s, sample_png())

    def test_identity_and_persistence(self):
        pin_id = self.map.add(4, 8, " 밭 ", "a")
        self.s.db.close()
        reopened = Store(self.path)
        self.addCleanup(reopened.db.close)
        other_map = FarmingMap(reopened, sample_png(1))
        self.assertEqual(other_map.pins(), [])
        other_map.remove(pin_id)
        restored = FarmingMap(reopened, sample_png())
        self.assertEqual(restored.pins()[0]["location"], "밭")
        with reopened.db:
            reopened.db.execute("UPDATE items SET ko='새 번역' WHERE id='a'")
        self.assertEqual(restored.pins()[0]["ko"], "새 번역")
        restored.remove(pin_id)
        self.assertEqual(restored.pins(), [])

    def test_validation(self):
        for data in (b"broken", sample_png()[:16] + struct.pack(">II", 8000, 8000)):
            with self.assertRaises(ValueError):
                FarmingMap(self.s, data)
        with self.s.db:
            self.s.db.execute("UPDATE items SET active=0 WHERE id='b'")
        self.map.add(0, 0, "원점", "a")
        for pin in [(0, 0, "중복", "a"), (128, 0, "경계", "a"), (-1, 0, "범위", "a"),
                    (1.5, 1, "소수", "a"), (2, 1, " ", "a"), (2, 1, "금지", "unknown"),
                    (2, 1, "비활성", "b")]:
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                self.map.add(*pin)
        with self.assertRaises(ValueError):
            self.map.route((1, 128))
        self.assertEqual(len(self.map.pins()), 1)

    def test_only_known_deficits_one_stop_per_item(self):
        self.s.planner.set_state("[메인] 수확", "in_progress")
        for item, x in zip("abcde", (10, 80, 1, 2, 3)):
            self.map.add(x, 0, "밭", item)
            self.s.save_pref(item, 5, False, False)
            self.s.put(item, "stash", 2)
            if item != "c":  # Unknown bag.
                self.s.put(item, "bag", 3 if item == "d" else 1)
        self.map.add(100, 0, "대체 밭", "a")
        self.assertEqual([(p["x"], qty) for p, qty in self.map.route((0, 0))],
                         [(10, 2), (80, 2)])
        self.assertEqual([p["x"] for p, _ in self.map.route((88, 0))], [80, 100])
        self.s.put("a", "bag", 3)
        with self.s.db:
            self.s.db.execute("UPDATE items SET active=0 WHERE id='b'")
        self.assertEqual(self.map.route((0, 0)), [])
        self.assertEqual(len(self.map.pins()), 6)

    def test_canvas_smoke(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.withdraw()
        window = MapWindow(SimpleNamespace(root=root, s=self.s, selected="a"))
        window.win.attributes("-alpha", 0)
        window.win.update()
        png = self.path.with_suffix(".png")
        png.write_bytes(sample_png())
        with patch("farming_map.filedialog.askopenfilename", return_value=str(png)):
            window.open_map()
        window.pick(SimpleNamespace(x=16, y=32))
        window.location.insert(0, "채집지")
        window.add()
        window.pick(SimpleNamespace(x=0, y=0))
        window.set_start()
        self.s.save_pref("a", 3, False, False)
        self.s.put("a", "stash", 0)
        self.s.put("a", "bag", 1)
        window.refresh()
        pin, = window.tree.get_children()
        self.assertEqual(window.tree.set(pin, "qty"), "2")
        window.tree.selection_set(pin)
        window.select()
        self.assertEqual(window.point, (16, 32))
        with patch("farming_map.messagebox.askyesno", return_value=True):
            window.remove()
        self.assertFalse(window.tree.get_children())
        window.win.destroy()
        self.assertIsNone(window.photo)
        self.assertIsNone(window.image)


if __name__ == "__main__":
    unittest.main()
