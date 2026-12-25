"""One-shot Windows OCR and the shared, local PowerShell image routines."""

from concurrent.futures import CancelledError
import atexit
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time


# Windows PowerShell 5.1 exposes WinRT without Python packages. Keep the script
# constant. Paths, coordinates and settings are data, never PowerShell syntax.
_OCR_CORE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$inputData = ConvertFrom-Json -InputObject $env:HUNGER_OCR_INPUT
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$ocr = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$bitmap = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]

$languages = $ocr::AvailableRecognizerLanguages
$requested = @($inputData.language)
if ($inputData.language -eq 'auto') { $requested = @('ko', 'en') }
foreach ($tag in $requested) {
    $language = $languages | Where-Object { $_.LanguageTag.Split('-')[0] -eq $tag } | Select-Object -First 1
    if ($language) {
        $engine = $ocr::TryCreateFromLanguage($language)
        if ($engine) { break }
    }
}
if (-not $engine) { exit 10 }

$format = [Drawing.Imaging.PixelFormat]::Format32bppRgb

function Initialize-Screen {
    # Physical coordinates across monitors, including displays left of the primary.
    if (-not ("Hunger.Dpi" -as [type])) {
        Add-Type -Name Dpi -Namespace Hunger -MemberDefinition '
            [System.Runtime.InteropServices.DllImport("user32.dll")]
            public static extern System.IntPtr SetThreadDpiAwarenessContext(System.IntPtr value);'
        Add-Type -AssemblyName System.Windows.Forms
    }
    [void][Hunger.Dpi]::SetThreadDpiAwarenessContext([IntPtr](-4))
}

function Get-Frame($inputData, $allowCapture) {
    $region = $inputData.region
    $file = $null
    if ($inputData.path) {
        $file = [Drawing.Image]::FromFile($inputData.path)
        $formats = @([Drawing.Imaging.ImageFormat]::Png.Guid,
                     [Drawing.Imaging.ImageFormat]::Jpeg.Guid,
                     [Drawing.Imaging.ImageFormat]::Bmp.Guid)
        if ($file.RawFormat.Guid -notin $formats) { exit 11 }
        $bounds = [Drawing.Rectangle]::new(0, 0, $file.Width, $file.Height)
        if ($bounds.Width * [long]$bounds.Height -gt 33554432) { exit 12 }
    } else {
        Initialize-Screen
        $bounds = [Windows.Forms.SystemInformation]::VirtualScreen
    }
    if ($region) {
        $rect = [Drawing.Rectangle]::new($region[0], $region[1], $region[2], $region[3])
        if (-not $bounds.Contains($rect)) {
            if ($allowCapture -and (-not $file)) { return }
            exit 13
        }
    } elseif ($file) {
        $rect = $bounds
    } else {
        exit 13
    }
    $w, $h = $rect.Width, $rect.Height
    $limit = $ocr::MaxImageDimension
    if ($w -gt $limit -or $h -gt $limit -or $w * [long]$h -gt 16777216) { exit 12 }

    # GDI screen copies do not guarantee a meaningful alpha byte. Keep those
    # pixels opaque even when the image passes through the scaler below.
    $image = [Drawing.Bitmap]::new($w, $h, $format)
    $graphics = [Drawing.Graphics]::FromImage($image)
    $ok = $false
    try {
        if ($file) {
            $graphics.DrawImage($file, [Drawing.Rectangle]::new(0, 0, $w, $h),
                                $rect, [Drawing.GraphicsUnit]::Pixel)
        } else {
            if ($allowCapture -and -not (& $allowCapture)) { return }
            try {
                $graphics.CopyFromScreen($rect.Location, [Drawing.Point]::Empty, $rect.Size)
            } catch [System.ComponentModel.Win32Exception] {
                return
            }
            if ($allowCapture -and -not (& $allowCapture)) { return }
        }
        $ok = $true
    } finally {
        $graphics.Dispose()
        if ($file) { $file.Dispose() }
        if (-not $ok) { $image.Dispose() }
    }
    return $image
}

function Get-ImageBytes($source) {
    $area = [Drawing.Rectangle]::new(0, 0, $source.Width, $source.Height)
    $bits = $source.LockBits($area, [Drawing.Imaging.ImageLockMode]::ReadOnly, $format)
    try {
        $bytes = [byte[]]::new($source.Width * $source.Height * 4)
        [Runtime.InteropServices.Marshal]::Copy($bits.Scan0, $bytes, 0, $bytes.Length)
        return ,$bytes
    } finally {
        $source.UnlockBits($bits)
    }
}

function Read-Image($source) {
    $bytes = Get-ImageBytes $source
    $buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes)
    $pixels = $bitmap::CreateCopyFromBuffer($buffer, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                                           $source.Width, $source.Height,
                                           [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
    try {
        $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
        } | Select-Object -First 1
        $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($engine.RecognizeAsync($pixels)))
        $result = $task.GetAwaiter().GetResult()
        $result.Lines | ForEach-Object { $_.Text }
    } finally {
        $pixels.Dispose()
    }
}

