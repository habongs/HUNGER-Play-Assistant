//! Pure-Rust Premultiplied BGRA32 Vector & Windows TrueType (`Malgun Gothic`) Alpha Text Canvas.
//!
//! Enables Phase C (`PlayAssistantNative.exe`) to render crisp anti-aliased Korean/English HUD cards,
//! priority slot borders (`Q!`, `Q?`, `미`, `₩`, `스`, `직`), compass directional pills, and map pins
//! directly in native Rust with ZERO Pillow / ZERO Python / ZERO magenta color-keying.

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::ptr::null_mut;

use windows_sys::Win32::Foundation::SIZE;
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, CreateFontW, DeleteDC, DeleteObject, GdiFlush,
    GetTextExtentPoint32W, SelectObject, SetBkMode, SetTextColor, TextOutW, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HGDIOBJ,
};

#[derive(Clone, Copy, Debug)]
pub struct Rgba {
    pub r: u8,
    pub g: u8,
    pub b: u8,
    pub a: u8,
}

impl Rgba {
    pub const fn new(r: u8, g: u8, b: u8, a: u8) -> Self {
        Self { r, g, b, a }
    }

    pub fn from_hex(hex: &str, default_alpha: u8) -> Self {
        let s = hex.trim().trim_start_matches('#');
        match s.len() {
            3 => {
                let r = u8::from_str_radix(&s[0..1], 16).unwrap_or(240) * 17;
                let g = u8::from_str_radix(&s[1..2], 16).unwrap_or(248) * 17;
                let b = u8::from_str_radix(&s[2..3], 16).unwrap_or(250) * 17;
                Self::new(r, g, b, default_alpha)
            }
            6 => {
                let r = u8::from_str_radix(&s[0..2], 16).unwrap_or(240);
                let g = u8::from_str_radix(&s[2..4], 16).unwrap_or(248);
                let b = u8::from_str_radix(&s[4..6], 16).unwrap_or(250);
                Self::new(r, g, b, default_alpha)
            }
            8 => {
                let r = u8::from_str_radix(&s[0..2], 16).unwrap_or(240);
                let g = u8::from_str_radix(&s[2..4], 16).unwrap_or(248);
                let b = u8::from_str_radix(&s[4..6], 16).unwrap_or(250);
                let a = u8::from_str_radix(&s[6..8], 16).unwrap_or(default_alpha);
                Self::new(r, g, b, a)
            }
            _ => Self::new(240, 248, 250, default_alpha),
        }
    }
}

pub struct NativeCanvas {
    pub width: i32,
    pub height: i32,
    /// Premultiplied BGRA32 buffer (`width * height * 4` bytes)
    pub bgra: Vec<u8>,
}

impl NativeCanvas {
    pub fn new(width: i32, height: i32) -> Self {
        let w = width.max(1);
        let h = height.max(1);
        Self {
            width: w,
            height: h,
            bgra: vec![0u8; (w as usize) * (h as usize) * 4],
        }
    }

    pub fn clear(&mut self) {
        self.bgra.fill(0);
    }

    pub fn resize_or_clear(&mut self, width: i32, height: i32) {
        let w = width.max(1);
        let h = height.max(1);
        let needed = (w as usize) * (h as usize) * 4;
        self.width = w;
        self.height = h;
        if self.bgra.len() != needed {
            self.bgra.resize(needed, 0);
        }
        self.bgra.fill(0);
    }

    #[inline]
    pub fn blend_pixel(&mut self, x: i32, y: i32, col: Rgba, coverage: u8) {
        if x < 0 || y < 0 || x >= self.width || y >= self.height || col.a == 0 || coverage == 0 {
            return;
        }
        let eff_a = ((col.a as u32 * coverage as u32 + 127) / 255) as u32;
        if eff_a == 0 {
            return;
        }
        let idx = ((y as usize) * (self.width as usize) + (x as usize)) * 4;
        let sb = (col.b as u32 * eff_a + 127) / 255;
        let sg = (col.g as u32 * eff_a + 127) / 255;
        let sr = (col.r as u32 * eff_a + 127) / 255;
        let inv = 255 - eff_a;

        let db = self.bgra[idx] as u32;
        let dg = self.bgra[idx + 1] as u32;
        let dr = self.bgra[idx + 2] as u32;
        let da = self.bgra[idx + 3] as u32;

        self.bgra[idx] = (sb + (db * inv + 127) / 255).min(255) as u8;
        self.bgra[idx + 1] = (sg + (dg * inv + 127) / 255).min(255) as u8;
        self.bgra[idx + 2] = (sr + (dr * inv + 127) / 255).min(255) as u8;
        self.bgra[idx + 3] = (eff_a + (da * inv + 127) / 255).min(255) as u8;
    }

