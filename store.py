"""Local SQLite store with multi-character profiles, safe migrations, and unified recommendations."""

from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path
import sqlite3
import zipfile

from core.app_log import get_logger
from core.profession_cosmetics import ensure_profession_cosmetics_schema
from economy import SCHEMA as ECONOMY_SCHEMA
from inventory import SCHEMA as INVENTORY_SCHEMA

_LOG = get_logger("store")
from locres import clean_text, norm, parse, patch_sources, split_bilingual
from migrations import migrate
from planner import Planner
from profiles import ProfileManager
from quest_names import index_patch_titles
from recommendation import (
    DEFAULT_PRICE,
    ProfileRecommendationCache,
    evaluate_item,
    sync_catalog_objectives,
)

# KB v1.0 QUEST table retained as non-binding reference catalog only.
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
    def __init__(self, path, *, check_same_thread: bool = True):
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=check_same_thread)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA + INVENTORY_SCHEMA + ECONOMY_SCHEMA)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=3000")
        self.planner = Planner(self)
        self.migration_info = migrate(self.db, path)
        ensure_profession_cosmetics_schema(self.db, seed=True)
        from core.ai_commander import ensure_ai_commander_schema

        ensure_ai_commander_schema(self.db)
        self._cache_version = 0
        self.profile_epoch = 0
        self._profile_listeners = []
        self.profiles = ProfileManager(self)
        self.active_profile_id = self._restore_active_profile_id()
        self._rec_cache = ProfileRecommendationCache(self)
        self._db_data_version = self._query_data_version()

    def _query_data_version(self) -> int:
        try:
            row = self.db.execute("PRAGMA data_version").fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0

    def sync_external_changes(self) -> bool:
        """Detect writes made by another process (e.g. START.bat <-> START_WEB.bat) via PRAGMA data_version.

        Returns True when external changes were detected and in-memory caches were invalidated.
        """
        ver = self._query_data_version()
        if ver == self._db_data_version:
            return False
        self._db_data_version = ver
        new_pid = self._restore_active_profile_id()
        if new_pid != self.active_profile_id:
            self.active_profile_id = new_pid
            self.profile_epoch += 1
        self.invalidate_caches()
        _LOG.info(
            "External SQLite write detected (data_version=%d, active_profile=%d); caches reloaded",
            ver, self.active_profile_id,
        )
        return True

    def db_revision_token(self) -> str:
        """Compact cross-process revision signature for lightweight Web UI auto-refresh."""
        self.sync_external_changes()
        try:
            q_cnt = int(
                self.db.execute(
                    "SELECT COUNT(*) FROM HA_UserQuestProgress WHERE profile_id=? AND status IN ('in_progress','pinned')",
                    (self.active_profile_id,),
                ).fetchone()[0]
            )
            q_ver = int(
                self.db.execute(
                    "SELECT COALESCE(MAX(change_id), 0) FROM HA_QuestChangeLog"
                ).fetchone()[0]
            )
            inv_ver = int(
                self.db.execute(
                    "SELECT COALESCE(MAX(rowid), 0) FROM HA_InventoryChange"
                ).fetchone()[0]
            )
            st_sum = int(
                self.db.execute(
                    "SELECT COALESCE(SUM(owned_qty), 0) FROM HA_StashInventory WHERE profile_id=?",
                    (self.active_profile_id,),
                ).fetchone()[0]
            )
            return f"p{self.active_profile_id}:dv{self._db_data_version}:cv{self._cache_version}:qa{q_cnt}:ql{q_ver}:il{inv_ver}:st{st_sum}"
        except sqlite3.Error:
            return f"p{self.active_profile_id}:dv{self._db_data_version}:cv{self._cache_version}"

    def _restore_active_profile_id(self) -> int:
        row = self.db.execute(
            "SELECT profile_id FROM HA_UserProfile WHERE is_active=1 ORDER BY profile_id LIMIT 1"
        ).fetchone()
        if row is not None:
            return int(row["profile_id"])
        row = self.db.execute(
            "SELECT profile_id FROM HA_UserProfile ORDER BY profile_id LIMIT 1"
        ).fetchone()
        if row is not None:
            with self.db:
                self.db.execute(
                    "UPDATE HA_UserProfile SET is_active=1 WHERE profile_id=?", (row["profile_id"],)
                )
            return int(row["profile_id"])
        return 1

    def on_profile_change(self, callback) -> None:
        if callback not in self._profile_listeners:
            self._profile_listeners.append(callback)

    def _on_profile_changed(self, new_profile_id: int) -> None:
        self.active_profile_id = int(new_profile_id)
        self.profile_epoch += 1
        self.invalidate_caches()
        for cb in list(self._profile_listeners):
            try:
                cb(self.active_profile_id, self.profile_epoch)
            except Exception:
                pass

    def invalidate_caches(self) -> None:
        self._cache_version += 1
        if hasattr(self, "_rec_cache") and self._rec_cache is not None:
            self._rec_cache.invalidate()
        if hasattr(self, "planner") and self.planner is not None:
            self.planner.invalidate()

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
            from core.ai_commander import reapply_custom_items

            reapply_custom_items(self)
            sync_catalog_objectives(self)
            self.set("item_source_sha", hashlib.sha256(raw).hexdigest())
            self.db.execute("INSERT INTO history(kind,detail) VALUES(?,?)", ("items", str(len(ids))))
        self.invalidate_caches()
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
                texts = {clean_text(t) for _, _, t in valid if clean_text(t)}
                if len(texts) != 1:
                    ambiguous.append(en)
                    continue
                display = next(iter(texts))
                s = split_bilingual(display)
                new = clean_text(s[0]) if s and norm(s[1]) == norm(en) else display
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
        self.invalidate_caches()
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
        """Read active character's stash/bag count (None = unknown, never 0)."""
        if place == "shared_stash":
            qty, _ = self.profiles.get_shared_stash(id)
            return qty
        r = self.db.execute(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=? AND item_id=? AND location=?",
            (self.active_profile_id, id, place),
        ).fetchone()
        if r is not None:
            return int(r[0])
        # Legacy fallback ONLY for legacy profile if raw SQL inserted into `stock`.
        if self.profiles.active().is_legacy:
            r2 = self.db.execute("SELECT qty FROM stock WHERE id=? AND place=?", (id, place)).fetchone()
            if r2 is not None:
                return int(r2[0])
        return None

    def put(self, id, place, qty):
        """Write active character's stash/bag count (or delete when qty is None)."""
        if place not in ("stash", "bag"):
            raise ValueError("수량 오류")
        if qty is not None and (type(qty) is not int or not 0 <= qty <= 1000000):
            raise ValueError("수량 오류")
        pid = self.active_profile_id
        is_legacy = self.profiles.active().is_legacy
        with self.db:
            if qty is None:
                self.db.execute(
                    "DELETE FROM HA_StashInventory WHERE profile_id=? AND item_id=? AND location=?",
                    (pid, id, place),
                )
                if is_legacy:
                    self.db.execute("DELETE FROM stock WHERE id=? AND place=?", (id, place))
            else:
                self.db.execute(
                    """INSERT INTO HA_StashInventory(
                        profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                    ) VALUES(?, ?, ?, ?, 0, 'manual', CURRENT_TIMESTAMP)
                    ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                        owned_qty=excluded.owned_qty, updated_at=CURRENT_TIMESTAMP""",
                    (pid, id, place, qty),
                )
                if is_legacy:
                    self.db.execute("INSERT OR REPLACE INTO stock(id,place,qty) VALUES(?,?,?)", (id, place, qty))
        self.invalidate_caches()

    def pref(self, id):
        r = self.db.execute(
            """SELECT item_id AS id, custom_target_qty AS target, locked, recipe_known
               FROM HA_ProfilePreference WHERE profile_id=? AND item_id=?""",
            (self.active_profile_id, id),
        ).fetchone()
        if r is not None:
            return r
        if self.profiles.active().is_legacy:
            return self.db.execute("SELECT * FROM preferences WHERE id=?", (id,)).fetchone()
        return None

    def save_pref(self, id, target, locked, known):
        if target is not None and (type(target) is not int or not 0 <= target <= 1000000):
            raise ValueError("목표 수량 오류")
        pid = self.active_profile_id
        is_legacy = self.profiles.active().is_legacy
        with self.db:
            self.db.execute(
                """INSERT INTO HA_ProfilePreference(
                    profile_id, item_id, custom_target_qty, locked, recipe_known, manual_rule, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(profile_id, item_id) DO UPDATE SET
                    custom_target_qty=excluded.custom_target_qty,
                    locked=excluded.locked,
                    recipe_known=excluded.recipe_known,
                    manual_rule=excluded.manual_rule,
                    updated_at=CURRENT_TIMESTAMP""",
                (pid, id, target, int(bool(locked)), int(bool(known)), "ALWAYS_KEEP" if locked else "AUTO"),
            )
            if is_legacy:
                self.db.execute(
                    "INSERT OR REPLACE INTO preferences VALUES(?,?,?,?)",
                    (id, target, int(bool(locked)), int(bool(known))),
                )
        self.invalidate_caches()

    def recommend(self, item_id: str, high_price: int = DEFAULT_PRICE):
        """Single unified recommendation API shared across UI, hover, swaps, and diagnostics."""
        return evaluate_item(self, item_id, high_price)

    def target(self, i):
        """Return (effective_goal, reason) using the shared recommendation engine.

        Personal target = 0 NEVER erases an active in-progress quest's required quantity.
        """
        decision = evaluate_item(self, i["id"])
        if decision.has_active_quest:
            if decision.quest_uncertain:
                return None, f"수량/충돌 확인 필요 ({decision.quest_reason})"
            quest_req = decision.required_total or 0
            if decision.personal_target is not None and decision.personal_target > quest_req:
                return decision.personal_target, f"개인 목표 ({decision.quest_reason} 포함)"
            return quest_req, f"진행 퀘스트 ({decision.quest_reason})"
        if decision.personal_target is not None:
            return decision.personal_target, "개인 목표"
        if decision.quest_uncertain:
            return None, "퀘스트 연결 확인 필요"
        if decision.reference_candidates:
            return 0, f"참고 후보(미수락): {decision.reference_candidates[0]}"
        return None, "미설정"

    def advice(self, i):
        """Return (label, detail) backed directly by the shared recommendation engine."""
        decision = evaluate_item(self, i["id"])
        return decision.advice_label, decision.advice_detail
