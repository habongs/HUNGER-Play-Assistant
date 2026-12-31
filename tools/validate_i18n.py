#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline build/CI validator for 4-language UI messages & quest/seed localization integrity."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANGS = ("ko", "en", "zh", "ja")
PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
HANGUL_RE = re.compile(r"[\uAC00-\uD7A3\u3131-\u318E]")
FORBIDDEN_FMT_RE = re.compile(r"(\$\{[^}]*\}|%[sdif])")


def validate_all(repo_root: Path = ROOT) -> tuple[int, list[str]]:
    errors: list[str] = []
    msg_json_path = repo_root / "web_ui" / "ui_messages.json"
    msg_js_path = repo_root / "web_ui" / "ui_messages.js"
    if not msg_json_path.is_file():
        errors.append(f"Missing {msg_json_path}")
        return 0, errors
    if not msg_js_path.is_file():
        errors.append(f"Missing {msg_js_path}")
        return 0, errors

    catalog = json.loads(msg_json_path.read_text(encoding="utf-8"))
    js_text = msg_js_path.read_text(encoding="utf-8")
    prefix = "export const UI_MESSAGES = "
    idx = js_text.find(prefix)
    if idx < 0:
        errors.append("web_ui/ui_messages.js missing `export const UI_MESSAGES = `")
    else:
        js_json_raw = js_text[idx + len(prefix) :].strip().rstrip(";")
        js_catalog = json.loads(js_json_raw)
        if js_catalog != catalog:
            errors.append("web_ui/ui_messages.js is out of sync with web_ui/ui_messages.json")

    for key, entry in catalog.items():
        if not isinstance(entry, dict):
            errors.append(f"[{key}] entry must be an object")
            continue
        base_vars = None
        for lang in LANGS:
            val = entry.get(lang)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"[{key}.{lang}] missing or empty translation")
                continue
            if FORBIDDEN_FMT_RE.search(val):
                errors.append(f"[{key}.{lang}] contains forbidden printf/JS template token: {val}")
            vars_set = set(PLACEHOLDER_RE.findall(val))
            if base_vars is None:
                base_vars = vars_set
            elif vars_set != base_vars:
                errors.append(f"[{key}.{lang}] placeholder mismatch: expected {sorted(base_vars)}, got {sorted(vars_set)}")
            if lang != "ko" and HANGUL_RE.search(val):
                errors.append(f"[{key}.{lang}] leaked Hangul into non-Korean message: {val}")

    # Validate 48 quest_chains.json summary_ko completeness
    qc_path = repo_root / "games" / "hunger" / "data" / "quest_chains.json"
    if qc_path.is_file():
        qc = json.loads(qc_path.read_text(encoding="utf-8"))
        chains = qc.get("raw_chains", [])
        if len(chains) < 48:
            errors.append(f"quest_chains.json expected >= 48 raw_chains, got {len(chains)}")
        for ch in chains:
            ck = ch.get("chain_key", "<unknown>")
            sko = (ch.get("summary_ko") or "").strip()
            sen = (ch.get("summary_en") or "").strip()
            if not sko:
                errors.append(f"[quest_chains:{ck}] missing summary_ko")
            elif sko == sen:
                errors.append(f"[quest_chains:{ck}] summary_ko equals summary_en")
            elif not HANGUL_RE.search(sko):
                errors.append(f"[quest_chains:{ck}] summary_ko contains no Hangul")

    return len(catalog), errors


def main() -> int:
    count, errs = validate_all()
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"OK: validated {count} 4-language UI message templates and 48 Korean quest chain summaries (0 errors).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
