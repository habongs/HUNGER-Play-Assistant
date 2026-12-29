"""First-Run Data Onboarding, Read-Only Steam `Game.locres` Auto-Discovery & Web File Importer (`v3.0.0`).

Ensures that a user who installs PlayAssistant from a single distributable `PlayAssistant_Setup.exe`
on a clean Windows 10/11 PC can complete initial catalog & Korean localization setup in 1 click
directly inside the Web Companion — without opening legacy Tkinter menus or bundling third-party
copyrighted files inside the installer.

Safety & AGENTS.md Rule #2 / #4 Guarantees:
  - Strictly read-only inspection of local `Downloads`, `Desktop`, and Steam `HUNGER` directories.
  - Zero modification of game files, zero game process/memory interaction, zero outbound network calls.
"""

from __future__ import annotations

import base64
import binascii
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any
import zipfile

from core.asset_vault import get_vault_bytes
from core.game_data_loader import game_data_path, has_game_json
from core.game_spec import GameSpec, get_active_game_spec
import locres

MAX_UPLOAD_DECODED_BYTES = 34 * 1024 * 1024
_VDF_PATH_RE = re.compile(r'"path"\s+"([^"]+)"', re.IGNORECASE)


def detect_windows_ocr_languages(*, timeout_sec: float = 4.0) -> dict[str, Any]:
    """Check whether Windows Optical Character Recognition (`ko` / `en-US`) packs are installed."""
    if sys.platform != "win32":
        return {"checked": False, "ko": False, "en": False, "available_tags": []}
    ps_cmd = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null; "
        "$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; "
        "@([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }) -join ','"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        raw = (proc.stdout or "").strip()
        tags = [t.strip() for t in raw.split(",") if t.strip()]
        lower_tags = [t.lower() for t in tags]
        has_ko = any(t == "ko" or t.startswith("ko-") for t in lower_tags)
        has_en = any(t == "en" or t.startswith("en-") for t in lower_tags)
        return {
            "checked": proc.returncode == 0,
            "ko": has_ko,
            "en": has_en,
            "available_tags": tags,
        }
    except Exception:
        return {"checked": False, "ko": False, "en": False, "available_tags": []}


