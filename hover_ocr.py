"""One request per hover. Keep the Windows OCR engine warm, never poll pixels."""

from concurrent.futures import CancelledError
import base64
import json
import math
import threading
import time

from bag_preview import preview_details
from hover_target import bag_box, standalone_bag_box
from win_ocr import _ERRORS, _OCR_CORE, _source_path, _start_worker


_SCRIPT = _OCR_CORE + r"""
Initialize-Tooltip
Initialize-Screen
Add-Type -Name Target -Namespace Hunger -MemberDefinition '
    struct Point { public int x, y; }
    struct Rect { public int left, top, right, bottom; }
    struct CursorInfo { public int size, flags; public System.IntPtr cursor; public Point pos; }
    [DllImport("user32.dll")] static extern System.IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern System.IntPtr WindowFromPoint(Point p);
    [DllImport("user32.dll")] static extern System.IntPtr GetAncestor(System.IntPtr h, uint flags);
    [DllImport("user32.dll")] static extern bool GetCursorInfo(ref CursorInfo info);
    [DllImport("user32.dll")] static extern bool GetClientRect(System.IntPtr h, out Rect r);
    [DllImport("user32.dll")] static extern bool ClientToScreen(System.IntPtr h, ref Point p);
    public static bool Check(long handle, int x, int y, int w, int height, int px, int py) {
        var h = new System.IntPtr(handle);
        var origin = new Point();
        Rect client;
        var mouse = new CursorInfo { size = Marshal.SizeOf(typeof(CursorInfo)) };
        return handle > 0 && GetClientRect(h, out client) && ClientToScreen(h, ref origin)
            && x >= origin.x && y >= origin.y
            && x + w <= origin.x + client.right && y + height <= origin.y + client.bottom
            && GetCursorInfo(ref mouse) && mouse.flags == 1
            && System.Math.Abs(mouse.pos.x - px) <= 6 && System.Math.Abs(mouse.pos.y - py) <= 6
            && GetAncestor(WindowFromPoint(mouse.pos), 2) == h && GetForegroundWindow() == h;
    }'

function Read-Hover($inputData, [ref]$patchOut, [ref]$frameOut) {
    $r = $inputData.region
    $p = $inputData.point
    $image = Get-Frame $inputData {
        [Hunger.Target]::Check($inputData.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
    }
    if (-not $image) { return @{reason='frame'} }
    $returned = $null
    try {
        $icon = $null
        $box = Find-Tooltip $image ([ref]$icon) ($p[0]-$r[0]) ($p[1]-$r[1])
        if (-not $box) { $returned = @{reason='panel'}; return $returned }
        if ($box.Count -ne 6) { $returned = @{reason='multiple'}; return $returned }
        # Refuse a clipped panel whose title might still match a shorter item.
        if ($box[0] -le 12 -or $box[5] -ge $image.Width) { $returned = @{reason='clipped'}; return $returned }
        if (-not $icon) { $returned = @{reason='slot'}; return $returned }
        # Do not OCR the surrounding desktop, description or equipment stats.
        $swOcr = [Diagnostics.Stopwatch]::StartNew()
        $title = [Drawing.Rectangle]::new($box[0], $box[1], $box[2], 39)
        function Join-WrappedBilingual($arr) {
            if ($arr -and $arr.Count -eq 2 -and $arr[0] -match '\([A-Za-z]' -and $arr[0] -notmatch '\)' -and $arr[1] -match '\)') {
                return @("$($arr[0].Trim()) $($arr[1].Trim())")
            }
            return $arr
        }
        $lines = Join-WrappedBilingual @(Read-Label $image $title $false)
        $other = @()
        if ($lines.Count -ne 1) {
            $lines = Join-WrappedBilingual @(Read-Label $image $title $false 2 $true)
        }
        if ($lines.Count -ne 1) {
            $lines = Join-WrappedBilingual @(Read-Label $image $title $false 3 $true)
        }
        if ($inputData.retry) {
            $other = Join-WrappedBilingual @(Read-Label $image $title $false 2 $true)
            if ($other.Count -ne 1 -or ($lines.Count -eq 1 -and $other[0] -eq $lines[0])) {
                $other = Join-WrappedBilingual @(Read-Label $image $title $false 3 $true)
            }
            if ($lines.Count -ne 1) { $lines = $other }
        }
        $swOcr.Stop()
        if ($lines.Count -ne 1) { $returned = @{reason='title'; ocr_ms=[Math]::Round($swOcr.Elapsed.TotalMilliseconds, 2)}; return $returned }
        $result = @{line=$lines[0]}
        if ($icon.Count -eq 3) {
            $sx = $icon[0]; $sy = $icon[1]; $sw = $icon[2]
            $result.x = $sx + $r[0]
            $result.y = $sy + $r[1]
            $result.w = $sw
            $result.dim = $true
        } else {
            $sx = $icon[-2]; $sy = $icon[-1]; $sw = 80
            $result.x = $sx + $r[0]
            $result.y = $sy + $r[1]
            if ($icon.Count -eq 77) { $result.icon = $icon[0..74] }
            else { $result.dim = $true }
        }
        $imgBytes = Get-ImageBytes $image
        $qsig = [Hunger.Tooltip]::QtySig($imgBytes, $image.Width, $image.Height, $sx, $sy, $sw)
        if ($qsig) { $result.qty_sig = $qsig }
        if (-not $result.icon) {
            $psig = [Hunger.Tooltip]::SlotSig($imgBytes, $image.Width, $image.Height, $sx, $sy, $sw)
            if ($psig) { $result.probe_icon = $psig }
        }
        if ($other.Count -eq 1 -and $other[0] -ne $lines[0]) { $result.alt = $other[0] }
        if ($box[4] -gt 0) {
            $swOcr.Start()
            $badge = [Drawing.Rectangle]::new($box[3], $box[1]+9, $box[4], 24)
            $qtyText = (Read-Label $image $badge $true) -join ''
            $swOcr.Stop()
            if ($qtyText -match '^QTY\s*[x×]\s*([1-9][0-9]{0,3})$') {
                $result.qty = [int]$Matches[1]
            }
        }
        $result.ocr_ms = [Math]::Round($swOcr.Elapsed.TotalMilliseconds, 2)
        if ($inputData.want_patch -and ($sw -eq 80 -or $sw -eq 164) -and $sx -ge 0 -and $sy -ge 0 -and ($sx + $sw) -le $image.Width -and ($sy + 80) -le $image.Height) {
            $pCrop = $image.Clone([Drawing.Rectangle]::new($sx, $sy, $sw, 80), $format)
            try { $patchOut.Value = Get-ImageBytes $pCrop }
            finally { $pCrop.Dispose() }
        }
        $returned = $result
        return $result
    } finally {
        if ($inputData.want_fallback_frame -and $returned -and (-not $returned.line) -and $returned.reason -ne 'frame') {
            $frameOut.Value = Get-ImageBytes $image
        }
        $image.Dispose()
    }
}

function Read-SlotProbe($inputData) {
    $r = $inputData.region
    $p = $inputData.point
    $image = Get-Frame $inputData {
        [Hunger.Target]::Check($inputData.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
    }
    if (-not $image) { return @{reason='frame'} }
    try {
        $bytes = Get-ImageBytes $image
        $sig = [Hunger.Tooltip]::SlotProbe($bytes, $image.Width, $image.Height, [bool]$inputData.require_highlight)
        if (-not $sig) { return @{probe=$null} }
        return @{probe=$sig}
    } finally {
        $image.Dispose()
    }
}

[Console]::WriteLine('ready')
$stream = [Console]::OpenStandardOutput()
while ($null -ne ($request = [Console]::ReadLine())) {
    $job = $null
    try {
        $job = ConvertFrom-Json -InputObject $request
        if ($job.probe) {
            $result = Read-SlotProbe $job
            [Console]::WriteLine((ConvertTo-Json -InputObject $result -Compress))
            continue
        }
        if ($job.ocr_png) {
            $swOcr = [Diagnostics.Stopwatch]::StartNew()
            $ms = [IO.MemoryStream]::new([Convert]::FromBase64String($job.ocr_png))
            $img = [Drawing.Bitmap]::new($ms)
            try {
                $lines = @(Read-Image $img)
                $swOcr.Stop()
                $result = @{lines=$lines; ocr_ms=[Math]::Round($swOcr.Elapsed.TotalMilliseconds, 2)}
            } finally {
                $img.Dispose()
                $ms.Dispose()
            }
            [Console]::WriteLine((ConvertTo-Json -InputObject $result -Compress))
            continue
        }
        $patchBytes = $null
        $frameBytes = $null
        $result = Read-Hover $job ([ref]$patchBytes) ([ref]$frameBytes)
        $pixels = $null
        if ($job.bag -and $result.line) {
            # Read only the visible ordinary bag region (right split-screen first,
            # then standalone top-left fallback), under the same focus and pointer
            # checks as the tooltip. Never write a screenshot to disk.
            $r = $job.bag
            $p = $job.point
            $fs = $job.full_size
            $job.region = $r
            $bag = Get-Frame $job {
                [Hunger.Target]::Check($job.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
            }
            if ($bag) {
                try {
                    $raw = Get-ImageBytes $bag
                    $bo = $job.bag_origin
                    if ([Hunger.Tooltip]::HasBagHeader($raw, $bag.Width, $bag.Height, $bo[0], $bo[1], $fs[0], $fs[1], $false)) {
                        $pixels = $raw
                        $result.bytes = $pixels.Length
                        $result.bag_side = 'right'
                    }
                } finally { $bag.Dispose() }
            } else { $result = @{reason='frame'}; $patchBytes = $null; $frameBytes = $null }
            if ($result.line -and -not $pixels -and $job.bag_left) {
                $r = $job.bag_left
                $job.region = $r
                $bag2 = Get-Frame $job {
                    [Hunger.Target]::Check($job.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
                }
                if ($bag2) {
                    try {
                        $raw = Get-ImageBytes $bag2
                        $lo = $job.bag_left_origin
                        if ([Hunger.Tooltip]::HasBagHeader($raw, $bag2.Width, $bag2.Height, $lo[0], $lo[1], $fs[0], $fs[1], $true)) {
                            $pixels = $raw
                            $result.bytes = $pixels.Length
                            $result.bag_side = 'left'
                        }
                    } finally { $bag2.Dispose() }
                } else { $result = @{reason='frame'}; $patchBytes = $null; $frameBytes = $null }
            }
        }
        if ($patchBytes) { $result.patch_bytes = $patchBytes.Length }
        if ($frameBytes) { $result.frame_bytes = $frameBytes.Length }
        [Console]::WriteLine((ConvertTo-Json -InputObject $result -Compress))
        if ($pixels) { $stream.Write($pixels, 0, $pixels.Length) }
        if ($patchBytes) { $stream.Write($patchBytes, 0, $patchBytes.Length) }
        if ($frameBytes) { $stream.Write($frameBytes, 0, $frameBytes.Length) }
        if ($pixels -or $patchBytes -or $frameBytes) {
            $stream.Flush()
            $pixels = $null
            $patchBytes = $null
            $frameBytes = $null
        }
    } catch {
        if ([string]$_.Exception.Message -eq 'capture') { throw }
        if ($job -and $job.probe) {
            [Console]::WriteLine('{"probe":null}')
        } elseif ($job -and $job.ocr_png) {
            [Console]::WriteLine('{"lines":[],"ocr_ms":0}')
        } else {
            [Console]::WriteLine('{"reason":"frame"}')
        }
    }
}
"""


