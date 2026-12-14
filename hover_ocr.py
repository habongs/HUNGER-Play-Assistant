"""One request per hover. Keep the Windows OCR engine warm, never poll pixels."""

from concurrent.futures import CancelledError
import json
import threading

from bag_preview import preview
from hover_target import bag_box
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

function Read-Hover($inputData) {
    $r = $inputData.region
    $p = $inputData.point
    $image = Get-Frame $inputData {
        [Hunger.Target]::Check($inputData.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
    }
    if (-not $image) { return @{reason='frame'} }
    try {
        $icon = $null
        $box = Find-Tooltip $image ([ref]$icon) ($p[0]-$r[0]) ($p[1]-$r[1])
        if (-not $box) { return @{reason='panel'} }
        if ($box.Count -ne 6) { return @{reason='multiple'} }
        # Refuse a clipped panel whose title might still match a shorter item.
        if ($box[0] -le 12 -or $box[5] -ge $image.Width) { return @{reason='clipped'} }
        if (-not $icon) { return @{reason='slot'} }
        # Do not OCR the surrounding desktop, badge, description or quantities.
        $title = [Drawing.Rectangle]::new($box[0], $box[1], $box[2], 39)
        $lines = @(Read-Label $image $title $false)
        $other = @()
        if ($inputData.retry) {
            # Enlarge the same title, not a second observation of the screen.
            $other = @(Read-Label $image $title $false 3)
            if ($lines.Count -ne 1) { $lines = $other }
        }
        if ($lines.Count -ne 1) { return @{reason='title'} }
        $result = @{line=$lines[0]; x=$icon[-2]+$r[0]; y=$icon[-1]+$r[1]}
        if ($other.Count -eq 1 -and $other[0] -ne $lines[0]) { $result.alt = $other[0] }
        if ($icon.Count -eq 77) { $result.icon = $icon[0..74] }
        else { $result.dim = $true }
        return $result
    } finally {
        $image.Dispose()
    }
}

[Console]::WriteLine('ready')
$stream = [Console]::OpenStandardOutput()
while ($null -ne ($request = [Console]::ReadLine())) {
    $job = ConvertFrom-Json -InputObject $request
    $result = Read-Hover $job
    $pixels = $null
    if ($job.bag -and $result.line) {
        # Read only the right inventory region, under the same focus and
        # pointer checks as the tooltip. Never write a screenshot to disk.
        $r = $job.bag
        $p = $job.point
        $job.region = $r
        $bag = Get-Frame $job {
            [Hunger.Target]::Check($job.hwnd, $r[0], $r[1], $r[2], $r[3], $p[0], $p[1])
        }
        if ($bag) {
            try {
                $pixels = Get-ImageBytes $bag
                $result.bytes = $pixels.Length
            } finally { $bag.Dispose() }
        } else { $result = @{reason='frame'} }
    }
    [Console]::WriteLine((ConvertTo-Json -InputObject $result -Compress))
    if ($pixels) {
        $stream.Write($pixels, 0, $pixels.Length)
        $stream.Flush()
        $pixels = $null
    }
}
"""


def _decode(output, region, point):
    data = output if isinstance(output, dict) else json.loads(output)
    if not isinstance(data, dict):
        return None
    line, icon, x, y = (data.get(k) for k in ("line", "icon", "x", "y"))
    left, top, w, h = region
    px, py = point
    dim = data.get("dim") is True and "icon" not in data
    if (isinstance(line, str) and 0 < len(line.strip()) <= 500
            and (dim or (isinstance(icon, list) and len(icon) == 75
                         and all(type(c) is int and 0 <= c < 64 for c in icon)))
            and type(x) is int and type(y) is int
            and left <= x <= px < x + 80 <= left + w
            and top <= y <= py < y + 80 <= top + h):
        return [line.strip()], None if dim else bytes(icon), (x, y, 80, 80)
    return None


class HoverOCR:
    """Call prepare/read on a worker thread. close() may be called by the UI."""

    def __init__(self, *, read_bag=False):
        self._process = None
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self.read_bag = read_bag
        self.last_reason = self.bag_note = self.alternative = ""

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
                # A small JSON header precedes the optional, exactly sized
                # binary crop. Avoid base64 or passing raw pixels to Tk.
                pixels = None
                if "bytes" in data:
                    box = request.get("bag")
                    if not box or type(data["bytes"]) is not int or data["bytes"] != 4 * box[2] * box[3]:
                        raise OSError()
                    pixels = process.stdout.read(data["bytes"])
                    if len(pixels) != data["bytes"]:
                        raise OSError()
                    self._check()
                return data, pixels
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

    def read(self, region, *, hwnd, point, path=None, bounds=None, retry=False):
        """Recognize one highlighted slot. Tests may supply a file in image coordinates."""
        self._check()
        self.last_reason = self.bag_note = self.alternative = ""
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
            return None
        bag = bag_box(bounds) if self.read_bag and bounds else None
        data, pixels = self._exchange(dict(path=path, region=region, point=point, hwnd=hwnd,
                                          want_icon=True, retry=retry, bag=bag))
        result = _decode(data, region, point)
        if result is None:
            self.last_reason = data.get("reason", "title")
            return None
        alt = data.get("alt")
        if retry and isinstance(alt, str) and 0 < len(alt.strip()) <= 500:
            self.alternative = alt.strip()
        if pixels:
            _, icon, (sx, sy, sw, sh) = result
            left, top, width, height = bounds
            bx, by, bw, bh = bag
            rgb = bytearray(bw * bh * 3)
            rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
            self._check()
            self.bag_note = preview(rgb, bw, bh, (bx-left, by-top), (width, height),
                                    icon, (sx-left, sy-top, sw, sh))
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
