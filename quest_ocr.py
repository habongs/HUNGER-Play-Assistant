"""Scale-adaptive Journal (일지) & Field Right-Side Tracker (우측 추적기) OCR integration.

Design rules:
- Event-driven / one-shot only; zero per-frame polling or background capture.
- Anchor & relative-region based (no hardcoded pixel coordinates or hardcoded OCR typo maps).
- Korean Hangul Jamo similarity + giver + objective-item multi-signal disambiguation;
  ambiguous observations return ranked candidates for user confirmation.
- Separates total required qty, already submitted qty, game progress, confirmed stash, and bag.
  Never fills unknown quantities with 0 or 1.
- Never auto-completes a quest from a faint strikethrough or because it is hidden/unpinned.
- Never auto-overwrites manual confirmations, completed states, or conflicting quantities;
  produces reviewable before/after proposals backed by undoable HA_QuestChangeLog batches.
"""

from __future__ import annotations

from concurrent.futures import CancelledError
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import uuid

from core.canonical_dictionary import (
    rejoin_wrapped_bilingual_lines,
    split_bilingual_smart,
)
from locres import norm
from planner import UNSET
from quest_chain_seed import (
    CHAIN_BY_QID,
    get_strict_ancestors,
    load_quest_chain_meta_db,
    load_quest_prereq_graph_db,
)
from quest_names import PATCH_KO_TITLE_ALIASES, QuestNames
from recommendation import ACTIVE_QUEST_STATUSES, parse_quest_tag

from core import vision_ops as cv2

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    cv2 = None
    np = None
    HAS_CV2 = False


# Known NPC bilingual canonical name groups (game lore NPCs, not OCR typos).
NPC_SYNONYMS: tuple[tuple[str, ...], ...] = (
    ("eloise", "엘로이즈", "엘루아즈"),
    ("louis", "루이"),
    ("piro", "피로"),
    ("reynauld", "레이노", "레노"),
    ("mr sweet", "mrsweet", "미스터 스위트", "스위트 씨", "스위트씨"),
)

_NPC_CANON: dict[str, str] = {}
for group in NPC_SYNONYMS:
    canon = group[0]
    for alias in group:
        _NPC_CANON[norm(alias).replace(" ", "")] = canon

# Hangul Jamo decomposition for general typo/OCR resilience without hardcoding misreads.
_CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNGSEONG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONGSEONG = ("", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ",
              "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ")

_QTY_RE = re.compile(r"(\d+)\s*개")
_PROGRESS_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_NARRATIVE_RE = re.compile(r"(부탁했다|권했다|찾아야\s*한다|모으면|원재료를|야영지를|말했다|보았다|전했다|추적기에\s*고정|고정\s*해제)")
_OBJECTIVE_VERB_RE = re.compile(r"(찾으세요|구하세요|수집|제출|전달|처치|가져|획득|방문|확인|탐색|사용|대화|찾으세|차으세|짯은세)")
_REWARD_HEADER_RE = re.compile(r"(보상|경험치|평판|전리품|난이도)")
_GARBLED_QTY_RE = re.compile(
    r"(?:[,『』\[\]\|/\\`~]|[^\s\d가-힣])\s*\d*\s*(?:개|가|비|피|패|唱|를)|(?:[^\d\s](?:개|가)|비|피|패)를\s*(?:찾|구|차)"
)