def _decode(output, region, point):
    data = output if isinstance(output, dict) else json.loads(output)
    if not isinstance(data, dict):
        return None
    line, icon, x, y = (data.get(k) for k in ("line", "icon", "x", "y"))
    sw = data.get("w", 80)
    left, top, w, h = region
    px, py = point
    dim = data.get("dim") is True and "icon" not in data
    if (isinstance(line, str) and 0 < len(line.strip()) <= 500
            and type(sw) is int and sw in (80, 164)
            and (dim or (sw == 80 and isinstance(icon, list) and len(icon) == 75
                         and all(type(c) is int and 0 <= c < 64 for c in icon)))
            and type(x) is int and type(y) is int
            and left <= x <= px < x + sw <= left + w
            and top <= y <= py < y + 80 <= top + h):
        return [line.strip()], None if dim else bytes(icon), (x, y, sw, 80)
    return None


def _probe_icon_same(icon, cur_icon) -> bool:
    """Compare 75-byte slot signatures while tolerating hover-corner flash and rarity border sweep.

    Additive red corner flashes and purple epic sweeps shift raw RGB L1 well past 36
    (up to ~175) while keeping zero-mean spatial structure (gray & green NCC) > 0.98.
    Distinct items fail either NCC, contrast ratio, or green-mean shift.
    """
    delta = [abs(a - b) for a, b in zip(icon, cur_icon)]
    raw_l1 = sum(delta)
    if max(delta) <= 1 or raw_l1 <= 36:
        return True
    if raw_l1 > 210:
        return False

    def _ncc_stats(u: list[float], v: list[float]) -> tuple[float, float, float, float]:
        mu = sum(u) / 25.0
        mv = sum(v) / 25.0
        du = [x - mu for x in u]
        dv = [x - mv for x in v]
        nu = math.sqrt(sum(x * x for x in du))
        nv = math.sqrt(sum(x * x for x in dv))
        if nu < 1e-6 or nv < 1e-6:
            return 0.0, 0.0, 0.0, abs(mu - mv)
        ncc = sum(x * y for x, y in zip(du, dv)) / (nu * nv)
        return ncc, min(nu, nv) / 5.0, min(nu, nv) / max(nu, nv), abs(mu - mv)

    ga = [(icon[i] + icon[i + 1] + icon[i + 2]) / 3.0 for i in range(0, 75, 3)]
    gb = [(cur_icon[i] + cur_icon[i + 1] + cur_icon[i + 2]) / 3.0 for i in range(0, 75, 3)]
    gra = [float(icon[i + 1]) for i in range(0, 75, 3)]
    grb = [float(cur_icon[i + 1]) for i in range(0, 75, 3)]
    ng, min_sg, r_sg, _ = _ncc_stats(ga, gb)
    ngr, min_sgr, r_sgr, dm_gr = _ncc_stats(gra, grb)
    if (
        min(min_sg, min_sgr) >= 1.5
        and ng >= 0.96
        and ngr >= 0.96
        and min(r_sg, r_sgr) >= 0.80
        and dm_gr <= 3.5
    ):
        return True
    # Low-contrast dark items (e.g. dark pistols like '되') have small std (< 2.0) where
    # red hover-corner flash dominates R/B while green interior stays tightly anchored.
    if min(min_sg, min_sgr) < 2.0 and max(icon[1::3]) > 0 and max(cur_icon[1::3]) > 0 and raw_l1 <= 160:
        g_deltas = [abs(icon[i + 1] - cur_icon[i + 1]) for i in range(0, 75, 3)]
        if sum(g_deltas) <= 14 and max(g_deltas) <= 2:
            return True
    return False