function Read-ImageBoxes($source) {
    $bytes = Get-ImageBytes $source
    $buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes)
    $pixels = $bitmap::CreateCopyFromBuffer($buffer, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                                           $source.Width, $source.Height,
                                           [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
    try {
        $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
        } | Select-Object -First 1
        $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($engine.RecognizeAsync($pixels)))
        $result = $task.GetAwaiter().GetResult()
        $items = @()
        foreach ($line in $result.Lines) {
            $words = @($line.Words)
            if ($words.Count -eq 0) { continue }
            $x0 = [double]::PositiveInfinity; $y0 = [double]::PositiveInfinity
            $x1 = [double]::NegativeInfinity; $y1 = [double]::NegativeInfinity
            foreach ($wd in $words) {
                $r = $wd.BoundingRect
                if ($r.X -lt $x0) { $x0 = $r.X }
                if ($r.Y -lt $y0) { $y0 = $r.Y }
                if (($r.X + $r.Width) -gt $x1) { $x1 = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $y1) { $y1 = $r.Y + $r.Height }
            }
            if ([double]::IsInfinity($x0)) { continue }
            $items += @{
                text = $line.Text
                x = [int][Math]::Round($x0)
                y = [int][Math]::Round($y0)
                w = [int][Math]::Max(1, [Math]::Round($x1 - $x0))
                h = [int][Math]::Max(1, [Math]::Round($y1 - $y0))
            }
        }
        return $items
    } finally {
        $pixels.Dispose()
    }
}

