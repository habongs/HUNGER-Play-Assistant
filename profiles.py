"""Multi-character profile & account shared-stash management.

- Multiple profiles of the same Living character type are supported (distinguished by nickname).
- Switching profiles increments `store.profile_epoch` and invalidates caches so late OCR
  responses from another character can never leak across profiles.
- Account shared stash lives at `profile_id = 0, location = 'shared_stash'` and is NEVER
  duplicated per character; it is summed into a character's available stock ONLY when
  `shared_usable = 1` is explicitly confirmed.
"""

from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from growth_seed import LIVING_BY_KEY, LIVING_CHARACTERS, SEED_BUILDS


SHARED_PROFILE_ID = 0


@dataclass(frozen=True)
class Profile:
    profile_id: int
    profile_name: str
    character_key: str
    character_level: int
    mastery_points: int
    active_build_id: str | None
    primary_profession: str
    primary_prof_level: int
    secondary_profession: str
    secondary_prof_level: int
    is_legacy: bool
    is_active: bool

    @property
    def character_label(self) -> str:
        meta = LIVING_BY_KEY.get(self.character_key.lower())
        if meta:
            return f"{meta['name_ko']} ({meta['name_en']})"
        return self.character_key

    @property
    def display_tag(self) -> str:
        meta = LIVING_BY_KEY.get(self.character_key.lower())
        char_ko = meta["name_ko"] if meta else self.character_key
        return f"{self.profile_name} · {char_ko} Lv.{self.character_level}"


def _clean_name(value: str) -> str:
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("프로필 별명을 한 줄로 입력하세요.")
    cleaned = " ".join(value.split())
    if not 1 <= len(cleaned) <= 48:
        raise ValueError("프로필 별명은 1~48자로 입력하세요.")
    return cleaned


def _clean_level(value: int) -> int:
    if type(value) is not int or not 1 <= value <= 100:
        raise ValueError("캐릭터 레벨은 1~100 사이의 정수로 입력하세요.")
    return value


def _clean_points(value: int) -> int:
    if type(value) is not int or not 0 <= value <= 91:
        raise ValueError("잔여 숙련 포인트는 0~91 사이의 정수로 입력하세요.")
    return value


def _row_to_profile(row: sqlite3.Row) -> Profile:
    return Profile(
        profile_id=int(row["profile_id"]),
        profile_name=str(row["profile_name"]),
        character_key=str(row["character_key"]),
        character_level=int(row["character_level"]),
        mastery_points=int(row["mastery_points"]),
        active_build_id=row["active_build_id"],
        primary_profession=str(row["primary_profession"] or ""),
        primary_prof_level=int(row["primary_prof_level"] or 0),
        secondary_profession=str(row["secondary_profession"] or ""),
        secondary_prof_level=int(row["secondary_prof_level"] or 0),
        is_legacy=bool(row["is_legacy"]),
        is_active=bool(row["is_active"]),
    )