    pub fn fill_rect(&mut self, x: i32, y: i32, w: i32, h: i32, col: Rgba) {
        let x0 = x.max(0);
        let y0 = y.max(0);
        let x1 = (x + w).min(self.width);
        let y1 = (y + h).min(self.height);
        for py in y0..y1 {
            for px in x0..x1 {
                self.blend_pixel(px, py, col, 255);
            }
        }
    }

    pub fn stroke_rect(&mut self, x: i32, y: i32, w: i32, h: i32, thickness: i32, col: Rgba) {
        let t = thickness.max(1);
        self.fill_rect(x, y, w, t, col);
        self.fill_rect(x, y + h - t, w, t, col);
        self.fill_rect(x, y + t, t, (h - 2 * t).max(0), col);
        self.fill_rect(x + w - t, y + t, t, (h - 2 * t).max(0), col);
    }

    /// Anti-aliased rounded glass panel with optional border.
    pub fn rounded_panel(
        &mut self,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        radius: i32,
        fill: Rgba,
        outline: Option<(Rgba, i32)>,
    ) {
        if w <= 0 || h <= 0 {
            return;
        }
        let r = radius.max(0).min(w / 2).min(h / 2) as f32;
        let x0 = x.max(0);
        let y0 = y.max(0);
        let x1 = (x + w).min(self.width);
        let y1 = (y + h).min(self.height);

        let cx_min = x as f32 + r;
        let cx_max = (x + w) as f32 - r;
        let cy_min = y as f32 + r;
        let cy_max = (y + h) as f32 - r;

        for py in y0..y1 {
            let fy = py as f32 + 0.5;
            let dy = if fy < cy_min {
                cy_min - fy
            } else if fy > cy_max {
                fy - cy_max
            } else {
                0.0
            };
            for px in x0..x1 {
                let fx = px as f32 + 0.5;
                let dx = if fx < cx_min {
                    cx_min - fx
                } else if fx > cx_max {
                    fx - cx_max
                } else {
                    0.0
                };
                let dist = (dx * dx + dy * dy).sqrt() - r;
                if dist >= 0.75 {
                    continue;
                }
                let outer_cov = ((0.75 - dist).clamp(0.0, 1.0) * 255.0) as u8;
                if let Some((bcol, bw)) = outline {
                    let inner_dist = dist + (bw.max(1) as f32);
                    if inner_dist >= -0.5 {
                        let border_weight = (inner_dist + 0.5).clamp(0.0, 1.0);
                        let fill_cov = ((1.0 - border_weight) * outer_cov as f32) as u8;
                        let b_cov = (border_weight * outer_cov as f32) as u8;
                        if fill_cov > 0 {
                            self.blend_pixel(px, py, fill, fill_cov);
                        }
                        if b_cov > 0 {
                            self.blend_pixel(px, py, bcol, b_cov);
                        }
                        continue;
                    }
                }
                self.blend_pixel(px, py, fill, outer_cov);
            }
        }
    }

    pub fn draw_up_chevron(&mut self, cx: i32, tip_y: i32, base_y: i32, col: Rgba, thick: bool) {
        for py in (tip_y + 3)..=base_y {
            self.blend_pixel(cx, py, col, 255);
            if thick {
                self.blend_pixel(cx + 1, py, col, 200);
            }
        }
        for dy in 0..=4 {
            for dx in -dy..=dy {
                self.blend_pixel(cx + dx, tip_y + dy, col, 240);
            }
        }
    }

