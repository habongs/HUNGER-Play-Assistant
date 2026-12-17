r"""Home Gaming PC Build-by-Build Automated Smoke Verifier & Test Checklist Generator (`v2.1.0`).

Usage on Home PC:
    .\.venv\Scripts\python.exe build_tools\verify_home_builds.py --build-all
    .\.venv\Scripts\python.exe build_tools\verify_home_builds.py               # Verify existing dist/ EXEs
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from build_tools.build_exe import BUILD_PROFILES
from build_tools import build_exe


def verify_single_exe(exe_path: Path, games: tuple[str, ...] = ("hunger", "tarkov", "tactical_fps")) -> dict:
    """Run ``<exe> --smoke-test --game <gid>`` on a built executable and capture JSON results."""
    if not exe_path.is_file():
        return {"exe": str(exe_path), "exists": False, "ok": False, "results": {}}

    per_game: dict[str, dict] = {}
    all_ok = True
    for gid in games:
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [str(exe_path), "--smoke-test", "--game", gid],
                cwd=str(exe_path.parent),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=35,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
            parsed = json.loads(lines[-1]) if lines else {}
            game_ok = (proc.returncode == 0) and bool(parsed.get("ok"))
            per_game[gid] = {
                "ok": game_ok,
                "return_code": proc.returncode,
                "elapsed_ms": elapsed_ms,
                "report": parsed,
                "stderr_tail": (proc.stderr or "").strip()[-300:],
            }
            if not game_ok:
                all_ok = False
        except Exception as exc:
            all_ok = False
            per_game[gid] = {"ok": False, "error": str(exc)}

    return {
        "exe": str(exe_path),
        "exists": True,
        "ok": all_ok,
        "results": per_game,
    }


def format_home_checklist_ko(verification_rows: list[dict]) -> str:
    from core.vision_ops import BACKEND_NAME, HAS_NATIVE_VISION

    lines = [
        "========================================================================",
        "  Play Assistant v2.2.0 — 집 게이밍 PC 빌드별 자동 검증 & 실게임 체크리스트",
        "========================================================================",
        f"Python 실행 환경 : {sys.executable}",
        f"자체 비전 엔진   : {BACKEND_NAME} ({'활성 · OpenCV 90MB 제외 경량화' if HAS_NATIVE_VISION else 'numpy/Pillow 미설치'})",
        "",
        "[1] 빌드별 자동 스모크 테스트 (--smoke-test: 리소스/JSON/뷰모듈/DB이관/자체비전엔진/트레이/3개 게임팩)",
    ]
    for row in verification_rows:
        status = "PASS" if row["ok"] else ("SKIP (미빌드)" if not row["exists"] else "FAIL")
        lines.append(f"  - [{status}] {row['profile_id']} : {row['exe']}")
        for gid, res in row.get("results", {}).items():
            g_st = "OK" if res.get("ok") else "FAIL"
            ms = res.get("elapsed_ms", "-")
            vb = res.get("report", {}).get("vision_backend", "native_simd" if res.get("report", {}).get("has_opencv") else "OFF")
            tr_tag = "tray=OK" if res.get("report", {}).get("win32_tray_tested") else "tray=SKIP"
            lines.append(f"      · game={gid:<13} -> {g_st} ({ms} ms, vision={vb}, {tr_tag})")

    lines.extend(
        [
            "",
            "[2] 실게임 / 데스크톱 5분 시나리오 체크리스트 (dist 폴더 내 원클릭 실행기)",
            "  1) dist\\TEST_1_GAME_SAFETY_HUB.bat 실행",
            "     -> 기동 전 다크 네이티브 [게임 선택 & 안티치트 안전 고지 허브] 팝업 확인",
            "     -> 필수 동의 체크 없이 시작 클릭 시 차단 메시지 확인 후, 동의 체크 & HUNGER 시작",
            "  2) dist\\TEST_2_TRAY_RESIDENT_QUIET.bat 실행",
            "     -> 화면 위 플로팅 미니 바와 브라우저 팝업 없이 Windows 우하단 시스템 트레이 상주 확인",
            "     -> 트레이 아이콘 우클릭 -> [미니 컨트롤 바 표시] / [게임 선택 허브] / [완전 종료] 동작 확인",
            "  3) dist\\TEST_3_TARKOV_PACK.bat 실행",
            "     -> Escape from Tarkov (BattlEye 고지 · 루블 ₽ 단위 · 샘플 3종 자동 로드 · 귀환 정산) 확인",
            "  4) dist\\TEST_4_COD_SECOND_SCREEN_SAFE.bat 실행",
            "     -> Call of Duty / Tactical FPS [보조 모니터 전용 안전 모드] 전환 및 F6 인게임 오버레이 차단 확인",
            "  5) HUNGER 실게임(테두리 없는 창모드) + dist\\PlayAssistant\\PlayAssistant.exe 실행",
            "     -> 우하단 맥락형 단축키 HUD, 마우스 측면 버튼(MB4) 라디얼 휠, F5 퀘스트, F6 전체슬롯 테두리 확인",
            "========================================================================",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build & verify all PlayAssistant.exe variants on Home PC.")
    parser.add_argument("--build-all", action="store_true", help="Build standard + portable + diag EXEs before testing")
    parser.add_argument(
        "--profile",
        default="all",
        choices=["standard", "portable", "diag", "all"],
        help="Which profile(s) to build/verify",
    )
    args = parser.parse_args(argv)

    if args.build_all:
        rc = build_exe.main(["--profile", args.profile])
        if rc != 0:
            return rc

    dist_dir = ROOT / "dist"
    target_keys = list(BUILD_PROFILES.keys()) if args.profile == "all" else [args.profile]
    rows: list[dict] = []
    for key in target_keys:
        prof = BUILD_PROFILES[key]
        exe_path = prof.output_exe_path(dist_dir)
        ver = verify_single_exe(exe_path)
        ver["profile_id"] = key
        rows.append(ver)

    report_txt = format_home_checklist_ko(rows)
    print(report_txt)

    if dist_dir.is_dir():
        (dist_dir / "HOME_TEST_REPORT.txt").write_text(report_txt, encoding="utf-8")
        (dist_dir / "HOME_TEST_REPORT.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    any_existing_failed = any(r["exists"] and not r["ok"] for r in rows)
    return 1 if any_existing_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
