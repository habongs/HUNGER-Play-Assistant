"""Offline UE5 Compact v1 `Game.locres` Bilingual (`한글 (English)`) Preview & Export Builder.

Safety & Policy Compliance (`AGENTS.md` Rules 2 & 4):
  - Strictly offline utility: NEVER reads, modifies, or writes inside any Steam / HUNGER game
    installation directory (`steamapps`, `Content/Paks`, etc.). Output paths inside game folders
    are hard-rejected with `PermissionError`.
  - Preserves NPC dialogue & prose untouched in Korean while appending `(English)` to non-dialogue
    domain labels (items, recipes, skills, skill branches, places/landmarks, professions, quest
    titles, cosmetics, and loot containers) matched deterministically by Unreal `source_hash`
    (`UTF-32-LE IEEE CRC32`) via `HA_CanonicalDictionary`.
  - Note on UE5 IoStore packaging: HUNGER's Korean patch distributes `Hunger-Korean-EA_P.pak`,
    `.ucas`, and `.utoc` where `Game.locres` is stored inside `.pak` and `.ucas` (with chunk byte
    lengths & SHA-1 hashes indexed in `.utoc`). Because appending `(English)` changes `.locres`
    byte length, using a modified `Game.locres` in UE5 requires offline IoStore repacking (e.g.,
    `retoc` / `UnrealPak`), and modifying game Paks carries user-side EAC policy responsibility.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from core.canonical_dictionary import (
    CANONICAL_PROFESSIONS,
    format_bilingual,
    sync_canonical_dictionary,
    ue_candidate_hashes,
)
from core.paths import app_home_dir
import locres


_FORBIDDEN_PATH_TOKENS = (
    "steamapps",
    "content\\paks",
    "content/paks",
    "epic games",
    "easyanticheat",
)
_DIALOGUE_END_RE = re.compile(r"[\.!\?…]$|(?:어요|아요|네요|군요|시오|세요|했다|였다|한다|된다|이다)\.?$")


def _assert_safe_export_dir(out_dir: Path) -> None:
    resolved = str(out_dir.resolve()).lower()
    for tok in _FORBIDDEN_PATH_TOKENS:
        if tok in resolved:
            raise PermissionError(
                f"EAC 안전 수칙(AGENTS.md Rule 2): 게임 설치/Pak 폴더 내부로는 출력할 수 없습니다 ({out_dir})"
            )


def _is_dialogue_or_prose(ns: str, pure_ko: str) -> bool:
    if ns == "NPCDialogues":
        return True
    if not pure_ko or "\n" in pure_ko or len(pure_ko) > 36:
        return True
    if _DIALOGUE_END_RE.search(pure_ko):
        return True
    return False


def _collect_hash_to_english_map(db: sqlite3.Connection | None) -> dict[int, tuple[str, str]]:
    """Build `{ue_source_hash: (entity_type, canonical_english)}` across all non-dialogue domains."""
    mapping: dict[int, tuple[str, str]] = {}

    def _register(etype: str, en_text: str) -> None:
        en_clean = locres.clean_text(en_text)
        if not en_clean:
            return
        for idx, h in enumerate(ue_candidate_hashes(en_clean)):
            # Exact hash (idx == 0) always wins; variant hashes only fill empty slots
            if idx == 0 or h not in mapping:
                mapping[h] = (etype, en_clean)

    # 1. Built-in static seeds (always available even without a DB file)
    for _pkey, pen, _pko, _pals in CANONICAL_PROFESSIONS:
        _register("profession", pen)
    try:
        from growth_seed import MASTERY_BRANCHES, SEED_SKILLS

        for b in MASTERY_BRANCHES:
            _register("branch", str(b.get("name_en") or ""))
        for sk in SEED_SKILLS:
            _register("skill", str(sk.get("name_en") or ""))
    except Exception:
        pass
    try:
        from quest_chain_seed import SEED_QUEST_CHAINS

        for q in SEED_QUEST_CHAINS:
            _register("quest", str(q.get("title_en") or ""))
    except Exception:
        pass
    try:
        from quest_map_guide import EXPEDITION_MAPS, MAP_LANDMARKS, QUEST_MAP_PINS

        for minfo in EXPEDITION_MAPS.values():
            _register("place", minfo.name_en)
        for lms in MAP_LANDMARKS.values():
            for lm in lms:
                lbl = str(lm.get("label") or "").strip()
                if lbl:
                    _register("place", lbl.title().replace("'S", "'s"))
        for pin in QUEST_MAP_PINS:
            _register("quest", pin.title_en)
            _register("place", pin.landmark_en)
    except Exception:
        pass

    # 2. SQLite Canonical Dictionary & Items Catalog (read-only)
    if db is not None:
        has_dict = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='HA_CanonicalDictionary'"
        ).fetchone()
        if has_dict:
            for etype, name_en, h_val in db.execute(
                "SELECT entity_type, name_en, ue_source_hash FROM HA_CanonicalDictionary"
            ):
                _register(str(etype), str(name_en))
                if h_val:
                    mapping.setdefault(int(h_val), (str(etype), locres.clean_text(name_en)))
        has_items = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'"
        ).fetchone()
        if has_items:
            for (en_item,) in db.execute("SELECT en FROM items WHERE active=1"):
                _register("item", str(en_item))

    return mapping


def build_extended_bilingual_locres(
    patch_path: str | Path,
    *,
    db: sqlite3.Connection | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Build an extended non-dialogue bilingual `Game.locres` in memory (and optionally export offline).

    Starts from the patch's `bilingual` edition if present (preserving all 2,113 existing item/quest
    bilingual strings), or `korean` / standalone `Game.locres`, and appends `(English)` to all
    remaining non-dialogue `place`, `skill`, `branch`, `profession`, `quest`, `cosmetic`, `container`,
    and `item` entries matched by `ue_source_hash`.
    """
    sources = locres.patch_sources(patch_path)
    base_raw = sources.get("bilingual") or sources.get("korean") or sources.get("active")
    if base_raw is None:
        raise ValueError("입력 파일에서 Game.locres를 찾지 못했습니다.")
    pure_ko_records = locres.parse(sources["korean"]) if "korean" in sources else None
    base_records = locres.parse(base_raw)

    hash_map = _collect_hash_to_english_map(db)
    stats: Counter[str] = Counter()
    sample_changes: list[dict[str, str]] = []
    out_records: dict[tuple[str, str], tuple[int, str]] = {}

    for (ns, key), (source_hash, cur_text) in base_records.items():
        cleaned = locres.clean_text(cur_text)
        pure_ko = (
            locres.clean_text(pure_ko_records[(ns, key)][1])
            if (pure_ko_records and (ns, key) in pure_ko_records)
            else (locres.split_bilingual(cleaned)[0] if locres.split_bilingual(cleaned) else cleaned)
        )

        # Already bilingual in base `한영 병기`
        if locres.split_bilingual(cleaned) is not None:
            out_records[(ns, key)] = (source_hash, cur_text)
            stats["already_bilingual"] += 1
            continue

        # Preserve dialogue & long narrative sentences in pure Korean
        if _is_dialogue_or_prose(ns, pure_ko):
            out_records[(ns, key)] = (source_hash, cur_text)
            stats["dialogue_or_prose_preserved"] += 1
            continue

        hit = hash_map.get(int(source_hash))
        if hit is not None:
            etype, en_name = hit
            new_text = format_bilingual(pure_ko, en_name)
            if new_text != cleaned:
                out_records[(ns, key)] = (source_hash, new_text)
                stats[f"added_{etype}"] += 1
                if len(sample_changes) < 25:
                    sample_changes.append(
                        {
                            "entity_type": etype,
                            "ns": ns,
                            "key": key,
                            "before": cleaned,
                            "after": new_text,
                        }
                    )
                continue

        out_records[(ns, key)] = (source_hash, cur_text)
        stats["unchanged_ui_or_unmapped"] += 1

    serialized = locres.serialize(out_records)
    # Round-trip integrity verification
    reparsed = locres.parse(serialized)
    if len(reparsed) != len(base_records):
        raise RuntimeError(f"LocRes 직렬화 검증 실패: {len(reparsed)} != {len(base_records)}")

    exported_locres_path = ""
    exported_report_path = ""
    if out_dir is not None:
        out_p = Path(out_dir)
        _assert_safe_export_dir(out_p)
        out_p.mkdir(parents=True, exist_ok=True)
        loc_file = out_p / "Game.locres"
        rep_file = out_p / "bilingual_diff_report.json"
        loc_file.write_bytes(serialized)
        exported_locres_path = str(loc_file)
        exported_report_path = str(rep_file)

    report = {
        "total_entries": len(out_records),
        "input_bytes": len(base_raw),
        "output_bytes": len(serialized),
        "counts": dict(stats),
        "sample_added_bilingual": sample_changes,
        "exported_locres": exported_locres_path,
        "exported_report": exported_report_path,
        "iostore_and_eac_note": (
            "UE5 IoStore 안내: 배포된 한글패치의 Hunger-Korean-EA_P.pak/.ucas/.utoc는 내부 청크 길이와 "
            "SHA-1 해시를 검증하므로, 문자열 길이가 늘어난 Game.locres를 실제 패치 컨테이너로 묶으려면 "
            "오프라인 IoStore 리패커(retoc 등)가 필요하며 게임 파일 변조 시 EAC 정책 유의가 필요합니다."
        ),
    }
    if exported_report_path:
        Path(exported_report_path).write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return report


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Offline UE5 Compact v1 Game.locres non-dialogue bilingual preview/export builder"
    )
    ap.add_argument("patch_path", help="Path to 'Hunger 한글패치.zip' or standalone 'Game.locres'")
    ap.add_argument(
        "--out-dir",
        default="",
        help="Safe non-game local output folder for Game.locres + bilingual_diff_report.json (omit for dry-run)",
    )
    ap.add_argument(
        "--db",
        default="",
        help="Optional read-only SQLite DB path (defaults to local hunger.sqlite3 if present)",
    )
    args = ap.parse_args()

    db_conn: sqlite3.Connection | None = None
    db_file = Path(args.db) if args.db else (app_home_dir() / "hunger.sqlite3")
    if db_file.is_file():
        # Copy into an in-memory connection so live personal DB is strictly untouched (`?mode=ro`)
        ro = sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True)
        db_conn = sqlite3.connect(":memory:")
        try:
            ro.backup(db_conn)
        finally:
            ro.close()
        sync_canonical_dictionary(db_conn, propagate_to_catalog=False)

    try:
        report = build_extended_bilingual_locres(
            args.patch_path,
            db=db_conn,
            out_dir=(args.out_dir or None),
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        if db_conn is not None:
            db_conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