def to_jamo(text: str) -> str:
    """Decompose Hangul syllables into Jamo letters for general fuzzy comparison."""
    out: list[str] = []
    for ch in norm(text).replace(" ", ""):
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            idx = code - 0xAC00
            out.append(_CHOSEONG[idx // 588])
            out.append(_JUNGSEONG[(idx % 588) // 28])
            jong = _JONGSEONG[idx % 28]
            if jong:
                out.append(jong)
        elif 0x4E00 <= code <= 0x9FFF:
            # Skip stray CJK Hanja glyphs misread from decorative HUD icons beside Korean text.
            continue
        elif ch.isalnum():
            out.append(ch)
    return "".join(out)


def jamo_similarity(a: str, b: str) -> float:
    ja, jb = to_jamo(a), to_jamo(b)
    if not ja or not jb:
        return 0.0
    if ja == jb:
        return 1.0
    return SequenceMatcher(None, ja, jb).ratio()


def canonical_giver(text: str) -> str:
    """Resolve Korean/English NPC name to a canonical key using general fuzzy match."""
    compact = norm(text).replace(" ", "")
    if not compact:
        return ""
    if compact in _NPC_CANON:
        return _NPC_CANON[compact]
    # Subsequence / fuzzy match for spaced uppercase OCR (e.g. 'M R S W T', 'L I S', 'P I R 0', 'LOIIIS', 'RE YNA IILD')
    cleaned = compact.replace("0", "o").replace("1", "i").replace("|", "i").replace("이", "oi")
    if cleaned in _NPC_CANON:
        return _NPC_CANON[cleaned]
    cleaned_u = cleaned.replace("ii", "u").replace("ll", "u")
    if cleaned_u in _NPC_CANON:
        return _NPC_CANON[cleaned_u]
    best_canon = ""
    best_score = 0.0
    for cand_str in (cleaned, cleaned_u):
        for alias, canon in _NPC_CANON.items():
            score = SequenceMatcher(None, cand_str, alias).ratio()
            # Bonus if all observed characters appear in order inside alias (handles dropped OCR letters)
            if len(cand_str) >= 3:
                it = iter(alias)
                if all(ch in it for ch in cand_str):
                    score = max(score, 0.55 + 0.35 * (len(cand_str) / max(1, len(alias))))
            if score > best_score:
                best_score = score
                best_canon = canon
    return best_canon if best_score >= 0.62 else ""


@dataclass(frozen=True)
class ObservedObjective:
    raw_text: str
    item_hint: str
    required_qty: int | None          # Total required count (e.g. '5개를 찾으세요' -> 5). None = unknown!
    game_progress_qty: int | None     # Observed 'X/Y' progress if shown on screen.
    strikethrough: bool = False       # True if dimmed + horizontal strike detected (never auto-completes quest).
    qty_uncertain: bool = False       # True if a quantity slot looked corrupted/garbled in OCR.
    condition_type: str = "collect"   # 'collect' | 'submit' | 'hold' | 'interact'


@dataclass(frozen=True)
class ObservedQuest:
    source: str                       # 'journal_ocr' | 'tracker_ocr'
    title_raw: str
    giver_raw: str = ""
    selected: bool = False
    pinned: bool = False
    objectives: tuple[ObservedObjective, ...] = ()
    observed_tab: str = "active"      # 'active' | 'completed' (Journal tab detection)


@dataclass(frozen=True)
class QuestCandidate:
    quest_id: str
    display_title: str
    giver: str
    score: float
    title_score: float
    giver_matched: bool
    objective_hits: int
    evidence: str


@dataclass(frozen=True)
class MatchedQuestObservation:
    observed: ObservedQuest
    matched_quest_id: str | None
    confidence: str                   # 'confirmed' | 'ambiguous' | 'unmatched'
    candidates: tuple[QuestCandidate, ...]
    evidence: str


@dataclass(frozen=True)
class SyncChange:
    entity_type: str                  # 'quest' | 'objective'
    quest_id: str
    objective_id: str | None
    item_id: str | None
    label: str
    before_summary: str
    after_summary: str
    action: str                       # 'update' | 'clear_conflict' | 'flag_conflict' | 'skip_protected' | 'needs_choice'
    evidence: str
    proposed_status: str | None = None
    proposed_required_qty: int | None = None
    proposed_game_progress: int | None = None
    conflict_detail: str = ""
    candidates: tuple[QuestCandidate, ...] = ()


@dataclass(frozen=True)
class QuestSyncProposal:
    profile_id: int
    source: str
    screen_type: str
    observations: tuple[MatchedQuestObservation, ...]
    changes: tuple[SyncChange, ...]
    warnings: tuple[str, ...] = ()
    profile_epoch: int = 0
    before_snapshots: tuple[tuple[str, str, str | None], ...] = ()


def parse_objective_line(line: str, *, strikethrough: bool = False) -> ObservedObjective:
    """Parse one Korean/English objective text line without guessing unknown numbers."""
    text = " ".join((line or "").split())
    # Strip leading diamond/bullet symbols OCR produces for ◈
    text = re.sub(r"^[◈◆◇十•·\-\+\*\.\s]+", "", text).strip()

    req_qty: int | None = None
    game_prog: int | None = None
    qty_uncertain = False

    m_prog = _PROGRESS_RE.search(text)
    if m_prog:
        game_prog = int(m_prog.group(1))
        req_qty = int(m_prog.group(2))
    else:
        m_qty = _QTY_RE.search(text)
        if m_qty:
            parsed_n = int(m_qty.group(1))
            if parsed_n > 0:
                req_qty = parsed_n
            else:
                # 0개 in an objective line is an OCR digit clip (e.g. '10개' -> '0개'); never treat as 0!
                qty_uncertain = True
        elif (
            "개를" in text
            or "개 " in text
            or _GARBLED_QTY_RE.search(text)
        ):
            # A quantity token was present, but the digit was garbled (e.g. ',개를', ',7唱', '피를').
            qty_uncertain = True

    cond = "collect"
    if any(k in text for k in ("제출", "전달", "건네", "에게 줄")):
        cond = "submit"
    elif any(k in text for k in ("보유", "소지", "지니")):
        cond = "hold"
    elif not _OBJECTIVE_VERB_RE.search(text) and req_qty is None:
        cond = "interact"

    # Extract probable item name fragment by removing giver prefix and trailing verb
    hint = re.sub(r"^[가-힣A-Za-z\s]{1,14}(?:를|을)\s*위해\s*", "", text)
    hint = re.sub(r"^[가-힣A-Za-z\s\.]{1,16}에게\s*줄\s*", "", hint)
    hint = re.sub(r"\s*(\d+\s*/\s*\d+|\d+\s*개|[^\s]{1,3}개|[^\s\d가-힣]\s*가)(?:를|을)?\s*(?:찾으세요|구하세요|수집.*|제출.*)?\.?$", "", hint)
    hint = re.sub(r"(?:를|을)\s*(?:찾으세요|구하세요|수집하세요|제출하세요)\.?$", "", hint)
    hint = hint.strip(" .·•")

    return ObservedObjective(
        raw_text=text,
        item_hint=hint,
        required_qty=req_qty,
        game_progress_qty=game_prog,
        strikethrough=strikethrough,
        qty_uncertain=qty_uncertain,
        condition_type=cond,
    )


_BATCH_OCR_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $type) {
  $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $t.Wait() | Out-Null
  return $t.Result
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
while ($null -ne ($line = [Console]::In.ReadLine())) {
  if ($line -eq '__EXIT__') { break }
  try {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($line)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
      $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      try {
        $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $texts = @($res.Lines | ForEach-Object { $_.Text })
      } finally { $bmp.Dispose() }
    } finally { $stream.Dispose() }
    [Console]::Out.WriteLine((ConvertTo-Json -Compress -InputObject $texts))
  } catch {
    [Console]::Out.WriteLine('[]')
  }
  [Console]::Out.Flush()
}
"""

_OCR_TLS = threading.local()


class _QuestOcrBatch:
    """Single-process persistent Windows WinRT OCR worker for one Journal/Tracker scan (~10x faster)."""

    def __init__(self, cancel=None):
        self.cancel = cancel
        self.proc: subprocess.Popen | None = None
        self._prev = None

    def __enter__(self):
        self._prev = getattr(_OCR_TLS, "batch", None)
        # SHARED_WARM_OCR handles all win32 crops in memory without spawning a separate PowerShell process per F5!
        return self

    def read_path(self, path: Path) -> list[str] | None:
        if self.proc is None or self.proc.poll() is not None:
            return None
        if self.cancel is not None and self.cancel.is_set():
            self.close()
            raise CancelledError("취소됨")
        assert self.proc.stdin is not None and self.proc.stdout is not None
        try:
            self.proc.stdin.write(str(path) + "\n")
            self.proc.stdin.flush()
            out_line = self.proc.stdout.readline()
            if not out_line:
                return None
            data = json.loads(out_line)
            if isinstance(data, list):
                return [str(x) for x in data if str(x).strip()]
            if isinstance(data, str) and data.strip():
                return [data.strip()]
            return []
        except CancelledError:
            raise
        except Exception:
            self.close()
            return None

    def close(self) -> None:
        p, self.proc = self.proc, None
        if p is not None:
            try:
                if p.stdin:
                    p.stdin.write("__EXIT__\n")
                    p.stdin.flush()
            except Exception:
                pass
            try:
                p.wait(timeout=0.8)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
            for pipe in (p.stdin, p.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass

    def __exit__(self, *_exc):
        if getattr(_OCR_TLS, "batch", None) is self:
            _OCR_TLS.batch = self._prev
        self.close()
        return False


def _ocr_bgr_crop(bgr_crop, *, scale: int = 3, invert_light_text: bool = False, cancel=None) -> list[str]:
    """Run Windows OCR on an in-memory BGR crop via warm in-memory WinRT OCR (zero temp PNG disk I/O)."""
    from win_ocr import recognize, recognize_bgr_warm

    if bgr_crop is None or bgr_crop.size == 0:
        return []
    img = bgr_crop
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if invert_light_text:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        p10 = float(np.percentile(gray, 10))
        p99 = max(p10 + 40.0, float(np.percentile(gray, 99.5)))
        inv = np.clip(255.0 - (gray.astype(np.float32) - p10) * (235.0 / (p99 - p10)), 0, 255).astype(np.uint8)
        img = np.repeat(inv[:, :, None], 3, axis=2) if bgr_crop.ndim == 3 else inv
    border_val = tuple(int(v) for v in np.median(img[0], axis=0)) if img.ndim == 3 else int(np.median(img[0]))
    img = cv2.copyMakeBorder(img, 10, 10, 14, 14, cv2.BORDER_CONSTANT, value=border_val)
    if sys.platform == "win32":
        try:
            return list(recognize_bgr_warm(img, language="ko", want_boxes=False, cancel=cancel))
        except CancelledError:
            raise
        except Exception:
            pass
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return []
        tmp_path.write_bytes(buf.tobytes())
        batch = getattr(_OCR_TLS, "batch", None)
        if batch is not None:
            res = batch.read_path(tmp_path)
            if res is not None:
                return res
        return recognize(path=tmp_path, language="ko", cancel=cancel)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _find_parchment_box(bgr) -> tuple[int, int, int, int] | None:
    """Detect the central bright parchment journal page using relative tone/brightness."""
    h, w = bgr.shape[:2]
    # Parchment occupies central horizontal band (~28%..72% width) and has high luminance + warm tint.
    x0, x1 = int(w * 0.28), int(w * 0.72)
    y0, y1 = int(h * 0.10), int(h * 0.92)
    roi = bgr[y0:y1, x0:x1]
    b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    mask = ((r.astype(np.int16) > 135) & (g.astype(np.int16) > 125) & (b.astype(np.int16) > 105)
            & (r.astype(np.int16) >= b.astype(np.int16) - 10))
    col_frac = mask.mean(axis=0)
    row_frac = mask.mean(axis=1)
    xs = np.where(col_frac > 0.35)[0]
    ys = np.where(row_frac > 0.35)[0]
    if len(xs) < w * 0.18 or len(ys) < h * 0.30:
        return None
    return (x0 + int(xs[0]), y0 + int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1))


def _segment_journal_left_cards(bgr, left_right_x: int) -> list[tuple[int, int, int, int, bool]]:
    """Detect stacked quest cards in the left journal column and identify the highlighted active card."""
    h, w = bgr.shape[:2]
    x0 = max(0, int(w * 0.035))
    x1 = min(left_right_x - int(w * 0.02), int(w * 0.285))
    y0 = int(h * 0.145)
    y1 = int(h * 0.88)
    if x1 <= x0 + 40 or y1 <= y0 + 40:
        return []

    gray = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    # Text strokes inside each card reach max intensity > 105 even when card fill is dark (~10-15).
    row_max = gray.max(axis=1)
    bright_rows = np.where(row_max >= 105)[0]
    if len(bright_rows) == 0:
        return []

    # Group contiguous text rows belonging to the same card (giver + title are ~10-20px apart;
    # consecutive cards are separated by >= 32px of dark background/borders).
    card_gap = max(26, int(round(h * 0.030)))
    clusters: list[tuple[int, int]] = []
    start = int(bright_rows[0])
    prev = start
    for r in bright_rows[1:]:
        ri = int(r)
        if ri - prev > card_gap:
            clusters.append((start, prev))
            start = ri
        prev = ri
    clusters.append((start, prev))

    pad_y = max(10, int(round(h * 0.012)))
    cards: list[tuple[int, int, int, int, float]] = []
    for c0, c1 in clusters:
        if c1 - c0 < 12:
            continue
        cy0 = max(0, c0 - pad_y)
        cy1 = min(y1 - y0, c1 + pad_y)
        patch = gray[cy0:cy1, int(gray.shape[1] * 0.08):int(gray.shape[1] * 0.90)]
        # Selected card has bright grey fill (~35-45 mean) vs dark unselected cards (~9-15 mean).
        mean_lum = float(patch.mean()) if patch.size else 0.0
        cards.append((x0, y0 + cy0, x1 - x0, cy1 - cy0, mean_lum))

    if not cards:
        return []
    means = [c[4] for c in cards]
    median_lum = float(np.median(means))
    max_lum = max(means)
    has_highlight = (max_lum - median_lum) >= 12.0 or (len(cards) == 1 and max_lum >= 30.0)
    return [
        (x, y, cw, ch, bool(has_highlight and abs(lum - max_lum) <= 5.0))
        for x, y, cw, ch, lum in cards
    ]


def _extract_parchment_objectives(bgr, parch_rect: tuple[int, int, int, int], cancel=None) -> tuple[str, list[ObservedObjective]]:
    """Read center journal title and ONLY diamond-prefixed objective rows (excluding narrative body)."""
    px, py, pw, ph = parch_rect
    page = bgr[py:py + ph, px:px + pw]
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)

    # Dark ink pixels on bright parchment
    ink = gray < 115
    row_ink = ink[:, int(pw * 0.08):int(pw * 0.92)].sum(axis=1)

    # Segment horizontal text line bands on parchment
    bands: list[tuple[int, int]] = []
    in_band = False
    b0 = 0
    for r in range(len(row_ink)):
        if row_ink[r] >= max(6, int(pw * 0.01)):
            if not in_band:
                b0 = r
                in_band = True
        elif in_band:
            if r - b0 >= 8:
                bands.append((b0, r))
            in_band = False
    if in_band and len(row_ink) - b0 >= 8:
        bands.append((b0, len(row_ink)))

    if not bands:
        return "", []

    # Title anchor is the first prominent centered text band in top 25% of parchment
    title_band = None
    obj_start_idx = 0
    for idx, (r0, r1) in enumerate(bands):
        if r0 > int(ph * 0.28):
            break
        if r1 - r0 >= max(14, int(ph * 0.02)):
            title_band = (r0, r1)
            obj_start_idx = idx + 1
            break

    title_text = ""
    if title_band is not None:
        r0, r1 = title_band
        pad = max(6, int((r1 - r0) * 0.4))
        crop = page[max(0, r0 - pad):min(ph, r1 + pad), int(pw * 0.06):int(pw * 0.94)]
        tlines = _ocr_bgr_crop(crop, scale=3, invert_light_text=False, cancel=cancel)
        title_text = " ".join(tlines).strip()

    # After title anchor, inspect subsequent bands until a vertical paragraph gap or narrative sentence appears.
    objectives: list[ObservedObjective] = []
    prev_bottom = title_band[1] if title_band else 0
    for idx in range(obj_start_idx, len(bands)):
        r0, r1 = bands[idx]
        # Stop if well below upper 55% of parchment (bottom area is narrative/buttons)
        if r0 > int(ph * 0.62):
            break
        # Check for diamond bullet ◈ near the left margin of this line (compact dark marker before text gap)
        band_ink = ink[max(0, r0 - 2):min(ph, r1 + 2), int(pw * 0.06):int(pw * 0.22)]
        has_left_bullet = False
        if band_ink.size > 0:
            col_sums = band_ink.sum(axis=0)
            nz = np.where(col_sums >= 2)[0]
            if len(nz) >= 3:
                # Look for a small separated bullet cluster followed by a clear gap before text
                gaps = np.where(np.diff(nz) >= max(4, int(pw * 0.008)))[0]
                if len(gaps) > 0:
                    bullet_w = int(nz[gaps[0]] - nz[0] + 1)
                    if 4 <= bullet_w <= max(24, int(pw * 0.045)):
                        has_left_bullet = True

        # If we already collected objectives and hit a larger gap + non-bullet band, narrative started!
        if objectives and not has_left_bullet and (r0 - prev_bottom) > max(18, int(ph * 0.025)):
            break

        pad = max(5, int((r1 - r0) * 0.35))
        crop = page[max(0, r0 - pad):min(ph, r1 + pad), int(pw * 0.06):int(pw * 0.95)]
        lines = _ocr_bgr_crop(crop, scale=3, invert_light_text=False, cancel=cancel)
        line_text = " ".join(lines).strip()
        if not line_text:
            prev_bottom = r1
            continue
        # Stop before narrative body paragraphs or buttons ('추적기에 고정')
        if _NARRATIVE_RE.search(line_text):
            break
        if not has_left_bullet and not _OBJECTIVE_VERB_RE.search(line_text) and not _QTY_RE.search(line_text):
            if objectives:
                break
            prev_bottom = r1
            continue
        # Require diamond bullet (or leading bullet glyph) once objectives started so narrative mentioning items is excluded
        has_ocr_bullet = bool(re.match(r"^[◈◆◇十•·\-\+\*]", line_text))
        if objectives and not has_left_bullet and not has_ocr_bullet:
            break

        obj = parse_objective_line(line_text)
        # If quantity slot looked garbled (e.g. '5' misread on parchment), retry with tighter 4x binary crop!
        if obj.qty_uncertain or (obj.required_qty is None and "개" in line_text):
            lines_4x = _ocr_bgr_crop(crop, scale=4, invert_light_text=False, cancel=cancel)
            alt_text = " ".join(lines_4x).strip()
            alt_obj = parse_objective_line(alt_text)
            if alt_obj.required_qty is not None:
                obj = alt_obj
            else:
                # Keep qty_uncertain=True and required_qty=None (never invent 0 or 1!)
                obj = ObservedObjective(
                    raw_text=obj.raw_text,
                    item_hint=obj.item_hint,
                    required_qty=None,
                    game_progress_qty=obj.game_progress_qty,
                    strikethrough=False,
                    qty_uncertain=True,
                    condition_type=obj.condition_type,
                )
        objectives.append(obj)
        prev_bottom = r1

    return title_text, objectives


def _extract_journal_right_giver(bgr, parch_rect: tuple[int, int, int, int], cancel=None) -> str:
    """Read ONLY the giver ('의뢰인') from the right detail panel, strictly excluding timers & rewards."""
    h, w = bgr.shape[:2]
    rx0 = min(w - 1, parch_rect[0] + parch_rect[2] + int(w * 0.01))
    rx1 = int(w * 0.98)
    ry0 = int(h * 0.10)
    ry1 = int(h * 0.44)  # Upper detail block ('상세 정보' -> '남은 시간'/'시간제한 유형'/'난이도'/'의뢰인'), above '보상'
    if rx1 <= rx0 + 40 or ry1 <= ry0 + 40:
        return ""
    crop = bgr[ry0:ry1, rx0:rx1]
    lines = _ocr_bgr_crop(crop, scale=2, invert_light_text=True, cancel=cancel)
    if not lines:
        lines = _ocr_bgr_crop(crop, scale=2, invert_light_text=False, cancel=cancel)
    _non_giver_tokens = {"보통", "쉬움", "어려움", "• 보통", "일일", "주간", "월간", "상세 정보", "남은 시간", "시간제한 유형"}
    _timer_re = re.compile(r"\b\d{1,2}\s*[hHmMsS]\b")
    clean_lines: list[str] = []
    for ln in lines:
        if "보상" in ln or "경험치" in ln or "평판" in ln:
            break
        clean_lines.append(ln.strip())
    # 1. Prefer any line after/around '의뢰인' that resolves to a known NPC giver (handles 2-column OCR order)
    for ln in clean_lines:
        cand = ln.split("의뢰인", 1)[-1].strip(" :·•") if "의뢰인" in ln else ln.strip(" •·:")
        if cand and not _timer_re.search(cand) and canonical_giver(cand):
            return cand
    # 2. Fallback: non-header, non-timer token after '의뢰인'
    for idx, ln in enumerate(clean_lines):
        if "의뢰인" in ln:
            tail = ln.split("의뢰인", 1)[-1].strip(" :·•")
            if tail and not _timer_re.search(tail) and tail not in _non_giver_tokens:
                return tail
            for nxt in clean_lines[idx + 1:]:
                nt = nxt.strip(" •·:")
                if nt and not _REWARD_HEADER_RE.search(nt) and not _timer_re.search(nt) and nt not in _non_giver_tokens:
                    return nt
    return ""


def _detect_journal_tab(bgr, parch: tuple[int, int, int, int], *, cancel=None) -> str:
    """Distinguish Journal '[!]' (진행 중인 퀘스트) vs '[✓]' (완료한 퀘스트) tab relative to parchment."""
    h, w = bgr.shape[:2]
    px, py, _pw, _ph = parch
    hx0 = int(w * 0.02)
    hx1 = max(hx0 + 40, px - int(w * 0.03))
    hy0 = max(0, py - int(h * 0.045))
    hy1 = min(h, py + int(h * 0.015))
    if hy1 - hy0 < 12 or hx1 - hx0 < 40:
        return "active"
    strip = bgr[hy0:hy1, hx0:hx1]
    try:
        lines = _ocr_bgr_crop(strip, scale=2, cancel=cancel)
    except Exception:
        lines = []
    joined = norm(" ".join(lines))
    if any(tok in joined for tok in ("완료", "completed", "finished")):
        return "completed"
    if any(tok in joined for tok in ("진행", "active", "ongoing")):
        return "active"
    # Fallback: compare brightness of left [!] toggle vs right [✓] toggle on the right end of header strip
    sw = strip.shape[1]
    right_part = cv2.cvtColor(strip[:, int(sw * 0.68):], cv2.COLOR_BGR2GRAY)
    rw = right_part.shape[1]
    if rw >= 24:
        mid = rw // 2
        left_hi = float(np.percentile(right_part[:, :mid], 90))
        right_hi = float(np.percentile(right_part[:, mid:], 90))
        if right_hi - left_hi >= 35.0:
            return "completed"
    return "active"


def read_journal_bgr(bgr, cancel=None) -> tuple[str, list[ObservedQuest]]:
    """Read a full Journal ('일지') BGR frame in memory using anchor & relative regions."""
    if not HAS_CV2:
        raise RuntimeError("일지 화면 구조 분석에는 OpenCV(cv2)가 필요합니다.")
    if bgr is None or getattr(bgr, "size", 0) == 0:
        raise ValueError("이미지를 열지 못했습니다.")
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")

    parch = _find_parchment_box(bgr)
    if parch is None:
        return "not_journal", []

    cards = _segment_journal_left_cards(bgr, parch[0])
    with _QuestOcrBatch(cancel=cancel):
        journal_tab = _detect_journal_tab(bgr, parch, cancel=cancel)
        center_title, center_objs = _extract_parchment_objectives(bgr, parch, cancel=cancel)
        right_giver = _extract_journal_right_giver(bgr, parch, cancel=cancel)

        observed: list[ObservedQuest] = []
        selected_bound = False

        def _parse_card_lines(clines: list[str]) -> tuple[str, str]:
            clines = rejoin_wrapped_bilingual_lines(clines)
            gr = ""
            tr = ""
            if len(clines) >= 2:
                gr = clines[0].strip()
                tr = " ".join(clines[1:]).strip()
            elif len(clines) == 1:
                tr = clines[0].strip()
            if tr and not canonical_giver(gr):
                m_mix = re.match(r"^([A-Za-z0-9\s\.\-']{3,}?)\s+([가-힣].*)$", tr)
                if m_mix and canonical_giver(m_mix.group(1)):
                    gr = m_mix.group(1).strip()
                    tr = m_mix.group(2).strip()
            if tr:
                tr = re.sub(r"\s+[0Oo◎●○]$", "", tr).strip()
            return gr, tr

        for x, y, cw, ch, is_selected in cards:
            if cancel is not None and cancel.is_set():
                raise CancelledError("취소됨")
            card_bgr = bgr[y:y + ch, x:x + cw]
            # Trim right-side hourglass / difficulty / red-dot icons (~76% left text zone) + contrast-invert dim dark cards!
            text_w = cw if cw < 120 else max(80, int(round(cw * 0.76)))
            card_text_bgr = card_bgr[:, :text_w]
            inv_lines = _ocr_bgr_crop(card_text_bgr, scale=3, invert_light_text=True, cancel=cancel)
            g_raw, t_raw = _parse_card_lines(inv_lines)
            need_raw_fallback = (
                not t_raw
                or not canonical_giver(g_raw)
                or bool(re.search(r"[\\/|口]", t_raw))
            )
            if need_raw_fallback:
                raw_lines = _ocr_bgr_crop(card_text_bgr, scale=3, invert_light_text=False, cancel=cancel)
                if not raw_lines and text_w < cw:
                    raw_lines = _ocr_bgr_crop(card_bgr, scale=3, invert_light_text=False, cancel=cancel)
                g_alt, t_alt = _parse_card_lines(raw_lines)
                if not canonical_giver(g_raw) and canonical_giver(g_alt):
                    g_raw = g_alt
                elif not g_raw and g_alt:
                    g_raw = g_alt
                ko_cnt_inv = len(re.findall(r"[가-힣]", t_raw))
                ko_cnt_alt = len(re.findall(r"[가-힣]", t_alt))
                noise_inv = len(re.findall(r"[\\/|口0-9]", t_raw))
                noise_alt = len(re.findall(r"[\\/|口0-9]", t_alt))
                if (not t_raw and t_alt) or (ko_cnt_alt > ko_cnt_inv and noise_alt <= noise_inv):
                    t_raw = t_alt
            if not t_raw and not g_raw:
                continue

            # Bind center objectives + right giver ONLY to the selected quest card!
            attach_detail = False
            if is_selected and not selected_bound:
                attach_detail = True
                selected_bound = True
            elif not any(c[4] for c in cards) and center_title and jamo_similarity(t_raw, center_title) >= 0.78 and not selected_bound:
                attach_detail = True
                selected_bound = True

            observed.append(
                ObservedQuest(
                    source="journal_ocr",
                    title_raw=center_title if (attach_detail and center_title) else t_raw,
                    giver_raw=right_giver if (attach_detail and right_giver) else g_raw,
                    selected=attach_detail,
                    pinned=False,
                    objectives=tuple(center_objs) if attach_detail else (),
                    observed_tab=journal_tab,
                )
            )

        # If left list cards weren't segmented cleanly but center parchment was found, still emit the selected quest
        if not observed and center_title:
            observed.append(
                ObservedQuest(
                    source="journal_ocr",
                    title_raw=center_title,
                    giver_raw=right_giver,
                    selected=True,
                    pinned=False,
                    objectives=tuple(center_objs),
                    observed_tab=journal_tab,
                )
            )

    return "journal", observed


def read_journal_screen(path: str | Path, cancel=None) -> tuple[str, list[ObservedQuest]]:
    """Read a full Journal ('일지') screenshot file using anchor & relative regions."""
    if not HAS_CV2:
        raise RuntimeError("일지 화면 구조 분석에는 OpenCV(cv2)가 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return read_journal_bgr(bgr, cancel=cancel)


def read_field_tracker_bgr(
    bgr,
    cancel=None,
    *,
    is_already_cropped: bool = False,
    full_height: int | None = None,
) -> tuple[str, list[ObservedQuest]]:
    """Read ONLY the narrow right-side HUD quest tracker from an in-memory BGR frame.

    Detects:
    - Quest title groups via horizontal white underlines beneath each title
    - Objective lines under each title
    - Dimmed + horizontal-strikethrough lines (flagged individually, NEVER auto-completes quest)
    """
    if not HAS_CV2:
        raise RuntimeError("우측 추적기 분석에는 OpenCV(cv2)가 필요합니다.")
    if bgr is None or getattr(bgr, "size", 0) == 0:
        raise ValueError("이미지를 열지 못했습니다.")
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")

    if is_already_cropped:
        roi = bgr
        rh, rw = roi.shape[:2]
        h = int(full_height) if full_height else max(rh, int(round(rh / 0.57)))
    else:
        h, w = bgr.shape[:2]
        # Narrow right-edge tracker crop (relative coordinates, works across FHD/QHD/16:9)
        rx0 = int(w * 0.72)
        ry0 = int(h * 0.08)
        ry1 = int(h * 0.65)
        roi = bgr[ry0:ry1, rx0:w]
        rh, rw = roi.shape[:2]

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2]

    # Detect thin horizontal underlines directly below right-aligned quest titles.
    # A quest underline spans the right ~45% of the tracker column (~180..240px on FHD)
    # and stands out sharply above rows +/- 2px (rm - max(above, below) >= 22),
    # whereas a strikethrough inside an objective line has dense glyph pixels +/- 2px above & below!
    underline_w = max(120, int(rw * 0.45))
    underline_rows: list[int] = []
    for y in range(3, rh - 3):
        strip = gray[y, -underline_w:]
        above = gray[y - 2, -underline_w:]
        below = gray[y + 2, -underline_w:]
        rm = float(strip.mean())
        jump = rm - max(float(above.mean()), float(below.mean()))
        # Require continuous bright line across >= 75% of the right underline width
        bright_frac = float((strip >= max(60.0, rm - 25.0)).mean())
        if jump >= 22.0 and rm >= 65.0 and bright_frac >= 0.72:
            if not underline_rows or y - underline_rows[-1] >= max(36, int(h * 0.04)):
                underline_rows.append(y)

    if not underline_rows:
        return "not_tracker", []

    # Segment quest blocks bounded by underline rows
    title_h = max(24, int(round(h * 0.028)))
    line_step = max(20, int(round(h * 0.023)))
    observed: list[ObservedQuest] = []

    with _QuestOcrBatch(cancel=cancel):
        for idx, uy in enumerate(underline_rows):
            observed_one = _read_one_tracker_block(
                roi, gray, sat, val, rh, rw, h, uy, idx, underline_rows, title_h, line_step, cancel
            )
            if observed_one is not None:
                observed.append(observed_one)

    return ("field_tracker" if observed else "not_tracker"), observed


def _read_one_tracker_block(
    roi, gray, sat, val, rh, rw, h, uy, idx, underline_rows, title_h, line_step, cancel
) -> ObservedQuest | None:
    if True:
        ty0 = max(0, uy - title_h)
        ty1 = max(ty0 + 10, uy - 1)
        title_crop = roi[ty0:ty1, :]
        tlines = _ocr_bgr_crop(title_crop, scale=3, cancel=cancel)
        title_raw = " ".join(tlines).strip()

        obj_y0 = min(rh - 1, uy + 4)
        if idx + 1 < len(underline_rows):
            obj_y1 = max(obj_y0, underline_rows[idx + 1] - title_h - 3)
        else:
            obj_y1 = min(rh, uy + int(h * 0.14))

        objs: list[ObservedObjective] = []
        if obj_y1 > obj_y0 + 10:
            sub_val = val[obj_y0:obj_y1, :]
            sub_sat = sat[obj_y0:obj_y1, :]
            sub_gray = gray[obj_y0:obj_y1, :]
            # Detect any thin horizontal strikethrough rows inside this quest's objective area
            strike_ys: list[int] = []
            for sy in range(2, sub_gray.shape[0] - 2):
                s_row = sub_gray[sy, -min(rw, max(80, int(rw * 0.40))):]
                # A dimmed strikethrough has a localized horizontal bright ridge >= 75px wide
                run_b = (s_row >= 95) & (sub_sat[sy, -len(s_row):] <= 60)
                if run_b.sum() >= 65:
                    pad = np.concatenate(([0], run_b.view(np.uint8), [0]))
                    d = np.diff(pad)
                    st_i, en_i = np.where(d == 1)[0], np.where(d == -1)[0]
                    if len(st_i) and int((en_i - st_i).max()) >= 50:
                        if not strike_ys or sy - strike_ys[-1] > 12:
                            strike_ys.append(sy)

            # Low-saturation bright/dim text mask relative to local row background
            bg_row = np.percentile(sub_gray, 25, axis=1, keepdims=True)
            text_mask = ((sub_gray.astype(np.int16) - bg_row.astype(np.int16)) >= 30) & (sub_sat <= 75)
            row_counts = text_mask.sum(axis=1)

            lbands: list[tuple[int, int]] = []
            in_b = False
            b0 = 0
            for r in range(len(row_counts)):
                if row_counts[r] >= 6:
                    if not in_b:
                        b0 = r
                        in_b = True
                elif in_b:
                    if r - b0 >= 8:
                        lbands.append((b0, r))
                    in_b = False
            if in_b and len(row_counts) - b0 >= 8:
                lbands.append((b0, len(row_counts)))

            # If background variation merged multiple lines or found 0 bands, read full objective block at 3x!
            valid_bands = [(b0, b1) for b0, b1 in lbands if b1 - b0 <= line_step * 2.2]
            if not valid_bands:
                block_crop = roi[obj_y0:obj_y1, :]
                for raw_line in _ocr_bgr_crop(block_crop, scale=3, cancel=cancel):
                    cleaned = raw_line.strip()
                    if cleaned and len(cleaned) >= 3:
                        objs.append(parse_objective_line(cleaned, strikethrough=False))
                if strike_ys:
                    objs.append(
                        ObservedObjective(
                            raw_text="(우측 추적기 취소선 행 감지 — 퀘스트 완료 자동 처리 안 함)",
                            item_hint="",
                            required_qty=None,
                            game_progress_qty=None,
                            strikethrough=True,
                            qty_uncertain=True,
                            condition_type="collect",
                        )
                    )
            else:
                line_peaks = []
                for b0, b1 in valid_bands:
                    pts = sub_val[b0:b1][text_mask[b0:b1]]
                    line_peaks.append(float(np.percentile(pts, 90)) if pts.size else 0.0)
                ref_peak = max(line_peaks) if line_peaks else 220.0

                for (b0, b1), peak in zip(valid_bands, line_peaks):
                    band_cols = np.where(text_mask[b0:b1].any(axis=0))[0]
                    if len(band_cols) < 16:
                        continue
                    lx0 = max(0, int(band_cols[0]) - 8)
                    lx1 = min(rw, int(band_cols[-1]) + 8)
                    ly0 = max(0, obj_y0 + b0 - 3)
                    ly1 = min(rh, obj_y0 + b1 + 3)

                    mid_y0 = b0 + int((b1 - b0) * 0.25)
                    mid_y1 = b0 + max(1, int((b1 - b0) * 0.78))
                    mid_mask = text_mask[mid_y0:mid_y1, band_cols[0]:band_cols[-1] + 1]
                    max_row_cov = float(mid_mask.mean(axis=1).max()) if mid_mask.size else 0.0
                    has_strike_row = any(b0 - 2 <= sy <= b1 + 2 for sy in strike_ys)
                    is_struck = bool(has_strike_row or max_row_cov >= 0.65 or (peak < ref_peak - 25.0 and max_row_cov >= 0.45))

                    line_crop = roi[ly0:ly1, lx0:lx1]
                    ocr_lines = _ocr_bgr_crop(line_crop, scale=3, cancel=cancel)
                    raw_line = " ".join(ocr_lines).strip()
                    if not raw_line:
                        if is_struck:
                            objs.append(
                                ObservedObjective(
                                    raw_text="(취소선/흐릿한 목표 행)",
                                    item_hint="",
                                    required_qty=None,
                                    game_progress_qty=None,
                                    strikethrough=True,
                                    qty_uncertain=True,
                                    condition_type="collect",
                                )
                            )
                        continue
                    objs.append(parse_objective_line(raw_line, strikethrough=is_struck))

        if title_raw or objs:
            return ObservedQuest(
                source="tracker_ocr",
                title_raw=title_raw,
                giver_raw="",
                selected=False,
                pinned=True,
                objectives=tuple(objs),
            )
    return None


def read_field_tracker_screen(path: str | Path, cancel=None) -> tuple[str, list[ObservedQuest]]:
    """Read ONLY the narrow right-side HUD quest tracker on a saved screenshot file."""
    if not HAS_CV2:
        raise RuntimeError("우측 추적기 분석에는 OpenCV(cv2)가 필요합니다.")
    p = Path(path)
    bgr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("이미지를 열지 못했습니다.")
    return read_field_tracker_bgr(bgr, cancel=cancel, is_already_cropped=False)


from core.win32_window import (
    _CAPTURE_REGION_PS,
    capture_region_bgr,
    find_visible_game_window,
    get_active_window_bounds,
)


def tracker_crop_region(bounds: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Compute the narrow right-side HUD tracker screen region from a client rect."""
    left, top, w, h = bounds
    rx0 = int(w * 0.72)
    ry0 = int(h * 0.08)
    ry1 = int(h * 0.65)
    return (left + rx0, top + ry0, max(32, w - rx0), max(32, ry1 - ry0))


def capture_active_window_quest(
    mode: str,
    *,
    target=None,
    window_provider=None,
    capture_fn=None,
    cancel=None,
) -> tuple[str, list[ObservedQuest]]:
    """One-shot capture + OCR from the active foreground game window.

    - `mode == 'journal'`: reads full active window client rect with journal anchors.
    - `mode == 'tracker'`: captures ONLY the narrow right-side tracker strip.
    - Strictly refuses to capture/OCR when window is inactive, minimized, hidden, or cancelled.
    """
    if mode not in ("journal", "tracker"):
        raise ValueError("mode는 'journal' 또는 'tracker'여야 합니다.")
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")

    provider = window_provider or (lambda: get_active_window_bounds(target))
    win_info = provider()
    if win_info is None:
        return "inactive_window", []
    hwnd, bounds = win_info
    cap = capture_fn or capture_region_bgr
    if cancel is not None and cancel.is_set():
        raise CancelledError("취소됨")

    if mode == "tracker":
        region = tracker_crop_region(bounds)
        bgr = cap(region, expected_hwnd=hwnd, cancel=cancel)
        if bgr is None:
            return "inactive_window", []
        return read_field_tracker_bgr(bgr, cancel=cancel, is_already_cropped=True, full_height=bounds[3])

    bgr = cap(bounds, expected_hwnd=hwnd, cancel=cancel)
    if bgr is None:
        return "inactive_window", []
    return read_journal_bgr(bgr, cancel=cancel)


def match_quest_observation(store, obs: ObservedQuest, names: QuestNames | None = None) -> MatchedQuestObservation:
    """Disambiguate an observed quest using title + giver + objective items + aliases.

    NEVER relies on hardcoded misread strings. Misread title alone without giver/objective
    corroboration stays 'ambiguous' and returns ranked choices for the user.
    """
    qnames = names or QuestNames(store)
    journal = qnames.journal

    obs_title = (obs.title_raw or "").strip()
    obs_ko_part, obs_en_part, obs_en_closed = split_bilingual_smart(obs_title)
    obs_title_variants: list[tuple[str, str]] = []
    for cand_t in (
        (obs_en_part if (obs_en_closed and obs_en_part) else ""),
        obs_ko_part,
        obs_title,
    ):
        ct = (cand_t or "").strip()
        cc = norm(ct).replace(" ", "")
        if ct and cc and all(cc != prev_c for _pt, prev_c in obs_title_variants):
            obs_title_variants.append((ct, cc))
    obs_title_compact = norm(obs_ko_part or obs_title).replace(" ", "")
    obs_giver_canon = canonical_giver(obs.giver_raw)
    obs_obj_hints = [o.item_hint for o in obs.objectives if o.item_hint]
    obs_obj_raws = [o.raw_text for o in obs.objectives if o.raw_text]

    dict_quest_titles: dict[str, list[str]] = {}
    dict_item_titles: dict[str, list[str]] = {}
    has_canon_dict = store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_CanonicalDictionary'"
    ).fetchone()
    if has_canon_dict:
        for etype, cid, den, dko, dbi, dals in store.db.execute(
            """SELECT entity_type, canonical_id, name_en, name_ko_current, bilingual_display, aliases_json
               FROM HA_CanonicalDictionary WHERE entity_type IN ('quest', 'item')"""
        ):
            target_dict = dict_quest_titles if etype == "quest" else dict_item_titles
            bucket = target_dict.setdefault(str(cid), [])
            try:
                parsed_als = json.loads(dals or "[]")
            except Exception:
                parsed_als = []
            for tok in (den, dko, dbi, *(parsed_als if isinstance(parsed_als, list) else ())):
                ts = str(tok or "").strip()
                if ts and ts not in bucket:
                    bucket.append(ts)

    # Also check if any objective line mentions an NPC giver (e.g. '엘로이즈를 위해...', '미스터 스위트에게...')
    if not obs_giver_canon:
        for raw in obs_obj_raws:
            for alias, canon in _NPC_CANON.items():
                if len(alias) >= 2 and alias in norm(raw).replace(" ", ""):
                    obs_giver_canon = canon
                    break
            if obs_giver_canon:
                break

    chain_meta = load_quest_chain_meta_db(store.db)
    scored: list[QuestCandidate] = []
    for qkey, q in journal.items():
        # Collect all known titles & aliases for this quest (patch ko, patch en, Companion ko, aliases, catalog title)
        titles = [qkey.split("] ", 1)[-1].rsplit(" · ", 1)[-1], *PATCH_KO_TITLE_ALIASES.get(qkey, ())]
        disp = titles[0]
        if qkey in qnames.links:
            t = qnames.titles[qnames.links[qkey]]
            disp = t["ko"]
            titles.extend([t["ko"], t["en"], *t.get("aliases", ())])
        cinfo = chain_meta.get(qkey)
        if cinfo:
            for extra in (cinfo.get("title_ko_patch"), cinfo.get("title_ko_companion"), cinfo.get("title_en")):
                if extra and extra not in titles:
                    titles.append(extra)
        for d_extra in dict_quest_titles.get(qkey, ()):
            if d_extra not in titles:
                titles.append(d_extra)
        # Compute best title similarity across full, stripped Korean, and parenthesized canonical English!
        best_title_sim = 0.0
        exact_title = False
        for tlabel in titles:
            tc = norm(tlabel).replace(" ", "")
            if not tc:
                continue
            for v_raw, v_cmp in (obs_title_variants or [(obs_title, obs_title_compact)]):
                if tc == v_cmp:
                    best_title_sim = 1.0
                    exact_title = True
                    break
                sim = jamo_similarity(v_raw, tlabel)
                if sim > best_title_sim:
                    best_title_sim = sim
            if exact_title:
                break

        # Giver cross-check
        q_giver_raw = q.get("giver") or ""
        q_giver_canon = canonical_giver(q_giver_raw)
        giver_matched = bool(obs_giver_canon and q_giver_canon and obs_giver_canon == q_giver_canon)

        # Objective item cross-check against catalog requirements (+ Canonical Dictionary aliases & bilingual splits)
        obj_hits = 0
        matched_items: list[str] = []
        for req_id, req in q["requirements"].items():
            req_names = [req["ko"], req["en"], *dict_item_titles.get(req_id, ())]
            for hint, raw in zip(obs_obj_hints, obs_obj_raws):
                h_ko, h_en, h_closed = split_bilingual_smart(hint)
                hint_parts = [p for p in ((h_en if h_closed else None), h_ko, hint) if p]
                raw_cmp = norm(raw).replace(" ", "")
                hit = False
                for rname in req_names:
                    rc = norm(rname).replace(" ", "")
                    if not rc or len(rc) < 2:
                        continue
                    if rc in raw_cmp or any(jamo_similarity(hp, rname) >= 0.72 for hp in hint_parts):
                        hit = True
                        break
                if hit:
                    obj_hits += 1
                    matched_items.append(req["ko"])
                    break

        # Combined multi-signal score
        score = best_title_sim * 0.65
        if giver_matched:
            score += 0.22
        if obj_hits > 0:
            score += min(0.35, 0.22 + 0.08 * (obj_hits - 1))

        if score >= 0.42:
            ev_parts = []
            if exact_title:
                ev_parts.append("제목 정확 일치")
            elif best_title_sim >= 0.70:
                ev_parts.append(f"제목 유사 {best_title_sim:.0%}")
            if giver_matched:
                ev_parts.append(f"의뢰인 일치({q_giver_raw})")
            if obj_hits > 0:
                ev_parts.append(f"목표 품목 일치({', '.join(matched_items[:2])})")
            scored.append(
                QuestCandidate(
                    quest_id=qkey,
                    display_title=disp,
                    giver=q_giver_raw,
                    score=round(score, 4),
                    title_score=round(best_title_sim, 4),
                    giver_matched=giver_matched,
                    objective_hits=obj_hits,
                    evidence=" + ".join(ev_parts) or f"유사도 {score:.0%}",
                )
            )

    scored.sort(key=lambda c: (-c.score, -c.objective_hits, -int(c.giver_matched), c.quest_id))
    top = tuple(scored[:5])

    if not top:
        # Fallback: match confirmed non-item exploration/story quests present in Korean patch `quest_titles`
        patch_hit = _match_unlinked_patch_quest(obs, qnames, obs_title, obs_title_compact, obs_giver_canon)
        if patch_hit is not None:
            return patch_hit
        return MatchedQuestObservation(obs, None, "unmatched", (), f"일치 후보 없음: '{obs_title}'")

    best = top[0]
    runner_up_score = top[1].score if len(top) > 1 else 0.0
    margin = best.score - runner_up_score

    # Strict confirmation rule:
    # 1) Exact title match with unique margin (or giver/objective corroborated), OR
    # 2) High Jamo title match (>= 0.78) CORROBORATED by giver OR objective item hit with clear margin, OR
    # 3) Strong objective-item match (>= 2 items or 1 item + giver) even when HUD title OCR was noisy!
    exact_unique = best.title_score == 1.0 and (len(top) == 1 or top[1].title_score < 1.0 or best.giver_matched or best.objective_hits > 0)
    corroborated_title = best.title_score >= 0.78 and (best.giver_matched or best.objective_hits > 0) and margin >= 0.12
    strong_objectives = (best.objective_hits >= 2 or (best.objective_hits >= 1 and best.giver_matched)) and margin >= 0.12

    if exact_unique or corroborated_title or strong_objectives:
        return MatchedQuestObservation(obs, best.quest_id, "confirmed", top, best.evidence)

    # Before marking ambiguous against a weak catalog hit, check if it EXACTLY matches a non-item patch quest!
    if best.title_score < 0.85:
        patch_hit = _match_unlinked_patch_quest(
            obs, qnames, obs_title, obs_title_compact, obs_giver_canon, chain_meta=chain_meta
        )
        if patch_hit is not None and patch_hit.confidence == "confirmed":
            return patch_hit

    # Misread title alone (no giver/objective corroboration) or close candidates -> ask user!
    return MatchedQuestObservation(
        obs,
        None,
        "ambiguous",
        top,
        f"모호함('{obs_title}') — 후보 선택 필요: {best.display_title} ({best.evidence})",
    )


_GIVER_KO = {
    "eloise": "엘루아즈",
    "louis": "루이",
    "piro": "피로",
    "reynauld": "레이노",
    "mr sweet": "스위트 씨",
}


def _match_unlinked_patch_quest(
    obs: ObservedQuest,
    qnames: QuestNames,
    obs_title: str,
    obs_title_compact: str,
    obs_giver_canon: str,
    *,
    chain_meta: dict[str, dict] | None = None,
) -> MatchedQuestObservation | None:
    """Match non-item exploration/story quests from paired Korean patch titles (strict exact or giver-corroborated)."""
    if not obs_title_compact or len(obs_title_compact) < 2 or not qnames.titles:
        return None
    obs_ko_part, obs_en_part, obs_en_closed = split_bilingual_smart(obs_title)
    linked_tokens = set(qnames.links.values())
    # Index non-item story chain entries by normalized English/Korean title so we preserve canonical quest_id
    chain_by_norm: dict[str, dict] = {}
    for qid_c, cinfo in (chain_meta or CHAIN_BY_QID).items():
        if not qid_c.startswith("[탐험] "):
            continue
        for lbl in (cinfo.get("title_en", ""), cinfo.get("title_ko_patch", ""), cinfo.get("title_ko_companion", "")):
            nc = norm(lbl).replace(" ", "")
            if nc:
                chain_by_norm[nc] = cinfo
    pin_by_norm: dict[str, tuple[str, str]] = {}
    try:
        from quest_map_guide import QUEST_MAP_PINS

        for pin in QUEST_MAP_PINS:
            if pin.quest_id.startswith("[메인] "):
                continue
            for lbl in (pin.title_ko, pin.title_en, *pin.aliases):
                nc = norm(lbl.split("(", 1)[0]).replace(" ", "")
                if nc:
                    pin_by_norm.setdefault(nc, (pin.quest_id, pin.giver))
    except Exception:
        pass
    cands: list[QuestCandidate] = []
    for token, t in qnames.titles.items():
        if token in linked_tokens:
            continue
        labels = [t.get("ko", ""), t.get("en", ""), *t.get("aliases", ())]
        en_norm = norm(t.get("en", "")).replace(" ", "")
        ko_norm = norm(t.get("ko", "")).replace(" ", "")
        cinfo = chain_by_norm.get(en_norm) or chain_by_norm.get(ko_norm)
        pinfo = pin_by_norm.get(en_norm) or pin_by_norm.get(ko_norm)
        if cinfo and cinfo.get("title_ko_companion"):
            labels.append(cinfo["title_ko_companion"])
        best_sim = 0.0
        exact = False
        for lbl in labels:
            lc = norm(lbl).replace(" ", "")
            if not lc:
                continue
            for v_raw, v_cmp in (
                [(obs_en_part, norm(obs_en_part).replace(" ", ""))] if (obs_en_closed and obs_en_part) else []
            ) + [(obs_ko_part or obs_title, obs_title_compact)]:
                if lc == v_cmp:
                    best_sim = 1.0
                    exact = True
                    break
                sim = jamo_similarity(v_raw, lbl)
                if sim > best_sim:
                    best_sim = sim
            if exact:
                break
        if best_sim >= 0.80:
            ko_name = (t.get("ko") or "").strip()
            g_ko = _GIVER_KO.get(obs_giver_canon, "")
            if cinfo is not None:
                qid = cinfo["quest_id"]
                g_ko = g_ko or cinfo.get("giver", "")
            elif pinfo is not None and not g_ko:
                qid = pinfo[0]
                g_ko = pinfo[1]
            else:
                qid = f"[탐험] {g_ko} · {ko_name}" if g_ko else f"[탐험] {ko_name}"
            ev = "패치 퀘스트 제목 정확 일치" if exact else f"패치 퀘스트 제목 유사 {best_sim:.0%}"
            if g_ko:
                ev += f" + 의뢰인({g_ko})"
            cands.append(
                QuestCandidate(
                    quest_id=qid,
                    display_title=ko_name,
                    giver=g_ko,
                    score=round(best_sim * 0.75 + (0.20 if g_ko else 0.0), 4),
                    title_score=round(best_sim, 4),
                    giver_matched=bool(g_ko),
                    objective_hits=0,
                    evidence=ev,
                )
            )
    if not cands:
        return None
    cands.sort(key=lambda c: (-c.score, c.quest_id))
    best = cands[0]
    margin = best.score - (cands[1].score if len(cands) > 1 else 0.0)
    if best.title_score == 1.0 and (len(cands) == 1 or cands[1].title_score < 1.0):
        return MatchedQuestObservation(obs, best.quest_id, "confirmed", tuple(cands[:3]), best.evidence)
    if best.title_score >= 0.82 and best.giver_matched and margin >= 0.12:
        return MatchedQuestObservation(obs, best.quest_id, "confirmed", tuple(cands[:3]), best.evidence)
    return None


def _snapshot_entity(store, pid: int, entity_type: str, entity_id: str) -> str | None:
    """Capture canonical before-state JSON for optimistic concurrency verification before apply."""
    if entity_type == "quest":
        row = store.db.execute(
            """SELECT status, manual_confirmed, repeat_count, last_source, conflict_note
               FROM HA_UserQuestProgress WHERE profile_id=? AND quest_id=?""",
            (pid, entity_id),
        ).fetchone()
    else:
        row = store.db.execute(
            """SELECT quest_id, required_qty, submitted_qty, game_progress_qty, status,
                      manual_confirmed, conflict_flag, conflict_detail, last_source
               FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?""",
            (pid, entity_id),
        ).fetchone()
    return json.dumps(dict(row), ensure_ascii=False, sort_keys=True) if row else None


def plan_quest_sync(
    store,
    observations: list[ObservedQuest],
    *,
    screen_type: str = "journal",
) -> QuestSyncProposal:
    """Build a reviewable, deduplicated before/after sync proposal from OCR observations.

    Protections:
    - Deduplicates identical quests/objectives observed across Journal and Field Tracker.
    - Checks BOTH quest-level AND objective-level protection (completed / manual_confirmed):
      protected quests block writes to ALL child objectives, emitting display-only observations.
    - Never overwrites unprovided objective fields (submitted_qty / game_progress_qty / status).
    - Re-reading accurate quantities after an earlier conflict emits a reviewable conflict-clear action.
    - Captures profile_epoch and row snapshots for optimistic concurrency validation on apply.
    """
    pid = store.active_profile_id
    epoch = getattr(store, "profile_epoch", 0)
    qnames = QuestNames(store)
    journal = qnames.journal

    matched_list = [match_quest_observation(store, obs, qnames) for obs in observations]
    merged_by_qid: dict[str, list[MatchedQuestObservation]] = {}
    changes: list[SyncChange] = []
    warnings: list[str] = []
    snaps: dict[tuple[str, str], str | None] = {}

    for m in matched_list:
        if m.confidence != "confirmed" or not m.matched_quest_id:
            changes.append(
                SyncChange(
                    entity_type="quest",
                    quest_id=m.candidates[0].quest_id if m.candidates else "",
                    objective_id=None,
                    item_id=None,
                    label=m.observed.title_raw or "(제목 미인식)",
                    before_summary="미연결",
                    after_summary="후보 선택 필요" if m.candidates else "일치 없음",
                    action="needs_choice",
                    evidence=m.evidence,
                    candidates=m.candidates,
                )
            )
            continue
        merged_by_qid.setdefault(m.matched_quest_id, []).append(m)

    chain_meta = load_quest_chain_meta_db(store.db)
    for qid, group in merged_by_qid.items():
        q = journal.get(qid)
        if q is None:
            if qid.startswith(("[탐험] ", "[일간] ", "[주간] ", "[월간] ")):
                q = {"state": "reference_candidate", "manual_confirmed": False, "requirements": {}}
            else:
                continue
        snaps[("quest", qid)] = _snapshot_entity(store, pid, "quest", qid)
        cur_state = q["state"]
        manual_confirmed = bool(q.get("manual_confirmed"))
        disp = qnames.label(qid)
        any_pinned = any(m.observed.pinned for m in group)
        all_completed_tab = all(getattr(m.observed, "observed_tab", "active") == "completed" for m in group)
        ev = " / ".join(dict.fromkeys(f"{m.observed.source}:{m.evidence}" for m in group))

        proposed_q_status = "completed" if all_completed_tab else ("pinned" if any_pinned else "in_progress")
        # One-time story quests ([메인] & HA_QuestChain) stay permanently protected once completed.
        # Repeatable quests ([일간]/[주간]/[월간]/non-chain time-limited [탐험] like '투기장 챔피언')
        # that appear again on the active Journal tab have rotated back for a new cycle and must re-activate!
        is_one_time_story = qid.startswith("[메인]") or (qid in chain_meta)
        repeatable_journal_reopen = (
            (not is_one_time_story)
            and (not all_completed_tab)
            and any(m.observed.source == "journal_ocr" for m in group)
            and cur_state == "completed"
        )
        quest_protected = (
            False
            if repeatable_journal_reopen
            else (
                (cur_state == "completed")
                or (
                    manual_confirmed and cur_state in ("excluded", "ready_to_turn_in", "satisfied", "in_progress", "pinned")
                    if all_completed_tab
                    else (manual_confirmed and cur_state in ("excluded", "ready_to_turn_in", "satisfied"))
                )
            )
        )
        if cur_state == "completed" and not repeatable_journal_reopen:
            changes.append(
                SyncChange(
                    entity_type="quest",
                    quest_id=qid,
                    objective_id=None,
                    item_id=None,
                    label=disp,
                    before_summary="완료(보호)",
                    after_summary=f"관측됨({proposed_q_status}) — 완료 퀘스트·하위 목표 쓰기 차단",
                    action="skip_protected",
                    evidence=ev,
                )
            )
        elif quest_protected:
            changes.append(
                SyncChange(
                    entity_type="quest",
                    quest_id=qid,
                    objective_id=None,
                    item_id=None,
                    label=disp,
                    before_summary=f"{cur_state}(수동 확정 보호)",
                    after_summary=f"관측됨({proposed_q_status}) — 수동 확정 유지",
                    action="skip_protected",
                    evidence=ev,
                )
            )
        elif cur_state != proposed_q_status:
            if not (cur_state == "pinned" and proposed_q_status == "in_progress"):
                changes.append(
                    SyncChange(
                        entity_type="quest",
                        quest_id=qid,
                        objective_id=None,
                        item_id=None,
                        label=disp,
                        before_summary=cur_state,
                        after_summary=proposed_q_status,
                        action="update",
                        evidence=ev,
                        proposed_status=proposed_q_status,
                    )
                )

        # Deduplicate objective observations across journal + tracker for this quest!
        all_objs: list[tuple[str, ObservedObjective]] = []
        for m in group:
            for obj in m.observed.objectives:
                all_objs.append((m.observed.source, obj))

        seen_req_ids: set[str] = set()
        for req_id, req in q["requirements"].items():
            matching_obs = []
            for src, obj in all_objs:
                rc_ko = norm(req["ko"]).replace(" ", "")
                rc_en = norm(req["en"]).replace(" ", "")
                raw_c = norm(obj.raw_text).replace(" ", "")
                if (rc_ko and rc_ko in raw_c) or (rc_en and rc_en in raw_c) or jamo_similarity(obj.item_hint, req["ko"]) >= 0.72:
                    matching_obs.append((src, obj))
            if not matching_obs or req_id in seen_req_ids:
                continue
            seen_req_ids.add(req_id)

            oid = req["objective_id"]
            snaps[("objective", oid)] = _snapshot_entity(store, pid, "objective", oid)
            db_qty = req["qty"]
            obj_status = req.get("status", cur_state)
            obj_manual = bool(req.get("manual_confirmed"))
            obj_conflict = bool(req.get("conflict_flag"))
            obj_protected = quest_protected or (obj_status == "completed") or obj_manual

            best_src, best_obj = sorted(
                matching_obs,
                key=lambda x: (x[1].qty_uncertain, x[0] != "journal_ocr", x[1].required_qty is None),
            )[0]
            obs_qty = best_obj.required_qty
            obs_prog = best_obj.game_progress_qty
            any_strike = any(o.strikethrough for _, o in matching_obs)

            # Protected parent quest OR protected manual/completed objective: NEVER write! Display observation only.
            if obj_protected:
                if any_strike or best_obj.qty_uncertain or (obs_qty is not None and db_qty is not None and obs_qty != db_qty):
                    changes.append(
                        SyncChange(
                            entity_type="objective",
                            quest_id=qid,
                            objective_id=oid,
                            item_id=req_id,
                            label=f"{disp} · {req['ko']}",
                            before_summary=f"보호({obj_status} · 요구 {db_qty if db_qty is not None else '?'})",
                            after_summary=f"관측 불일치('{best_obj.raw_text}') — 보호 대상 유지(쓰기 차단)",
                            action="skip_protected",
                            evidence=f"{best_src}: 보호된 퀘스트/목표이므로 자동 덮어쓰기 차단",
                        )
                    )
                continue

            if any_strike:
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary=f"목표 {obj_status} (요구 {db_qty if db_qty is not None else '?'})",
                        after_summary="취소선 관측 — 목표 충족 검토 후보 (퀘스트 완료 자동 처리 안 함)",
                        action="flag_conflict",
                        evidence=f"{best_src}: '{best_obj.raw_text}' (흐릿한 취소선 감지)",
                        proposed_required_qty=None,
                        conflict_detail="우측 추적기 취소선 감지 · 퀘스트 완료 자동 처리 안 함(직접 확인 필요)",
                    )
                )
            elif best_obj.qty_uncertain:
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary=f"로컬 DB 요구 {db_qty if db_qty is not None else '미확인'}",
                        after_summary="OCR 숫자 불확실 — 수량 재확인 필요 (임의 0/1 입력 금지)",
                        action="flag_conflict",
                        evidence=f"{best_src}: '{best_obj.raw_text}'",
                        proposed_required_qty=db_qty,
                        conflict_detail=f"OCR 숫자 판독 불확실('{best_obj.raw_text}') · 로컬 DB={db_qty}",
                    )
                )
            elif obs_qty is not None and db_qty is not None and obs_qty != db_qty:
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary=f"로컬 DB {db_qty}개",
                        after_summary=f"화면 관측 {obs_qty}개 (불일치 — 재확인 대상, 기존 제출/진행 보존)",
                        action="flag_conflict",
                        evidence=f"{best_src}: '{best_obj.raw_text}'",
                        proposed_required_qty=db_qty,
                        conflict_detail=f"화면 관측({obs_qty}개) ≠ 로컬 DB({db_qty}개) · 재확인 필요",
                    )
                )
            elif obj_conflict and obs_qty is not None and db_qty is not None and obs_qty == db_qty:
                # Accurate re-read matches local DB -> offer reviewable conflict clearance back to Q!!
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary=f"충돌 표시 (로컬 DB {db_qty}개)",
                        after_summary=f"충돌 해제 · 요구량 {obs_qty}개 재확인 일치",
                        action="clear_conflict",
                        evidence=f"{best_src}: '{best_obj.raw_text}' (DB {db_qty}개와 일치)",
                        proposed_required_qty=obs_qty,
                        proposed_game_progress=obs_prog,
                    )
                )
            elif obs_qty is not None and db_qty is None:
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary="로컬 DB 수량 미확인",
                        after_summary=f"요구량 {obs_qty}개 확인",
                        action="update",
                        evidence=f"{best_src}: '{best_obj.raw_text}'",
                        proposed_required_qty=obs_qty,
                        proposed_game_progress=obs_prog,
                    )
                )
            elif obs_prog is not None and obs_prog != req.get("game_progress_qty"):
                changes.append(
                    SyncChange(
                        entity_type="objective",
                        quest_id=qid,
                        objective_id=oid,
                        item_id=req_id,
                        label=f"{disp} · {req['ko']}",
                        before_summary=f"게임 진행도 {req.get('game_progress_qty')}",
                        after_summary=f"게임 진행도 {obs_prog}/{db_qty or obs_qty}",
                        action="update",
                        evidence=f"{best_src}: '{best_obj.raw_text}'",
                        proposed_required_qty=db_qty if db_qty is not None else obs_qty,
                        proposed_game_progress=obs_prog,
                    )
                )

    source_name = observations[0].source if observations else "ocr"
    return QuestSyncProposal(
        profile_id=pid,
        source=source_name,
        screen_type=screen_type,
        observations=tuple(matched_list),
        changes=tuple(changes),
        warnings=tuple(warnings),
        profile_epoch=epoch,
        before_snapshots=tuple((et, eid, val) for (et, eid), val in sorted(snaps.items())),
    )


