"""Unit tests for the game-agnostic core/ library and declarative games/hunger/ profile."""

from __future__ import annotations

import unittest

from core import (
    GameSpec,
    build_slot_mask_rows,
    cadence_to_cycle_with_spec,
    compute_hover_capture_box,
    compute_region_crop_box,
    compute_wide_slot_width,
    decompose_currency,
    expected_pitch_for_width,
    format_currency,
    game_spec_from_dict,
    get_active_game_spec,
    get_game_spec,
    is_valid_slot_rect,
    list_registered_games,
    matches_game_window,
    parse_quest_tag_with_spec,
    qty_crop_bounds,
    slot_size_from_pitch,
    synthesize_mosaic_base,
    value_per_slot,
)
from hover import valid_slot
from hover_target import Sample, bag_box, capture_box, standalone_bag_box
from recommendation import cadence_to_cycle, parse_quest_tag


def _make_mock_second_game() -> GameSpec:
    """Create a completely different game profile (64px Unity grid, Credits, English tags)."""
    return game_spec_from_dict(
        {
            "game_id": "mock_extraction",
            "display_name": "Mock Extraction",
            "app_title_prefix": "Mock Extraction Assistant",
            "storage_dir_name": "MockExtractionAssistant",
            "db_filename": "mock_extraction.sqlite3",
            "window": {
                "title_regex": "^MockExtraction\\b",
                "window_classes": ["UnityWndClass"],
                "min_client_width": 800,
                "min_client_height": 600,
            },
            "currency": {
                "base_unit_name": "credits",
                "base_unit_symbol": " Cr",
                "display_template": "{amount:,}{symbol}",
                "sub_units": [["kcr", 1000], ["credits", 1]],
            },
            "vision": {
                "reference_width": 1920,
                "reference_pitch": 68,
                "reference_slot_size": 64,
                "canonical_slot_size": 64,
                "template_size": 32,
                "wide_slot_multiplier": 3,
                "capture": {
                    "reach_x": 500,
                    "above_y": 300,
                    "below_y": 150,
                    "retry_reach_x": 700,
                    "retry_above_y": 500,
                    "retry_below_y": 150,
                },
                "region_crops": {
                    "right_bag": {
                        "min_width": 1280,
                        "max_width": 3840,
                        "min_height": 720,
                        "max_height": 2160,
                        "x_ratio": 0.50,
                        "x_offset": 0,
                        "y_ratio": 0.10,
                        "y_offset": 0,
                        "right_ratio": 0.95,
                        "right_extra_px": 0,
                        "bottom_ratio": 0.90,
                        "bottom_extra_px": 0,
                    }
                },
                "highlight": {
                    "bgr_low": [200, 180, 10],
                    "bgr_high": [255, 255, 100],
                    "side_hit_ratio": 0.65,
                },
                "icon_mask": {
                    "border_margin_ratio": 0.125,
                    "min_border_px": 4,
                    "exclude_rects": [
                        {"label": "top_strip", "x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 0.25},
                    ],
                },
                "landmark": {
                    "name": "stash_2x2",
                    "base_size": 20,
                    "grid_rows": 2,
                    "grid_cols": 2,
                    "tile_step": 10,
                    "tile_size": 8,
                    "tile_offset": 1,
                    "bright_tiles": [[0, 0], [1, 1]],
                },
                "qty_region": {
                    "canonical_h": 64,
                    "wide_canonical_w": 196,
                    "wide_aspect_threshold": 1.6,
                    "top_px": 44,
                    "bottom_px": 60,
                    "right_inset_start": 28,
                    "right_inset_end": 4,
                    "grid_rows": 4,
                    "grid_cols": 4,
                    "ink_min_channel": 130,
                },
            },
            "quest_tags": {
                "tag_regex": r"^\[(Story|Daily|Weekly)\]\s*(.+?)(?:\s+x\s*(\d+))?$",
                "giver_separator": " - ",
                "cadence_to_cycle": {
                    "Story": "main",
                    "Daily": "daily",
                    "Weekly": "weekly",
                },
            },
            "recommendation": {
                "default_high_price": 5000,
                "colors": {"essential": "#00FF88"},
            },
        }
    )


class CoreGameSpecTests(unittest.TestCase):
    def test_builtin_hunger_spec_loads_and_registers(self):
        self.assertIn("hunger", list_registered_games())
        active = get_active_game_spec()
        self.assertEqual(active.game_id, "hunger")
        self.assertEqual(get_game_spec("hunger"), active)
        self.assertEqual(active.storage_dir_name, "HungerLocalAssistant")
        self.assertEqual(active.db_filename, "hunger.sqlite3")
        self.assertEqual(active.vision.reference_pitch, 84)
        self.assertEqual(active.vision.reference_slot_size, 80)
        self.assertEqual(active.vision.reference_wide_width, 164)

    def test_hunger_geometry_and_crop_parity(self):
        # Exact parity with legacy hover_target.bag_box / standalone_bag_box / capture_box
        fhd = (0, 0, 1920, 1080)
        self.assertEqual(bag_box(fhd), (744, 340, 1176, 646))
        self.assertEqual(standalone_bag_box(fhd), (18, 38, 1206, 580))

        win = (10, 20, 1912, 1023)
        self.assertEqual(bag_box(win), (10 + (1912 * 40 // 100 - 24), 20 + (1023 * 36 // 100 - 48), 1912 - (1912 * 40 // 100 - 24), min(1023, 1023 * 60 // 100 + 338) - (1023 * 36 // 100 - 48)))

        sample = Sample(hwnd=1, bounds=fhd, point=(900, 500))
        self.assertEqual(capture_box(sample, retry=False), (280, 90, 1240, 510))
        self.assertEqual(capture_box(sample, retry=True), (50, 0, 1700, 600))

    def test_hunger_mask_and_mosaic_exact_parity(self):
        hunger = get_game_spec("hunger")
        for size in (80, 36):
            rows = build_slot_mask_rows(size, hunger.vision.icon_mask)
            # Recompute legacy formula directly and verify pixel-for-pixel equality
            m = max(4, int(round(size * 10 / 80)))
            expected = [[0] * size for _ in range(size)]
            for y in range(m, size - m):
                for x in range(m, size - m):
                    expected[y][x] = 255
            for y in range(int(round(size * 29 / 80))):
                for x in range(int(round(size * 51 / 80)), size):
                    expected[y][x] = 0
            for y in range(int(round(size * 54 / 80)), size):
                for x in range(int(round(size * 38 / 80)), size):
                    expected[y][x] = 0
            for y in range(int(round(size * 62 / 80)), size):
                for x in range(int(round(size * 26 / 80))):
                    expected[y][x] = 0
            self.assertEqual(rows, expected, f"Mask mismatch for size={size}")

        base = synthesize_mosaic_base(hunger.vision.landmark)
        self.assertEqual(len(base), 28)
        self.assertEqual(len(base[0]), 28)
        # (0,0) bright, (1,0) dark, (1,1) bright, border bg
        self.assertEqual(base[0][0], 15.0)
        self.assertEqual(base[2][2], 225.0)
        self.assertEqual(base[11][2], 45.0)
        self.assertEqual(base[11][11], 225.0)

        self.assertEqual(qty_crop_bounds(80, 80, hunger.vision.qty_region), (80, 80, 56, 76, 44, 76))
        self.assertEqual(qty_crop_bounds(164, 80, hunger.vision.qty_region), (164, 80, 56, 76, 128, 160))

    def test_currency_and_quest_tag_functions(self):
        hunger = get_game_spec("hunger")
        self.assertTrue(hunger.currency.tiered_display)
        self.assertEqual(format_currency(0, hunger.currency), "0동")
        self.assertEqual(format_currency(85, hunger.currency), "85동")
        self.assertEqual(format_currency(100, hunger.currency), "1실")
        self.assertEqual(format_currency(120, hunger.currency), "1실 20동")
        self.assertEqual(format_currency(10000, hunger.currency), "1금")
        self.assertEqual(format_currency(10005, hunger.currency), "1금 5동")
        self.assertEqual(format_currency(10500, hunger.currency), "1금 5실")
        self.assertEqual(format_currency(12345, hunger.currency), "1금 23실 45동")
        self.assertEqual(format_currency(-250, hunger.currency), "-2실 50동")
        self.assertEqual(format_currency(12345, hunger.currency, lang="en"), "1g 23s 45c")
        self.assertEqual(format_currency(12345, hunger.currency, lang="zh"), "1金 23银 45铜")
        self.assertEqual(format_currency(12345, hunger.currency, lang="ja"), "1金 23銀 45銅")
        self.assertEqual(format_currency(None, hunger.currency), "-")
        self.assertEqual(
            [t.color_hex for t in hunger.currency.tiers],
            ["#FFD24D", "#DCE6F2", "#E08B58"],
        )
        self.assertEqual(decompose_currency(12345, hunger.currency), {"gold": 1, "silver": 23, "copper": 45})
        self.assertAlmostEqual(value_per_slot(250, max_stack=5, slot_size=1), 1250.0)

        parsed = parse_quest_tag("[메인] 가르동 · 신선한 달걀 ×5")
        self.assertEqual(parsed, ("[메인] 가르동 · 신선한 달걀", "메인", "가르동", "신선한 달걀", 5))
        self.assertEqual(cadence_to_cycle("메인"), "main")

    def test_second_game_works_without_changing_core_code(self):
        other = _make_mock_second_game()
        # Window matching uses the second game's rules
        self.assertTrue(matches_game_window("MockExtraction - Raid", "UnityWndClass", other.window))
        self.assertFalse(matches_game_window("HUNGER", "UnrealWindow", other.window))

        # Slot pitch, wide slot, and valid_slot adapt to 64px / 3x wide
        self.assertEqual(expected_pitch_for_width(1920, other.vision), 68)
        self.assertEqual(slot_size_from_pitch(68, other.vision), 64)
        self.assertEqual(compute_wide_slot_width(64, 4, other.vision), 196)

        bounds = (0, 0, 1920, 1080)
        sample = Sample(hwnd=2, bounds=bounds, point=(120, 120))
        self.assertTrue(valid_slot(sample, (100, 100, 64, 64), spec=other))
        self.assertTrue(valid_slot(sample, (100, 100, 196, 64), spec=other))
        self.assertFalse(valid_slot(sample, (100, 100, 80, 80), spec=other))

        # Capture box and bag crop use the second game's spec
        self.assertEqual(compute_hover_capture_box(bounds, (600, 400), other.vision), (100, 100, 1000, 450))
        self.assertEqual(bag_box(bounds, spec=other), (960, 108, 864, 864))

        # Top 25% strip excluded in custom icon mask
        mask = build_slot_mask_rows(64, other.vision.icon_mask)
        self.assertEqual(mask[10][32], 0)
        self.assertEqual(mask[32][32], 255)

        # Currency & English quest tags work via the same pure functions
        self.assertEqual(format_currency(15250, other.currency), "15,250 Cr")
        self.assertEqual(decompose_currency(15250, other.currency), {"kcr": 15, "credits": 250})
        self.assertEqual(
            parse_quest_tag("[Story] Trader - Secure Docs x 3", spec=other),
            ("[Story] Trader - Secure Docs", "Story", "Trader", "Secure Docs", 3),
        )
        self.assertEqual(cadence_to_cycle("Story", spec=other), "main")


if __name__ == "__main__":
    unittest.main()
