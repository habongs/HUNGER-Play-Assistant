// PlayAssistant Phase B Game-Agnostic Native Capture & Overlay Sidecar (Win32 x64 Bootstrap)
// Implements exact byte-identical `pa_overlay_ipc.v1` JSON-Lines + `PASM` 64-byte Shared Memory
// contract shared with `native_engine/` Rust crates (`pa-protocol`, `pa-capture`, `pa-compositor`, `pa-sidecar`).
// Compiled via Windows built-in x64 `csc.exe /platform:x64 /optimize+ /unsafe` when `cargo` is not yet installed.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace PlayAssistant.NativeSidecar
{
    [StructLayout(LayoutKind.Sequential, Pack = 1)]
    internal struct PasmHeader
    {
        public uint Magic;        // 0x4D534150 ("PASM" LE)
        public uint Version;      // 1
        public uint PixelFormat;  // 1 = BGRA32_PREMUL, 2 = BGR24
        public uint Width;
        public uint Height;
        public uint Stride;
        public uint PayloadLen;
        public uint Flags;        // bit0=READY, bit1=FRESH
        public ulong Seq;
        public ulong Hash64;
        public ulong TimestampUs;
        public ulong Reserved;
    }

    internal struct ScreenRect
    {
        public int X, Y, W, H;
        public bool IsValid { get { return W > 0 && H > 0; } }
        public bool Intersects(ScreenRect o)
        {
            if (!IsValid || !o.IsValid) return false;
            long ax2 = (long)X + W, ay2 = (long)Y + H;
            long bx2 = (long)o.X + o.W, by2 = (long)o.Y + o.H;
            return X < bx2 && ax2 > o.X && Y < by2 && ay2 > o.Y;
        }
    }

    internal sealed class CaptureRoiSpec
    {
        public string RoiId = "";
        public ScreenRect Rect;
    }

    internal static class Win32
    {
        public const uint PASM_MAGIC = 0x4D534150u;
        public const int PASM_HEADER_SIZE = 64;
        public const uint PIXEL_FMT_BGRA32_PREMUL = 1u;
        public const uint PIXEL_FMT_BGR24 = 2u;

        public const uint WDA_NONE = 0x00u;
        public const uint WDA_EXCLUDEFROMCAPTURE = 0x11u;

        public const uint WS_POPUP = 0x80000000u;
        public const uint WS_EX_TOPMOST = 0x00000008u;
        public const uint WS_EX_TRANSPARENT = 0x00000020u;
        public const uint WS_EX_TOOLWINDOW = 0x00000080u;
        public const uint WS_EX_LAYERED = 0x00080000u;
        public const uint WS_EX_NOACTIVATE = 0x08000000u;

        public const int SW_HIDE = 0;
        public const int SW_SHOWNOACTIVATE = 4;
        public static readonly IntPtr HWND_TOPMOST = new IntPtr(-1);
        public const uint SWP_NOSIZE = 0x0001u;
        public const uint SWP_NOZORDER = 0x0004u;
        public const uint SWP_NOACTIVATE = 0x0010u;
        public const uint SWP_SHOWWINDOW = 0x0040u;

        public const uint ULW_ALPHA = 0x02u;
        public const byte AC_SRC_OVER = 0x00;
        public const byte AC_SRC_ALPHA = 0x01;
        public const int SRCCOPY = 0x00CC0020;

        public const uint FILE_MAP_READ = 0x0004u;
        public const uint FILE_MAP_ALL_ACCESS = 0x000F001Fu;
        public const uint PM_REMOVE = 0x0001u;
        public const uint WM_QUIT = 0x0012u;

        [StructLayout(LayoutKind.Sequential)]
        public struct POINT { public int X, Y; }

        [StructLayout(LayoutKind.Sequential)]
        public struct SIZE { public int CX, CY; }

        [StructLayout(LayoutKind.Sequential, Pack = 1)]
        public struct BLENDFUNCTION
        {
            public byte BlendOp;
            public byte BlendFlags;
            public byte SourceConstantAlpha;
            public byte AlphaFormat;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct BITMAPINFOHEADER
        {
            public uint biSize;
            public int biWidth;
            public int biHeight;
            public ushort biPlanes;
            public ushort biBitCount;
            public uint biCompression;
            public uint biSizeImage;
            public int biXPelsPerMeter;
            public int biYPelsPerMeter;
            public uint biClrUsed;
            public uint biClrImportant;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct BITMAPINFO
        {
            public BITMAPINFOHEADER bmiHeader;
            public uint bmiColors;
        }

        [StructLayout(LayoutKind.Sequential)]
        public struct MSG
        {
            public IntPtr hwnd;
            public uint message;
            public IntPtr wParam;
            public IntPtr lParam;
            public uint time;
            public POINT pt;
        }

        [DllImport("user32.dll")]
        public static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);

        [DllImport("user32.dll")]
        public static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern IntPtr CreateWindowExW(
            uint dwExStyle, string lpClassName, string lpWindowName, uint dwStyle,
            int x, int y, int nWidth, int nHeight,
            IntPtr hWndParent, IntPtr hMenu, IntPtr hInstance, IntPtr lpParam);

        [DllImport("user32.dll")]
        public static extern bool DestroyWindow(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        public static extern bool SetWindowPos(
            IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);

        [DllImport("user32.dll")]
        public static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint dwAffinity);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool UpdateLayeredWindow(
            IntPtr hwnd, IntPtr hdcDst, ref POINT pptDst, ref SIZE psize,
            IntPtr hdcSrc, ref POINT pptSrc, uint crKey, ref BLENDFUNCTION pblend, uint dwFlags);

        [DllImport("user32.dll")]
        public static extern IntPtr GetDC(IntPtr hWnd);

        [DllImport("user32.dll")]
        public static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);

        [DllImport("user32.dll")]
        public static extern bool PeekMessageW(out MSG lpMsg, IntPtr hWnd, uint wMsgFilterMin, uint wMsgFilterMax, uint wRemoveMsg);

        [DllImport("user32.dll")]
        public static extern bool TranslateMessage(ref MSG lpMsg);

        [DllImport("user32.dll")]
        public static extern IntPtr DispatchMessageW(ref MSG lpMsg);

        [DllImport("gdi32.dll")]
        public static extern IntPtr CreateCompatibleDC(IntPtr hdc);

        [DllImport("gdi32.dll")]
        public static extern bool DeleteDC(IntPtr hdc);

        [DllImport("gdi32.dll")]
        public static extern IntPtr CreateDIBSection(
            IntPtr hdc, ref BITMAPINFO pbmi, uint usage, out IntPtr ppvBits, IntPtr hSection, uint offset);

        [DllImport("gdi32.dll")]
        public static extern IntPtr SelectObject(IntPtr hdc, IntPtr h);

        [DllImport("gdi32.dll")]
        public static extern bool DeleteObject(IntPtr ho);

        [DllImport("gdi32.dll")]
        public static extern bool BitBlt(
            IntPtr hdc, int x, int y, int cx, int cy, IntPtr hdcSrc, int x1, int y1, int rop);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        public static extern IntPtr OpenFileMappingW(uint dwDesiredAccess, bool bInheritHandle, string lpName);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr MapViewOfFile(
            IntPtr hFileMappingObject, uint dwDesiredAccess, uint dwFileOffsetHigh, uint dwFileOffsetLow, UIntPtr dwNumberOfBytesToMap);

        [DllImport("kernel32.dll")]
        public static extern bool UnmapViewOfFile(IntPtr lpBaseAddress);

        [DllImport("kernel32.dll")]
        public static extern bool CloseHandle(IntPtr hObject);
    }

    // Minimal zero-dependency JSON object scanner for flat `pa_overlay_ipc.v1` commands
    internal static class FlatJson
    {
        public static string GetString(string json, string key, string defVal = "")
        {
            string pat = "\"" + key + "\"";
            int idx = json.IndexOf(pat, StringComparison.Ordinal);
            if (idx < 0) return defVal;
            int colon = json.IndexOf(':', idx + pat.Length);
            if (colon < 0) return defVal;
            int i = colon + 1;
            while (i < json.Length && char.IsWhiteSpace(json[i])) i++;
            if (i >= json.Length || json[i] != '"') return defVal;
            i++;
            var sb = new StringBuilder();
            while (i < json.Length)
            {
                char c = json[i++];
                if (c == '\\' && i < json.Length)
                {
                    char esc = json[i++];
                    if (esc == '"' || esc == '\\' || esc == '/') sb.Append(esc);
                    else if (esc == 'n') sb.Append('\n');
                    else if (esc == 't') sb.Append('\t');
                    else sb.Append(esc);
                }
                else if (c == '"') break;
                else sb.Append(c);
            }
            return sb.ToString();
        }

        public static long GetLong(string json, string key, long defVal = 0)
        {
            string pat = "\"" + key + "\"";
            int idx = json.IndexOf(pat, StringComparison.Ordinal);
            if (idx < 0) return defVal;
            int colon = json.IndexOf(':', idx + pat.Length);
            if (colon < 0) return defVal;
            int i = colon + 1;
            while (i < json.Length && char.IsWhiteSpace(json[i])) i++;
            int start = i;
            if (i < json.Length && json[i] == '-') i++;
            while (i < json.Length && char.IsDigit(json[i])) i++;
            if (i <= start) return defVal;
            long val;
            return long.TryParse(json.Substring(start, i - start), NumberStyles.Integer, CultureInfo.InvariantCulture, out val) ? val : defVal;
        }

        public static bool GetBool(string json, string key, bool defVal = false)
        {
            string pat = "\"" + key + "\"";
            int idx = json.IndexOf(pat, StringComparison.Ordinal);
            if (idx < 0) return defVal;
            int colon = json.IndexOf(':', idx + pat.Length);
            if (colon < 0) return defVal;
            int i = colon + 1;
            while (i < json.Length && char.IsWhiteSpace(json[i])) i++;
            if (i + 4 <= json.Length && string.CompareOrdinal(json, i, "true", 0, 4) == 0) return true;
            if (i + 5 <= json.Length && string.CompareOrdinal(json, i, "false", 0, 5) == 0) return false;
            return defVal;
        }

        public static List<CaptureRoiSpec> ParseRois(string json)
        {
            var list = new List<CaptureRoiSpec>();
            int arrIdx = json.IndexOf("\"rois\"", StringComparison.Ordinal);
            if (arrIdx < 0) return list;
            int lb = json.IndexOf('[', arrIdx);
            int rb = json.LastIndexOf(']');
            if (lb < 0 || rb <= lb) return list;
            int pos = lb + 1;
            while (pos < rb)
            {
                int ob = json.IndexOf('{', pos);
                if (ob < 0 || ob >= rb) break;
                int cb = json.IndexOf('}', ob + 1);
                if (cb < 0 || cb > rb) break;
                string sub = json.Substring(ob, cb - ob + 1);
                list.Add(new CaptureRoiSpec
                {
                    RoiId = GetString(sub, "roi_id", "roi"),
                    Rect = new ScreenRect
                    {
                        X = (int)GetLong(sub, "x", 0),
                        Y = (int)GetLong(sub, "y", 0),
                        W = (int)GetLong(sub, "w", 0),
                        H = (int)GetLong(sub, "h", 0),
                    }
                });
                pos = cb + 1;
            }
            return list;
        }

        public static string Escape(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            return s.Replace("\\", "\\\\").Replace("\"", "\\\"");
        }
    }

    internal sealed unsafe class PersistentDib : IDisposable
    {
        public IntPtr MemDc;
        public IntPtr Dib;
        public IntPtr OldObj;
        public byte* Bits;
        public int W, H, Stride;

        public PersistentDib(int w, int h, int bitCount)
        {
            IntPtr sdc = Win32.GetDC(IntPtr.Zero);
            if (sdc == IntPtr.Zero) throw new InvalidOperationException("GetDC_failed");
            MemDc = Win32.CreateCompatibleDC(sdc);
            Win32.ReleaseDC(IntPtr.Zero, sdc);
            if (MemDc == IntPtr.Zero) throw new InvalidOperationException("CreateCompatibleDC_failed");

            W = w;
            H = h;
            Stride = bitCount == 32 ? (w * 4) : (((w * 3 + 3) & ~3));
            var bmi = new Win32.BITMAPINFO();
            bmi.bmiHeader.biSize = (uint)Marshal.SizeOf(typeof(Win32.BITMAPINFOHEADER));
            bmi.bmiHeader.biWidth = w;
            bmi.bmiHeader.biHeight = -h;
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = (ushort)bitCount;
            bmi.bmiHeader.biCompression = 0;
            bmi.bmiHeader.biSizeImage = (uint)(Stride * h);

            IntPtr ptr;
            Dib = Win32.CreateDIBSection(MemDc, ref bmi, 0, out ptr, IntPtr.Zero, 0);
            if (Dib == IntPtr.Zero || ptr == IntPtr.Zero)
            {
                Win32.DeleteDC(MemDc);
                MemDc = IntPtr.Zero;
                throw new InvalidOperationException("CreateDIBSection_failed");
            }
            OldObj = Win32.SelectObject(MemDc, Dib);
            Bits = (byte*)ptr.ToPointer();
        }

        public void Dispose()
        {
            if (MemDc != IntPtr.Zero)
            {
                if (OldObj != IntPtr.Zero) { Win32.SelectObject(MemDc, OldObj); OldObj = IntPtr.Zero; }
                if (Dib != IntPtr.Zero) { Win32.DeleteObject(Dib); Dib = IntPtr.Zero; }
                Win32.DeleteDC(MemDc);
                MemDc = IntPtr.Zero;
            }
            Bits = null;
        }
    }

    internal sealed unsafe class OverlayLayer : IDisposable
    {
        public string LayerId;
        public IntPtr Hwnd;
        public PersistentDib Dib;
        public ScreenRect Rect;
        public byte Opacity = 255;
        public bool Visible;
        public string Policy = "auto_disjoint";
        public uint AppliedAffinity = uint.MaxValue;
        public ulong UploadedSeq;
        public ulong Uploads;
        public ulong Moves;

        public OverlayLayer(string layerId)
        {
            LayerId = layerId;
            uint ex = Win32.WS_EX_NOACTIVATE | Win32.WS_EX_LAYERED | Win32.WS_EX_TOOLWINDOW | Win32.WS_EX_TRANSPARENT | Win32.WS_EX_TOPMOST;
            Hwnd = Win32.CreateWindowExW(ex, "STATIC", "PA_NativeOverlay_" + layerId, Win32.WS_POPUP, 0, 0, 1, 1, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
            if (Hwnd == IntPtr.Zero) throw new InvalidOperationException("CreateWindowExW_failed");
        }

        public void SyncAffinity(List<CaptureRoiSpec> rois)
        {
            uint desired = Win32.WDA_NONE;
            if (Policy == "exclude") desired = Win32.WDA_EXCLUDEFROMCAPTURE;
            else if (Policy == "none") desired = Win32.WDA_NONE;
            else
            {
                for (int i = 0; i < rois.Count; i++)
                {
                    if (Rect.Intersects(rois[i].Rect))
                    {
                        desired = Win32.WDA_EXCLUDEFROMCAPTURE;
                        break;
                    }
                }
            }
            if (desired != AppliedAffinity)
            {
                Win32.SetWindowDisplayAffinity(Hwnd, desired);
                AppliedAffinity = desired;
            }
        }

        public void Dispose()
        {
            if (Dib != null) { Dib.Dispose(); Dib = null; }
            if (Hwnd != IntPtr.Zero)
            {
                Win32.ShowWindow(Hwnd, Win32.SW_HIDE);
                Win32.DestroyWindow(Hwnd);
                Hwnd = IntPtr.Zero;
            }
        }
    }

    internal sealed class WorkItem
    {
        public string RawJson;
        public string ResponseJson;
        public ManualResetEventSlim Done = new ManualResetEventSlim(false);
        public bool ShouldShutdown;
    }

    internal static unsafe class Program
    {
        private static readonly Queue<WorkItem> _queue = new Queue<WorkItem>();
        private static readonly object _qLock = new object();
        private static readonly AutoResetEvent _wake = new AutoResetEvent(false);

        private static readonly Dictionary<string, PersistentDib> _capDibs = new Dictionary<string, PersistentDib>();
        private static readonly Dictionary<string, ulong> _capHashes = new Dictionary<string, ulong>();
        private static readonly Dictionary<string, OverlayLayer> _layers = new Dictionary<string, OverlayLayer>();
        private static List<CaptureRoiSpec> _activeRois = new List<CaptureRoiSpec>();

        private static ulong _capSeq;
        private static ulong _capCalls;
        private static ulong _capSameSkips;
        private static ulong _lastCapUs;

        private static ulong Fnv1aSampled(byte* ptr, int len, int step)
        {
            ulong h = 14695981039346656037UL;
            int s = step < 1 ? 1 : step;
            for (int i = 0; i < len; i += s)
            {
                h ^= ptr[i];
                h *= 1099511628211UL;
            }
            return h;
        }

        private static string IdPrefix(long id)
        {
            return id >= 0 ? ("\"id\":" + id.ToString(CultureInfo.InvariantCulture) + ",") : "";
        }

        private static string HandleCommand(string line, out bool shutdown)
        {
            shutdown = false;
            long id = FlatJson.GetLong(line, "id", -1);
            string cmd = FlatJson.GetString(line, "cmd", "");
            string idp = IdPrefix(id);

            try
            {
                if (cmd == "ping")
                {
                    return "{" + idp + "\"ok\":true,\"event\":\"pong\",\"protocol\":\"pa_overlay_ipc.v1\",\"engine_kind\":\"win32_native_x64\",\"pid\":" + Process.GetCurrentProcess().Id + "}";
                }
                if (cmd == "set_capture_rois")
                {
                    _activeRois = FlatJson.ParseRois(line);
                    foreach (var kv in _layers) kv.Value.SyncAffinity(_activeRois);
                    return "{" + idp + "\"ok\":true,\"roi_count\":" + _activeRois.Count + "}";
                }
                if (cmd == "capture_roi")
                {
                    string roiId = FlatJson.GetString(line, "roi_id", "default");
                    int x = (int)FlatJson.GetLong(line, "x", 0);
                    int y = (int)FlatJson.GetLong(line, "y", 0);
                    int w = (int)FlatJson.GetLong(line, "w", 0);
                    int h = (int)FlatJson.GetLong(line, "h", 0);
                    long expHwnd = FlatJson.GetLong(line, "expected_hwnd", 0);
                    string shmName = FlatJson.GetString(line, "shm_name", "");
                    if (w <= 0 || h <= 0 || string.IsNullOrEmpty(shmName))
                        return "{" + idp + "\"ok\":false,\"error\":\"invalid_args\"}";

                    var sw = Stopwatch.StartNew();
                    if (expHwnd != 0)
                    {
                        long fg = Win32.GetForegroundWindow().ToInt64();
                        if (fg != expHwnd)
                            return "{" + idp + "\"ok\":false,\"error\":\"foreground_mismatch\"}";
                    }

                    bool foundRoi = false;
                    for (int i = 0; i < _activeRois.Count; i++)
                    {
                        if (_activeRois[i].RoiId == roiId)
                        {
                            _activeRois[i].Rect = new ScreenRect { X = x, Y = y, W = w, H = h };
                            foundRoi = true;
                            break;
                        }
                    }
                    if (!foundRoi) _activeRois.Add(new CaptureRoiSpec { RoiId = roiId, Rect = new ScreenRect { X = x, Y = y, W = w, H = h } });
                    foreach (var kv in _layers) kv.Value.SyncAffinity(_activeRois);

                    PersistentDib dib;
                    if (!_capDibs.TryGetValue(roiId, out dib) || dib.W != w || dib.H != h)
                    {
                        if (dib != null) dib.Dispose();
                        dib = new PersistentDib(w, h, 24);
                        _capDibs[roiId] = dib;
                    }

                    IntPtr sdc = Win32.GetDC(IntPtr.Zero);
                    if (sdc == IntPtr.Zero) return "{" + idp + "\"ok\":false,\"error\":\"GetDC_failed\"}";
                    bool bltOk = Win32.BitBlt(dib.MemDc, 0, 0, w, h, sdc, x, y, Win32.SRCCOPY);
                    Win32.ReleaseDC(IntPtr.Zero, sdc);
                    if (!bltOk) return "{" + idp + "\"ok\":false,\"error\":\"BitBlt_failed\"}";

                    int tightStride = w * 3;
                    int payloadLen = tightStride * h;
                    ulong hash64 = Fnv1aSampled(dib.Bits, dib.Stride * h, 19);
                    ulong prevHash;
                    bool same = _capHashes.TryGetValue(roiId, out prevHash) && prevHash == hash64;
                    _capHashes[roiId] = hash64;

                    _capCalls++;
                    if (same) _capSameSkips++;
                    ulong seq = ++_capSeq;

                    IntPtr hMap = Win32.OpenFileMappingW(Win32.FILE_MAP_ALL_ACCESS, false, shmName);
                    if (hMap == IntPtr.Zero) return "{" + idp + "\"ok\":false,\"error\":\"OpenFileMappingW_failed\"}";
                    IntPtr view = Win32.MapViewOfFile(hMap, Win32.FILE_MAP_ALL_ACCESS, 0, 0, (UIntPtr)(Win32.PASM_HEADER_SIZE + payloadLen));
                    if (view == IntPtr.Zero)
                    {
                        Win32.CloseHandle(hMap);
                        return "{" + idp + "\"ok\":false,\"error\":\"MapViewOfFile_failed\"}";
                    }

                    byte* dstBase = (byte*)view.ToPointer();
                    byte* dstPix = dstBase + Win32.PASM_HEADER_SIZE;
                    if (dib.Stride == tightStride)
                    {
                        Buffer.MemoryCopy(dib.Bits, dstPix, payloadLen, payloadLen);
                    }
                    else
                    {
                        for (int r = 0; r < h; r++)
                            Buffer.MemoryCopy(dib.Bits + r * dib.Stride, dstPix + r * tightStride, tightStride, tightStride);
                    }

                    PasmHeader* hdr = (PasmHeader*)dstBase;
                    hdr->Magic = Win32.PASM_MAGIC;
                    hdr->Version = 1;
                    hdr->PixelFormat = Win32.PIXEL_FMT_BGR24;
                    hdr->Width = (uint)w;
                    hdr->Height = (uint)h;
                    hdr->Stride = (uint)tightStride;
                    hdr->PayloadLen = (uint)payloadLen;
                    hdr->Flags = 1u | (same ? 0u : 2u);
                    hdr->Seq = seq;
                    hdr->Hash64 = hash64;
                    hdr->TimestampUs = (ulong)(Stopwatch.GetTimestamp() * 1000000.0 / Stopwatch.Frequency);
                    hdr->Reserved = 0;

                    Win32.UnmapViewOfFile(view);
                    Win32.CloseHandle(hMap);

                    sw.Stop();
                    ulong elapsedUs = (ulong)(sw.ElapsedTicks * 1000000.0 / Stopwatch.Frequency);
                    _lastCapUs = elapsedUs;
                    return "{" + idp + "\"ok\":true,\"seq\":" + seq + ",\"w\":" + w + ",\"h\":" + h + ",\"stride\":" + tightStride + ",\"hash64\":" + hash64 + ",\"same\":" + (same ? "true" : "false") + ",\"elapsed_us\":" + elapsedUs + "}";
                }
                if (cmd == "upsert_layer")
                {
                    string layerId = FlatJson.GetString(line, "layer_id", "default");
                    int x = (int)FlatJson.GetLong(line, "x", 0);
                    int y = (int)FlatJson.GetLong(line, "y", 0);
                    int w = (int)FlatJson.GetLong(line, "w", 0);
                    int h = (int)FlatJson.GetLong(line, "h", 0);
                    byte opacity = (byte)Math.Max(0, Math.Min(255, (int)FlatJson.GetLong(line, "opacity", 255)));
                    bool vis = FlatJson.GetBool(line, "visible", true);
                    string policy = FlatJson.GetString(line, "affinity_policy", "auto_disjoint");
                    string shmName = FlatJson.GetString(line, "shm_name", "");
                    ulong seq = (ulong)Math.Max(0, FlatJson.GetLong(line, "seq", 0));

                    if (w <= 0 || h <= 0 || string.IsNullOrEmpty(shmName))
                        return "{" + idp + "\"ok\":false,\"error\":\"invalid_layer_args\"}";

                    OverlayLayer layer;
                    if (!_layers.TryGetValue(layerId, out layer))
                    {
                        layer = new OverlayLayer(layerId);
                        _layers[layerId] = layer;
                    }
                    layer.Rect = new ScreenRect { X = x, Y = y, W = w, H = h };
                    layer.Policy = policy;
                    layer.SyncAffinity(_activeRois);

                    bool needUpload = seq == 0 || seq != layer.UploadedSeq || layer.Dib == null || layer.Dib.W != w || layer.Dib.H != h || opacity != layer.Opacity;
                    if (needUpload)
                    {
                        int payloadLen = w * h * 4;
                        IntPtr hMap = Win32.OpenFileMappingW(Win32.FILE_MAP_READ, false, shmName);
                        if (hMap == IntPtr.Zero) return "{" + idp + "\"ok\":false,\"error\":\"OpenFileMappingW_failed\"}";
                        IntPtr view = Win32.MapViewOfFile(hMap, Win32.FILE_MAP_READ, 0, 0, (UIntPtr)(Win32.PASM_HEADER_SIZE + payloadLen));
                        if (view == IntPtr.Zero)
                        {
                            Win32.CloseHandle(hMap);
                            return "{" + idp + "\"ok\":false,\"error\":\"MapViewOfFile_failed\"}";
                        }

                        PasmHeader* hdr = (PasmHeader*)view.ToPointer();
                        if (hdr->Magic != Win32.PASM_MAGIC || hdr->PixelFormat != Win32.PIXEL_FMT_BGRA32_PREMUL)
                        {
                            Win32.UnmapViewOfFile(view);
                            Win32.CloseHandle(hMap);
                            return "{" + idp + "\"ok\":false,\"error\":\"invalid_pasm_bgra\"}";
                        }
                        ulong hdrSeq = hdr->Seq;

                        if (layer.Dib == null || layer.Dib.W != w || layer.Dib.H != h)
                        {
                            if (layer.Dib != null) layer.Dib.Dispose();
                            layer.Dib = new PersistentDib(w, h, 32);
                        }
                        Buffer.MemoryCopy(((byte*)view.ToPointer()) + Win32.PASM_HEADER_SIZE, layer.Dib.Bits, payloadLen, payloadLen);
                        Win32.UnmapViewOfFile(view);
                        Win32.CloseHandle(hMap);

                        IntPtr sdc = Win32.GetDC(IntPtr.Zero);
                        var ptDst = new Win32.POINT { X = x, Y = y };
                        var sz = new Win32.SIZE { CX = w, CY = h };
                        var ptSrc = new Win32.POINT { X = 0, Y = 0 };
                        var blend = new Win32.BLENDFUNCTION
                        {
                            BlendOp = Win32.AC_SRC_OVER,
                            BlendFlags = 0,
                            SourceConstantAlpha = opacity,
                            AlphaFormat = Win32.AC_SRC_ALPHA
                        };
                        bool ulwOk = Win32.UpdateLayeredWindow(layer.Hwnd, sdc, ref ptDst, ref sz, layer.Dib.MemDc, ref ptSrc, 0, ref blend, Win32.ULW_ALPHA);
                        Win32.ReleaseDC(IntPtr.Zero, sdc);
                        if (!ulwOk) return "{" + idp + "\"ok\":false,\"error\":\"UpdateLayeredWindow_failed\"}";

                        layer.Opacity = opacity;
                        layer.UploadedSeq = seq != 0 ? seq : hdrSeq;
                        layer.Uploads++;
                    }
                    else
                    {
                        Win32.SetWindowPos(layer.Hwnd, Win32.HWND_TOPMOST, x, y, 0, 0, Win32.SWP_NOACTIVATE | Win32.SWP_NOSIZE | Win32.SWP_NOZORDER);
                        layer.Moves++;
                    }

                    if (vis && !layer.Visible)
                    {
                        Win32.ShowWindow(layer.Hwnd, Win32.SW_SHOWNOACTIVATE);
                        Win32.SetWindowPos(layer.Hwnd, Win32.HWND_TOPMOST, x, y, w, h, Win32.SWP_NOACTIVATE | Win32.SWP_SHOWWINDOW);
                        layer.Visible = true;
                    }
                    else if (!vis && layer.Visible)
                    {
                        Win32.ShowWindow(layer.Hwnd, Win32.SW_HIDE);
                        layer.Visible = false;
                    }

                    return "{" + idp + "\"ok\":true,\"hwnd\":" + layer.Hwnd.ToInt64() + ",\"effective_affinity\":" + layer.AppliedAffinity + ",\"uploaded\":" + (needUpload ? "true" : "false") + "}";
                }
                if (cmd == "set_layer_visible")
                {
                    string layerId = FlatJson.GetString(line, "layer_id", "");
                    bool vis = FlatJson.GetBool(line, "visible", false);
                    OverlayLayer layer;
                    if (_layers.TryGetValue(layerId, out layer))
                    {
                        Win32.ShowWindow(layer.Hwnd, vis ? Win32.SW_SHOWNOACTIVATE : Win32.SW_HIDE);
                        layer.Visible = vis;
                        return "{" + idp + "\"ok\":true,\"found\":true}";
                    }
                    return "{" + idp + "\"ok\":true,\"found\":false}";
                }
                if (cmd == "hide_all")
                {
                    int hidden = 0;
                    foreach (var kv in _layers)
                    {
                        if (kv.Value.Visible)
                        {
                            Win32.ShowWindow(kv.Value.Hwnd, Win32.SW_HIDE);
                            kv.Value.Visible = false;
                            hidden++;
                        }
                    }
                    return "{" + idp + "\"ok\":true,\"hidden\":" + hidden + "}";
                }
                if (cmd == "destroy_layer")
                {
                    string layerId = FlatJson.GetString(line, "layer_id", "");
                    OverlayLayer layer;
                    if (_layers.TryGetValue(layerId, out layer))
                    {
                        layer.Dispose();
                        _layers.Remove(layerId);
                        return "{" + idp + "\"ok\":true,\"removed\":true}";
                    }
                    return "{" + idp + "\"ok\":true,\"removed\":false}";
                }
                if (cmd == "get_stats")
                {
                    var sb = new StringBuilder();
                    sb.Append("{").Append(idp)
                      .Append("\"ok\":true,\"engine_kind\":\"win32_native_x64\",\"protocol\":\"pa_overlay_ipc.v1\",\"pid\":")
                      .Append(Process.GetCurrentProcess().Id)
                      .Append(",\"capture_calls\":").Append(_capCalls)
                      .Append(",\"capture_same_skips\":").Append(_capSameSkips)
                      .Append(",\"last_capture_us\":").Append(_lastCapUs)
                      .Append(",\"roi_count\":").Append(_activeRois.Count)
                      .Append(",\"layers\":[");
                    bool first = true;
                    foreach (var kv in _layers)
                    {
                        if (!first) sb.Append(',');
                        first = false;
                        var l = kv.Value;
                        sb.Append("{\"layer_id\":\"").Append(FlatJson.Escape(l.LayerId))
                          .Append("\",\"hwnd\":").Append(l.Hwnd.ToInt64())
                          .Append(",\"visible\":").Append(l.Visible ? "true" : "false")
                          .Append(",\"rect\":{\"x\":").Append(l.Rect.X).Append(",\"y\":").Append(l.Rect.Y).Append(",\"w\":").Append(l.Rect.W).Append(",\"h\":").Append(l.Rect.H).Append("}")
                          .Append(",\"effective_affinity\":").Append(l.AppliedAffinity)
                          .Append(",\"uploads\":").Append(l.Uploads)
                          .Append(",\"moves\":").Append(l.Moves)
                          .Append("}");
                    }
                    sb.Append("]}");
                    return sb.ToString();
                }
                if (cmd == "shutdown")
                {
                    shutdown = true;
                    CleanupAll();
                    return "{" + idp + "\"ok\":true}";
                }
                return "{" + idp + "\"ok\":false,\"error\":\"unknown_cmd\"}";
            }
            catch (Exception ex)
            {
                return "{" + idp + "\"ok\":false,\"error\":\"" + FlatJson.Escape(ex.Message) + "\"}";
            }
        }

        private static void CleanupAll()
        {
            foreach (var kv in _layers) kv.Value.Dispose();
            _layers.Clear();
            foreach (var kv in _capDibs) kv.Value.Dispose();
            _capDibs.Clear();
        }

        private static void UiThreadMain()
        {
            Win32.MSG msg;
            Win32.PeekMessageW(out msg, IntPtr.Zero, 0, 0, Win32.PM_REMOVE);
            try
            {
                while (true)
                {
                    while (Win32.PeekMessageW(out msg, IntPtr.Zero, 0, 0, Win32.PM_REMOVE))
                    {
                        if (msg.message == Win32.WM_QUIT) { CleanupAll(); return; }
                        Win32.TranslateMessage(ref msg);
                        Win32.DispatchMessageW(ref msg);
                    }

                    WorkItem item = null;
                    lock (_qLock)
                    {
                        if (_queue.Count > 0) item = _queue.Dequeue();
                    }
                    if (item != null)
                    {
                        bool shutdown;
                        item.ResponseJson = HandleCommand(item.RawJson, out shutdown);
                        item.ShouldShutdown = shutdown;
                        item.Done.Set();
                        if (shutdown) return;
                    }
                    else
                    {
                        _wake.WaitOne(12);
                    }
                }
            }
            finally
            {
                CleanupAll();
            }
        }

        public static int Main(string[] args)
        {
            try { Win32.SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch { }

            int parentPid = 0;
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (args[i] == "--parent-pid") int.TryParse(args[i + 1], out parentPid);
            }

            if (parentPid > 0)
            {
                var wd = new Thread(() =>
                {
                    try
                    {
                        var proc = Process.GetProcessById(parentPid);
                        proc.WaitForExit();
                    }
                    catch { }
                    Environment.Exit(0);
                });
                wd.IsBackground = true;
                wd.Name = "PA_ParentWatchdog";
                wd.Start();
            }

            var uiThread = new Thread(UiThreadMain);
            uiThread.IsBackground = false;
            uiThread.SetApartmentState(ApartmentState.STA);
            uiThread.Name = "PA_NativeUiThread";
            uiThread.Start();

            Console.InputEncoding = new UTF8Encoding(false);
            Console.OutputEncoding = new UTF8Encoding(false);

            string line;
            while ((line = Console.ReadLine()) != null)
            {
                string trimmed = line.Trim();
                if (trimmed.Length == 0) continue;
                var wi = new WorkItem { RawJson = trimmed };
                lock (_qLock) { _queue.Enqueue(wi); }
                _wake.Set();
                wi.Done.Wait();
                Console.Out.WriteLine(wi.ResponseJson);
                Console.Out.Flush();
                if (wi.ShouldShutdown) break;
            }

            var stopWi = new WorkItem { RawJson = "{\"cmd\":\"shutdown\"}" };
            lock (_qLock) { _queue.Enqueue(stopWi); }
            _wake.Set();
            uiThread.Join(300);
            return 0;
        }
    }
}