    pub fn fill_circle(&mut self, cx: i32, cy: i32, radius: i32, fill: Rgba, outline: Option<Rgba>) {
        let r = radius.max(1) as f32;
        for py in (cy - radius - 2).max(0)..=(cy + radius + 2).min(self.height - 1) {
            for px in (cx - radius - 2).max(0)..=(cx + radius + 2).min(self.width - 1) {
                let d = (((px - cx) as f32).powi(2) + ((py - cy) as f32).powi(2)).sqrt();
                if d <= r - 1.0 {
                    self.blend_pixel(px, py, fill, 255);
                } else if d <= r + 0.8 {
                    let cov = (((r + 0.8 - d) / 1.8).clamp(0.0, 1.0) * 255.0) as u8;
                    self.blend_pixel(px, py, outline.unwrap_or(fill), cov);
                }
            }
        }
    }

    /// Anti-aliased diamond (`◆` / `◇`) marker for minimalist secondary/primary compass waypoints.
    pub fn draw_diamond_marker(
        &mut self,
        cx: i32,
        cy: i32,
        radius: i32,
        fill: Rgba,
        outline: Option<Rgba>,
    ) {
        let r = radius.max(2) as f32;
        for py in (cy - radius - 2).max(0)..=(cy + radius + 2).min(self.height - 1) {
            for px in (cx - radius - 2).max(0)..=(cx + radius + 2).min(self.width - 1) {
                let md = (px - cx).abs() as f32 + (py - cy).abs() as f32;
                if md <= r - 1.0 {
                    self.blend_pixel(px, py, fill, 255);
                } else if md <= r + 0.75 {
                    let cov = (((r + 0.75 - md) / 1.75).clamp(0.0, 1.0) * 255.0) as u8;
                    self.blend_pixel(px, py, outline.unwrap_or(fill), cov);
                }
            }
        }
    }

    /// Minimalist top-left corner `Acquire` indicator (`◤` L-bracket + crisp `+` glyph, 1px dark outline).
    /// Conveys action by BOTH color and shape without hiding item rarity borders, quantity, or durability.
    pub fn draw_corner_acquire(
        &mut self,
        x: i32,
        y: i32,
        arm: i32,
        thick: i32,
        col: Rgba,
        outline: Rgba,
    ) {
        let a = arm.max(6);
        let t = thick.max(2);
        self.fill_rect(x - 1, y - 1, a + 2, t + 2, outline);
        self.fill_rect(x - 1, y - 1, t + 2, a + 2, outline);
        self.fill_rect(x, y, a, t, col);
        self.fill_rect(x, y, t, a, col);
        let px = x + t + 2;
        let py = y + t + 2;
        let ps = (t + 3).max(5) | 1; // odd size for symmetric cross
        let mid = ps / 2;
        self.fill_rect(px - 1, py + mid - 1, ps + 2, 3, outline);
        self.fill_rect(px + mid - 1, py - 1, 3, ps + 2, outline);
        self.fill_rect(px, py + mid, ps, 1, col);
        self.fill_rect(px + mid, py, 1, ps, col);
    }

    /// Minimalist top-left corner `Verify / Caution` indicator (`◤` L-bracket + `!` caution glyph).
    pub fn draw_corner_verify(
        &mut self,
        x: i32,
        y: i32,
        arm: i32,
        thick: i32,
        col: Rgba,
        outline: Rgba,
    ) {
        let a = arm.max(6);
        let t = thick.max(2);
        self.fill_rect(x - 1, y - 1, a + 2, t + 2, outline);
        self.fill_rect(x - 1, y - 1, t + 2, a + 2, outline);
        self.fill_rect(x, y, a, t, col);
        self.fill_rect(x, y, t, a, col);
        let bx = x + t + 3;
        let by = y + t + 1;
        let stem_h = (a - t - 3).clamp(3, 7);
        self.fill_rect(bx - 1, by - 1, 4, stem_h + 4, outline);
        self.fill_rect(bx, by, 2, stem_h, col);
        self.fill_rect(bx, by + stem_h + 1, 2, 2, col);
    }

