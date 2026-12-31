//! Core pure-Rust SIMD-friendly image operations & game-agnostic Win32 window/cursor queries.

use std::ptr::null_mut;

use pa_db::game_pack::WindowMatchSpec;
use pa_protocol::ScreenRect;
use regex::RegexBuilder;
use windows_sys::Win32::Foundation::{BOOL, HWND, LPARAM, POINT, RECT};
use windows_sys::Win32::Graphics::Gdi::ClientToScreen;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetClassNameW, GetClientRect, GetCursorInfo, GetCursorPos, GetForegroundWindow,
    GetWindowRect, GetWindowTextW, GetWindowThreadProcessId, IsIconic, IsWindowVisible, CURSORINFO,
    CURSOR_SHOWING,
};

/// Exact area-averaging BGR24 downsampler/resizer (`(sw, sh) -> (dw, dh)`).
pub fn resize_bgr_area(src: &[u8], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<u8> {
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh * 3 {
        return vec![0u8; dw * dh * 3];
    }
    if sw == dw && sh == dh {
        return src[..sw * sh * 3].to_vec();
    }
    let mut dst = vec![0u8; dw * dh * 3];
    let sx = sw as f32 / dw as f32;
    let sy = sh as f32 / dh as f32;

    for dy in 0..dh {
        let fy0 = dy as f32 * sy;
        let fy1 = ((dy + 1) as f32 * sy).min(sh as f32);
        let iy0 = (fy0.floor() as usize).min(sh - 1);
        let iy1 = (fy1.ceil() as usize).clamp(iy0 + 1, sh);
        for dx in 0..dw {
            let fx0 = dx as f32 * sx;
            let fx1 = ((dx + 1) as f32 * sx).min(sw as f32);
            let ix0 = (fx0.floor() as usize).min(sw - 1);
            let ix1 = (fx1.ceil() as usize).clamp(ix0 + 1, sw);

            let mut acc_b = 0.0f32;
            let mut acc_g = 0.0f32;
            let mut acc_r = 0.0f32;
            let mut w_sum = 0.0f32;

            for yy in iy0..iy1 {
                let wy = (yy as f32 + 1.0).min(fy1) - (yy as f32).max(fy0);
                if wy <= 0.0 {
                    continue;
                }
                let row_off = yy * sw * 3;
                for xx in ix0..ix1 {
                    let wx = (xx as f32 + 1.0).min(fx1) - (xx as f32).max(fx0);
                    if wx <= 0.0 {
                        continue;
                    }
                    let w = wx * wy;
                    let o = row_off + xx * 3;
                    acc_b += src[o] as f32 * w;
                    acc_g += src[o + 1] as f32 * w;
                    acc_r += src[o + 2] as f32 * w;
                    w_sum += w;
                }
            }
            let out_o = (dy * dw + dx) * 3;
            if w_sum > 1e-6 {
                let inv = 1.0 / w_sum;
                dst[out_o] = (acc_b * inv).round().clamp(0.0, 255.0) as u8;
                dst[out_o + 1] = (acc_g * inv).round().clamp(0.0, 255.0) as u8;
                dst[out_o + 2] = (acc_r * inv).round().clamp(0.0, 255.0) as u8;
            }
        }
    }
    dst
}

/// Smooth bilinear BGR24 upscaler (`(sw, sh) -> (dw, dh)`) so thin Hangul/italic strokes
/// scale cleanly without nearest-neighbor stair-step artifacts that confuse WinRT OCR.
pub fn upscale_bgr_bilinear(src: &[u8], sw: usize, sh: usize, dw: usize, dh: usize) -> Vec<u8> {
    if sw == 0 || sh == 0 || dw == 0 || dh == 0 || src.len() < sw * sh * 3 {
        return vec![0u8; dw * dh * 3];
    }
    if sw == dw && sh == dh {
        return src[..sw * sh * 3].to_vec();
    }
    let mut dst = vec![0u8; dw * dh * 3];
    let sx = sw as f32 / dw as f32;
    let sy = sh as f32 / dh as f32;
    for dy in 0..dh {
        let fy = ((dy as f32 + 0.5) * sy - 0.5).clamp(0.0, (sh - 1) as f32);
        let y0 = fy.floor() as usize;
        let y1 = (y0 + 1).min(sh - 1);
        let wy = fy - y0 as f32;
        let wy0 = 1.0 - wy;
        for dx in 0..dw {
            let fx = ((dx as f32 + 0.5) * sx - 0.5).clamp(0.0, (sw - 1) as f32);
            let x0 = fx.floor() as usize;
            let x1 = (x0 + 1).min(sw - 1);
            let wx = fx - x0 as f32;
            let wx0 = 1.0 - wx;

            let o00 = (y0 * sw + x0) * 3;
            let o10 = (y0 * sw + x1) * 3;
            let o01 = (y1 * sw + x0) * 3;
            let o11 = (y1 * sw + x1) * 3;
            let out_o = (dy * dw + dx) * 3;

            let w00 = wy0 * wx0;
            let w10 = wy0 * wx;
            let w01 = wy * wx0;
            let w11 = wy * wx;
            for c in 0..3 {
                let v = src[o00 + c] as f32 * w00
                    + src[o10 + c] as f32 * w10
                    + src[o01 + c] as f32 * w01
                    + src[o11 + c] as f32 * w11;
                dst[out_o + c] = v.round().clamp(0.0, 255.0) as u8;
            }
        }
    }
    dst
}

/// Nearest/bilinear 2x upscaler for OCR readability on small Hangul tooltip titles.
pub fn upscale_bgr_2x(src: &[u8], sw: usize, sh: usize) -> (Vec<u8>, usize, usize) {
    let dw = sw * 2;
    let dh = sh * 2;
    let mut dst = vec![0u8; dw * dh * 3];
    for y in 0..dh {
        let sy0 = (y / 2).min(sh.saturating_sub(1));
        let sy1 = (sy0 + (y & 1)).min(sh.saturating_sub(1));
        for x in 0..dw {
            let sx0 = (x / 2).min(sw.saturating_sub(1));
            let sx1 = (sx0 + (x & 1)).min(sw.saturating_sub(1));
            let o00 = (sy0 * sw + sx0) * 3;
            let o10 = (sy0 * sw + sx1) * 3;
            let o01 = (sy1 * sw + sx0) * 3;
            let o11 = (sy1 * sw + sx1) * 3;
            let dst_o = (y * dw + x) * 3;
            for c in 0..3 {
                let v = (src[o00 + c] as u16
                    + src[o10 + c] as u16
                    + src[o01 + c] as u16
                    + src[o11 + c] as u16
                    + 2)
                    >> 2;
                dst[dst_o + c] = v as u8;
            }
        }
    }
    (dst, dw, dh)
}

/// Compute canonical 75-byte (`5x5x3`) central-artwork color descriptor (matches `slot_scan.signature`).
pub fn compute_75byte_signature(bgr: &[u8], w: usize, h: usize) -> [u8; 75] {
    let mut sig = [0u8; 75];
    if w < 10 || h < 10 || bgr.len() < w * h * 3 {
        return sig;
    }
    let mx0 = (w * 18) / 100;
    let mx1 = (w * 78) / 100;
    let my0 = (h * 18) / 100;
    let my1 = (h * 78) / 100;
    let cw = (mx1.saturating_sub(mx0)).max(5);
    let ch = (my1.saturating_sub(my0)).max(5);

    let mut idx = 0usize;
    for gy in 0..5 {
        let y0 = my0 + (gy * ch) / 5;
        let y1 = (my0 + ((gy + 1) * ch) / 5).clamp(y0 + 1, h);
        for gx in 0..5 {
            let x0 = mx0 + (gx * cw) / 5;
            let x1 = (mx0 + ((gx + 1) * cw) / 5).clamp(x0 + 1, w);
            let mut sb = 0u32;
            let mut sg = 0u32;
            let mut sr = 0u32;
            let mut cnt = 0u32;
            for yy in y0..y1 {
                for xx in x0..x1 {
                    let o = (yy * w + xx) * 3;
                    sb += bgr[o] as u32;
                    sg += bgr[o + 1] as u32;
                    sr += bgr[o + 2] as u32;
                    cnt += 1;
                }
            }
            if cnt > 0 {
                sig[idx] = (sb / cnt) as u8;
                sig[idx + 1] = (sg / cnt) as u8;
                sig[idx + 2] = (sr / cnt) as u8;
            }
            idx += 3;
        }
    }
    sig
}

#[inline]
pub fn l1_distance_75(a: &[u8; 75], b: &[u8; 75]) -> u32 {
    let mut sum = 0u32;
    for i in 0..75 {
        sum += (a[i] as i32 - b[i] as i32).unsigned_abs();
    }
    sum
}

/// Pure game-agnostic window title/class/size matcher driven strictly by `GameSpec.window`.
pub fn matches_game_window(
    spec: &WindowMatchSpec,
    title: &str,
    cls: &str,
    w: i32,
    h: i32,
) -> bool {
    // Fast integer & class checks first (`0` regex overhead for 99% of desktop windows!)
    if w < spec.min_client_width || h < spec.min_client_height {
        return false;
    }
    if !spec.window_classes.is_empty()
        && !spec
            .window_classes
            .iter()
            .any(|c| c.eq_ignore_ascii_case(cls))
    {
        return false;
    }
    if !spec.title_regex.is_empty() {
        thread_local! {
            static WIN_RE_CACHE: std::cell::RefCell<Option<(String, Option<regex::Regex>)>> =
                const { std::cell::RefCell::new(None) };
        }
        let matched = WIN_RE_CACHE.with(|cell| {
            let mut slot = cell.borrow_mut();
            let needs_build = slot
                .as_ref()
                .is_none_or(|(pat, _)| pat != &spec.title_regex);
            if needs_build {
                let built = RegexBuilder::new(&spec.title_regex)
                    .case_insensitive(true)
                    .build()
                    .ok();
                *slot = Some((spec.title_regex.clone(), built));
            }
            if let Some((_, Some(ref re))) = *slot {
                re.is_match(title.trim()) || re.is_match(title)
            } else {
                true
            }
        });
        if !matched {
            return false;
        }
    }
    true
}

/// Game-agnostic active foreground window matcher driven strictly by `GameSpec.window`.
pub fn get_active_game_window_bounds(spec: &WindowMatchSpec) -> Option<(u64, ScreenRect)> {
    unsafe {
        let fg = GetForegroundWindow();
        if fg.is_null() {
            return None;
        }
        let mut title_buf = [0u16; 256];
        let t_len = GetWindowTextW(fg, title_buf.as_mut_ptr(), 256);
        let title = if t_len > 0 {
            String::from_utf16_lossy(&title_buf[..t_len as usize])
        } else {
            String::new()
        };

        let mut cls_buf = [0u16; 128];
        let c_len = GetClassNameW(fg, cls_buf.as_mut_ptr(), 128);
        let cls = if c_len > 0 {
            String::from_utf16_lossy(&cls_buf[..c_len as usize])
        } else {
            String::new()
        };

        let mut rc = RECT {
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
        };
        let mut w = 0;
        let mut h = 0;
        let mut ox = 0;
        let mut oy = 0;
        if GetClientRect(fg, &mut rc) != 0 && (rc.right - rc.left) > 0 && (rc.bottom - rc.top) > 0 {
            w = rc.right - rc.left;
            h = rc.bottom - rc.top;
            let mut pt = POINT { x: 0, y: 0 };
            let _ = ClientToScreen(fg, &mut pt);
            ox = pt.x;
            oy = pt.y;
        } else if GetWindowRect(fg, &mut rc) != 0 {
            ox = rc.left;
            oy = rc.top;
            w = rc.right - rc.left;
            h = rc.bottom - rc.top;
        }

        if !matches_game_window(spec, &title, &cls, w, h) {
            return None;
        }
        Some((fg as usize as u64, ScreenRect { x: ox, y: oy, w, h }))
    }
}

unsafe fn inspect_hwnd_for_spec(hwnd: HWND, spec: &WindowMatchSpec) -> Option<(u64, ScreenRect)> {
    if hwnd.is_null() || IsWindowVisible(hwnd) == 0 || IsIconic(hwnd) != 0 {
        return None;
    }
    let mut title_buf = [0u16; 256];
    let t_len = GetWindowTextW(hwnd, title_buf.as_mut_ptr(), 256);
    let title = if t_len > 0 {
        String::from_utf16_lossy(&title_buf[..t_len as usize])
    } else {
        String::new()
    };

    let mut cls_buf = [0u16; 128];
    let c_len = GetClassNameW(hwnd, cls_buf.as_mut_ptr(), 128);
    let cls = if c_len > 0 {
        String::from_utf16_lossy(&cls_buf[..c_len as usize])
    } else {
        String::new()
    };

    let mut rc = RECT {
        left: 0,
        top: 0,
        right: 0,
        bottom: 0,
    };
    let mut w = 0;
    let mut h = 0;
    let mut ox = 0;
    let mut oy = 0;
    if GetClientRect(hwnd, &mut rc) != 0 && (rc.right - rc.left) > 0 && (rc.bottom - rc.top) > 0 {
        w = rc.right - rc.left;
        h = rc.bottom - rc.top;
        let mut pt = POINT { x: 0, y: 0 };
        let _ = ClientToScreen(hwnd, &mut pt);
        ox = pt.x;
        oy = pt.y;
    } else if GetWindowRect(hwnd, &mut rc) != 0 {
        ox = rc.left;
        oy = rc.top;
        w = rc.right - rc.left;
        h = rc.bottom - rc.top;
    }

    if !matches_game_window(spec, &title, &cls, w, h) {
        return None;
    }
    Some((hwnd as usize as u64, ScreenRect { x: ox, y: oy, w, h }))
}

struct EnumCtx<'a> {
    spec: &'a WindowMatchSpec,
    found: Option<(u64, ScreenRect)>,
}