class ProfileManager:
    def __init__(self, store):
        self.store = store
        self.db = store.db

    def list_profiles(self) -> list[Profile]:
        rows = self.db.execute(
            "SELECT * FROM HA_UserProfile ORDER BY is_active DESC, profile_id ASC"
        ).fetchall()
        return [_row_to_profile(r) for r in rows]

    def get(self, profile_id: int) -> Profile | None:
        row = self.db.execute(
            "SELECT * FROM HA_UserProfile WHERE profile_id=?", (int(profile_id),)
        ).fetchone()
        return _row_to_profile(row) if row else None

    def active(self) -> Profile:
        row = self.db.execute(
            "SELECT * FROM HA_UserProfile WHERE profile_id=?", (self.store.active_profile_id,)
        ).fetchone()
        if row is None:
            row = self.db.execute(
                "SELECT * FROM HA_UserProfile WHERE is_active=1 ORDER BY profile_id LIMIT 1"
            ).fetchone()
        if row is None:
            row = self.db.execute(
                "SELECT * FROM HA_UserProfile ORDER BY profile_id LIMIT 1"
            ).fetchone()
        if row is None:
            return self.create("기본 캐릭터", "gabriel", 1, activate=True)
        return _row_to_profile(row)

    def needs_setup(self) -> bool:
        return self.store.get("profile.setup_needed", "0") == "1"

    def mark_setup_done(self) -> None:
        with self.db:
            self.store.set("profile.setup_needed", "0")

    def _validate_build_for_profile(self, build_id: str | None, profile_id: int | None) -> str | None:
        if not build_id:
            return None
        row = self.db.execute(
            "SELECT profile_id, is_preset FROM HA_Build WHERE build_id=?", (build_id,)
        ).fetchone()
        if row is None:
            raise ValueError("선택한 빌드가 존재하지 않습니다.")
        owner_pid = int(row["profile_id"])
        is_preset = int(row["is_preset"])
        if owner_pid == 0 and is_preset == 1:
            return build_id
        if profile_id is not None and owner_pid == int(profile_id):
            return build_id
        raise ValueError("다른 캐릭터 소유의 개인 빌드는 직접 선택하거나 연결할 수 없습니다.")

    def _sync_profile_professions_in_tx(
        self, profile_id: int, p1: str, p1l: int, p2: str, p2l: int
    ) -> None:
        has_tbl = self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_professions'"
        ).fetchone()
        if not has_tbl:
            return
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(HA_professions)").fetchall()}
        if "profile_id" not in cols:
            return
        for pname, plvl in ((p1, p1l), (p2, p2l)):
            cleaned = (pname or "").strip()
            if cleaned:
                self.db.execute(
                    """INSERT INTO HA_professions(profile_id, name, level) VALUES(?, ?, ?)
                       ON CONFLICT(profile_id, name) DO UPDATE SET level=excluded.level""",
                    (int(profile_id), cleaned, max(0, int(plvl))),
                )

    def create(
        self,
        profile_name: str,
        character_key: str = "gabriel",
        character_level: int = 1,
        *,
        mastery_points: int = 0,
        active_build_id: str | None = "preset_farming_efficiency",
        primary_profession: str = "",
        primary_prof_level: int = 0,
        secondary_profession: str = "",
        secondary_prof_level: int = 0,
        activate: bool = True,
    ) -> Profile:
        name = _clean_name(profile_name)
        lvl = _clean_level(character_level)
        pts = _clean_points(mastery_points)
        ckey = (character_key or "gabriel").strip().lower()
        if not ckey or len(ckey) > 32:
            raise ValueError("캐릭터 종류를 확인하세요.")
        validated_build = self._validate_build_for_profile(active_build_id, None)
        p1 = primary_profession.strip().lower()
        p1l = max(0, int(primary_prof_level))
        p2 = secondary_profession.strip().lower()
        p2l = max(0, int(secondary_prof_level))
        with self.db:
            if activate:
                self.db.execute("UPDATE HA_UserProfile SET is_active=0")
            cur = self.db.execute(
                """INSERT INTO HA_UserProfile(
                    profile_name, character_key, character_level, mastery_points,
                    active_build_id, primary_profession, primary_prof_level,
                    secondary_profession, secondary_prof_level, is_legacy, is_active
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (
                    name, ckey, lvl, pts, validated_build,
                    p1, p1l, p2, p2l,
                    1 if activate else 0,
                ),
            )
            pid = int(cur.lastrowid)
            for b in SEED_BUILDS:
                bid = b["build_id"]
                self.db.execute(
                    """INSERT OR IGNORE INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible)
                       VALUES(?, ?, ?, 0)""",
                    (pid, bid, 1 if bid == validated_build else 0),
                )
            self._sync_profile_professions_in_tx(pid, p1, p1l, p2, p2l)
            self.store.set("profile.setup_needed", "0")
            if activate:
                self.store.set("profile.active_id", str(pid))
        if activate:
            self.store._on_profile_changed(pid)
        return self.get(pid)

    def update(
        self,
        profile_id: int,
        *,
        profile_name: str | None = None,
        character_key: str | None = None,
        character_level: int | None = None,
        mastery_points: int | None = None,
        active_build_id: str | None = None,
        primary_profession: str | None = None,
        primary_prof_level: int | None = None,
        secondary_profession: str | None = None,
        secondary_prof_level: int | None = None,
        clear_legacy_flag: bool = False,
    ) -> Profile:
        current = self.get(profile_id)
        if current is None:
            raise ValueError("수정할 프로필을 찾을 수 없습니다.")
        new_name = _clean_name(profile_name) if profile_name is not None else current.profile_name
        new_char = (character_key or current.character_key).strip().lower()
        new_lvl = _clean_level(character_level) if character_level is not None else current.character_level
        new_pts = _clean_points(mastery_points) if mastery_points is not None else current.mastery_points
        new_build = (
            self._validate_build_for_profile(active_build_id, profile_id)
            if active_build_id is not None
            else current.active_build_id
        )
        p1 = primary_profession.strip().lower() if primary_profession is not None else current.primary_profession
        p1l = max(0, int(primary_prof_level)) if primary_prof_level is not None else current.primary_prof_level
        p2 = secondary_profession.strip().lower() if secondary_profession is not None else current.secondary_profession
        p2l = max(0, int(secondary_prof_level)) if secondary_prof_level is not None else current.secondary_prof_level
        is_legacy = 0 if clear_legacy_flag else int(current.is_legacy)
        with self.db:
            self.db.execute(
                """UPDATE HA_UserProfile
                   SET profile_name=?, character_key=?, character_level=?, mastery_points=?,
                       active_build_id=?, primary_profession=?, primary_prof_level=?,
                       secondary_profession=?, secondary_prof_level=?, is_legacy=?,
                       updated_at=CURRENT_TIMESTAMP
                   WHERE profile_id=?""",
                (new_name, new_char, new_lvl, new_pts, new_build, p1, p1l, p2, p2l, is_legacy, profile_id),
            )
            if new_build:
                self.db.execute(
                    "UPDATE HA_UserBuild SET is_active=0 WHERE profile_id=?", (profile_id,)
                )
                self.db.execute(
                    """INSERT INTO HA_UserBuild(profile_id, build_id, is_active, compare_visible)
                       VALUES(?, ?, 1, 0)
                       ON CONFLICT(profile_id, build_id) DO UPDATE SET
                           is_active=1, updated_at=CURRENT_TIMESTAMP""",
                    (profile_id, new_build),
                )
            self._sync_profile_professions_in_tx(profile_id, p1, p1l, p2, p2l)
            self.store.set("profile.setup_needed", "0")
        self.store.invalidate_caches()
        return self.get(profile_id)

    def switch(self, profile_id: int) -> Profile:
        """Switch active profile atomically and invalidate all pending OCR & caches."""
        target = self.get(profile_id)
        if target is None:
            raise ValueError("선택한 캐릭터 프로필이 존재하지 않습니다.")
        with self.db:
            self.db.execute("UPDATE HA_UserProfile SET is_active=0")
            self.db.execute(
                "UPDATE HA_UserProfile SET is_active=1, updated_at=CURRENT_TIMESTAMP WHERE profile_id=?",
                (profile_id,),
            )
            self.store.set("profile.active_id", str(profile_id))
            self.store.set("profile.setup_needed", "0")
        self.store._on_profile_changed(profile_id)
        return self.get(profile_id)

    def delete(self, profile_id: int) -> Profile:
        all_profiles = self.list_profiles()
        if len(all_profiles) <= 1:
            raise ValueError("최소 1개의 캐릭터 프로필은 남겨 두어야 합니다.")
        if not any(p.profile_id == profile_id for p in all_profiles):
            raise ValueError("삭제할 프로필을 찾을 수 없습니다.")
        fallback = next(p for p in all_profiles if p.profile_id != profile_id)
        with self.db:
            for tbl in (
                "HA_StashInventory",
                "HA_ProfilePreference",
                "HA_UserQuestProgress",
                "HA_UserObjectiveProgress",
                "HA_UserSkill",
                "HA_UserBuild",
                "HA_MapBookmark",
                "HA_InventoryChange",
                "HA_raids",
                "HA_professions",
                "HA_recipe_jobs",
            ):
                if self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
                ).fetchone():
                    self.db.execute(f"DELETE FROM {tbl} WHERE profile_id=?", (profile_id,))
            owned_bids = [
                r[0]
                for r in self.db.execute(
                    "SELECT build_id FROM HA_Build WHERE profile_id=? AND is_preset=0",
                    (profile_id,),
                ).fetchall()
            ]
            for bid in owned_bids:
                self.db.execute("DELETE FROM HA_BuildStep WHERE build_id=?", (bid,))
                self.db.execute("DELETE FROM HA_UserBuild WHERE build_id=?", (bid,))
                self.db.execute("DELETE FROM HA_Build WHERE build_id=?", (bid,))
            self.db.execute("DELETE FROM HA_UserProfile WHERE profile_id=?", (profile_id,))
            if self.store.active_profile_id == profile_id:
                self.db.execute("UPDATE HA_UserProfile SET is_active=0")
                self.db.execute(
                    "UPDATE HA_UserProfile SET is_active=1 WHERE profile_id=?",
                    (fallback.profile_id,),
                )
                self.store.set("profile.active_id", str(fallback.profile_id))
        new_active = fallback.profile_id if self.store.active_profile_id == profile_id else self.store.active_profile_id
        self.store._on_profile_changed(new_active)
        return self.active()

    # --- Account Shared Stash (stored once at profile_id=0; NEVER duplicated per character) ---
    def get_shared_stash(self, item_id: str) -> tuple[int | None, bool]:
        """Return (quantity_or_None, confirmed_usable) for account-wide shared stash."""
        row = self.db.execute(
            """SELECT owned_qty, shared_usable FROM HA_StashInventory
               WHERE profile_id=? AND item_id=? AND location='shared_stash'""",
            (SHARED_PROFILE_ID, item_id),
        ).fetchone()
        if not row:
            return None, False
        return int(row["owned_qty"]), bool(row["shared_usable"])

    def set_shared_stash(
        self, item_id: str, quantity: int | None, *, shared_usable: bool = False
    ) -> None:
        """Record or clear account shared stash for an item (never replicated per character)."""
        with self.db:
            if quantity is None:
                self.db.execute(
                    """DELETE FROM HA_StashInventory
                       WHERE profile_id=? AND item_id=? AND location='shared_stash'""",
                    (SHARED_PROFILE_ID, item_id),
                )
            else:
                if type(quantity) is not int or not 0 <= quantity <= 1_000_000:
                    raise ValueError("공용 보관함 수량은 0~1,000,000 사이의 정수로 입력하세요.")
                self.db.execute(
                    """INSERT INTO HA_StashInventory(
                        profile_id, item_id, location, owned_qty, shared_usable, source, updated_at
                    ) VALUES(?, ?, 'shared_stash', ?, ?, 'manual', CURRENT_TIMESTAMP)
                    ON CONFLICT(profile_id, item_id, location) DO UPDATE SET
                        owned_qty=excluded.owned_qty,
                        shared_usable=excluded.shared_usable,
                        updated_at=CURRENT_TIMESTAMP""",
                    (SHARED_PROFILE_ID, item_id, quantity, int(bool(shared_usable))),
                )
        self.store.invalidate_caches()