    /// Minimalist top-left vector padlock icon (`Personal Lock / Protected`, zero emoji font dependency).
    pub fn draw_corner_lock(&mut self, x: i32, y: i32, size: i32, col: Rgba, outline: Rgba) {
        let bw = size.clamp(7, 15);
        let bh = ((bw * 3) / 4).max(5);
        let sh_w = (bw - 4).max(3);
        let sh_x = x + (bw - sh_w) / 2;
        let sh_h = (bh - 1).max(4);
        let body_y = y + sh_h - 1;
        // Outer dark halo for outdoor/indoor contrast
        self.fill_rect(sh_x - 1, y - 1, sh_w + 2, sh_h + 1, outline);
        self.fill_rect(x - 1, body_y - 1, bw + 2, bh + 2, outline);
        // Shackle arch
        self.stroke_rect(sh_x, y, sh_w, sh_h, 1, col);
        self.fill_rect(sh_x + 1, y + 1, (sh_w - 2).max(1), (sh_h - 2).max(1), outline);
        // Solid padlock body with subtle keyhole dot
        self.fill_rect(x, body_y, bw, bh, col);
        self.fill_rect(x + bw / 2, body_y + bh / 2 - 1, 1, 2, outline);
    }

    /// Crisp `⇄` swap glyph for Full-Bag Focus Mode single swap candidate slot.
    pub fn draw_swap_arrows_glyph(&mut self, x: i32, y: i32, width: i32, col: Rgba, outline: Rgba) {
        let w = width.clamp(8, 18);
        let h = (w - 2).clamp(7, 14);
        self.fill_rect(x - 1, y - 1, w + 2, h + 2, outline);
        let y_top = y + 2;
        let y_bot = y + h - 3;
        // Right-pointing top arrow
        self.fill_rect(x + 1, y_top, w - 3, 2, col);
        self.blend_pixel(x + w - 4, y_top - 1, col, 255);
        self.blend_pixel(x + w - 4, y_top + 2, col, 255);
        self.blend_pixel(x + w - 2, y_top, col, 255);
        // Left-pointing bottom arrow
        self.fill_rect(x + 2, y_bot, w - 3, 2, col);
        self.blend_pixel(x + 3, y_bot - 1, col, 255);
        self.blend_pixel(x + 3, y_bot + 2, col, 255);
        self.blend_pixel(x + 1, y_bot, col, 255);
    }

    /// Draw crisp text with 1px 4-neighbor dark outline for readability without heavy opaque boxes.
    pub fn draw_text_outlined(
        &mut self,
        x: i32,
        y: i32,
        text: &str,
        font_px: i32,
        bold: bool,
        fg: Rgba,
        outline: Rgba,
    ) -> (i32, i32) {
        if text.is_empty() || fg.a == 0 {
            return (0, 0);
        }
        for &(ox, oy) in &[(-1, 0), (1, 0), (0, -1), (0, 1)] {
            self.draw_text(x + ox, y + oy, text, font_px, bold, outline);
        }
        self.draw_text(x, y, text, font_px, bold, fg)
    }

    /// Measure `(width, height)` of UTF-8 Korean/English text using Windows `Malgun Gothic`.
    pub fn measure_text(text: &str, font_px: i32, bold: bool) -> (i32, i32) {
        Self::measure_text_font(text, font_px, bold, "Malgun Gothic")
    }

    /// Measure `(width, height)` of UTF-8 text using an explicit Windows TrueType/OpenType font family.
    pub fn measure_text_font(text: &str, font_px: i32, bold: bool, font_family: &str) -> (i32, i32) {
        if text.is_empty() {
            return (0, 0);
        }
        let fam = if font_family.trim().is_empty() {
            "Malgun Gothic"
        } else {
            font_family
        };
        unsafe {
            let mem_dc = CreateCompatibleDC(null_mut());
            if mem_dc.is_null() {
                return ((text.chars().count() as i32) * font_px, font_px + 4);
            }
            let face: Vec<u16> = OsStr::new(fam)
                .encode_wide()
                .chain(core::iter::once(0))
                .collect();
            let hfont = CreateFontW(
                -font_px.max(9),
                0,
                0,
                0,
                if bold { 700 } else { 400 },
                0,
                0,
                0,
                1, // DEFAULT_CHARSET
                0,
                0,
                4, // ANTIALIASED_QUALITY
                0,
                face.as_ptr(),
            );
            let old = SelectObject(mem_dc, hfont as HGDIOBJ);
            let wide: Vec<u16> = text.encode_utf16().collect();
            let mut sz = SIZE { cx: 0, cy: 0 };
            let _ = GetTextExtentPoint32W(mem_dc, wide.as_ptr(), wide.len() as i32, &mut sz);
            SelectObject(mem_dc, old);
            DeleteObject(hfont as HGDIOBJ);
            DeleteDC(mem_dc);
            (sz.cx.max(1), sz.cy.max(font_px))
        }
    }