def _discover_steam_library_roots() -> list[Path]:
    """Read-only discovery of Steam library directories on Windows."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(cand: Path) -> None:
        try:
            key = str(cand).lower().rstrip("\\/")
            if key and key not in seen and cand.is_dir():
                seen.add(key)
                roots.append(cand)
        except OSError:
            pass

    if sys.platform == "win32":
        try:
            import winreg

            for hive, subkey in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as k:
                        val, _ = winreg.QueryValueEx(k, "SteamPath")
                        if val:
                            _add(Path(str(val)))
                        val2, _ = winreg.QueryValueEx(k, "InstallPath")
                        if val2:
                            _add(Path(str(val2)))
                except OSError:
                    continue
        except Exception:
            pass

        for fixed in (
            Path(r"C:\Program Files (x86)\Steam"),
            Path(r"C:\Program Files\Steam"),
        ):
            _add(fixed)
        for drive in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            for folder in ("SteamLibrary", "Steam", r"Games\SteamLibrary"):
                _add(Path(f"{drive}:\\{folder}"))

    # Expand libraryfolders.vdf entries
    for base in list(roots):
        vdf = base / "steamapps" / "libraryfolders.vdf"
        if not vdf.is_file():
            continue
        try:
            txt = vdf.read_text(encoding="utf-8", errors="ignore")
            for m in _VDF_PATH_RE.finditer(txt):
                raw_path = m.group(1).replace("\\\\", "\\")
                _add(Path(raw_path))
        except OSError:
            continue
    return roots


def detect_steam_hunger_locres(
    *,
    extra_game_dirs: list[Path] | None = None,
    include_system_steam: bool | None = None,
) -> list[dict[str, Any]]:
    """Read-only search for installed HUNGER `Game.locres` files across Steam libraries."""
    game_dirs: list[Path] = []
    if extra_game_dirs is not None:
        game_dirs.extend(Path(p) for p in extra_game_dirs if p)
    scan_system = (extra_game_dirs is None) if include_system_steam is None else bool(include_system_steam)
    if scan_system:
        for lib in _discover_steam_library_roots():
            common = lib / "steamapps" / "common"
            for folder_name in ("HUNGER", "Hunger", "HUNGER Playtest"):
                cand = common / folder_name
                if cand.is_dir():
                    game_dirs.append(cand)

    found: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    for gdir in game_dirs:
        try:
            loc_candidates = list(gdir.glob("**/Content/Localization/Game/**/Game.locres"))
            if not loc_candidates:
                loc_candidates = list(gdir.glob("**/Game.locres"))
        except OSError:
            continue
        for lf in loc_candidates:
            try:
                resolved_key = str(lf.resolve()).lower()
                if resolved_key in seen_files or not lf.is_file():
                    continue
                size = lf.stat().st_size
                if size < 32 or size > locres.MAX:
                    continue
                with lf.open("rb") as fh:
                    hdr = fh.read(17)
                if hdr[:16] != locres.MAGIC or hdr[16:17] != b"\x01":
                    continue
                seen_files.add(resolved_key)
                found.append(
                    {
                        "path": str(lf),
                        "name": lf.name,
                        "locale_dir": lf.parent.name,
                        "size_bytes": size,
                        "source": "steam_installed",
                    }
                )
            except OSError:
                continue
    return found


def _inspect_zip_candidate(path: Path) -> dict[str, Any]:
    """Read ZIP central directory only (no extraction) to see if it holds items_db.json or Game.locres."""
    info: dict[str, Any] = {
        "has_items_db": False,
        "items_member": "",
        "has_locres": False,
        "has_bilingual_locres": False,
        "has_korean_locres": False,
    }
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for zi in zf.infolist():
                if zi.is_dir():
                    continue
                low = zi.filename.replace("\\", "/").lower()
                base = low.rsplit("/", 1)[-1]
                if base == "items_db.json" and 0 < zi.file_size <= 16 * 1024 * 1024:
                    info["has_items_db"] = True
                    # Prefer root-level items_db.json if present
                    if not info["items_member"] or "/" not in low:
                        info["items_member"] = zi.filename
                elif base == "game.locres" and 0 < zi.file_size <= locres.MAX:
                    info["has_locres"] = True
                    if "한영 병기" in zi.filename:
                        info["has_bilingual_locres"] = True
                    if "한글" in zi.filename and "한영 병기" not in zi.filename:
                        info["has_korean_locres"] = True
    except Exception:
        pass
    return info


def detect_local_data_candidates(
    *,
    spec: GameSpec | None = None,
    search_dirs: list[Path] | None = None,
    extra_steam_dirs: list[Path] | None = None,
    include_ocr_check: bool = False,
) -> dict[str, Any]:
    """Scan local Downloads / Desktop & Steam HUNGER folders (read-only) for 1-click onboarding."""
    active = spec or get_active_game_spec()
    dirs: list[Path] = []
    if search_dirs is not None:
        dirs.extend(Path(d) for d in search_dirs if d)
    else:
        home = Path.home()
        for sub in ("Downloads", "Desktop"):
            cand = home / sub
            if cand.is_dir():
                dirs.append(cand)
        if sys.platform == "win32":
            try:
                from core.desktop_launcher import get_windows_desktop_dir

                desk = get_windows_desktop_dir()
                if desk.is_dir() and desk not in dirs:
                    dirs.append(desk)
            except Exception:
                pass

    items_candidates: list[dict[str, Any]] = []
    patch_candidates: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    for folder in dirs:
        if not folder.is_dir():
            continue
        try:
            entries = sorted(
                folder.iterdir(),
                key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
                reverse=True,
            )
        except OSError:
            continue

        for entry in entries[:180]:
            try:
                if not entry.is_file():
                    continue
                key = str(entry.resolve()).lower()
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                ext = entry.suffix.lower()
                size = entry.stat().st_size

                if ext == ".json" and entry.name.lower() in ("items_db.json", f"{active.game_id}_items.json"):
                    if 10 < size <= 16 * 1024 * 1024:
                        items_candidates.append(
                            {
                                "path": str(entry),
                                "name": entry.name,
                                "kind": "json",
                                "size_bytes": size,
                            }
                        )
                elif ext == ".locres" and 32 <= size <= locres.MAX:
                    patch_candidates.append(
                        {
                            "path": str(entry),
                            "name": entry.name,
                            "kind": "locres",
                            "bilingual": False,
                            "size_bytes": size,
                        }
                    )
                elif ext == ".zip" and 32 <= size <= 64 * 1024 * 1024:
                    zinfo = _inspect_zip_candidate(entry)
                    if zinfo["has_items_db"]:
                        items_candidates.append(
                            {
                                "path": str(entry),
                                "name": entry.name,
                                "kind": "zip",
                                "member": zinfo["items_member"],
                                "size_bytes": size,
                            }
                        )
                    if zinfo["has_locres"]:
                        patch_candidates.append(
                            {
                                "path": str(entry),
                                "name": entry.name,
                                "kind": "zip",
                                "bilingual": bool(zinfo["has_bilingual_locres"]),
                                "korean": bool(zinfo["has_korean_locres"]),
                                "size_bytes": size,
                            }
                        )
            except OSError:
                continue

    # Prefer bilingual Korean-patch ZIPs first so first-time mapping succeeds cleanly
    patch_candidates.sort(key=lambda c: (not bool(c.get("bilingual")), c.get("kind") != "zip"))

    steam_locres = detect_steam_hunger_locres(extra_game_dirs=extra_steam_dirs) if active.game_id == "hunger" else []
    starter_path = game_data_path(active.game_id, "starter_items.json")
    has_starter = has_game_json(active.game_id, "starter_items.json")

    res: dict[str, Any] = {
        "game_id": active.game_id,
        "has_starter_catalog": has_starter,
        "starter_catalog_path": str(starter_path) if starter_path.is_file() else (f"vault://games/{active.game_id}/data/starter_items.json" if has_starter else ""),
        "items_candidates": items_candidates[:8],
        "patch_candidates": patch_candidates[:8],
        "steam_locres": steam_locres[:6],
    }
    if include_ocr_check:
        res["windows_ocr"] = detect_windows_ocr_languages()
    return res


def import_starter_catalog_for_game(store, game_id: str) -> int:
    """Import bundled `starter_items.json` from encrypted vault or disk."""
    vkey = f"games/{(game_id or '').strip().lower()}/data/starter_items.json"
    raw = get_vault_bytes(vkey)
    if raw is not None:
        with tempfile.NamedTemporaryFile(prefix="pa_starter_", suffix=".json", delete=False) as tf:
            tf.write(raw)
            tmp_json = Path(tf.name)
        try:
            return int(store.import_items(tmp_json))
        finally:
            tmp_json.unlink(missing_ok=True)
    starter_path = game_data_path(game_id, "starter_items.json")
    if not starter_path.is_file():
        raise FileNotFoundError(f"Starter catalog not found for {game_id}")
    return int(store.import_items(starter_path))


def smart_import_items(store, file_path: str | Path) -> int:
    """Import `items_db.json` directly or from a `.zip` (supporting root or nested `items_db.json`)."""
    p = Path(file_path)
    if not p.is_file():
        raise FileNotFoundError(f"아이템 DB 파일을 찾을 수 없습니다: {p}")
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p, "r") as zf:
            names = zf.namelist()
            if "items_db.json" in names:
                return int(store.import_items(p))
            nested = next(
                (n for n in names if n.replace("\\", "/").lower().rsplit("/", 1)[-1] == "items_db.json"),
                None,
            )
            if not nested:
                raise ValueError("선택한 ZIP 파일 안에 items_db.json이 없습니다.")
            zi = zf.getinfo(nested)
            if zi.file_size > 16 * 1024 * 1024:
                raise ValueError("아이템 DB 파일 크기가 허용 한도(16MB)를 초과했습니다.")
            raw = zf.read(zi)
        with tempfile.NamedTemporaryFile(prefix="pa_items_", suffix=".json", delete=False) as tf:
            tf.write(raw)
            tmp_json = Path(tf.name)
        try:
            return int(store.import_items(tmp_json))
        finally:
            tmp_json.unlink(missing_ok=True)
    return int(store.import_items(p))


def import_uploaded_file_base64(
    store,
    *,
    filename: str,
    content_base64: str,
    kind: str = "auto",
    mode: str = "korean",
) -> dict[str, Any]:
    """Decode a browser-selected `.json` / `.zip` / `.locres` file on 127.0.0.1 and import into Store."""
    clean_name = Path(str(filename or "upload.bin")).name
    ext = Path(clean_name).suffix.lower()
    if ext not in (".json", ".zip", ".locres"):
        raise ValueError("지원되는 파일 형식은 .json (items_db.json), .zip (어시스턴트/한글패치), .locres (Game.locres) 입니다.")
    if not content_base64 or not isinstance(content_base64, str):
        raise ValueError("업로드된 파일 데이터가 비어 있습니다.")

    # Strip optional Data-URL prefix (`data:...;base64,`)
    b64_payload = content_base64.split(",", 1)[1] if "," in content_base64[:120] and "base64" in content_base64[:120] else content_base64
    if len(b64_payload) > int(MAX_UPLOAD_DECODED_BYTES * 1.4) + 1024:
        raise ValueError("업로드 파일 크기가 허용 한도(34MB)를 초과했습니다.")
    try:
        raw_bytes = base64.b64decode(b64_payload, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Base64 파일 디코딩에 실패했습니다: {exc}") from exc

    if not raw_bytes or len(raw_bytes) > MAX_UPLOAD_DECODED_BYTES:
        raise ValueError("업로드 파일이 비어 있거나 허용 크기(34MB)를 초과했습니다.")

    clean_mode = mode if mode in ("korean", "bilingual") else "korean"
    req_kind = (kind or "auto").strip().lower()

    with tempfile.NamedTemporaryFile(prefix="pa_upload_", suffix=ext, delete=False) as tf:
        tf.write(raw_bytes)
        tmp_path = Path(tf.name)

    try:
        imported_items: int | None = None
        patch_result: dict[str, Any] | None = None

        if ext == ".json":
            if req_kind == "patch":
                raise ValueError(".json 파일은 한글패치(.locres/.zip)가 아닌 아이템 DB로 가져와야 합니다.")
            imported_items = smart_import_items(store, tmp_path)
        elif ext == ".locres":
            if req_kind == "items":
                raise ValueError(".locres 파일은 아이템 DB가 아닌 한글패치로 가져와야 합니다.")
            patch_result = store.import_patch(tmp_path, mode=clean_mode)
        elif ext == ".zip":
            zinfo = _inspect_zip_candidate(tmp_path)
            if req_kind in ("auto", "items") and zinfo["has_items_db"]:
                imported_items = smart_import_items(store, tmp_path)
            if req_kind in ("auto", "patch") and zinfo["has_locres"]:
                patch_result = store.import_patch(tmp_path, mode=clean_mode)
            if imported_items is None and patch_result is None:
                raise ValueError("선택한 ZIP 파일에서 items_db.json 또는 Game.locres를 찾지 못했습니다.")

        parts: list[str] = []
        if imported_items is not None:
            parts.append(f"아이템 DB {imported_items}종 등록")
        if patch_result is not None:
            parts.append(f"한글 번역 {patch_result.get('matched', 0)}종 매핑 ({patch_result.get('changed', 0)}종 갱신)")
        summary_txt = " · ".join(parts) or "가져오기 완료"
        manual_path = f"[직접 선택한 파일] {clean_name}"
        if patch_result is not None:
            try:
                store.set("loc_source", clean_name)
                store.set("loc_selected_path", manual_path)
                store.set("loc_selected_name", clean_name)
                store.set("loc_selected_entry", "")
                store.set("loc_origin", "manual_upload")
                store.set("loc_last_summary", summary_txt)
            except Exception:
                pass
        return {
            "ok": True,
            "filename": clean_name,
            "selected_path": manual_path,
            "selected_name": clean_name,
            "selected_entry": "",
            "selected_origin": "manual_upload",
            "summary": summary_txt,
            "imported_items": imported_items,
            "patch": patch_result,
            "message": summary_txt,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


def auto_onboard_local_data(
    store,
    *,
    spec: GameSpec | None = None,
    search_dirs: list[Path] | None = None,
    extra_steam_dirs: list[Path] | None = None,
    fallback_starter: bool = True,
    mode: str = "korean",
    prefer_path: str | Path | None = None,
) -> dict[str, Any]:
    """1-click automatic onboarding using local Downloads/Desktop/Steam files or built-in starter seed."""
    active = spec or get_active_game_spec()
    clean_mode = "bilingual" if mode == "bilingual" else "korean"

    if prefer_path:
        target = Path(prefer_path)
        if not target.is_file():
            raise ValueError(f"선택한 파일을 찾을 수 없습니다: {target}")
        ext = target.suffix.lower()
        imported_items_p: int | None = None
        patch_res_p: dict[str, Any] | None = None
        if ext == ".json":
            imported_items_p = smart_import_items(store, target)
            summary_p = f"아이템 DB {imported_items_p}종 등록"
        else:
            if ext == ".zip":
                zinfo = _inspect_zip_candidate(target)
                if zinfo["has_items_db"]:
                    imported_items_p = smart_import_items(store, target)
            req_mode = "bilingual" if (mode == "auto" and ext == ".zip") else clean_mode
            patch_res_p = store.import_patch(target, mode=req_mode)
            summary_p = f"{patch_res_p.get('matched', 0)}종 매칭 · {patch_res_p.get('changed', 0)}종 명칭 갱신"
            store.set("loc_source", str(target))
            store.set("loc_selected_path", str(target))
            store.set("loc_selected_name", target.name)
            store.set("loc_selected_entry", "")
            store.set("loc_origin", "manual_path")
            store.set("loc_last_summary", summary_p)
        cur_cnt = int(store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0])
        return {
            "ok": True,
            "active_item_count": cur_cnt,
            "imported_items": imported_items_p,
            "patch": patch_res_p,
            "patch_source": target.name,
            "selected_path": str(target),
            "selected_name": target.name,
            "selected_entry": "",
            "selected_origin": "manual_path",
            "summary": summary_p,
            "message": f"'{target.name}' 적용 완료: {summary_p}",
        }

    detected = detect_local_data_candidates(
        spec=active,
        search_dirs=search_dirs,
        extra_steam_dirs=extra_steam_dirs,
        include_ocr_check=False,
    )

    imported_items: int | None = None
    items_source = ""
    patch_result: dict[str, Any] | None = None
    patch_source = ""
    selected_path = ""
    selected_name = ""
    selected_origin = ""
    summary_txt = ""
    notes: list[str] = []

    current_count = int(store.db.execute("SELECT COUNT(*) FROM items WHERE active=1").fetchone()[0])

    # 1. Item catalog import
    if detected["items_candidates"]:
        cand = detected["items_candidates"][0]
        imported_items = smart_import_items(store, Path(cand["path"]))
        items_source = cand["name"]
        selected_path = str(cand["path"])
        selected_name = str(cand["name"])
        selected_origin = "auto_file"
        current_count = imported_items
        notes.append(f"로컬 '{cand['name']}'에서 아이템 {imported_items}종을 불러왔습니다.")
    elif current_count == 0 and fallback_starter and detected["has_starter_catalog"]:
        imported_items = import_starter_catalog_for_game(store, active.game_id)
        items_source = "starter_items.json (내장 핵심 시드)"
        current_count = imported_items
        notes.append(
            f"내장 핵심 퀘스트·직업 시드 아이템 {imported_items}종으로 초기화했습니다 "
            "(전체 907종 items_db.json 파일이 있으면 언제든 덮어써서 확장할 수 있습니다)."
        )

    # 2. Korean patch / Steam Game.locres mapping (only if items exist)
    if current_count > 0:
        patch_list = list(detected["patch_candidates"]) + list(detected["steam_locres"])
        for pc in patch_list:
            try:
                req_mode = "bilingual" if (mode == "auto" and pc.get("bilingual")) else clean_mode
                patch_result = store.import_patch(Path(pc["path"]), mode=req_mode)
                patch_source = pc["name"]
                selected_path = str(pc["path"])
                selected_name = (
                    "Game.locres (스팀 설치본)"
                    if pc.get("source") == "steam_installed"
                    else str(pc["name"])
                )
                selected_origin = "steam" if pc.get("source") == "steam_installed" else "auto_file"
                summary_txt = f"{patch_result.get('matched', 0)}종 매칭 · {patch_result.get('changed', 0)}종 명칭 갱신"
                store.set("loc_source", selected_path)
                store.set("loc_selected_path", selected_path)
                store.set("loc_selected_name", selected_name)
                store.set("loc_selected_entry", "")
                store.set("loc_origin", selected_origin)
                store.set("loc_last_summary", summary_txt)
                notes.append(
                    f"'{pc['name']}' 번역 {patch_result.get('matched', 0)}종을 연결했습니다 "
                    f"({patch_result.get('changed', 0)}종 한글화)."
                )
                break
            except ValueError as exc:
                notes.append(f"'{pc['name']}' 자동 연결 보류: {exc}")
                continue

    if not notes:
        if current_count > 0:
            notes.append(f"이미 활성 아이템 {current_count}종이 등록되어 있습니다.")
        else:
            notes.append("자동 감지된 로컬 데이터 파일이 없습니다. [파일 선택 가져오기]를 이용하세요.")

    return {
        "ok": current_count > 0,
        "active_item_count": current_count,
        "imported_items": imported_items,
        "items_source": items_source,
        "patch": patch_result,
        "patch_source": patch_source,
        "selected_path": selected_path,
        "selected_name": selected_name,
        "selected_entry": "",
        "selected_origin": selected_origin,
        "summary": summary_txt,
        "notes": notes,
        "message": " ".join(notes),
    }