def _read_exact(stream, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        if not chunk:
            raise OSError("unexpected EOF on worker binary stream")
        buf.extend(chunk)
    return bytes(buf)


class HoverOCR:
    """Call prepare/read on a worker thread. close() may be called by the UI."""

    can_probe = True
    selected_engine = "legacy"

    def __init__(self, *, read_bag=False, want_patch=False, want_fallback_frame=False):
        self._process = None
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self.read_bag = read_bag
        self.want_patch = bool(want_patch)
        self.want_fallback_frame = bool(want_fallback_frame)
        self.last_reason = self.bag_note = self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.probe_icon = None
        self.executed_engine = "legacy"
        self.ocr_ms = 0.0
        self.total_ms = 0.0
        self.bag_total_slots = None
        self.bag_occluded_slots = None
        self.screen_type = "unknown"
        self.match_confidence = None
        self.slot_patch_bgra = None
        self.fallback_frame_bgra = None

    def _check(self):
        if self._closed.is_set():
            raise CancelledError()

    def _exchange(self, request=None):
        with self._lock:
            self._check()
            cold = self._process is None
            if cold:
                self._process = _start_worker(_SCRIPT, '{"language":"auto"}', interactive=True)
            process = self._process
            # Bound shutdown even if the OCR engine or pipe stops responding.
            watchdog = threading.Timer(15, process.kill)
            watchdog.daemon = True
            watchdog.start()
            try:
                self._check()
                if cold and process.stdout.readline(64).strip() != b"ready":
                    raise OSError()
                self._check()
                if request is None:
                    return
                process.stdin.write(json.dumps(request).encode("ascii") + b"\n")
                process.stdin.flush()
                result = process.stdout.readline(16384)
                self._check()
                if not result.endswith(b"\n"):
                    raise OSError()
                data = json.loads(result)
                if not isinstance(data, dict):
                    raise OSError()
                # Small JSON header precedes optional, strictly sized binary payloads
                # (bag crop, 80x80 slot patch, or fallback hover region). Never write to disk.
                pixels = None
                patch_bgra = None
                frame_bgra = None
                if "bytes" in data:
                    box = request.get("bag_left") if data.get("bag_side") == "left" else request.get("bag")
                    if not box or type(data["bytes"]) is not int or data["bytes"] != 4 * box[2] * box[3]:
                        raise OSError()
                    pixels = _read_exact(process.stdout, data["bytes"])
                    self._check()
                if "patch_bytes" in data:
                    if data["patch_bytes"] not in (4 * 80 * 80, 4 * 164 * 80):
                        raise OSError()
                    patch_bgra = _read_exact(process.stdout, data["patch_bytes"])
                    self._check()
                if "frame_bytes" in data:
                    reg = request.get("region")
                    if not reg or type(data["frame_bytes"]) is not int or data["frame_bytes"] != 4 * reg[2] * reg[3]:
                        raise OSError()
                    frame_bgra = _read_exact(process.stdout, data["frame_bytes"])
                    self._check()
                return data, pixels, patch_bgra, frame_bgra
            except (OSError, CancelledError, ValueError) as exc:
                self._reap()
                self._check()
                message = _ERRORS.get(process.returncode, "마우스 툴팁 OCR 작업이 중단되었습니다.")
                raise RuntimeError(message) from exc
            finally:
                watchdog.cancel()

    def prepare(self):
        """Optional warmup. No screenshot is taken."""
        self._exchange()

    def ocr_png_bytes(self, png_bytes: bytes) -> tuple[list[str], float]:
        """Run warm in-memory Windows OCR on an encoded PNG crop (zero disk writes)."""
        self._check()
        if not png_bytes or len(png_bytes) > 2 * 1024 * 1024:
            return [], 0.0
        b64 = base64.b64encode(png_bytes).decode("ascii")
        data, _, _, _ = self._exchange(dict(ocr_png=b64))
        lines = data.get("lines")
        ocr_ms = float(data.get("ocr_ms", 0.0)) if isinstance(data.get("ocr_ms"), (int, float)) else 0.0
        if isinstance(lines, list):
            return [s.strip() for s in lines if isinstance(s, str) and s.strip()], round(ocr_ms, 2)
        return [], round(ocr_ms, 2)

    def probe_slot(self, slot, icon, *, hwnd, point, path=None, qty_sig=None) -> bool | None:
        """Compare one visible slot without OCR. None means no usable observation."""
        self._check()
        if self._process is None:
            return None
        x, y, w, h = slot
        has_art = w in (80, 164) and icon is not None and len(icon) == 75
        data, _, _, _ = self._exchange(dict(probe=True, path=_source_path(path, slot),
                                            require_highlight=not has_art,
                                            region=[x, y, w, h], point=list(point), hwnd=hwnd))
        if data.get("reason") == "frame":
            return None
        current = data.get("probe")
        if current is None or not isinstance(current, list):
            return False
        if w == 164 and not has_art:
            if len(current) != 17 or current[0] != 164:
                return False
            cur_q = current[1:]
        else:
            if len(current) == 91:
                cur_icon, cur_q = current[:75], current[75:]
            elif len(current) == 75:
                cur_icon, cur_q = current, None
            else:
                return False
            if has_art:
                if not _probe_icon_same(icon, cur_icon):
                    return False
        if qty_sig is not None and cur_q is not None and len(qty_sig) == 16 and len(cur_q) == 16:
            diffs = [abs(a - b) for a, b in zip(qty_sig, cur_q)]
            if sum(diffs) > 10 or max(diffs) > 5:
                return False
        return True

    def read(self, region, *, hwnd, point, path=None, bounds=None, retry=False):
        """Recognize one highlighted slot. Tests may supply a file in image coordinates."""
        t0 = time.perf_counter()
        self._check()
        self.last_reason = self.bag_note = self.alternative = ""
        self.stack_qty = None
        self.qty_sig = None
        self.probe_icon = None
        self.executed_engine = "legacy"
        self.ocr_ms = 0.0
        self.total_ms = 0.0
        self.bag_total_slots = None
        self.bag_occluded_slots = None
        self.screen_type = "unknown"
        self.match_confidence = None
        self.slot_patch_bgra = None
        self.fallback_frame_bgra = None
        path = _source_path(path, region)
        if region is None or not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("마우스 좌표와 인식 영역을 지정하세요.")
        if path is None and (type(hwnd) is not int or not 0 < hwnd < 2**63):
            raise ValueError("대상 창을 지정하세요.")
        x, y, w, h = region
        px, py = point
        if type(px) is not int or type(py) is not int or not (x <= px < x + w and y <= py < y + h):
            raise ValueError("마우스가 지정 영역을 벗어났습니다.")
        if w < 454 or h < 89:
            self.last_reason = "clipped"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None
        bag = bag_box(bounds) if self.read_bag and bounds else None
        bag_left = standalone_bag_box(bounds) if self.read_bag and bounds else None
        payload = dict(path=path, region=region, point=point, hwnd=hwnd,
                       want_icon=True, retry=retry, bag=bag,
                       want_patch=self.want_patch, want_fallback_frame=self.want_fallback_frame)
        if bag and bounds:
            left, top, width, height = bounds
            payload["full_size"] = [width, height]
            payload["bag_origin"] = [bag[0] - left, bag[1] - top]
            if bag_left:
                payload["bag_left"] = bag_left
                payload["bag_left_origin"] = [bag_left[0] - left, bag_left[1] - top]
        data, pixels, patch_bgra, frame_bgra = self._exchange(payload)
        self.slot_patch_bgra = patch_bgra
        self.fallback_frame_bgra = frame_bgra
        if isinstance(data.get("ocr_ms"), (int, float)):
            self.ocr_ms = round(float(data["ocr_ms"]), 2)
        result = _decode(data, region, point)
        if result is None:
            self.last_reason = data.get("reason", "title")
            if self.last_reason == "frame":
                self.executed_engine = "none"
            self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None
        alt = data.get("alt")
        if retry and isinstance(alt, str) and 0 < len(alt.strip()) <= 500:
            self.alternative = alt.strip()
        qty = data.get("qty")
        if type(qty) is int and 1 <= qty <= 9999:
            self.stack_qty = qty
        qsig = data.get("qty_sig")
        if isinstance(qsig, list) and len(qsig) == 16 and all(type(v) is int and 0 <= v <= 40 for v in qsig):
            self.qty_sig = tuple(qsig)
        picon = data.get("probe_icon")
        if result[1] is not None:
            self.probe_icon = result[1]
        elif isinstance(picon, list) and len(picon) == 75 and all(type(v) is int and 0 <= v < 64 for v in picon):
            self.probe_icon = bytes(picon)
        if pixels:
            _, icon, (sx, sy, sw, sh) = result
            left, top, width, height = bounds
            chosen = bag_left if data.get("bag_side") == "left" else bag
            bx, by, bw, bh = chosen
            rgb = bytearray(bw * bh * 3)
            rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
            self._check()
            self.bag_note, self.bag_total_slots, self.bag_occluded_slots, self.screen_type = preview_details(
                rgb, bw, bh, (bx - left, by - top), (width, height),
                icon, (sx - left, sy - top, sw, sh),
            )
        self.total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return result

    def _reap(self):
        process, self._process = self._process, None
        if process is not None:
            with process:
                process.kill()

    def close(self):
        """Permanently disarm, including while starting up or waiting for OCR."""
        if self._closed.is_set():
            return
        self._closed.set()
        process = self._process
        if process is not None:
            process.kill()
            # Closing the pipes and waiting for the child are off the UI thread.
            def finish():
                with self._lock:
                    self._reap()

            threading.Thread(target=finish, daemon=True).start()