    /// Draw crisp anti-aliased UTF-8 Korean/English text with per-pixel alpha onto `self.bgra`.
    pub fn draw_text(&mut self, x: i32, y: i32, text: &str, font_px: i32, bold: bool, col: Rgba) -> (i32, i32) {
        self.draw_text_font(x, y, text, font_px, bold, "Malgun Gothic", col)
    }

    /// Draw crisp anti-aliased UTF-8 text using an explicit Windows font family onto `self.bgra`.
    #[allow(clippy::too_many_arguments)]
    pub fn draw_text_font(
        &mut self,
        x: i32,
        y: i32,
        text: &str,
        font_px: i32,
        bold: bool,
        font_family: &str,
        col: Rgba,
    ) -> (i32, i32) {
        if text.is_empty() || col.a == 0 {
            return (0, 0);
        }
        let fam = if font_family.trim().is_empty() {
            "Malgun Gothic"
        } else {
            font_family
        };
        unsafe {
            let mem_dc = CreateCompatibleDC(null_mut());
            if mem_dc.is_null() {
                return (0, 0);
            }
            let face: Vec<u16> = OsStr::new(fam)
                .encode_wide()
                .chain(core::iter::once(0))
                .collect();
            let hfont = CreateFontW(
                -font_px.max(9),
                0,
                0,
                0,
                if bold { 700 } else { 400 },
                0,
                0,
                0,
                1, // DEFAULT_CHARSET
                0,
                0,
                4, // ANTIALIASED_QUALITY (grayscale coverage without RGB subpixel fringing)
                0,
                face.as_ptr(),
            );
            let old_font = SelectObject(mem_dc, hfont as HGDIOBJ);
            let wide: Vec<u16> = text.encode_utf16().collect();
            let mut sz = SIZE { cx: 0, cy: 0 };
            let _ = GetTextExtentPoint32W(mem_dc, wide.as_ptr(), wide.len() as i32, &mut sz);
            let tw = (sz.cx + 4).max(4);
            let th = (sz.cy + 4).max(4);

            let mut bmi: BITMAPINFO = core::mem::zeroed();
            bmi.bmiHeader.biSize = core::mem::size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = tw;
            bmi.bmiHeader.biHeight = -th;
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB;
            bmi.bmiHeader.biSizeImage = (tw * th * 4) as u32;

            let mut bits: *mut core::ffi::c_void = null_mut();
            let dib = CreateDIBSection(null_mut(), &bmi, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
            if !dib.is_null() && !bits.is_null() {
                let old_bmp = SelectObject(mem_dc, dib as HGDIOBJ);
                core::ptr::write_bytes(bits as *mut u8, 0, (tw * th * 4) as usize);
                SetBkMode(mem_dc, 1); // TRANSPARENT
                SetTextColor(mem_dc, 0x00FF_FFFF);
                let _ = TextOutW(mem_dc, 1, 1, wide.as_ptr(), wide.len() as i32);
                let _ = GdiFlush();

                let src = core::slice::from_raw_parts(bits as *const u8, (tw * th * 4) as usize);
                for row in 0..th {
                    for cx_i in 0..tw {
                        let o = ((row * tw + cx_i) as usize) * 4;
                        let cov = src[o].max(src[o + 1]).max(src[o + 2]);
                        if cov > 0 {
                            self.blend_pixel(x + cx_i - 1, y + row - 1, col, cov);
                        }
                    }
                }

                SelectObject(mem_dc, old_bmp);
                DeleteObject(dib as HGDIOBJ);
            }

            SelectObject(mem_dc, old_font);
            DeleteObject(hfont as HGDIOBJ);
            DeleteDC(mem_dc);
            (sz.cx, sz.cy)
        }
    }
}

/// Pre-rasterized per-pixel coverage mask for `(text, font_px, bold)` eliminating repeated
/// GDI `CreateCompatibleDC` / `CreateFontW` / `CreateDIBSection` allocations on 60–100 Hz HUDs.
pub struct GlyphAlphaMask {
    pub width: i32,
    pub height: i32,
    pub pixels: Vec<(i32, i32, u8)>,
}

pub struct GlyphMaskCache {
    max_entries: usize,
    entries: HashMap<(String, i32, bool), GlyphAlphaMask>,
}

impl Default for GlyphMaskCache {
    fn default() -> Self {
        Self::new(512)
    }
}

impl GlyphMaskCache {
    pub fn new(max_entries: usize) -> Self {
        Self {
            max_entries: max_entries.max(32),
            entries: HashMap::new(),
        }
    }

