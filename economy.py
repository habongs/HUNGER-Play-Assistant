"""Opt-in, local observations. Never modify stock, preferences or the item catalogue."""
from unicodedata import normalize


SCHEMA = """
CREATE TABLE IF NOT EXISTS HA_quotes(
    item_id TEXT NOT NULL, trader TEXT NOT NULL COLLATE NOCASE,
    price INTEGER NOT NULL CHECK(price >= 0), seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(item_id, trader)
);
CREATE TABLE IF NOT EXISTS HA_raids(
    id INTEGER PRIMARY KEY, seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    area TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('탈출', '사망', '미확인')),
    revenue INTEGER CHECK(revenue >= 0), cost INTEGER CHECK(cost >= 0)
);
CREATE TABLE IF NOT EXISTS HA_professions(
    name TEXT PRIMARY KEY COLLATE NOCASE, level INTEGER NOT NULL CHECK(level >= 0)
);
CREATE TABLE IF NOT EXISTS HA_recipe_jobs(
    item_id TEXT PRIMARY KEY, profession TEXT NOT NULL COLLATE NOCASE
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


class Economy:
    def __init__(self, store):
        self.db = store.db
        self.db.executescript(SCHEMA)

    def record_price(self, item_id, trader, price):
        """Keep only the latest unit price for each item and trader."""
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
        values = (_name(area), outcome,
                  _number(revenue) if revenue is not None else None,
                  _number(cost) if cost is not None else None)
        with self.db:
            if raid_id is None:
                return self.db.execute("""
                    INSERT INTO HA_raids(area, outcome, revenue, cost) VALUES(?, ?, ?, ?)
                """, values).lastrowid
            result = self.db.execute("""
                UPDATE HA_raids SET area=?, outcome=?, revenue=?, cost=? WHERE id=?
            """, (*values, _number(raid_id)))
            if not result.rowcount:
                raise ValueError('수정할 출격 기록을 찾을 수 없습니다.')
            return raid_id

    def raids(self):
        return self.db.execute("""
            SELECT *, revenue - cost AS net FROM HA_raids ORDER BY id DESC
        """).fetchall()

    def recipes(self):
        return self.db.execute("""
            SELECT i.id, i.ko, j.profession FROM items i JOIN preferences p ON p.id=i.id
            LEFT JOIN HA_recipe_jobs j ON j.item_id=i.id
            WHERE i.active=1 AND i.category='Recipes' AND p.recipe_known=1
            ORDER BY i.ko, i.id
        """).fetchall()

    def professions(self):
        return self.db.execute('SELECT name, level FROM HA_professions ORDER BY name').fetchall()

    def save_profession(self, name, level, recipe_id=None):
        """An optional link associates one known recipe with exactly one profession."""
        name = _name(name)
        with self.db:
            self.db.execute("""
                INSERT INTO HA_professions(name, level) VALUES(?, ?)
                ON CONFLICT(name) DO UPDATE SET level=excluded.level
            """, (name, _number(level)))
            if recipe_id is not None:
                result = self.db.execute("""
                    INSERT INTO HA_recipe_jobs(item_id, profession)
                    SELECT i.id, ? FROM items i JOIN preferences p ON p.id=i.id
                    WHERE i.id=? AND i.active=1 AND i.category='Recipes' AND p.recipe_known=1
                    ON CONFLICT(item_id) DO UPDATE SET profession=excluded.profession
                """, (name, recipe_id))
                if not result.rowcount:
                    raise ValueError('메인 화면에서 제작법 등록 여부를 저장한 뒤 새로 고침하세요.')

    def unlink_recipe(self, recipe_id):
        with self.db:
            self.db.execute('DELETE FROM HA_recipe_jobs WHERE item_id=?', (recipe_id,))
