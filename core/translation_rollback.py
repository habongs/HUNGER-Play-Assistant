"""Korean patch translation history inspector and 1-click rollback engine (`v1.3.0`).

Operates strictly on catalog localization columns (`items.ko`, `translation_history`,
`settings['loc_hash']`) while preserving 100% of personal inventory, quest progress,
and historical search aliases.
"""

from __future__ import annotations

import json
from typing import Any


def list_translation_batches(store, *, preview_limit: int = 6) -> dict[str, Any]:
    """Return current localization status and chronological patch batches (newest first)."""
    db = store.db
    loc_hash = str(store.get("loc_hash", "") or "")
    loc_mode = str(store.get("loc_mode", "") or "")

    totals_row = db.execute(
        """SELECT COUNT(*) AS total_active,
                   COALESCE(SUM(CASE WHEN ko != base_ko THEN 1 ELSE 0 END), 0) AS customized_count
           FROM items WHERE active=1"""
    ).fetchone()
    total_active = int(totals_row["total_active"] or 0) if totals_row else 0
    customized_count = int(totals_row["customized_count"] or 0) if totals_row else 0

    batch_rows = db.execute(
        """SELECT hash,
                  MIN(rowid) AS min_rowid,
                  MAX(rowid) AS max_rowid,
                  MAX(ts) AS imported_at,
                  COUNT(*) AS changed_count
           FROM translation_history
           WHERE COALESCE(hash, '') != ''
           GROUP BY hash
           ORDER BY MAX(rowid) DESC"""
    ).fetchall()

    batches: list[dict[str, Any]] = []
    safe_preview = max(1, min(int(preview_limit), 25))
    for idx, brow in enumerate(batch_rows):
        sha = str(brow["hash"])
        samples_raw = db.execute(
            """SELECT th.id, th.old, th.new, COALESCE(i.en, th.id) AS en
               FROM translation_history th
               LEFT JOIN items i ON i.id = th.id
               WHERE th.hash = ?
               ORDER BY th.rowid ASC
               LIMIT ?""",
            (sha, safe_preview),
        ).fetchall()
        batches.append(
            {
                "sha": sha,
                "short_sha": sha[:12],
                "imported_at": str(brow["imported_at"] or ""),
                "changed_count": int(brow["changed_count"] or 0),
                "is_current": (sha == loc_hash) or (idx == 0 and not loc_hash),
                "is_latest": idx == 0,
                "sample_changes": [
                    {
                        "item_id": str(s["id"]),
                        "en": str(s["en"]),
                        "old": str(s["old"]),
                        "new": str(s["new"]),
                    }
                    for s in samples_raw
                ],
            }
        )

    return {
        "loc_hash": loc_hash,
        "short_loc_hash": loc_hash[:12] if loc_hash else "",
        "loc_mode": loc_mode,
        "total_active_items": total_active,
        "customized_count": customized_count,
        "batch_count": len(batches),
        "can_undo_latest": len(batches) > 0,
        "can_reset_to_base": customized_count > 0 or len(batches) > 0,
        "batches": batches,
    }


def rollback_translation_batch(
    store,
    *,
    mode: str = "undo_latest",
    target_sha: str | None = None,
) -> dict[str, Any]:
    """Roll back Korean patch item translations safely inside a single SQLite transaction.

    Supported ``mode`` values:
      - ``"undo_latest"``: Undo the most recent translation patch batch.
      - ``"restore_to"``: Undo all translation batches strictly newer than ``target_sha``
        so the catalog returns to the exact state right after ``target_sha`` was applied.
      - ``"reset_base"``: Restore ``items.ko = items.base_ko`` across all items and clear patch batches.
    """
    clean_mode = (mode or "undo_latest").strip().lower()
    if clean_mode not in ("undo_latest", "restore_to", "reset_base"):
        raise ValueError(f"지원하지 않는 번역 롤백 모드입니다: {mode}")

    db = store.db
    reverted_items = 0

    with db:
        if clean_mode == "reset_base":
            diff_rows = db.execute(
                "SELECT id, en, ko, base_ko FROM items WHERE ko != base_ko"
            ).fetchall()
            for r in diff_rows:
                db.execute("UPDATE items SET ko = base_ko WHERE id = ?", (r["id"],))
                store.alias(r["id"], r["base_ko"])
                store.alias(r["id"], f"{r['base_ko']} ({r['en']})")
                reverted_items += 1
            db.execute("DELETE FROM translation_history")
            store.set("loc_hash", "")
            store.set("loc_unresolved", "[]")
            new_hash = ""
        else:
            if clean_mode == "undo_latest":
                top = db.execute(
                    """SELECT hash, MIN(rowid) AS min_rid
                       FROM translation_history
                       WHERE COALESCE(hash, '') != ''
                       GROUP BY hash
                       ORDER BY MAX(rowid) DESC
                       LIMIT 1"""
                ).fetchone()
                if top is None:
                    raise ValueError("되돌릴 한글패치 번역 이력이 없습니다.")
                cutoff_rowid = int(top["min_rid"])
            else:
                sha = (target_sha or "").strip()
                if not sha:
                    raise ValueError("복원할 대상 패치 해시(target_sha)를 지정하세요.")
                anchor = db.execute(
                    "SELECT MAX(rowid) AS max_rid FROM translation_history WHERE hash = ?",
                    (sha,),
                ).fetchone()
                if anchor is None or anchor["max_rid"] is None:
                    raise ValueError(f"해당 번역 이력({sha[:12]})을 찾을 수 없습니다.")
                cutoff_rowid = int(anchor["max_rid"]) + 1

            undo_rows = db.execute(
                """SELECT rowid, id, old, new, hash
                   FROM translation_history
                   WHERE rowid >= ?
                   ORDER BY rowid DESC""",
                (cutoff_rowid,),
            ).fetchall()

            seen_ids: set[str] = set()
            for urow in undo_rows:
                iid = str(urow["id"])
                old_ko = str(urow["old"])
                db.execute("UPDATE items SET ko = ? WHERE id = ?", (old_ko, iid))
                store.alias(iid, old_ko)
                seen_ids.add(iid)
            reverted_items = len(seen_ids)
            db.execute("DELETE FROM translation_history WHERE rowid >= ?", (cutoff_rowid,))

            rem = db.execute(
                """SELECT hash FROM translation_history
                   WHERE COALESCE(hash, '') != ''
                   ORDER BY rowid DESC LIMIT 1"""
            ).fetchone()
            new_hash = str(rem["hash"]) if rem else ""
            store.set("loc_hash", new_hash)

        from recommendation import sync_catalog_objectives

        sync_catalog_objectives(store)
        db.execute(
            "INSERT INTO history(kind, detail) VALUES(?, ?)",
            (
                "translation_rollback",
                json.dumps(
                    {
                        "mode": clean_mode,
                        "target_sha": target_sha or "",
                        "reverted_items": reverted_items,
                        "active_sha": new_hash,
                    },
                    ensure_ascii=False,
                ),
            ),
        )

    store.invalidate_caches()
    return {
        "ok": True,
        "mode": clean_mode,
        "reverted_items": reverted_items,
        "active_loc_hash": new_hash,
        "history": list_translation_batches(store),
    }
