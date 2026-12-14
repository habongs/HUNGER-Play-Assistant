"""One request per hover. Keep the Windows OCR engine warm, never poll pixels."""

from concurrent.futures import CancelledError
import json
import threading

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
    if (-not $image) { return }
    try {
        $icon = $null
        $box = Find-Tooltip $image ([ref]$icon) ($p[0]-$r[0]) ($p[1]-$r[1])
        # Refuse a clipped panel whose title might still match a shorter item.
        if (-not $icon -or $box[0] -le 12 -or $box[5] -ge $image.Width) { return }
        # Do not OCR the surrounding desktop, badge, description or quantities.
        $title = [Drawing.Rectangle]::new($box[0], $box[1], $box[2], 39)
        $lines = @(Read-Label $image $title $false)
        if ($lines.Count -eq 1) {
            return @{line=$lines[0]; icon=$icon[0..74]; x=$icon[75]+$r[0]; y=$icon[76]+$r[1]}
        }
    } finally {
        $image.Dispose()
    }
}

[Console]::WriteLine('ready')
while ($null -ne ($request = [Console]::ReadLine())) {
    $result = Read-Hover (ConvertFrom-Json -InputObject $request)
    if ($null -eq $result) { [Console]::WriteLine('null') }
    else { [Console]::WriteLine((ConvertTo-Json -InputObject $result -Compress)) }
}
"""


def _decode(output, region, point):
    data = json.loads(output)
    if not isinstance(data, dict):
        return None
    line, icon, x, y = (data.get(k) for k in ("line", "icon", "x", "y"))
    left, top, w, h = region
    px, py = point
    if (isinstance(line, str) and 0 < len(line.strip()) <= 500
            and isinstance(icon, list) and len(icon) == 75
            and all(type(c) is int and 0 <= c < 64 for c in icon)
            and type(x) is int and type(y) is int
            and left <= x <= px < x + 80 <= left + w
            and top <= y <= py < y + 80 <= top + h):
        return [line.strip()], bytes(icon), (x, y, 80, 80)
    return None


class HoverOCR:
    """Call prepare/read on a worker thread. close() may be called by the UI."""

    def __init__(self):
        self._process = None
        self._closed = threading.Event()
        self._lock = threading.Lock()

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
                return result
            except (OSError, CancelledError) as exc:
                self._reap()
                self._check()
                message = _ERRORS.get(process.returncode, "마우스 툴팁 OCR 작업이 중단되었습니다.")
                raise RuntimeError(message) from exc
            finally:
                watchdog.cancel()

    def prepare(self):
        """Optional warmup. No screenshot is taken."""
        self._exchange()

    def read(self, region, *, hwnd, point, path=None):
        """Recognize one highlighted slot. Tests may supply a file in image coordinates."""
        self._check()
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
            return None
        output = self._exchange(dict(path=path, region=region, point=point, hwnd=hwnd, want_icon=True))
        try:
            return _decode(output, region, point)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RuntimeError("마우스 툴팁 OCR 응답을 읽지 못했습니다.") from exc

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