# Locate an FHD tooltip by its top rule, dark interior and two text rows.
# Scan native bytes instead of calling GetPixel once per pixel in PowerShell.
function Initialize-Tooltip {
    if ("Hunger.Tooltip" -as [type]) { return }
    Add-Type -Name Tooltip -Namespace Hunger -MemberDefinition '
        public static int[] Find(byte[] pixels, int width, int height, int cursorX) {
            bool hover = cursorX >= 0;
            int[] found = null;
            int foundY = -100, foundLeft = -100;
            double foundScore = -1.0;
            int stride = width * 4;
            int minG = 24;
            int maxG = hover ? 135 : 86;
            for (int y = 0; y + 81 <= height; y++) {
                int line = y * stride + 1;
                for (int x = 0; x < width; x++) {
                    int left = x, sum = 0, gaps = 0;
                    while (x < width) {
                        int col0 = line + x * 4;
                        int g = pixels[col0];
                        int bg12 = pixels[col0 + 12 * stride];
                        int nextBg12 = (x + 1 < width) ? pixels[col0 + 4 + 12 * stride] : 255;
                        bool cornerOk = g <= 86 && nextBg12 < 22 && x + 1 < width
                                        && pixels[col0 + 4] >= minG && pixels[col0 + 4] <= 86;
                        bool edgeOk = (x - left) < 6 && bg12 < 65 && g - bg12 >= 8;
                        bool ok = hover
                            ? (g >= minG && g <= maxG
                               && (bg12 < 22 || (bg12 < 42 && g - bg12 >= 12) || cornerOk || edgeOk))
                            : (g >= minG && g <= maxG);
                        if (!ok) {
                            // A drawn rule over a 3D world or slot border can have short bright
                            // or dark breaks while the interior 12 px below stays dark.
                            if (!hover || x - left < 30 || gaps >= 12) break;
                            int bridge = 0;
                            while (bridge < 4 && x + bridge < width) {
                                int col = line + (x + bridge) * 4;
                                int bgp = pixels[col];
                                int ibg = pixels[col + 12 * stride];
                                bool rok = bgp >= minG && bgp <= maxG && (ibg < 22 || (ibg < 42 && bgp - ibg >= 12));
                                if (rok) break;
                                if (ibg >= 38) { bridge = 0; break; }
                                bridge++;
                            }
                            if (bridge == 0 || x + bridge >= width || gaps + bridge > 12) break;
                            int rcol = line + (x + bridge) * 4;
                            int resume = pixels[rcol];
                            int rbg = pixels[rcol + 12 * stride];
                            bool resumeOk = resume >= minG && resume <= maxG && (rbg < 22 || (rbg < 42 && resume - rbg >= 12));
                            if (!resumeOk) break;
                            gaps += bridge;
                            x += bridge;
                            continue;
                        }
                        sum += g;
                        x++;
                    }
                    int w = x - left;
                    if (w < (hover ? 260 : 370) || w > (hover ? 780 : 520)
                        || sum < w * (hover ? 35 : 44)) continue;
                    int bg = 0, bg3 = 0, category = 0, right = 0, titleStart = x;
                    bool titleDone = false;
                    for (int i = left + 8; i < x - 8; i++) {
                        int col = line + i * 4;
                        bg += pixels[col + 12 * stride];
                        bg3 += pixels[col + 3 * stride];
                        for (int j = 20; j < 39; j++)
                            if (pixels[col + j * stride] > 65 || pixels[col + j * stride + 1] > 65) category++;
                        bool colTitle = false;
                        for (int j = 50; j < 75; j++)
                            if (pixels[col + j * stride] > 150 || pixels[col + j * stride + 1] > 150) {
                                colTitle = true;
                                break;
                            }
                        if (colTitle && !titleDone) {
                            if (titleStart == x) {
                                titleStart = i;
                                right = i;
                            } else if (i - right <= 60) {
                                right = i;
                            } else {
                                titleDone = true;
                            }
                        }
                    }
                    double meanRule = (double)sum / w;
                    double meanBg = (double)bg / (w - 16);
                    double meanBg3 = (double)bg3 / (w - 16);
                    bool darkInterior = hover
                        ? ((meanBg <= 20.0 && meanBg3 <= 30.0)
                           || (meanBg <= 34.0 && meanBg3 <= 36.0 && meanRule - meanBg >= 16.0 && meanRule - meanBg3 >= 14.0))
                        : (bg <= (w - 16) * 13);
                    if (!darkInterior || category < 20 || right < left + 26) continue;
                    if (hover && (titleStart > left + 65 || right >= x - 6)) continue;
                    // A stack has a white badge beside the title. Ignore
                    // quantities in the description and equipment statistics.
                    int titleEnd = System.Math.Min(right + 15, x);
                    int badgeX = 0, size = 0;
                    for (int i = left + 32; i < x - 8; i++) {
                        int start = i;
                        while (i < x - 8 && pixels[line + 53*stride + 4*i] > 235
                                         && pixels[line + 72*stride + 4*i] > 235) i++;
                        if (i - start >= 24 && i - start <= 70) {
                            int bLeft = start;
                            while (bLeft > left + 24 && (pixels[line + 53*stride + 4*(bLeft - 1)] > 90
                                                         || pixels[line + 72*stride + 4*(bLeft - 1)] > 90)) {
                                bLeft--;
                            }
                            titleEnd = System.Math.Min(titleEnd, System.Math.Max(left + 20, bLeft - 2));
                            badgeX = start + 1;
                            size = i - start - 2;
                            break;
                        }
                    }
                    // Ignore a side-by-side comparison only if its horizontal
                    // position rules out both 80px and 164px slots under the pointer.
                    if (hover && !(cursorX >= left-180 && cursorX < left+4)
                              && !(cursorX >= x-4 && cursorX < x+180)) continue;
                    int[] candidate = new int[]{left + 12, y + 42,
                        titleEnd - left - 12,
                        badgeX, size, x};
                    double score = meanRule - meanBg;
                    if (found != null) {
                        // Adjacent rows of the same panel top rule must not trigger a false overlap.
                        if (hover && System.Math.Abs(y - foundY) <= 4
                                  && System.Math.Abs(left - foundLeft) <= 12) {
                            if (score > foundScore) {
                                found = candidate;
                                foundY = y;
                                foundLeft = left;
                                foundScore = score;
                            }
                            continue;
                        }
                        return new int[]{-1};
                    }
                    found = candidate;
                    foundY = y;
                    foundLeft = left;
                    foundScore = score;
                }
            }
            return found;
        }

        // A single bright 80px square (or 164x80 weapon slot on hover) beside the tooltip.
        // Check each side independently to reject partial or unselected slots.
        static bool Edge(byte[] p, int start, int step, int inward, bool hover, int length) {
            int hits = 0, contrast = 0, span = length - 6;
            for (int i = 3; i < length - 3; i++) {
                int k = start + i * step;
                if (p[k + 2] >= 125 && p[k + 1] >= (hover ? 145 : 175) && p[k] >= 80) hits++;
                contrast += p[k + 1] - p[k + 1 + 4 * inward];
            }
            int minHits = hover ? (span * 48) / 74 : 60;
            int minContrast = (hover ? 45 : 70) * span;
            return hits >= minHits && contrast >= minContrast;
        }

        static int FindRect(byte[] p, int width, int height, int left, int top,
                            int right, int px, int py, int slotW) {
            int stride = width * 4, origin = -1;
            bool hover = px >= 0;
            int first = hover ? System.Math.Max(0, System.Math.Max(top - 60, py - 79)) : top + 9;
            int last = System.Math.Min(height - 80, hover ? py : top + 9);
            for (int side = 0; side < (hover ? 2 : 1); side++) {
                int start = side == 0 ? left - slotW - 5 : right + 5;
                int tolerance = hover ? 9 : 1;
                for (int x = start - tolerance; x <= start + tolerance; x++) {
                    if (x < 0 || x + slotW > width || (hover && (px < x || px >= x + slotW))) continue;
                    for (int y = first; y <= last; y++) {
                        int a = y * stride + x * 4;
                        if (!Edge(p, a, 4, stride, hover, slotW)
                            || !Edge(p, a + 79 * stride, 4, -stride, hover, slotW)
                            || !Edge(p, a, stride, 4, hover, 80)
                            || !Edge(p, a + (slotW - 1) * 4, stride, -4, hover, 80)) continue;
                        if (origin >= 0) return -2;
                        origin = a;
                    }
                }
            }
            return origin;
        }

        public static int[] Icon(byte[] p, int width, int height, int left, int top,
                                 int right, int px, int py) {
            int stride = width * 4;
            bool hover = px >= 0;
            int origin = FindRect(p, width, height, left, top, right, px, py, 80);
            if (origin == -2) return null;
            if (origin < 0) {
                if (!hover) return null;
                int wide = FindRect(p, width, height, left, top, right, px, py, 164);
                if (wide < 0) return null;
                return new int[]{(wide % stride) / 4, wide / stride, 164};
            }

            // Same RGB quantization as slot_scan.signature, directly on BGRA.
            // Never pass the raw crop out of the worker.
            int[] key = new int[77];
            key[75] = (origin % stride) / 4;
            key[76] = origin / stride;
            int n = 0, min = 64, max = 0;
            for (int dy = 16; dy < 56; dy += 8)
                for (int dx = 15; dx < 65; dx += 10)
                    for (int c = 2; c >= 0; c--) {
                        int sum = 0;
                        for (int j = 1; j <= 7; j += 2)
                            for (int i = 2; i <= 8; i += 2)
                                sum += p[origin + (dy + j) * stride + (dx + i) * 4 + c];
                        int value = sum / 64;
                        if (c == 1 && value < min) min = value;
                        if (c == 1 && value > max) max = value;
                        key[n++] = value;
                    }
            // Dim art can still have a valid title and square. Never teach
            // a flat descriptor or use it to identify another item.
            if (max - min < 6) return hover ? new int[]{key[75], key[76]} : null;
            return key;
        }

        public static int[] QtySig(byte[] p, int width, int height, int x, int y, int slotW) {
            // Lightweight 4x4 bright-ink grid over bottom-right quantity/ammo region.
            // Detects stack count or ammo changes on the same icon without running OCR.
            if (x < 0 || y < 0 || x + slotW > width || y + 80 > height || (slotW != 80 && slotW != 164))
                return null;
            int stride = width * 4;
            int ox = x + slotW - 36;
            int oy = y + 56;
            int[] bins = new int[16];
            int idx = 0;
            for (int r = 0; r < 4; r++) {
                for (int c = 0; c < 4; c++) {
                    int count = 0;
                    for (int dy = 0; dy < 5; dy++) {
                        int row = (oy + r * 5 + dy) * stride;
                        for (int dx = 0; dx < 8; dx++) {
                            int k = row + (ox + c * 8 + dx) * 4;
                            int m = p[k];
                            if (p[k + 1] < m) m = p[k + 1];
                            if (p[k + 2] < m) m = p[k + 2];
                            if (m >= 115) count++;
                        }
                    }
                    bins[idx++] = count;
                }
            }
            return bins;
        }

        public static int[] SlotSig(byte[] p, int width, int height, int x, int y, int slotW) {
            if (x < 0 || y < 0 || x + slotW > width || y + 80 > height || (slotW != 80 && slotW != 164))
                return null;
            int stride = width * 4;
            int origin = y * stride + x * 4;
            int xStart = slotW == 164 ? 25 : 15;
            int xStep = slotW == 164 ? 22 : 10;
            int[] key = new int[75];
            int n = 0;
            for (int r = 0; r < 5; r++) {
                int dy = 16 + r * 8;
                for (int col = 0; col < 5; col++) {
                    int dx = xStart + col * xStep;
                    for (int c = 2; c >= 0; c--) {
                        int sum = 0;
                        for (int j = 1; j <= 7; j += 2)
                            for (int i = 2; i <= 8; i += 2)
                                sum += p[origin + (dy + j) * stride + (dx + i) * 4 + c];
                        key[n++] = sum / 64;
                    }
                }
            }
            return key;
        }

        public static int[] SlotProbe(byte[] p, int width, int height, bool requireHighlight) {
            // For known artwork (including dim 80x80 and wide 164x80 weapon slots) the interior
            // is comparable even during red/purple glow animations or layered overlay borders.
            if ((width != 80 && width != 164) || height != 80) return null;
            int stride = width * 4;
            if (requireHighlight) {
                if (!Edge(p, 0, 4, stride, true, width)
                    || !Edge(p, 79 * stride, 4, -stride, true, width)
                    || !Edge(p, 0, stride, 4, true, 80)
                    || !Edge(p, (width - 1) * 4, stride, -4, true, 80)) return null;
            }
            int[] q = QtySig(p, width, height, 0, 0, width);
            if (width == 164 && requireHighlight) {
                int[] wideOut = new int[17];
                wideOut[0] = 164;
                for (int i = 0; i < 16; i++) wideOut[1 + i] = q[i];
                return wideOut;
            }
            int[] sig = SlotSig(p, width, height, 0, 0, width);
            if (sig == null) return null;
            int[] key = new int[91];
            for (int i = 0; i < 75; i++) key[i] = sig[i];
            for (int i = 0; i < 16; i++) key[75 + i] = q[i];
            return key;
        }

        public static bool HasBagHeader(byte[] pixels, int width, int height, int left, int top,
                                        int fullW, int fullH, bool standalone) {
            if (width < 168 || height < 168) return false;
            int x0 = System.Math.Max(9, (fullW * (standalone ? 1 : 38)) / 100 - left);
            int x1 = System.Math.Min((fullW * (standalone ? 22 : 65)) / 100 - left, width - 81);
            int y0 = System.Math.Max(42, (fullH * (standalone ? 8 : 32)) / 100 - top);
            int y1 = System.Math.Min((fullH * (standalone ? 34 : 65)) / 100 - top, height - 81);
            int stride = width * 4;
            for (int y = y0; y < y1; y++) {
                int row = (y - 38) * stride + 1;
                int rowTop = (y - 41) * stride + 1;
                for (int x = x0; x < x1; x++) {
                    int i = row + x * 4;
                    int j = rowTop + x * 4;
                    int c = pixels[i];
                    if (c <= 160 || pixels[i - 36] <= 160 || pixels[i + 36] <= 160) continue;
                    if (pixels[j] <= 160 || pixels[j - 36] <= 160 || pixels[j + 36] <= 160) continue;
                    int darkMax = System.Math.Min(95, c - 70);
                    if (pixels[i - 20] <= darkMax && pixels[i + 16] <= darkMax
                        && pixels[j - 20] <= darkMax && pixels[j + 16] <= darkMax
                        && pixels[i + 4 * stride] <= darkMax && pixels[i + 13 * stride] <= darkMax)
                        return true;
                }
            }
            return false;
        }'
}