def apply_quest_sync(
    store,
    proposal: QuestSyncProposal,
    *,
    selected_choices: dict[int, str] | None = None,
    apply_conflicts: bool = True,
    auto_complete_prereqs: bool = False,
) -> tuple[str, int]:
    """Apply an approved QuestSyncProposal inside ONE atomic SQLite transaction.

    - Re-checks active_profile_id, profile_epoch, and target row snapshots right before writing.
    - Re-checks quest & objective protection inside the transaction so protected items are never written.
    - Preserves any objective fields (submitted_qty, game_progress_qty, status, manual_confirmed)
      that OCR did not observe.
    - Rolls back ALL writes, change logs, and invalidates caches cleanly on any failure.
    """
    if (
        proposal.profile_id != store.active_profile_id
        or proposal.profile_epoch != getattr(store, "profile_epoch", 0)
    ):
        raise ValueError("프로필이 전환되어 이전 OCR 관측 결과를 폐기했습니다. 현재 캐릭터에서 다시 읽어 주세요.")

    db = store.db
    pid = store.active_profile_id
    batch_id = uuid.uuid4().hex
    applied = 0
    choices = selected_choices or {}
    snap_map = {(et, eid): val for et, eid, val in proposal.before_snapshots}

    db.execute("BEGIN IMMEDIATE")
    try:
        # 1. Re-verify no concurrent modification happened to any observed quest/objective since planning!
        for (et, eid), expected_json in snap_map.items():
            cur_json = _snapshot_entity(store, pid, et, eid)
            if cur_json != expected_json:
                raise ValueError(
                    "검토 도중 퀘스트 또는 목표 상태가 변경되어 반영을 취소했습니다. 최신 상태에서 다시 읽어 주세요."
                )

        # Track quests protected in DB so child objective writes are also blocked defensively
        chain_meta = load_quest_chain_meta_db(db)
        reopenable_repeatables: set[str] = {
            ch.quest_id
            for ch in proposal.changes
            if ch.entity_type == "quest"
            and ch.action == "update"
            and ch.proposed_status in ("in_progress", "pinned")
            and proposal.source == "journal_ocr"
            and not (ch.quest_id.startswith("[메인]") or ch.quest_id in chain_meta)
        }
        protected_quests: set[str] = set()
        prev_completed_repeatables: set[str] = set()
        for r in db.execute(
            "SELECT quest_id, status, manual_confirmed FROM HA_UserQuestProgress WHERE profile_id=?",
            (pid,),
        ).fetchall():
            rqid = r["quest_id"]
            if r["status"] == "completed":
                if rqid in reopenable_repeatables:
                    prev_completed_repeatables.add(rqid)
                else:
                    protected_quests.add(rqid)
            elif r["manual_confirmed"] and r["status"] in ("excluded", "ready_to_turn_in", "satisfied"):
                protected_quests.add(rqid)

        # 2. Apply all approved changes inside this single transaction
        for idx, ch in enumerate(proposal.changes):
            if ch.action == "skip_protected":
                continue
            if ch.action == "needs_choice":
                chosen_qid = choices.get(idx)
                if chosen_qid:
                    if chosen_qid in protected_quests:
                        continue
                    store.planner.set_state(
                        chosen_qid,
                        "pinned" if proposal.source == "tracker_ocr" else "in_progress",
                        manual_confirmed=True,
                        source=proposal.source,
                        evidence=f"사용자 선택 확정: {ch.evidence}",
                        batch_id=batch_id,
                        allow_unknown_quest=chosen_qid.startswith(("[탐험] ", "[일간] ", "[주간] ", "[월간] ")),
                        in_tx=True,
                    )
                    applied += 1
                continue
            if ch.entity_type == "quest" and ch.action == "update" and ch.proposed_status:
                if ch.quest_id in protected_quests:
                    continue
                store.planner.set_state(
                    ch.quest_id,
                    ch.proposed_status,
                    manual_confirmed=False,
                    source=proposal.source,
                    evidence=ch.evidence,
                    batch_id=batch_id,
                    allow_unknown_quest=ch.quest_id.startswith(("[탐험] ", "[일간] ", "[주간] ", "[월간] ")),
                    in_tx=True,
                )
                applied += 1
                # Fresh rotation of a previously completed repeatable quest -> clear prior cycle's objective counters
                if ch.quest_id in prev_completed_repeatables:
                    old_objs = db.execute(
                        """SELECT uop.objective_id, qo.item_id
                           FROM HA_UserObjectiveProgress uop
                           LEFT JOIN HA_QuestObjective qo ON qo.objective_id = uop.objective_id
                           WHERE uop.profile_id=? AND uop.quest_id=?""",
                        (pid, ch.quest_id),
                    ).fetchall()
                    for o_row in old_objs:
                        store.planner.set_objective_progress(
                            ch.quest_id,
                            o_row["objective_id"],
                            item_id=o_row["item_id"],
                            submitted_qty=0,
                            game_progress_qty=None,
                            status=ch.proposed_status,
                            manual_confirmed=False,
                            conflict_flag=False,
                            conflict_detail="",
                            source=proposal.source,
                            evidence=f"반복 퀘스트 재등장 초기화: {ch.evidence}",
                            batch_id=batch_id,
                            in_tx=True,
                        )
            elif ch.entity_type == "objective":
                if ch.quest_id in protected_quests:
                    continue
                # Defensive DB check on objective-level protection
                cur_obj = db.execute(
                    "SELECT status, manual_confirmed FROM HA_UserObjectiveProgress WHERE profile_id=? AND objective_id=?",
                    (pid, ch.objective_id),
                ).fetchone()
                if cur_obj and ch.quest_id not in prev_completed_repeatables and (cur_obj["status"] == "completed" or cur_obj["manual_confirmed"]):
                    continue
                if ch.action in ("update", "clear_conflict"):
                    store.planner.set_objective_progress(
                        ch.quest_id,
                        ch.objective_id,
                        item_id=ch.item_id,
                        required_qty=ch.proposed_required_qty if ch.proposed_required_qty is not None else UNSET,
                        submitted_qty=UNSET,  # Never clobber submitted_qty from OCR!
                        game_progress_qty=ch.proposed_game_progress if ch.proposed_game_progress is not None else UNSET,
                        status=ch.proposed_status if ch.proposed_status is not None else UNSET,
                        manual_confirmed=UNSET,
                        conflict_flag=False,
                        conflict_detail="",
                        source=proposal.source,
                        evidence=ch.evidence,
                        batch_id=batch_id,
                        in_tx=True,
                    )
                    applied += 1
                elif ch.action == "flag_conflict" and apply_conflicts:
                    store.planner.set_objective_progress(
                        ch.quest_id,
                        ch.objective_id,
                        item_id=ch.item_id,
                        required_qty=ch.proposed_required_qty if ch.proposed_required_qty is not None else UNSET,
                        submitted_qty=UNSET,      # Preserve existing submitted_qty!
                        game_progress_qty=UNSET,  # Preserve existing game_progress_qty!
                        status=UNSET,             # Preserve existing objective status!
                        manual_confirmed=UNSET,   # Preserve existing manual flag!
                        conflict_flag=True,
                        conflict_detail=ch.conflict_detail,
                        source=proposal.source,
                        evidence=ch.evidence,
                        batch_id=batch_id,
                        in_tx=True,
                    )
                    applied += 1

        # 3. Optional chain-prerequisite auto-completion (inside same atomic tx + Undo batch)
        if auto_complete_prereqs:
            observed_qids = {
                m.matched_quest_id
                for m in proposal.observations
                if m.confidence == "confirmed" and m.matched_quest_id
            }
            for chosen_qid in choices.values():
                if chosen_qid:
                    observed_qids.add(chosen_qid)
            if observed_qids:
                graph = load_quest_prereq_graph_db(db)
                ancestors = get_strict_ancestors(graph, observed_qids) - observed_qids
                if ancestors:
                    existing_map = {
                        str(r["quest_id"]): (str(r["status"]), bool(r["manual_confirmed"]))
                        for r in db.execute(
                            "SELECT quest_id, status, manual_confirmed FROM HA_UserQuestProgress WHERE profile_id=?",
                            (pid,),
                        ).fetchall()
                    }
                    downstream_labels = ", ".join(
                        sorted(q.split("] ", 1)[-1].rsplit(" · ", 1)[-1] for q in observed_qids)[:3]
                    )
                    for prereq_qid in sorted(ancestors):
                        cur_st, cur_man = existing_map.get(prereq_qid, ("reference_candidate", False))
                        # Preserve already completed or manually confirmed quests; advance OCR-only/reference ancestors
                        if cur_st == "completed" or cur_man:
                            continue
                        store.planner.set_state(
                            prereq_qid,
                            "completed",
                            manual_confirmed=False,
                            source="chain_inferred",
                            evidence=f"후행 퀘스트({downstream_labels}) 확인으로 선행 자동 완료",
                            batch_id=batch_id,
                            allow_unknown_quest=True,
                            in_tx=True,
                        )
                        applied += 1

        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        store.invalidate_caches()
        raise

    store.invalidate_caches()
    return batch_id, applied
