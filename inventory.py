"""Partial, absolute inventory observations scoped to the active profile. No OCR text or pixels go to disk."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import uuid

from recognition import parse_lines

SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_InventoryChange(
    batch TEXT NOT NULL,
    profile_id INTEGER NOT NULL DEFAULT 1,
    place TEXT NOT NULL CHECK(place IN ('stash','bag')),
    item_id TEXT NOT NULL,
    before_qty INTEGER,
    before_seen TEXT,
    after_qty INTEGER NOT NULL CHECK(after_qty BETWEEN 0 AND 1000000),
    seen TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('image','screen','text')),
    automatic INTEGER NOT NULL CHECK(automatic IN (0,1)),
    undone INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(batch,item_id)
);
"""


@dataclass(frozen=True)
class Entry:
    text: str
    candidates: tuple[str, ...]
    item_id: str | None
    qty: int | None
    reason: str
    corrected: bool = False


@dataclass
class Preview:
    place: str
    source: str
    catalog: tuple
    prior: dict
    entries: list[Entry]
    profile_id: int = 1

    def correct(self, index, item_id, qty):
        if not item_id or type(qty) is not int or not 0 <= qty <= 1_000_000:
            raise ValueError("아이템 ID와 0~1,000,000 사이의 정수 수량을 확인하세요.")
        self.entries[index] = replace(
            self.entries[index], item_id=item_id, qty=qty, reason="직접 확인", corrected=True
        )

    def before(self, item_id):
        return self.prior.get(item_id, (None, None))[0]

    def problems(self, automatic=False):
        counts = Counter(e.item_id for e in self.entries if e.item_id)
        for e in self.entries:
            if not e.item_id or type(e.qty) is not int or not 0 <= e.qty <= 1_000_000:
                yield "ID 또는 수량 확인 필요"
            elif counts[e.item_id] > 1:
                yield "중복 ID · 총량 1행만 남기세요"
            elif automatic and (e.corrected or e.qty == 0 or e.qty < (self.before(e.item_id) or 0)):
                yield "감소·0·수정은 직접 반영"
            else:
                yield ""


def _catalog(store):
    return store.get("item_source_sha"), store.get("loc_hash")


def _observed(store, place):
    pid = store.active_profile_id
    out = {
        key: (qty, seen)
        for key, qty, seen in store.db.execute(
            "SELECT item_id, owned_qty, updated_at FROM HA_StashInventory WHERE profile_id=? AND location=?",
            (pid, place),
        )
    }
    if store.profiles.active().is_legacy:
        for key, qty, seen in store.db.execute(
            "SELECT id, qty, seen FROM stock WHERE place=?", (place,)
        ):
            if key not in out:
                out[key] = (qty, seen)
    return out


def preview(store, lines, place, source):
    if place not in ("stash", "bag") or source not in ("image", "screen", "text"):
        raise ValueError("인식 대상 또는 입력 형식 오류")
    if len(lines) > 250 or any(len(line) > 500 for line in lines):
        raise ValueError("인식 범위를 줄이세요. 한 번에 250행, 각 500자까지 가능합니다.")
    catalog = _catalog(store)
    prior = _observed(store, place)
    entries = [
        Entry(
            r.text,
            r.candidates,
            r.candidates[0] if r.exact and len(r.candidates) == 1 else None,
            r.qty,
            r.reason,
        )
        for r in parse_lines(store, lines)
    ]
    return Preview(place, source, catalog, prior, entries, profile_id=store.active_profile_id)