function Find-Tooltip($source, [ref]$icon, $px = -1, $py = -1) {
    Initialize-Tooltip
    $bytes = Get-ImageBytes $source
    $box = [Hunger.Tooltip]::Find($bytes, $source.Width, $source.Height, $px)
    if ($inputData.want_icon -and $box.Count -eq 6) {
        $icon.Value = [Hunger.Tooltip]::Icon($bytes, $source.Width, $source.Height,
                                            $box[0]-12, $box[1]-42, $box[5], $px, $py)
    }
    return $box
}

function Read-Label($source, $crop, $badge, $scale = 2, $pad = $false) {
    $offset = if ($badge) { 160 } else { 0 }
    $padX = if ($badge -or -not $pad) { 0 } else { 18 }
    $padY = if ($badge -or -not $pad) { 0 } else { 10 }
    $part = $source.Clone($crop, $format)
    $label = [Drawing.Bitmap]::new($scale*$crop.Width+$offset+2*$padX, $scale*$crop.Height+2*$padY, $format)
    try {
        $g = [Drawing.Graphics]::FromImage($label)
        try {
            if ($badge) {
                # A short baseline helps Windows OCR recognize the isolated
                # multiplier. No digit is supplied by this prefix.
                $g.Clear([Drawing.Color]::White)
                $font = [Drawing.Font]::new('Arial', 20, [Drawing.FontStyle]::Bold)
                try { $g.DrawString('QTY', $font, [Drawing.Brushes]::Black, 95, 8) }
                finally { $font.Dispose() }
            } elseif ($pad) {
                # Dark border padding rescues short 2-4 char Korean titles dropped by tight crops.
                $g.Clear($part.GetPixel(0, 0))
            }
            $dest = [Drawing.Rectangle]::new($offset+$padX, $padY, $scale*$crop.Width, $scale*$crop.Height)
            $src = [Drawing.Rectangle]::new(0, 0, $part.Width, $part.Height)
            $g.DrawImage($part, $dest, $src, [Drawing.GraphicsUnit]::Pixel)
        } finally { $g.Dispose() }
        Read-Image $label
    } finally {
        $label.Dispose()
        $part.Dispose()
    }
}
"""

_SCRIPT = _OCR_CORE + r"""
$image = Get-Frame $inputData
$w, $h = $image.Width, $image.Height
$limit = $ocr::MaxImageDimension
try {
    $lines = @()
    $icon = $null
    if (($inputData.tooltip -or $inputData.reject_tooltip) -and $w -ge 370 -and $h -ge 81) {
        $box = Find-Tooltip $image ([ref]$icon)
        if ($box -and $inputData.reject_tooltip) { exit 14 }
        if ($box.Count -eq 6) {
            $title = [Drawing.Rectangle]::new($box[0], $box[1], $box[2], 39)
            $lines = @(Read-Label $image $title $false)
            if ($lines.Count -eq 1 -and $box[4]) {
                $badge = [Drawing.Rectangle]::new($box[3], $box[1]+9, $box[4], 24)
                $qty = (Read-Label $image $badge $true) -join ''
                if ($qty -match '^QTY\s*[x×]\s*([1-9][0-9]{0,3})$') {
                    $lines[0] += ' x' + $Matches[1]
                }
            }
        }
    }
    if (-not $lines.Count) {
        $icon = $null
        # Small labels benefit from enlargement. Leave large inventories at native size.
        if ($w * $h -le 524288 -and 2*$w -le $limit -and 2*$h -le $limit) {
            $scaled = [Drawing.Bitmap]::new($image, 2*$w, 2*$h)
            $image.Dispose()
            $image = $scaled
        }
        $lines = @(Read-Image $image)
    }
    if ($icon -and $lines.Count -eq 1) {
        [Console]::WriteLine((ConvertTo-Json -InputObject @{lines=$lines; icon=$icon[0..74]} -Compress))
    } else {
        [Console]::WriteLine((ConvertTo-Json -InputObject $lines -Compress))
    }
} finally {
    $image.Dispose()
}
"""

_BOXES_SCRIPT = _OCR_CORE + r"""
$image = Get-Frame $inputData
try {
    $boxes = @(Read-ImageBoxes $image)
    [Console]::WriteLine((ConvertTo-Json -InputObject @{boxes=$boxes} -Depth 4 -Compress))
} finally {
    $image.Dispose()
}
"""

_LANGUAGES = {"auto": "auto", "ko": "ko", "ko-kr": "ko", "en": "en", "en-us": "en"}
_ERRORS = {
    10: "선택한 OCR 언어를 찾지 못했습니다. Windows 언어 설정에서 문자 인식 기능을 확인하세요.",
    11: "PNG, JPEG, BMP 이미지만 읽을 수 있습니다.",
    12: "이미지가 너무 큽니다. 인식할 부분만 잘라서 시도하세요.",
    13: "선택 영역이 이미지 또는 화면 범위를 벗어났습니다.",
    14: "툴팁이 감지되었습니다. 툴팁 조회를 이용하거나 툴팁을 닫고 품목별 총량만 인식하세요.",
}


def _source_path(path, region):
    if path is None and region is None:
        raise ValueError("이미지 파일 또는 화면 영역을 지정하세요.")
    if region is not None:
        if (not isinstance(region, (list, tuple)) or len(region) != 4
                or any(type(n) is not int or abs(n) > 100000 for n in region)
                or region[2] <= 0 or region[3] <= 0):
            raise ValueError("영역은 x, y, 너비, 높이 순서이며 크기는 양수여야 합니다.")
    if path is not None:
        file = Path(path).absolute()
        if file.drive.startswith("\\\\"):
            raise ValueError("네트워크 경로 대신 로컬 이미지 파일을 선택하세요.")
        if file.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp"}:
            raise ValueError(_ERRORS[11])
        if not file.is_file() or file.stat().st_size > 64 * 1024 * 1024:
            raise ValueError("64MB 이하의 로컬 이미지 파일을 선택하세요.")
        path = str(file)
    return path


def _compact_ps_script(script: str) -> str:
    """Keep PowerShell command line comfortably below Windows CreateProcess's 32,767-char cap."""
    lines = []
    for raw in script.splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("//"):
            continue
        lines.append(s)
    return "\n".join(lines)


