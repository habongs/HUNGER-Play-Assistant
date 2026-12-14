import sqlite3, json, zipfile, hashlib, collections
from pathlib import Path
from locres import parse, patch_sources, norm, split_bilingual
from planner import Planner
from quest_names import index_patch_titles
from inventory import SCHEMA as INVENTORY_SCHEMA

# KB v1.0 QUEST table: conservative total floors; manually disable once no longer needed.
KB_TARGETS = {
    "Flour": 10,
    "Fresh Egg": 5,
    "Longboy": 1,
    "Thin Mead": 3,
    "Tavern Wine": 3,
    "Charcoal": 15,
    "Thick Branch": 2,
    "Damp Rag": 5,
    "Tallow Balm": 10,
    "Saltpetre": 20,
    "Heavy Ammunition": 10,
    "Glass Vial": 1,
    "Sealed Bloodbag": 1,
    "Silver Dish": 1,
    "Seamstress Needle": 5,
    "Arsenic": 1,
    "Bezoar": 3,
    "Hartshorn": 3,
    "Opium": 1,
    "Opium Pipe": 1,
    "China Bowl": 1,
    "Dreg Head": 10,
    "Waif Head": 10,
    "Bloat Spine": 5,
    "Shambler Hand": 5,
    "Brute Foot": 1,
    "Drooler Jaw": 1,
    "Bronze Key": 1,
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY,en TEXT NOT NULL,ko TEXT NOT NULL,base_ko TEXT NOT NULL,category TEXT,rarity TEXT,price INTEGER,stack INTEGER,tier TEXT,quests TEXT,active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS aliases(id TEXT,name TEXT,normalized TEXT,PRIMARY KEY(id,normalized));
CREATE TABLE IF NOT EXISTS loc_keys(id TEXT,ns TEXT,k TEXT,source_hash INTEGER,PRIMARY KEY(id,ns,k));
CREATE TABLE IF NOT EXISTS stock(id TEXT,place TEXT,qty INTEGER CHECK(qty>=0),seen TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(id,place));
CREATE TABLE IF NOT EXISTS preferences(id TEXT PRIMARY KEY,target INTEGER,locked INTEGER DEFAULT 0,recipe_known INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS history(ts TEXT DEFAULT CURRENT_TIMESTAMP,kind TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS translation_history(ts TEXT DEFAULT CURRENT_TIMESTAMP,id TEXT,old TEXT,new TEXT,hash TEXT);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA + INVENTORY_SCHEMA)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.planner = Planner(self)

    def get(self, k, default=""):
        r = self.db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
        return r[0] if r else default

    def set(self, k, v):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, str(v)))

    def alias(self, id, name):
        if name:
            self.db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?,?)", (id, name, norm(name)))

    def import_items(self, path):
        p = Path(path)
        if p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as z:
                i = z.getinfo("items_db.json")
                if i.file_size > 16 * 1024 * 1024:
                    raise ValueError("아이템 DB too large")
                raw = z.read(i)
        else:
            if p.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("아이템 DB too large")
            raw = p.read_bytes()
        rows = json.loads(raw)["items"]
        ids = set()
        if not isinstance(rows, list) or not rows:
            raise ValueError("아이템 목록이 비어 있거나 형식이 잘못되었습니다.")
        with self.db:
            self.db.execute("UPDATE items SET active=0")
            for i in rows:
                id = i["id"]
                en = i["en"]
                ko = i.get("ko") or en
                if not isinstance(id, str) or not id or id.strip() != id or not id.isprintable():
                    raise ValueError("아이템 ID는 공백으로 시작하거나 끝나지 않는 문자열이어야 합니다.")
                if any(not isinstance(name, str) or not name.strip() for name in (en, ko)):
                    raise ValueError("아이템 이름 오류")
                if not isinstance(i.get("quests", []), list) or any(
                    not isinstance(tag, str) for tag in i.get("quests", [])
                ):
                    raise ValueError("퀘스트 목록 오류")
                if id in ids:
                    raise ValueError("중복 ID")
                ids.add(id)
                price = i.get("base_price")
                stack = int(i.get("max_stack") or 1)
                if stack < 1 or (price is not None and (not isinstance(price, int) or price < 0)):
                    raise ValueError("가격/스택 오류")
                old = self.db.execute("SELECT en,ko FROM items WHERE id=?", (id,)).fetchone()
                current = old["ko"] if old and old["en"] == en else ko
                self.db.execute(
                    "INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                    (
                        id,
                        en,
                        current,
                        ko,
                        i.get("category", ""),
                        i.get("rarity", ""),
                        price,
                        stack,
                        i.get("tier", ""),
                        json.dumps(i.get("quests", []), ensure_ascii=False),
                    ),
                )
                for a in (en, ko, current, i.get("display_ko"), f"{current} ({en})"):
                    self.alias(id, a)
            self.set("item_source_sha", hashlib.sha256(raw).hexdigest())
            self.db.execute("INSERT INTO history(kind,detail) VALUES(?,?)", ("items", str(len(ids))))
        self.planner.invalidate()
        return len(ids)

    def import_patch(self, path, mode="korean"):
        sources = patch_sources(path)
        active = sources.get(mode) or sources.get("active")
        if active is None:
            raise ValueError("선택한 번역판 없음")
        records = parse(active)
        digest = hashlib.sha256(active).hexdigest()
        bi = records if active is sources.get("bilingual") else (
            parse(sources["bilingual"]) if "bilingual" in sources else None
        )
        korean = records if active is sources.get("korean") else (
            parse(sources["korean"]) if "korean" in sources else None
        )
        # A new bilingual file can seed keys too; never guess Korean-only keys from Korean names.
        if bi is None and sum(bool(split_bilingual(t)) for h, t in records.values()) > 500:
            bi = records
        allrows = list(self.db.execute("SELECT * FROM items WHERE active=1"))
        if not allrows:
            raise ValueError("먼저 아이템 DB를 가져오세요.")
        idx = collections.defaultdict(list)
        if bi:
            for key, (h, t) in bi.items():
                s = split_bilingual(t)
                if s:
                    idx[norm(s[1])].append((key, h))
        matched = changed = 0
        missing = []
        ambiguous = []
        with self.db:
            for item in allrows:
                id, en, old = item["id"], item["en"], item["ko"]
                if bi:
                    keys = idx.get(norm(en), [])
                else:
                    keys = [
                        ((r["ns"], r["k"]), r["source_hash"])
                        for r in self.db.execute("SELECT * FROM loc_keys WHERE id=?", (id,))
                    ]
                valid = [
                    (key, h, records[key][1]) for key, h in keys if key in records and records[key][0] == h
                ]
                if not valid:
                    missing.append(en)
                    continue
                # A name may have multiple localization keys; accept only unanimous display strings.
                texts = {t for _, _, t in valid}
                if len(texts) != 1:
                    ambiguous.append(en)
                    continue
                display = next(iter(texts))
                s = split_bilingual(display)
                new = s[0] if s and norm(s[1]) == norm(en) else display
                if not new.strip():
                    missing.append(en)
                    continue
                matched += 1
                if bi:
                    self.db.execute("DELETE FROM loc_keys WHERE id=?", (id,))
                    for (ns, k), h, _ in valid:
                        self.db.execute("INSERT OR IGNORE INTO loc_keys VALUES(?,?,?,?)", (id, ns, k, h))
                for a in (old, new, display, f"{new} ({en})"):
                    self.alias(id, a)
                if new != old:
                    changed += 1
                    self.db.execute("UPDATE items SET ko=? WHERE id=?", (new, id))
                    self.db.execute(
                        "INSERT INTO translation_history(id,old,new,hash) VALUES(?,?,?,?)",
                        (id, old, new, digest),
                    )
            if not matched:
                raise ValueError("번역 매핑 0건: 최초 한영 병기판 ZIP이 필요합니다.")
            index_patch_titles(self, records, korean, bi, allrows)
            self.set("loc_hash", digest)
            self.set("loc_unresolved", json.dumps(missing + ambiguous, ensure_ascii=False))
            self.set("loc_mode", mode)
            self.db.execute(
                "INSERT INTO history(kind,detail) VALUES(?,?)",
                (
                    "translation",
                    json.dumps(
                        {
                            "matched": matched,
                            "changed": changed,
                            "missing": len(missing),
                            "ambiguous": len(ambiguous),
                            "sha": digest,
                        }
                    ),
                ),
            )
        self.planner.invalidate()
        return dict(
            entries=len(records),
            matched=matched,
            changed=changed,
            missing=missing,
            ambiguous=ambiguous,
            sha=digest,
        )

    def search(self, q="", limit=300):
        q = norm(q)
        return list(
            self.db.execute(
                """SELECT DISTINCT i.* FROM items i LEFT JOIN aliases a ON i.id=a.id WHERE i.active=1 AND (?='' OR instr(a.normalized,?)>0 OR instr(lower(i.id),?)>0) ORDER BY CASE WHEN a.normalized=? THEN 0 ELSE 1 END,i.ko LIMIT ?""",
                (q, q, q, q, limit),
            )
        )

    def resolve(self, q):
        return list(
            self.db.execute(
                "SELECT i.* FROM items i JOIN aliases a ON i.id=a.id WHERE a.normalized=? AND i.active=1",
                (norm(q),),
            )
        )

    def count(self, id, place):
        r = self.db.execute("SELECT qty FROM stock WHERE id=? AND place=?", (id, place)).fetchone()
        return r[0] if r else None

    def put(self, id, place, qty):
        if place not in ("stash", "bag") or not 0 <= qty <= 1000000:
            raise ValueError("수량 오류")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO stock(id,place,qty) VALUES(?,?,?)", (id, place, qty))

    def pref(self, id):
        return self.db.execute("SELECT * FROM preferences WHERE id=?", (id,)).fetchone()

    def save_pref(self, id, target, locked, known):
        if target is not None and not 0 <= target <= 1000000:
            raise ValueError("목표 수량 오류")
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO preferences VALUES(?,?,?,?)", (id, target, int(locked), int(known))
            )

    def target(self, i):
        p = self.pref(i["id"])
        if p and p["target"] is not None:
            return p["target"], "개인 목표"
        total, uncertain, refs = self.planner.quest_target(i["id"])
        floor = 0
        if (
            i["en"] in KB_TARGETS
            and self.db.execute("SELECT count(*) FROM items WHERE active=1 AND en=?", (i["en"],)).fetchone()[
                0
            ]
            == 1
        ):
            main = [q for q, r in refs if q["cadence"] == "메인"]
            # Unlinked KB targets remain protected; linked floors disappear only when all linked main quests completed.
            if not main or not all(q["state"] == "completed" for q in main):
                floor = KB_TARGETS[i["en"]]
        if total or floor:
            return max(total, floor), "추적 퀘스트 합계 / KB 보수적 목표 중 큰 값"
        if uncertain:
            return None, "수량 미확정 퀘스트"
        if refs and all(q["state"] != "tracking" for q, r in refs):
            return 0, "추적 대상 없음"
        return None, "미설정"

    def advice(self, i):
        id = i["id"]
        p = self.pref(id)
        s = self.count(id, "stash")
        b = self.count(id, "bag")
        t, reason = self.target(i)
        if p and p["locked"]:
            return "보호", "사용자 잠금"
        if t is not None and t > 0:
            if s is None or b is None:
                return "보관/확인", f"{reason}: {t}개, 보유량 일부 미확인"
            if s + b < t:
                return "필수 획득", f"{reason}: {t - s - b}개 부족 (가방 포함, 반출 미확정)"
            if self.planner.quest_target(id)[1]:
                return "보관/확인", "확정 목표 충족, 추가 퀘스트 수량 미확정"
            return "목표 충족", f"{reason}: 창고 {s}, 가방 {b}; 초과분 별도 검토"
        quests = json.loads(i["quests"])
        _, uncertain, refs = self.planner.quest_target(id)
        if uncertain:
            return "보관/확인", "추적 퀘스트 수량 미확정"
        if any(q["state"] == "tracking" for q, r in refs) and t is None:
            return "보관/확인", "추적 퀘스트 연관"
        if quests and not refs:
            return "보관/확인", "해석되지 않은 퀘스트 표기"
        if i["category"] in ("Keys", "Maps", "Quest"):
            return "보관 권장", "LOOT-01/03/11: 열쇠·지도·퀘스트품"
        if i["category"] == "Recipes" and not (p and p["recipe_known"]):
            return "보관 권장", "LOOT-10: 등록 여부 확인"
        if i["category"] in ("Food", "Drink", "Medicine", "ArmorPatches", "Ammunition"):
            return "보급품", "LOOT-02: 출격 보급 필요량 확인"
        if any(x in i["en"].lower() for x in (" bar", "bolt of ", "cloth", "scrap metal")):
            return "직업 확인", "PROF-01/03: 스캐빈저 관련 가능성, 재료 확인"
        if i["en"] in json.loads(self.get("loc_unresolved", "[]")):
            return "확인 필요", "현재 번역 매핑 미확정"
        if i["price"] is None or s is None or b is None:
            return "확인 필요", "가격 또는 보유량 미확인"
        if any(q["state"] == "tracking" for q, r in refs) and t != 0:
            return "퀘스트 확인", "퀘스트/필요량 확인"
        return "판매 비교 후보", "LOOT-06: 기준 단가×수량; 크기·실매입가 미반영, 자동 폐기 없음"