unsafe extern "system" fn enum_game_win_proc(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let ctx = &mut *(lparam as *mut EnumCtx<'_>);
    if let Some(res) = inspect_hwnd_for_spec(hwnd, ctx.spec) {
        ctx.found = Some(res);
        return 0; // stop enumeration
    }
    1
}

/// Find the game window even when the user clicked the companion dashboard on a second monitor.
pub fn find_visible_game_window_bounds(spec: &WindowMatchSpec) -> Option<(u64, ScreenRect)> {
    if let Some(active) = get_active_game_window_bounds(spec) {
        return Some(active);
    }
    unsafe {
        let mut ctx = EnumCtx { spec, found: None };
        let _ = EnumWindows(Some(enum_game_win_proc), (&mut ctx as *mut EnumCtx<'_>) as LPARAM);
        ctx.found
    }
}

/// Dual-monitor safe game window state:
/// - `game_foreground == true`: game window itself has keyboard/mouse focus (hotkeys active + overlays visible).
/// - `companion_foreground == true`: user clicked our own PlayAssistant companion window on a 2nd monitor
///   while the game window remains visible & unminimized on the game monitor (keep overlays steady, mute game hotkeys!).
/// - `transient_null_fg == true`: Windows briefly returned `GetForegroundWindow() == null` during a frame transition.
#[derive(Clone, Copy, Debug)]
pub struct GameWindowState {
    pub hwnd: u64,
    pub bounds: ScreenRect,
    pub game_foreground: bool,
    pub companion_foreground: bool,
}

pub fn get_game_window_visibility_state(
    spec: &WindowMatchSpec,
    companion_pid: u32,
) -> Option<GameWindowState> {
    if let Some((hwnd, bounds)) = get_active_game_window_bounds(spec) {
        return Some(GameWindowState {
            hwnd,
            bounds,
            game_foreground: true,
            companion_foreground: false,
        });
    }
    unsafe {
        let mut ctx = EnumCtx { spec, found: None };
        let _ = EnumWindows(Some(enum_game_win_proc), (&mut ctx as *mut EnumCtx<'_>) as LPARAM);
        let (hwnd, bounds) = ctx.found?;

        let fg = GetForegroundWindow();
        if !fg.is_null() {
            let mut fg_pid: u32 = 0;
            GetWindowThreadProcessId(fg, &mut fg_pid);
            let is_own = fg_pid == companion_pid;
            let mut frc = RECT {
                left: 0,
                top: 0,
                right: 0,
                bottom: 0,
            };
            if GetWindowRect(fg, &mut frc) != 0 {
                let ix1 = bounds.x.max(frc.left);
                let iy1 = bounds.y.max(frc.top);
                let ix2 = (bounds.x + bounds.w).min(frc.right);
                let iy2 = (bounds.y + bounds.h).min(frc.bottom);
                let inter = if ix2 > ix1 && iy2 > iy1 {
                    ((ix2 - ix1) as i64) * ((iy2 - iy1) as i64)
                } else {
                    0
                };
                let garea = ((bounds.w.max(1)) as i64) * ((bounds.h.max(1)) as i64);
                // - Companion app (`is_own`): hide overlays if overlapping > 25% of the game monitor.
                // - External 2nd-monitor app (Chrome/Edge/Discord): keep Monitor 1 passive overlays visible
                //   (with game hotkeys muted!) ONLY when the focused window is on another monitor (`< 10%` overlap);
                //   single-monitor Alt-Tab (`>= 10%` overlap) immediately hides all overlays!
                let max_num = if is_own { 1 } else { 1 };
                let max_den = if is_own { 4 } else { 10 };
                if inter * max_den >= garea * max_num {
                    return None;
                }
            } else if !is_own {
                return None;
            }
        }
        Some(GameWindowState {
            hwnd,
            bounds,
            game_foreground: false,
            companion_foreground: true,
        })
    }
}

pub fn get_cursor_screen_pos() -> Option<(i32, i32)> {
    unsafe {
        let mut pt = POINT { x: 0, y: 0 };
        if GetCursorPos(&mut pt) != 0 {
            Some((pt.x, pt.y))
        } else {
            None
        }
    }
}

/// Returns `true` whenever the OS cursor is unlocked/visible (`CURSOR_SHOWING`),
/// regardless of whether the user moved the cursor onto a 2nd monitor!
pub fn is_system_cursor_showing() -> bool {
    unsafe {
        let mut ci: CURSORINFO = core::mem::zeroed();
        ci.cbSize = core::mem::size_of::<CURSORINFO>() as u32;
        if GetCursorInfo(&mut ci) == 0 {
            return false;
        }
        (ci.flags & CURSOR_SHOWING) != 0 && !ci.hCursor.is_null()
    }
}

pub fn is_os_cursor_visible(bounds: ScreenRect) -> bool {
    unsafe {
        let mut ci: CURSORINFO = core::mem::zeroed();
        ci.cbSize = core::mem::size_of::<CURSORINFO>() as u32;
        if GetCursorInfo(&mut ci) == 0 {
            return false;
        }
        if (ci.flags & CURSOR_SHOWING) == 0 || ci.hCursor == null_mut() {
            return false;
        }
        let px = ci.ptScreenPos.x;
        let py = ci.ptScreenPos.y;
        px >= bounds.x && px < bounds.x + bounds.w && py >= bounds.y && py < bounds.y + bounds.h
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_matches_game_window_case_insensitive_with_trailing_spaces() {
        let spec = WindowMatchSpec {
            title_regex: "^MYGAME\\b".to_string(),
            window_classes: vec!["UnrealWindow".to_string()],
            min_client_width: 800,
            min_client_height: 600,
            ..Default::default()
        };
        assert!(matches_game_window(&spec, "MyGame  ", "UnrealWindow", 1920, 1080));
        assert!(matches_game_window(&spec, "MYGAME", "unrealwindow", 1280, 720));
        assert!(!matches_game_window(&spec, "OtherApp", "UnrealWindow", 1920, 1080));
        assert!(!matches_game_window(&spec, "MyGame  ", "Chrome_WidgetWin_1", 1920, 1080));
    }
}