def _start_worker(script, request, *, interactive=False):
    if sys.platform != "win32":
        raise RuntimeError("화면 및 이미지 인식에는 Windows 10/11이 필요합니다.")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    compact = _compact_ps_script(script)
    try:
        return subprocess.Popen(
            [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", compact],
            stdin=subprocess.PIPE if interactive else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "HUNGER_OCR_INPUT": request},
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise RuntimeError("Windows PowerShell을 시작하지 못했습니다.") from exc


def recognize(*, path=None, region=None, language="auto", cancel=None,
              tooltip=False, reject_tooltip=False, icon_out=None) -> list[str]:
    """Read an image or explicitly selected (x, y, width, height) in physical pixels.

    With a path, region crops the file. Without a path, the worker captures the
    region once. Auto prefers the Korean model, then English. Call on a worker
    thread and set the optional threading.Event to cancel the running process.
    With tooltip=True, prefer a detected FHD tooltip title and its optional
    stack badge. If no tooltip is recognized, read the region as usual.
    Stock scans can set reject_tooltip=True to refuse visible tooltip panels.
    In tooltip mode an optional list receives one 75-byte signature when
    a single highlighted slot is fully visible next to the recognized title.
    """
    if cancel is not None and cancel.is_set():
        raise CancelledError()
    path = _source_path(path, region)
    lang = _LANGUAGES.get(str(language).lower())
    if lang is None:
        raise ValueError("OCR 언어는 자동, 한국어 또는 영어를 선택하세요.")
    want_icon = bool(tooltip and not reject_tooltip and icon_out is not None)
    request = json.dumps({
        "path": path, "region": region, "language": lang,
        "tooltip": bool(tooltip), "reject_tooltip": bool(reject_tooltip),
        "want_icon": want_icon,
    })
    process = _start_worker(_SCRIPT, request)
    deadline = time.monotonic() + 20
    with process:
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise CancelledError()
                if time.monotonic() >= deadline:
                    raise RuntimeError("OCR 시간이 초과되었습니다. 영역을 줄여 다시 시도하세요.")
                try:
                    output, _ = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if cancel is not None and cancel.is_set():
        raise CancelledError()
    if process.returncode:
        raise RuntimeError(_ERRORS.get(
            process.returncode, "Windows OCR 실패. 이미지, 화면 영역 및 OCR 언어 설치를 확인하세요."
        ))
    try:
        lines = json.loads(output.decode("utf-8-sig"))
        icon = None
        if want_icon and isinstance(lines, dict):
            icon, lines = lines.get("icon"), lines.get("lines")
        if isinstance(lines, list) and all(isinstance(line, str) for line in lines):
            result = [line.strip() for line in lines if line.strip()]
            if (len(result) == 1 and isinstance(icon, list) and len(icon) == 75
                    and all(type(value) is int and 0 <= value < 64 for value in icon)):
                icon_out.append(bytes(icon))
            return result
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    raise RuntimeError("Windows OCR 응답을 읽지 못했습니다.")


def recognize_boxes(*, path=None, region=None, language="auto", cancel=None) -> list[dict]:
    """Read text lines together with pixel bounding boxes {text, x, y, w, h} using WinRT OCR."""
    if cancel is not None and cancel.is_set():
        raise CancelledError()
    path = _source_path(path, region)
    lang = _LANGUAGES.get(str(language).lower())
    if lang is None:
        raise ValueError("OCR 언어는 자동, 한국어 또는 영어를 선택하세요.")
    request = json.dumps({"path": path, "region": region, "language": lang})
    process = _start_worker(_BOXES_SCRIPT, request)
    deadline = time.monotonic() + 20
    with process:
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise CancelledError()
                if time.monotonic() >= deadline:
                    raise RuntimeError("OCR 시간이 초과되었습니다.")
                try:
                    output, _ = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if cancel is not None and cancel.is_set():
        raise CancelledError()
    if process.returncode:
        raise RuntimeError(_ERRORS.get(
            process.returncode, "Windows OCR 실패. 이미지, 화면 영역 및 OCR 언어 설치를 확인하세요."
        ))
    try:
        parsed = json.loads(output.decode("utf-8-sig"))
        raw_boxes = parsed.get("boxes", []) if isinstance(parsed, dict) else []
        if isinstance(raw_boxes, dict):
            raw_boxes = [raw_boxes]
        out: list[dict] = []
        for item in raw_boxes:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            out.append({
                "text": text,
                "x": int(item.get("x", 0)),
                "y": int(item.get("y", 0)),
                "w": max(1, int(item.get("w", 1))),
                "h": max(1, int(item.get("h", 1))),
            })
        return out
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        pass
    raise RuntimeError("Windows OCR 박스 응답을 읽지 못했습니다.")


# Persistent warm in-memory WinRT OCR pipe daemon (zero temp PNG disk I/O, zero per-scan PowerShell cold spawn).
_WARM_DAEMON_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Web.Extensions
$js = [System.Web.Script.Serialization.JavaScriptSerializer]::new()
$ocr = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$bitmap = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]

