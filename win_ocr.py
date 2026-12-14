"""One-shot Windows OCR. Pixels stay in a short-lived local worker's memory."""

from concurrent.futures import CancelledError
import json
import os
from pathlib import Path
import subprocess
import sys
import time


# Windows PowerShell 5.1 exposes WinRT without Python packages. Keep the script
# constant. Paths, coordinates and settings are data, never PowerShell syntax.
_SCRIPT = r"""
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

$region = $inputData.region
if ($inputData.path) {
    $file = [Drawing.Image]::FromFile($inputData.path)
    $formats = @([Drawing.Imaging.ImageFormat]::Png.Guid,
                 [Drawing.Imaging.ImageFormat]::Jpeg.Guid,
                 [Drawing.Imaging.ImageFormat]::Bmp.Guid)
    if ($file.RawFormat.Guid -notin $formats) { exit 11 }
    $bounds = [Drawing.Rectangle]::new(0, 0, $file.Width, $file.Height)
    if ($bounds.Width * [long]$bounds.Height -gt 33554432) { exit 12 }
} else {
    # Physical coordinates across monitors, including displays left of the primary.
    Add-Type -Name Dpi -Namespace Hunger -MemberDefinition '
        [System.Runtime.InteropServices.DllImport("user32.dll")]
        public static extern System.IntPtr SetThreadDpiAwarenessContext(System.IntPtr value);'
    [void][Hunger.Dpi]::SetThreadDpiAwarenessContext([IntPtr](-4))
    Add-Type -AssemblyName System.Windows.Forms
    $bounds = [Windows.Forms.SystemInformation]::VirtualScreen
}
if ($region) {
    $rect = [Drawing.Rectangle]::new($region[0], $region[1], $region[2], $region[3])
    if (-not $bounds.Contains($rect)) { exit 13 }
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
$format = [Drawing.Imaging.PixelFormat]::Format32bppRgb
$image = [Drawing.Bitmap]::new($w, $h, $format)
$graphics = [Drawing.Graphics]::FromImage($image)
try {
    if ($file) {
        $graphics.DrawImage($file, [Drawing.Rectangle]::new(0, 0, $w, $h),
                            $rect, [Drawing.GraphicsUnit]::Pixel)
    } else {
        $graphics.CopyFromScreen($rect.Location, [Drawing.Point]::Empty, $rect.Size)
    }
} finally {
    $graphics.Dispose()
    if ($file) { $file.Dispose() }
}

# Small labels benefit from enlargement. Leave large inventories at native size.
if ($w * $h -le 524288 -and 2*$w -le $limit -and 2*$h -le $limit) {
    $w *= 2
    $h *= 2
    $scaled = [Drawing.Bitmap]::new($image, $w, $h)
    $image.Dispose()
    $image = $scaled
}
$area = [Drawing.Rectangle]::new(0, 0, $w, $h)
$bits = $image.LockBits($area, [Drawing.Imaging.ImageLockMode]::ReadOnly, $format)
try {
    $bytes = [byte[]]::new($w * $h * 4)
    [Runtime.InteropServices.Marshal]::Copy($bits.Scan0, $bytes, 0, $bytes.Length)
} finally {
    $image.UnlockBits($bits)
    $image.Dispose()
}
$buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes)
$pixels = $bitmap::CreateCopyFromBuffer($buffer, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                                       $w, $h, [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
try {
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($engine.RecognizeAsync($pixels)))
    $result = $task.GetAwaiter().GetResult()
    $lines = @($result.Lines | ForEach-Object { $_.Text })
    [Console]::WriteLine((ConvertTo-Json -InputObject $lines -Compress))
} finally {
    $pixels.Dispose()
}
"""

_LANGUAGES = {"auto": "auto", "ko": "ko", "ko-kr": "ko", "en": "en", "en-us": "en"}
_ERRORS = {
    10: "선택한 OCR 언어를 찾지 못했습니다. Windows 언어 설정에서 문자 인식 기능을 확인하세요.",
    11: "PNG, JPEG, BMP 이미지만 읽을 수 있습니다.",
    12: "이미지가 너무 큽니다. 인식할 부분만 잘라서 시도하세요.",
    13: "선택 영역이 이미지 또는 화면 범위를 벗어났습니다.",
}


def recognize(*, path=None, region=None, language="auto", cancel=None) -> list[str]:
    """Read an image or explicitly selected (x, y, width, height) in physical pixels.

    With a path, region crops the file. Without a path, the worker captures the
    region once. Auto prefers the Korean model, then English. Call on a worker
    thread and set the optional threading.Event to cancel the running process.
    """
    if cancel is not None and cancel.is_set():
        raise CancelledError()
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
    lang = _LANGUAGES.get(str(language).lower())
    if lang is None:
        raise ValueError("OCR 언어는 자동, 한국어 또는 영어를 선택하세요.")
    if sys.platform != "win32":
        raise RuntimeError("화면 및 이미지 인식에는 Windows 10/11이 필요합니다.")

    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    request = json.dumps({"path": path, "region": region, "language": lang})
    try:
        process = subprocess.Popen(
            [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "HUNGER_OCR_INPUT": request},
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise RuntimeError("Windows PowerShell을 시작하지 못했습니다.") from exc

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
        if isinstance(lines, list) and all(isinstance(line, str) for line in lines):
            return [line.strip() for line in lines if line.strip()]
    except (UnicodeDecodeError, json.JSONDecodeError):
        pass
    raise RuntimeError("Windows OCR 응답을 읽지 못했습니다.")
