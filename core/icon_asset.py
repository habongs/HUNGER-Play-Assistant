"""Zero-dependency tactical multi-resolution `.ico` & PNG icon generator.

Generates a clean dark-obsidian & cyan/mint tactical companion emblem (`16x16`,
`32x32`, `48x48`, `64x64`) using pure Python stdlib (`struct` + `zlib`) so both:
  - PyInstaller (`--icon build/play_assistant.ico`) embeds a crisp `.exe` icon
  - Win32 System Tray (`CreateIconFromResourceEx`) renders an in-memory `HICON`
without requiring Pillow, external `.ico` binary commits, or disk temp files.
"""

from __future__ import annotations

from pathlib import Path
import math
import struct
import zlib


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def encode_rgba_png(width: int, height: int, rgba_rows: list[bytes]) -> bytes:
    """Encode a list of ``height`` RGBA byte rows (each ``width * 4`` bytes) into a valid PNG."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)  # 8-bit Truecolor+Alpha
    raw = b"".join(b"\x00" + row for row in rgba_rows)
    idat = zlib.compress(raw, level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def render_tactical_emblem_png(size: int = 32, *, active: bool = True) -> bytes:
    """Render a crisp dark-slate rounded badge with a glowing cyan/mint beacon diamond."""
    s = max(16, int(size))
    half = (s - 1) / 2.0
    rad = s * 0.22

    # Accent color: mint green when overlay active, tactical sky-cyan when standby
    acc_r, acc_g, acc_b = (83, 242, 145) if active else (56, 189, 248)
    bg_top = (16, 26, 36)
    bg_bot = (9, 14, 20)
    border_col = (56, 189, 248) if not active else (83, 242, 145)

    rows: list[bytes] = []
    margin = s * 0.06
    inner_half = half - margin

    for y in range(s):
        row = bytearray(s * 4)
        t_y = y / max(1, s - 1)
        base_r = int(bg_top[0] * (1.0 - t_y) + bg_bot[0] * t_y)
        base_g = int(bg_top[1] * (1.0 - t_y) + bg_bot[1] * t_y)
        base_b = int(bg_top[2] * (1.0 - t_y) + bg_bot[2] * t_y)

        dy = abs(y - half)
        for x in range(s):
            dx = abs(x - half)
            # Signed distance to rounded square
            qx = max(dx - (inner_half - rad), 0.0)
            qy = max(dy - (inner_half - rad), 0.0)
            dist_sq = math.hypot(qx, qy) - rad

            off = x * 4
            if dist_sq > 0.75:
                continue  # Transparent outside rounded badge

            # Anti-aliased outer alpha
            alpha = 255 if dist_sq < -0.5 else int(max(0.0, min(1.0, 0.75 - dist_sq)) * 255)

            r, g, b = base_r, base_g, base_b

            # Outer 1.4px glowing rim
            if dist_sq > -1.6:
                rim_t = max(0.0, min(1.0, (dist_sq + 1.6) / 1.6))
                r = int(r * (1.0 - rim_t * 0.75) + border_col[0] * (rim_t * 0.75))
                g = int(g * (1.0 - rim_t * 0.75) + border_col[1] * (rim_t * 0.75))
                b = int(b * (1.0 - rim_t * 0.75) + border_col[2] * (rim_t * 0.75))

            # Center tactical compass/loot diamond + inner core dot
            manhattan = (dx + dy) / max(1.0, s * 0.31)
            ring_band = abs(manhattan - 0.86)
            if manhattan <= 0.36:
                r, g, b = acc_r, acc_g, acc_b
            elif ring_band <= 0.17:
                glow = max(0.0, 1.0 - ring_band / 0.17)
                r = int(r * (1.0 - glow) + acc_r * glow)
                g = int(g * (1.0 - glow) + acc_g * glow)
                b = int(b * (1.0 - glow) + acc_b * glow)

            row[off] = max(0, min(255, r))
            row[off + 1] = max(0, min(255, g))
            row[off + 2] = max(0, min(255, b))
            row[off + 3] = alpha
        rows.append(bytes(row))

    return encode_rgba_png(s, s, rows)


def build_tactical_ico_bytes(sizes: tuple[int, ...] = (16, 32, 48, 64)) -> bytes:
    """Build a standard multi-resolution Windows `.ico` binary containing PNG frames."""
    frames = [(sz, render_tactical_emblem_png(sz, active=False)) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(frames))  # Reserved=0, Type=1 (ICO), Count
    entries = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(frames)

    for sz, png in frames:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                w_byte,
                h_byte,
                0,       # Color palette count
                0,       # Reserved
                1,       # Color planes
                32,      # Bits per pixel
                len(png),
                offset,
            )
        )
        payload.extend(png)
        offset += len(png)

    return header + bytes(entries) + bytes(payload)


def ensure_exe_icon_file(target_path: str | Path) -> Path:
    """Write ``play_assistant.ico`` to ``target_path`` (creating parent dirs) and return it."""
    out = Path(target_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_tactical_ico_bytes())
    return out