$languages = $ocr::AvailableRecognizerLanguages
$engines = @{}
foreach ($tag in @('ko', 'en')) {
    $langObj = $languages | Where-Object { $_.LanguageTag.Split('-')[0] -eq $tag } | Select-Object -First 1
    if ($langObj) {
        $eng = $ocr::TryCreateFromLanguage($langObj)
        if ($eng) { $engines[$tag] = $eng }
    }
}
if ($engines.Count -eq 0) { exit 10 }

$asTaskMethod = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1).MakeGenericMethod($resultType)

$maxDim = [int]$ocr::MaxImageDimension
$inStream = [Console]::OpenStandardInput()
$br = [System.IO.BinaryReader]::new($inStream)

while ($true) {
    $hdrLenBytes = $br.ReadBytes(4)
    if ($null -eq $hdrLenBytes -or $hdrLenBytes.Length -lt 4) { break }
    $hdrLen = [BitConverter]::ToInt32($hdrLenBytes, 0)
    if ($hdrLen -le 0 -or $hdrLen -gt 65536) { break }
    $metaBytes = $br.ReadBytes($hdrLen)
    if ($null -eq $metaBytes -or $metaBytes.Length -lt $hdrLen) { break }
    $req = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString($metaBytes))
    $w = [int]$req.w
    $h = [int]$req.h
    if ($w -le 0 -or $h -le 0) {
        try {
            $warmEng = if ($engines.ContainsKey('ko')) { $engines['ko'] } else { $engines['en'] }
            $warmBuf = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer([byte[]]::new(16 * 16 * 4))
            $warmPix = $bitmap::CreateCopyFromBuffer($warmBuf, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, 16, 16, [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
            [void]$asTaskMethod.Invoke($null, @($warmEng.RecognizeAsync($warmPix))).GetAwaiter().GetResult()
            $warmPix.Dispose()
            [void]$js.Serialize('ok')
        } catch {}
        [Console]::Out.WriteLine('{"ok":true}')
        [Console]::Out.Flush()
        continue
    }
    $byteCount = $w * $h * 4
    $raw = $br.ReadBytes($byteCount)
    if ($null -eq $raw -or $raw.Length -lt $byteCount) { break }

    try {
        if ($w -gt $maxDim -or $h -gt $maxDim -or ($w * [long]$h) -gt 16777216) {
            [Console]::Out.WriteLine('{"error":"dimension_limit"}')
            [Console]::Out.Flush()
            continue
        }
        $reqLang = [string]$req.lang
        $engine = $null
        if ($reqLang -eq 'auto' -or -not $reqLang) {
            if ($engines.ContainsKey('ko')) { $engine = $engines['ko'] }
            elseif ($engines.ContainsKey('en')) { $engine = $engines['en'] }
        } else {
            if ($engines.ContainsKey($reqLang)) { $engine = $engines[$reqLang] }
            elseif ($engines.ContainsKey('ko')) { $engine = $engines['ko'] }
            elseif ($engines.ContainsKey('en')) { $engine = $engines['en'] }
        }
        if (-not $engine) {
            [Console]::Out.WriteLine('{"error":"no_engine"}')
            [Console]::Out.Flush()
            continue
        }
        $buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($raw)
        $pixels = $bitmap::CreateCopyFromBuffer(
            $buffer,
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
            $w,
            $h,
            [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore
        )
        try {
            $task = $asTaskMethod.Invoke($null, @($engine.RecognizeAsync($pixels)))
            $res = $task.GetAwaiter().GetResult()
            $sb = [System.Text.StringBuilder]::new(2048)
            if ([bool]$req.boxes) {
                [void]$sb.Append('{"boxes":[')
                $first = $true
                foreach ($line in $res.Lines) {
                    $x0 = [double]::PositiveInfinity; $y0 = [double]::PositiveInfinity
                    $x1 = [double]::NegativeInfinity; $y1 = [double]::NegativeInfinity
                    $wcnt = 0
                    foreach ($wd in $line.Words) {
                        $r = $wd.BoundingRect
                        if ($r.X -lt $x0) { $x0 = $r.X }
                        if ($r.Y -lt $y0) { $y0 = $r.Y }
                        $rx1 = $r.X + $r.Width
                        $ry1 = $r.Y + $r.Height
                        if ($rx1 -gt $x1) { $x1 = $rx1 }
                        if ($ry1 -gt $y1) { $y1 = $ry1 }
                        $wcnt++
                    }
                    if ($wcnt -eq 0 -or [double]::IsInfinity($x0)) { continue }
                    if (-not $first) { [void]$sb.Append(',') }
                    $first = $false
                    $bx = [int][Math]::Round($x0)
                    $by = [int][Math]::Round($y0)
                    $bw = [int][Math]::Max(1, [Math]::Round($x1 - $x0))
                    $bh = [int][Math]::Max(1, [Math]::Round($y1 - $y0))
                    [void]$sb.Append('{"text":').Append($js.Serialize([string]$line.Text)).Append(',"x":').Append($bx).Append(',"y":').Append($by).Append(',"w":').Append($bw).Append(',"h":').Append($bh).Append('}')
                }
                [void]$sb.Append(']}')
            } else {
                [void]$sb.Append('{"lines":[')
                $first = $true
                foreach ($line in $res.Lines) {
                    if (-not $first) { [void]$sb.Append(',') }
                    $first = $false
                    [void]$sb.Append($js.Serialize([string]$line.Text))
                }
                [void]$sb.Append(']}')
            }
            [Console]::Out.WriteLine($sb.ToString())
            [Console]::Out.Flush()
        } finally {
            $pixels.Dispose()
        }
    } catch {
        [Console]::Out.WriteLine('{"error":' + $js.Serialize([string]$_.Exception.Message) + '}')
        [Console]::Out.Flush()
    }
}
"""


class _WarmInMemoryOcrWorker:
    """Thread-safe persistent PowerShell WinRT OCR pipe worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None

    def _ensure_started_locked(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._close_locked()
        proc = _start_worker(_WARM_DAEMON_SCRIPT, "{}", interactive=True)
        # Verify readiness ping so startup cost is paid during prewarm, not during gameplay
        ping_hdr = b'{"w":0,"h":0,"lang":"ko","boxes":false}'
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(struct.pack("<I", len(ping_hdr)) + ping_hdr)
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            try:
                proc.kill()
            except OSError:
                pass
            raise RuntimeError("Windows Warm OCR 워커 초기화 실패.")
        self._proc = proc
        return proc

    def _close_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=0.5)
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def prewarm(self) -> bool:
        if sys.platform != "win32":
            return False
        with self._lock:
            try:
                self._ensure_started_locked()
                return True
            except Exception:
                self._close_locked()
                return False

    def request_bgra(
        self,
        bgra_buf,
        width: int,
        height: int,
        *,
        language: str = "ko",
        want_boxes: bool = False,
        cancel=None,
    ) -> dict:
        if cancel is not None and cancel.is_set():
            raise CancelledError()
        lang = _LANGUAGES.get(str(language).lower())
        if lang is None:
            raise ValueError("OCR 언어는 자동, 한국어 또는 영어를 선택하세요.")
        hdr = json.dumps(
            {"w": int(width), "h": int(height), "lang": lang, "boxes": bool(want_boxes)},
            separators=(",", ":"),
        ).encode("utf-8")
        prefix = struct.pack("<I", len(hdr)) + hdr

        with self._lock:
            if cancel is not None and cancel.is_set():
                raise CancelledError()
            last_err: Exception | None = None
            for _attempt in range(2):
                try:
                    proc = self._ensure_started_locked()
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(prefix)
                    proc.stdin.write(bgra_buf)
                    proc.stdin.flush()
                    raw_line = proc.stdout.readline()
                    if not raw_line:
                        raise RuntimeError("Warm OCR 파이프가 예기치 않게 종료되었습니다.")
                    parsed = json.loads(raw_line.decode("utf-8-sig"))
                    if not isinstance(parsed, dict):
                        raise RuntimeError("Warm OCR 응답 형식 오류.")
                    if "error" in parsed and parsed["error"]:
                        raise RuntimeError(f"Warm OCR 오류: {parsed['error']}")
                    if cancel is not None and cancel.is_set():
                        raise CancelledError()
                    return parsed
                except CancelledError:
                    raise
                except Exception as exc:
                    last_err = exc
                    self._close_locked()
            raise RuntimeError(f"Warm OCR 실행 실패: {last_err}")


SHARED_WARM_OCR = _WarmInMemoryOcrWorker()
atexit.register(SHARED_WARM_OCR.close)
_PREWARM_STARTED = False
_PREWARM_LOCK = threading.Lock()


def prewarm_ocr_async() -> None:
    """Pre-spawn the persistent WinRT OCR pipe worker on a daemon thread so the first '[' scan is instant."""
    global _PREWARM_STARTED
    if sys.platform != "win32":
        return
    with _PREWARM_LOCK:
        if _PREWARM_STARTED:
            return
        _PREWARM_STARTED = True
    threading.Thread(target=SHARED_WARM_OCR.prewarm, name="WarmWinRtOcrPrewarm", daemon=True).start()


def recognize_bgr_warm(
    bgr_or_gray,
    *,
    language: str = "ko",
    want_boxes: bool = False,
    cancel=None,
) -> list:
    """Run in-memory WinRT OCR directly on a NumPy BGR/BGRA/Gray array via SHARED_WARM_OCR (zero disk I/O)."""
    import numpy as np

    if cancel is not None and cancel.is_set():
        raise CancelledError()
    if bgr_or_gray is None or getattr(bgr_or_gray, "size", 0) == 0:
        return []
    arr = np.asarray(bgr_or_gray, dtype=np.uint8)
    # Match legacy win_ocr._SCRIPT behavior: 2x bilinear enlargement for small line crops (w * h <= 524288)
    if not want_boxes and arr.ndim in (2, 3):
        ah, aw = int(arr.shape[0]), int(arr.shape[1])
        if 0 < (aw * ah) <= 524288 and (2 * aw) <= 4096 and (2 * ah) <= 4096:
            from PIL import Image

            arr = np.asarray(
                Image.fromarray(arr).resize((2 * aw, 2 * ah), Image.Resampling.BILINEAR),
                dtype=np.uint8,
            )
    if arr.ndim == 2:
        h, w = arr.shape
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[..., 0] = arr
        bgra[..., 1] = arr
        bgra[..., 2] = arr
        bgra[..., 3] = 255
    elif arr.ndim == 3 and arr.shape[2] == 3:
        h, w = arr.shape[:2]
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[..., :3] = arr
        bgra[..., 3] = 255
    elif arr.ndim == 3 and arr.shape[2] == 4:
        h, w = arr.shape[:2]
        bgra = np.ascontiguousarray(arr, dtype=np.uint8)
    else:
        raise ValueError(f"지원하지 않는 이미지 배열 shape: {arr.shape}")

    if w <= 0 or h <= 0:
        return []

    parsed = SHARED_WARM_OCR.request_bgra(
        memoryview(bgra),
        w,
        h,
        language=language,
        want_boxes=want_boxes,
        cancel=cancel,
    )
    if want_boxes:
        raw_boxes = parsed.get("boxes") or []
        if isinstance(raw_boxes, dict):
            raw_boxes = [raw_boxes]
        out_boxes: list[dict] = []
        for item in raw_boxes:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            out_boxes.append({
                "text": text,
                "x": int(item.get("x", 0)),
                "y": int(item.get("y", 0)),
                "w": max(1, int(item.get("w", 1))),
                "h": max(1, int(item.get("h", 1))),
            })
        return out_boxes

    raw_lines = parsed.get("lines") or []
    if isinstance(raw_lines, str):
        raw_lines = [raw_lines]
    return [str(ln).strip() for ln in raw_lines if str(ln).strip()]