    pub fn clear(&mut self) {
        self.entries.clear();
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    fn get_or_rasterize(&mut self, text: &str, font_px: i32, bold: bool) -> &GlyphAlphaMask {
        let fpx = font_px.max(9);
        if self.entries.len() >= self.max_entries
            && !self.entries.contains_key(&(text.to_string(), fpx, bold))
        {
            self.entries.clear();
        }
        self.entries
            .entry((text.to_string(), fpx, bold))
            .or_insert_with(|| {
                let (w, h) = NativeCanvas::measure_text(text, fpx, bold);
                let mut tmp = NativeCanvas::new((w + 4).max(4), (h + 4).max(4));
                tmp.draw_text(1, 1, text, fpx, bold, Rgba::new(255, 255, 255, 255));
                let mut pixels = Vec::new();
                for py in 0..tmp.height {
                    for px in 0..tmp.width {
                        let a = tmp.bgra[((py * tmp.width + px) as usize) * 4 + 3];
                        if a > 0 {
                            pixels.push((px - 1, py - 1, a));
                        }
                    }
                }
                GlyphAlphaMask {
                    width: w,
                    height: h,
                    pixels,
                }
            })
    }

    pub fn measure(&mut self, text: &str, font_px: i32, bold: bool) -> (i32, i32) {
        if text.is_empty() {
            return (0, 0);
        }
        let m = self.get_or_rasterize(text, font_px, bold);
        (m.width, m.height)
    }

    pub fn draw(
        &mut self,
        canvas: &mut NativeCanvas,
        x: i32,
        y: i32,
        text: &str,
        font_px: i32,
        bold: bool,
        col: Rgba,
    ) -> (i32, i32) {
        if text.is_empty() || col.a == 0 {
            return (0, 0);
        }
        let m = self.get_or_rasterize(text, font_px, bold);
        let (w, h) = (m.width, m.height);
        for &(dx, dy, cov) in &m.pixels {
            canvas.blend_pixel(x + dx, y + dy, col, cov);
        }
        (w, h)
    }

    /// Cached 1px 4-way outlined text draw (`0` extra GDI calls after first rasterization!).
    #[allow(clippy::too_many_arguments)]
    pub fn draw_outlined(
        &mut self,
        canvas: &mut NativeCanvas,
        x: i32,
        y: i32,
        text: &str,
        font_px: i32,
        bold: bool,
        fg: Rgba,
        outline: Rgba,
    ) -> (i32, i32) {
        if text.is_empty() || fg.a == 0 {
            return (0, 0);
        }
        let m = self.get_or_rasterize(text, font_px, bold);
        let (w, h) = (m.width, m.height);
        if outline.a > 0 {
            for &(ox, oy) in &[(-1, 0), (1, 0), (0, -1), (0, 1)] {
                for &(dx, dy, cov) in &m.pixels {
                    canvas.blend_pixel(x + dx + ox, y + dy + oy, outline, cov);
                }
            }
        }
        for &(dx, dy, cov) in &m.pixels {
            canvas.blend_pixel(x + dx, y + dy, fg, cov);
        }
        (w, h)
    }
}
