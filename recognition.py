"""Read-only OCR matching. Each nonblank line is a separate observation."""
from collections import defaultdict
from dataclasses import dataclass
import json
import re

from core.canonical_dictionary import split_bilingual_smart
from locres import norm


@dataclass(frozen=True)
class Reading:
    text: str
    candidates: tuple[str, ...]
    qty: int | None
    exact: bool
    reason: str


_PUNCT = str.maketrans("’‘‐‑–—•·∙・", "''--------", "|¦")
_WIDTH = str.maketrans("０１２３４５６７８９ｘＸ：，", "0123456789xX:,")
_COUNT = re.compile(r"(?:[0-9]{1,7}|[0-9]{1,3}(?:,[0-9]{3}){1,2})\s*개?")
_LABEL = re.compile(
    r"(.+?)(?:\s+x(?![a-z])|x(?=[0-9])|(?<=[가-힣)\]])x|×|수\s*량|\bqty\.?)"
    r"\s*[:=]?\s*(.*)",
    re.IGNORECASE,
)
_PREFIX = re.compile(r"(?:[xX×]\s*([0-9,]+)\s+|([0-9,]+)\s*[xX×]\s*)(.+)")
_UNITS = re.compile(r"(.+?)(?<![0-9.,+-])([0-9,]+\s*개)")
_BARE = re.compile(r"(.+?)\s+([0-9,]+)")


def _key(name):
    # Windows OCR can separate each Korean syllable and space out punctuation.
    return norm(name).translate(_PUNCT).replace(" ", "")


def _quantity(raw):
    if _COUNT.fullmatch(raw):
        value = int(raw.removesuffix("개").replace(",", ""))
        if value <= 1_000_000:
            return value
    return None


def _near(a, b):
    """One insertion, deletion, substitution or transposition. Suggestions only."""
    if len(a) > len(b):
        a, b = b, a
    if len(a) < 3 or len(b) - len(a) > 1:
        return False
    for i, char in enumerate(a):
        if char != b[i]:
            if len(a) != len(b):
                return a[i:] == b[i + 1:]
            return (a[i + 1:] == b[i + 1:] or
                    (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]))
    return True


class _Catalog:
    def __init__(self, store):
        self.names = defaultdict(set)
        self.trusted = set()
        self.by_length = defaultdict(set)
        unresolved = set(json.loads(store.get("loc_unresolved", "[]")))
        for item_id, ko, en in store.db.execute("SELECT id,ko,en FROM items WHERE active=1"):
            if not item_id or item_id.strip() != item_id:
                continue
            for name in (item_id, ko, en, f"{ko} ({en})"):
                key = _key(name)
                if not key:
                    continue
                self.names[key].add(item_id)
                if name == item_id or en not in unresolved:
                    self.trusted.add((key, item_id))
                if name in (ko, en):
                    self.by_length[len(key)].add(key)
        rows = store.db.execute(
            "SELECT a.id, a.name FROM aliases a JOIN items i ON i.id=a.id WHERE i.active=1"
        )
        for item_id, name in rows:
            if item_id and item_id.strip() == item_id and name:
                self.names[_key(name)].add(item_id)
        has_dict = store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_CanonicalDictionary'"
        ).fetchone()
        if has_dict:
            active_ids = {
                str(r[0])
                for r in store.db.execute("SELECT id FROM items WHERE active=1").fetchall()
                if r[0] and str(r[0]).strip() == str(r[0])
            }
            for cid, d_en, d_ko, d_bi, d_als in store.db.execute(
                """SELECT canonical_id, name_en, name_ko_current, bilingual_display, aliases_json
                   FROM HA_CanonicalDictionary WHERE entity_type='item'"""
            ):
                if cid not in active_ids:
                    continue
                for trusted_name in (d_en, d_ko, d_bi):
                    tk = _key(trusted_name)
                    if tk:
                        self.names[tk].add(cid)
                        if d_en not in unresolved:
                            self.trusted.add((tk, cid))
                try:
                    als = json.loads(d_als or "[]")
                except Exception:
                    als = []
                if isinstance(als, list):
                    for al in als:
                        ak = _key(al)
                        if ak:
                            self.names[ak].add(cid)

    def suggestions(self, key):
        ids = set()
        for length in (len(key), len(key) - 1, len(key) + 1):
            for name in self.by_length.get(length, ()):
                if _near(key, name):
                    ids.update(self.names[name])
            if ids:
                break
        return tuple(sorted(ids)[:5])

    def lookup(self, name):
        key = _key(name)
        if key not in self.names and (key[:1], key[-1:]) in {("[", "]"), ("【", "】")}:
            return key[1:-1]
        return key

    def _resolve_bilingual_fallback(self, raw_name: str, cur_key: str) -> str:
        if cur_key in self.names or not raw_name:
            return cur_key
        ko_part, en_part, is_closed = split_bilingual_smart(raw_name)
        # 1. Closed parenthesized (English) is the immutable canonical source string:
        #    even if a custom Korean patch changed the Korean prefix or OCR garbled Korean,
        #    exact canonical English inside (...) resolves unambiguously!
        if is_closed and en_part:
            en_k = self.lookup(en_part)
            if en_k in self.names:
                return en_k
        # 2. Unclosed wrapped '(English...' or OCR typo inside brackets: clean Korean prefix rescues it.
        if ko_part and ko_part != raw_name:
            ko_k = self.lookup(ko_part)
            if ko_k in self.names:
                return ko_k
        return cur_key

    def read(self, text):
        line = text.strip().translate(_WIDTH)
        key = self.lookup(line)
        raw_item_part = line
        qty, warning = None, ""
        # Prefer an entire catalog name, including trailing numbers, over any split.
        # Never take a quantity from another line (e.g. the tooltip price).
        if key not in self.names:
            if match := _PREFIX.fullmatch(line):
                raw_item_part = match[3]
                key = self.lookup(raw_item_part)
                qty = _quantity(match[1] or match[2])
            elif match := _LABEL.fullmatch(line) or _UNITS.fullmatch(line):
                raw_item_part = match[1]
                key = self.lookup(raw_item_part)
                qty = _quantity(match[2])
            elif match := _BARE.fullmatch(line):
                cand_k = self._resolve_bilingual_fallback(match[1], self.lookup(match[1]))
                if cand_k in self.names:
                    raw_item_part = match[1]
                    key = cand_k
                    qty = _quantity(match[2])
                warning = "단위 없는 숫자 · 수량 확인"
            if match and qty is None:
                warning = "수량 형식 확인"
            key = self._resolve_bilingual_fallback(raw_item_part, key)
        ids = tuple(sorted(self.names.get(key, ())))
        if len(ids) > 1:
            non_tutorial = tuple(i for i in ids if not i.startswith("Tutorial_"))
            if len(non_tutorial) == 1:
                ids = non_tutorial
        if not ids:
            ids = self.suggestions(key)
            reason = "유사 이름 · 직접 확인" if ids else "일치 항목 없음"
        elif len(ids) > 1:
            reason = "동일 이름 · ID 선택"
        elif (key, ids[0]) not in self.trusted:
            reason = "이전 명칭 또는 번역 미확정"
        elif warning:
            reason = warning
        else:
            reason = "이름 일치 · 수량 미확인" if qty is None else "이름 및 수량 확인"
            return Reading(text, ids, qty, True, reason)
        return Reading(text, ids, qty, False, reason)


def parse_lines(store, lines: list[str]) -> list[Reading]:
    """Match active local IDs. Automation requires both exact and qty is not None."""
    catalog = _Catalog(store)
    return [catalog.read(text) for text in lines if text.strip()]
