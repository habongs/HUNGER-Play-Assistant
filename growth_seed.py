"""Reviewed non-combat character progression & build seed loader (`games/hunger/data/growth_seed.json`).

Strictly non-combat utility/farming/carry/crafting/extraction guidance externalized to JSON
so game patch updates require zero Python code changes while keeping 100% backward-compatible symbols.
"""

from __future__ import annotations

from core.game_data_loader import load_game_json

_GS_DATA = load_game_json("hunger", "growth_seed.json")

VERIFIED_DATE: str = str(_GS_DATA["verified_date"])
GAME_BUILD: str = str(_GS_DATA["game_build"])
LICENSE_PUBLIC_SUMMARY: str = str(_GS_DATA["license_public_summary"])


def _restore_character(raw: dict) -> dict:
    out = dict(raw)
    out["unlocks"] = [(int(u[0]), str(u[1]), str(u[2])) for u in raw.get("unlocks", ())]
    out["recommended_prof_pairs"] = [
        (str(p[0]), str(p[1]), str(p[2])) for p in raw.get("recommended_prof_pairs", ())
    ]
    out["ability_priority_steps"] = [str(s) for s in raw.get("ability_priority_steps", ())]
    return out


def _restore_build(raw: dict) -> dict:
    out = dict(raw)
    out["steps"] = [(int(s[0]), str(s[1]), int(s[2]), str(s[3])) for s in raw.get("steps", ())]
    return out


LIVING_CHARACTERS: tuple[dict, ...] = tuple(_restore_character(c) for c in _GS_DATA["living_characters"])
LIVING_BY_KEY: dict[str, dict] = {c["character_key"]: c for c in LIVING_CHARACTERS}

PROFESSION_ROLE_GUIDES: dict[str, dict] = {
    str(k): dict(v) for k, v in _GS_DATA["profession_role_guides"].items()
}
XP_LEVELING_TIPS: tuple[str, ...] = tuple(str(t) for t in _GS_DATA["xp_leveling_tips"])
BRANCH_LABELS: dict[str, str] = {str(k): str(v) for k, v in _GS_DATA["branch_labels"].items()}
MASTERY_BRANCHES: tuple[dict, ...] = tuple(dict(b) for b in _GS_DATA["mastery_branches"])
SEED_SKILLS: tuple[dict, ...] = tuple(dict(s) for s in _GS_DATA["seed_skills"])
SEED_PREREQUISITES: tuple[tuple[str, str, int], ...] = tuple(
    (str(p[0]), str(p[1]), int(p[2])) for p in _GS_DATA["seed_prerequisites"]
)
SEED_BUILDS: tuple[dict, ...] = tuple(_restore_build(b) for b in _GS_DATA["seed_builds"])
PROFESSION_TIERS: tuple[tuple[int, str], ...] = tuple(
    (int(t[0]), str(t[1])) for t in _GS_DATA["profession_tiers"]
)
PROFESSION_PAIRS: dict[str, dict] = {
    str(k): {
        "kind": str(v["kind"]),
        "partners": tuple(str(p) for p in v.get("partners", ())),
        "materials_by_tier": {int(tk): str(tv) for tk, tv in v.get("materials_by_tier", {}).items()},
    }
    for k, v in _GS_DATA["profession_pairs"].items()
}