def apply(store, draft, *, automatic=False):
    """Replace totals for listed IDs only. Reject the whole batch on any conflict or profile switch."""
    if not draft.entries or any(draft.problems(automatic)):
        raise ValueError("미확정·중복 행을 수정하거나 제외한 뒤 총량을 확인하세요.")
    if draft.profile_id != store.active_profile_id:
        raise ValueError("캐릭터 프로필이 변경되었습니다. 현재 프로필에서 다시 인식하세요.")
    db = store.db
    pid = store.active_profile_id
    is_legacy = store.profiles.active().is_legacy
    batch = uuid.uuid4().hex
    changed = 0
    with db:
        db.execute("BEGIN IMMEDIATE")
        if _catalog(store) != draft.catalog:
            raise ValueError("아이템 또는 번역 DB가 변경되었습니다. 다시 인식하세요.")
        prior = _observed(store, draft.place)
        stamp = datetime.now(timezone.utc).isoformat(sep=" ", timespec="microseconds")
        for entry in draft.entries:
            key, qty = entry.item_id, entry.qty
            if not db.execute("SELECT 1 FROM items WHERE id=? AND active=1", (key,)).fetchone():
                raise ValueError("사용 중인 아이템 ID를 확인하세요.")
            if prior.get(key) != draft.prior.get(key):
                raise ValueError("미리보기 후 재고가 바뀌었습니다. 다시 인식하세요.")
            old, seen = prior.get(key, (None, None))
            if old == qty:
                continue
            db.execute(
                """INSERT INTO HA_InventoryChange
                (batch,profile_id,place,item_id,before_qty,before_seen,after_qty,seen,source,automatic)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (batch, pid, draft.place, key, old, seen, qty, stamp, draft.source, int(automatic)),
            )
            db.execute(
                """INSERT INTO HA_StashInventory(
                    profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                ) VALUES(?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                    owned_qty=excluded.owned_qty, source=excluded.source, updated_at=excluded.updated_at""",
                (pid, key, draft.place, qty, draft.source, stamp),
            )
            if is_legacy:
                db.execute(
                    "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                    (key, draft.place, qty, stamp),
                )
            changed += 1
    store.invalidate_caches()
    return changed


def last_batch(store, profile_id=None):
    pid = store.active_profile_id if profile_id is None else int(profile_id)
    return list(
        store.db.execute(
            """SELECT * FROM HA_InventoryChange
               WHERE profile_id=? AND batch=(
                   SELECT batch FROM HA_InventoryChange
                   WHERE profile_id=? AND undone=0
                   ORDER BY rowid DESC LIMIT 1
               )
               ORDER BY item_id""",
            (pid, pid),
        )
    )


def undo(store, batch):
    """Restore observed/unknown values and their original timestamps for the active profile only."""
    db = store.db
    pid = store.active_profile_id
    is_legacy = store.profiles.active().is_legacy
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = last_batch(store, pid)
        if not rows or rows[0]["batch"] != batch or int(rows[0]["profile_id"]) != pid:
            raise ValueError("최근 동기화 기록이 변경되었습니다.")
        for r in rows:
            key = r["item_id"], r["place"]
            cursor = db.execute(
                "DELETE FROM HA_StashInventory WHERE profile_id=? AND item_id=? AND location=? AND owned_qty=? AND updated_at=?",
                (pid, key[0], key[1], r["after_qty"], r["seen"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("동기화 후 재고가 수정되어 되돌리기를 취소했습니다.")
            if r["before_qty"] is not None:
                db.execute(
                    """INSERT INTO HA_StashInventory(
                        profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                    ) VALUES(?, ?, ?, ?, 0, 'undo', ?)""",
                    (pid, key[0], key[1], r["before_qty"], r["before_seen"]),
                )
            if is_legacy:
                db.execute(
                    "DELETE FROM stock WHERE id=? AND place=? AND qty=? AND seen=?",
                    (*key, r["after_qty"], r["seen"]),
                )
                if r["before_qty"] is not None:
                    db.execute(
                        "INSERT OR REPLACE INTO stock(id,place,qty,seen) VALUES(?,?,?,?)",
                        (*key, r["before_qty"], r["before_seen"]),
                    )
        db.execute(
            "UPDATE HA_InventoryChange SET undone=1 WHERE batch=? AND profile_id=?",
            (batch, pid),
        )
    store.invalidate_caches()
    return len(rows)
