"""Opt-in, local observations. Never modify stock, preferences or the item catalogue."""
from unicodedata import normalize


SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_quotes(
    item_id TEXT NOT NULL, trader TEXT NOT NULL COLLATE NOCASE,
    price INTEGER NOT NULL CHECK(price >= 0), seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(item_id, trader)
);
CREATE TABLE IF NOT EXISTS HA_raids(
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL DEFAULT 1,
    seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    area TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('탈출', '사망', '미확인')),
    revenue INTEGER CHECK(revenue >= 0), cost INTEGER CHECK(cost >= 0)
);
CREATE TABLE IF NOT EXISTS HA_professions(
    profile_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL COLLATE NOCASE,
    level INTEGER NOT NULL CHECK(level >= 0),
    PRIMARY KEY(profile_id, name)
);
CREATE TABLE IF NOT EXISTS HA_recipe_jobs(
    profile_id INTEGER NOT NULL DEFAULT 1,
    item_id TEXT NOT NULL,
    profession TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY(profile_id, item_id)
);
"""
OUTCOMES = ('미확인', '탈출', '사망')


def _name(value):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError('이름을 한 줄로 입력하세요.')
    value = normalize('NFC', ' '.join(value.split()))
    if not 1 <= len(value) <= 64:
        raise ValueError('이름은 1~64자로 입력하세요.')
    return value


def _number(value):
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError('금액과 레벨은 0 이상의 정수로 입력하세요.')
    return value


def raid_summary(rows):
    """Sum paired observations only. A missing observation is never zero."""
    known = [r for r in rows if r['net'] is not None]
    return {
        'count': len(rows), 'complete': len(known),
        'escaped': sum(r['outcome'] == '탈출' for r in rows),
        'died': sum(r['outcome'] == '사망' for r in rows),
        **{k: sum(r[k] for r in known) if known else None for k in ('revenue', 'cost', 'net')},
    }


_GATHER_PROFS = frozenset({"scavenger", "naturalist", "conservator"})
_CRAFT_PROFS = frozenset({"outfitter", "physician", "cook", "artificer", "metallurgist", "gunsmith"})
_PROF_ALIAS_TO_KEY = {
    "scavenger": "scavenger", "수집가": "scavenger", "수색꾼": "scavenger", "스캐빈저": "scavenger", "고물상": "scavenger",
    "naturalist": "naturalist", "박물학자": "naturalist", "자연학자": "naturalist",
    "conservator": "conservator", "보존가": "conservator", "복원가": "conservator",
    "outfitter": "outfitter", "복식 제작자": "outfitter", "복식제작자": "outfitter", "장비 장인": "outfitter", "장비장인": "outfitter", "장비 제작자": "outfitter", "장비제작자": "outfitter",
    "physician": "physician", "의사": "physician", "의무관": "physician",
    "cook": "cook", "요리사": "cook", "조리사": "cook",
    "artificer": "artificer", "장인": "artificer", "기술자": "artificer",
    "metallurgist": "metallurgist", "야금술사": "metallurgist", "금속 공예가": "metallurgist", "금속공예가": "metallurgist", "금속공": "metallurgist",
    "gunsmith": "gunsmith", "총기 장인": "gunsmith", "총기장인": "gunsmith", "총포 제작자": "gunsmith", "총포제작자": "gunsmith",
}


def canonical_profession_key(name: str) -> str:
    cleaned = _name(name)
    low = cleaned.lower()
    return _PROF_ALIAS_TO_KEY.get(low, _PROF_ALIAS_TO_KEY.get(low.replace(" ", ""), cleaned))


class Economy:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.db.executescript(SCHEMA)

    def _pid(self, profile_id=None):
        return self.store.active_profile_id if profile_id is None else int(profile_id)

    def record_price(self, item_id, trader, price):
        """Keep only the latest unit price for each item and trader (global market observation)."""
        with self.db:
            result = self.db.execute("""
                INSERT INTO HA_quotes(item_id, trader, price)
                SELECT id, ?, ? FROM items WHERE active=1 AND id=?
                ON CONFLICT(item_id, trader) DO UPDATE SET
                    price=excluded.price, seen=CURRENT_TIMESTAMP
            """, (_name(trader), _number(price), item_id))
            if not result.rowcount:
                raise ValueError('현재 DB의 아이템을 선택하세요.')

    def prices(self, item_id):
        return self.db.execute("""
            SELECT q.trader, q.price, q.seen FROM HA_quotes q JOIN items i ON i.id=q.item_id
            WHERE i.active=1 AND q.item_id=? ORDER BY q.price DESC, q.seen DESC, q.trader
        """, (item_id,)).fetchall()

    def record_raid(self, area, outcome, revenue, cost, raid_id=None):
        if outcome not in OUTCOMES:
            raise ValueError('출격 결과를 선택하세요.')
        pid = self._pid()
        values = (_name(area), outcome,
                  _number(revenue) if revenue is not None else None,
                  _number(cost) if cost is not None else None)
        with self.db:
            if raid_id is None:
                return self.db.execute("""
                    INSERT INTO HA_raids(profile_id, area, outcome, revenue, cost) VALUES(?, ?, ?, ?, ?)
                """, (pid, *values)).lastrowid
            result = self.db.execute("""
                UPDATE HA_raids SET area=?, outcome=?, revenue=?, cost=? WHERE id=? AND profile_id=?
            """, (*values, _number(raid_id), pid))
            if not result.rowcount:
                raise ValueError('수정할 출격 기록을 찾을 수 없습니다.')
            return raid_id

    def raids(self, *, include_unassigned=False):
        pid = self._pid()
        if include_unassigned:
            return self.db.execute("""
                SELECT *, revenue - cost AS net FROM HA_raids
                WHERE profile_id IN (?, 0) ORDER BY id DESC
            """, (pid,)).fetchall()
        return self.db.execute("""
            SELECT *, revenue - cost AS net FROM HA_raids
            WHERE profile_id=? ORDER BY id DESC
        """, (pid,)).fetchall()

    def recipes(self):
        pid = self._pid()
        return self.db.execute("""
            SELECT i.id, i.ko, j.profession
            FROM items i
            JOIN HA_ProfilePreference p ON p.item_id=i.id AND p.profile_id=?
            LEFT JOIN HA_recipe_jobs j ON j.item_id=i.id AND j.profile_id=?
            WHERE i.active=1 AND i.category='Recipes' AND p.recipe_known=1
            ORDER BY i.ko, i.id
        """, (pid, pid)).fetchall()

    def professions(self):
        pid = self._pid()
        return self.db.execute(
            'SELECT name, level FROM HA_professions WHERE profile_id=? ORDER BY name',
            (pid,),
        ).fetchall()

    def save_profession(self, name, level, recipe_id=None):
        """Save active profile's profession level, optionally linking one known recipe, and sync profile."""
        pid = self._pid()
        name = canonical_profession_key(name)
        lvl = _number(level)
        with self.db:
            self.db.execute("""
                INSERT INTO HA_professions(profile_id, name, level) VALUES(?, ?, ?)
                ON CONFLICT(profile_id, name) DO UPDATE SET level=excluded.level
            """, (pid, name, lvl))
            if recipe_id is not None:
                result = self.db.execute("""
                    INSERT INTO HA_recipe_jobs(profile_id, item_id, profession)
                    SELECT ?, i.id, ?
                    FROM items i
                    JOIN HA_ProfilePreference p ON p.item_id=i.id AND p.profile_id=?
                    WHERE i.id=? AND i.active=1 AND i.category='Recipes' AND p.recipe_known=1
                    ON CONFLICT(profile_id, item_id) DO UPDATE SET profession=excluded.profession
                """, (pid, name, pid, recipe_id))
                if not result.rowcount:
                    raise ValueError('메인 화면에서 제작법 등록 여부를 저장한 뒤 새로 고침하세요.')
            # Sync profession level with HA_UserProfile (primary/secondary slots, max 2 equipped)
            prof_row = self.db.execute(
                """SELECT primary_profession, secondary_profession
                   FROM HA_UserProfile WHERE profile_id=?""",
                (pid,),
            ).fetchone()
            if prof_row is not None:
                norm_name = name.strip().lower()
                p1 = (prof_row["primary_profession"] or "").strip()
                p2 = (prof_row["secondary_profession"] or "").strip()
                if not p1 or p1.lower() == norm_name:
                    self.db.execute(
                        """UPDATE HA_UserProfile
                           SET primary_profession=?, primary_prof_level=?, updated_at=CURRENT_TIMESTAMP
                           WHERE profile_id=?""",
                        (norm_name, lvl, pid),
                    )
                elif not p2 or p2.lower() == norm_name:
                    self.db.execute(
                        """UPDATE HA_UserProfile
                           SET secondary_profession=?, secondary_prof_level=?, updated_at=CURRENT_TIMESTAMP
                           WHERE profile_id=?""",
                        (norm_name, lvl, pid),
                    )
                elif norm_name in _GATHER_PROFS and p1.lower() in _GATHER_PROFS:
                    self.db.execute(
                        """UPDATE HA_UserProfile
                           SET primary_profession=?, primary_prof_level=?, updated_at=CURRENT_TIMESTAMP
                           WHERE profile_id=?""",
                        (norm_name, lvl, pid),
                    )
                elif norm_name in _CRAFT_PROFS and p2.lower() in _CRAFT_PROFS:
                    self.db.execute(
                        """UPDATE HA_UserProfile
                           SET secondary_profession=?, secondary_prof_level=?, updated_at=CURRENT_TIMESTAMP
                           WHERE profile_id=?""",
                        (norm_name, lvl, pid),
                    )

    def set_equipped_professions(self, pairs, *, replace_slots: bool = True):
        """Atomically save up to 2 equipped professions (typically 1 Gathering + 1 Crafting).

        Syncs both `HA_professions` and `HA_UserProfile` primary/secondary columns cleanly.
        """
        pid = self._pid()
        dedup: list[tuple[str, int]] = []
        seen: set[str] = set()
        for raw_name, raw_lvl in pairs:
            if not raw_name or not str(raw_name).strip():
                continue
            key = canonical_profession_key(str(raw_name)).strip().lower()
            lvl = _number(int(raw_lvl))
            if lvl > 300:
                raise ValueError('직업 레벨은 0~300 사이의 정수로 입력하세요.')
            if key in seen:
                continue
            seen.add(key)
            dedup.append((key, lvl))
            if len(dedup) >= 2:
                break

        # Order Gathering first when both Gathering & Crafting are equipped
        if len(dedup) == 2 and dedup[1][0] in _GATHER_PROFS and dedup[0][0] not in _GATHER_PROFS:
            dedup = [dedup[1], dedup[0]]

        p1_name, p1_lvl = dedup[0] if len(dedup) >= 1 else ("", 0)
        p2_name, p2_lvl = dedup[1] if len(dedup) >= 2 else ("", 0)

        with self.db:
            if replace_slots:
                if dedup:
                    placeholders = ",".join("?" for _ in dedup)
                    self.db.execute(
                        f"DELETE FROM HA_professions WHERE profile_id=? AND LOWER(name) NOT IN ({placeholders})",
                        (pid, *[k for k, _ in dedup]),
                    )
                else:
                    self.db.execute("DELETE FROM HA_professions WHERE profile_id=?", (pid,))
            for key, lvl in dedup:
                self.db.execute(
                    """INSERT INTO HA_professions(profile_id, name, level) VALUES(?, ?, ?)
                       ON CONFLICT(profile_id, name) DO UPDATE SET level=excluded.level""",
                    (pid, key, lvl),
                )
            self.db.execute(
                """UPDATE HA_UserProfile
                   SET primary_profession=?, primary_prof_level=?,
                       secondary_profession=?, secondary_prof_level=?,
                       updated_at=CURRENT_TIMESTAMP
                   WHERE profile_id=?""",
                (p1_name, p1_lvl, p2_name, p2_lvl, pid),
            )
        return dedup

    def unlink_recipe(self, recipe_id):
        pid = self._pid()
        with self.db:
            self.db.execute(
                'DELETE FROM HA_recipe_jobs WHERE profile_id=? AND item_id=?',
                (pid, recipe_id),
            )

    def unassigned_legacy_counts(self):
        """Return counts of preserved pre-v4 ambiguous records stored under profile_id=0."""
        counts = {}
        for tbl in ("HA_raids", "HA_professions", "HA_recipe_jobs", "HA_InventoryChange"):
            if self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone():
                counts[tbl] = int(
                    self.db.execute(f"SELECT COUNT(*) FROM {tbl} WHERE profile_id=0").fetchone()[0]
                )
        return counts
