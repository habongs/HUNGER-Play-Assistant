"""Build Pure-Rust Standalone Single-File `dist/PlayAssistant.exe` & `dist/PlayAssistant_Native_Setup.exe`.

Produces:
  1. `dist/PlayAssistant.exe` (~4.6 MB, 100% standalone single-file portable native executable:
     tactical `.ico` embedded, `web_ui/*` + `games/*` embedded in RAM, zero Python, zero Tcl/Tk,
     zero `_internal/` folder — can be copied anywhere on Windows and double-clicked directly!).
  2. `dist/PlayAssistant_Native/PlayAssistant.exe` + `dist/PlayAssistant_Native_Setup.exe`
     (1-click Windows installer with Windows OCR check, Desktop/Start-Menu shortcuts & Uninstaller).
  3. `build/bin/pa_overlay_sidecar.exe` + `build/bin/PlayAssistant.exe` (+ `PlayAssistantNative.exe` alias).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.icon_asset import ensure_exe_icon_file


def find_cargo() -> Path:
    which_c = shutil.which("cargo")
    if which_c:
        return Path(which_c)
    home_c = Path.home() / ".cargo" / "bin" / "cargo.exe"
    if home_c.is_file():
        return home_c
    raise FileNotFoundError("Rust cargo.exe not found. Run SETUP_NATIVE_RUST.bat first.")


def stage_embedded_map_assets() -> int:
    """Convert local `Import/지도/*.png` (gitignored) into crisp JPEG assets under `build/map_assets/<game_id>/`
    so `pa-app/build.rs` embeds all main expedition maps directly inside standalone `PlayAssistant.exe`!
    Guarantees clean user PCs NEVER see broken map images in Web UI or miss in-game `M` map tracking.
    """
    from PIL import Image

    out_root = ROOT / "build" / "map_assets"
    staged = 0
    for spec_dir in sorted((ROOT / "games").iterdir()):
        if not spec_dir.is_dir() or spec_dir.name.startswith("_"):
            continue
        guides_path = spec_dir / "data" / "map_guides.json"
        if not guides_path.is_file():
            continue
        try:
            guides = json.loads(guides_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        exp_maps = guides.get("expedition_maps") or {}
        if not isinstance(exp_maps, dict):
            continue
        gid = spec_dir.name
        dst_dir = out_root / gid
        for mid, meta in exp_maps.items():
            if not isinstance(meta, dict):
                continue
            name_en = str(meta.get("name_en") or "").strip()
            candidates = [
                ROOT / "Import" / "지도" / f"{name_en}.png",
                ROOT / "Import" / "지도" / f"{mid}.png",
                ROOT / "Import" / "지도" / f"{name_en}.jpg",
                ROOT / "Import" / "지도" / f"{mid}.jpg",
            ]
            src = next((p for p in candidates if p.is_file()), None)
            if src is None:
                continue
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / f"{mid}.jpg"
            if (
                dst.is_file()
                and dst.stat().st_mtime >= src.stat().st_mtime
                and 50_000 < dst.stat().st_size <= 265_000
            ):
                staged += 1
                continue
            with Image.open(src) as im:
                im.convert("RGB").save(dst, format="JPEG", quality=68, optimize=True, progressive=True)
            staged += 1
    return staged


def _sha256_file_upper(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def generate_release_build_id(base_ver: str) -> str:
    """Generate a unique, traceable `release_build_id` at the start of every build.
    Combines root VERSION, microsecond UTC timestamp, Git HEAD short SHA (if available),
    and a worktree source fingerprint so even uncommitted rebuilds are 100% distinct.
    """
    now_utc = datetime.now(timezone.utc)
    ts = now_utc.strftime("%Y%m%dT%H%M%SZ")
    git_sha = "nogit"
    git_status_bytes = b""
    try:
        r_head = subprocess.run(
            ["git", "rev-parse", "--short=7", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r_head.returncode == 0 and r_head.stdout.strip():
            git_sha = r_head.stdout.strip()[:7]
        r_st = subprocess.run(
            ["git", "status", "--porcelain=v1"],
            cwd=str(ROOT),
            capture_output=True,
            timeout=5,
        )
        if r_st.returncode == 0:
            git_status_bytes = r_st.stdout or b""
    except Exception:
        pass

    fp = hashlib.sha256()
    fp.update(base_ver.encode("utf-8"))
    fp.update(now_utc.isoformat().encode("utf-8"))
    fp.update(str(os.getpid()).encode("utf-8"))
    fp.update(git_status_bytes)
    for rel_glob in ("native_engine/crates/*/src/*.rs", "web_ui/*.js", "web_ui/views/*.js", "build_tools/*.cs"):
        for sp in sorted(ROOT.glob(rel_glob)):
            if sp.is_file():
                st = sp.stat()
                fp.update(f"{sp.as_posix()}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    short_fp = fp.hexdigest()[:8]
    return f"{base_ver}-{ts}-{git_sha}-{short_fp}"


def build_pure_native_executables(*, build_setup: bool = True) -> dict:
    ver_path = ROOT / "VERSION"
    if not ver_path.is_file():
        raise FileNotFoundError(f"Missing single-source VERSION file: {ver_path}")
    base_ver = ver_path.read_text(encoding="utf-8").strip()
    if not base_ver or len(base_ver.split(".")) != 3:
        raise ValueError(f"Invalid root VERSION format: {base_ver!r}")
    expected_engine_ver = f"{base_ver}-native"
    release_build_id = (
        os.environ.get("PA_RELEASE_BUILD_ID", "").strip()
        or generate_release_build_id(base_ver)
    )
    stage_dir = ROOT / "build" / "staging" / release_build_id
    stage_native_pkg_dir = stage_dir / "PlayAssistant_Native"
    stage_pub_dir = stage_dir / f"PlayAssistant_Public_v{base_ver}"
    stage_native_pkg_dir.mkdir(parents=True, exist_ok=True)
    stage_pub_dir.mkdir(parents=True, exist_ok=True)

    ico_path = ensure_exe_icon_file(ROOT / "build" / "play_assistant.ico")
    staged_maps = stage_embedded_map_assets()
    print(
        f"[0/4] Build ID: {release_build_id} | Version: {expected_engine_ver} | "
        f"Staged {staged_maps} embedded map JPEGs"
    )
    cargo = find_cargo()
    manifest_toml = ROOT / "native_engine" / "Cargo.toml"

    cargo_env = os.environ.copy()
    cargo_env["PA_RELEASE_BUILD_ID"] = release_build_id

    print("[1/4] Compiling 7-crate Pure Rust workspace (--release, LTO, embedded web_ui + games + .ico)...")
    res = subprocess.run(
        [str(cargo), "build", "--manifest-path", str(manifest_toml), "--release"],
        cwd=str(ROOT),
        env=cargo_env,
    )
    if res.returncode != 0:
        raise RuntimeError(f"cargo build --release failed (exit code {res.returncode})")

    rel_dir = ROOT / "native_engine" / "target" / "release"
    built_app = rel_dir / "PlayAssistant.exe"
    built_sidecar = rel_dir / "pa_overlay_sidecar.exe"
    if not built_app.is_file():
        raise FileNotFoundError(f"Expected compiled binary not found: {built_app}")

    # Verify single-source version & release_build_id are genuinely embedded inside the compiled EXE!
    built_bytes = built_app.read_bytes()
    if expected_engine_ver.encode("utf-8") not in built_bytes:
        raise RuntimeError(
            f"Compiled PlayAssistant.exe does not contain expected version {expected_engine_ver!r}!"
        )
    if release_build_id.encode("utf-8") not in built_bytes:
        raise RuntimeError(
            f"Compiled PlayAssistant.exe does not contain expected release_build_id {release_build_id!r}!"
        )

    bin_dir = ROOT / "build" / "bin"
    dist_dir = ROOT / "dist"
    bin_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)

    if built_sidecar.is_file():
        shutil.copy2(built_sidecar, bin_dir / "pa_overlay_sidecar.exe")

    staged_portable_exe = stage_dir / "PlayAssistant.exe"
    for dst in (
        staged_portable_exe,
        stage_native_pkg_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistantNative.exe",
    ):
        shutil.copy2(built_app, dst)

    portable_sha = _sha256_file_upper(staged_portable_exe)
    portable_size = staged_portable_exe.stat().st_size
    portable_mb = round(portable_size / (1024 * 1024), 2)
    (dist_dir / "VERSION.txt").write_text(f"{expected_engine_ver}\n", encoding="utf-8")

    # P0-1 Isolation: `--no-setup` / partial dev builds stay strictly in `build/staging/<release_build_id>/`
    # (and update `dist/PlayAssistant.exe` candidate binary for local smoke tests), NEVER overwriting
    # `dist/PlayAssistant_Public_v<ver>/` or `dist/PlayAssistant_v<ver>_Release.zip`!
    portable_exe = dist_dir / "PlayAssistant.exe"
    try:
        shutil.copy2(staged_portable_exe, portable_exe)
    except PermissionError:
        # Non-destructive NTFS rename when user has `dist/PlayAssistant.exe` currently open:
        # NEVER kill the user's running process; move the mapped inode to `build/archive_candidates/` on the same volume!
        live_hold_dir = ROOT / "build" / "archive_candidates"
        live_hold_dir.mkdir(parents=True, exist_ok=True)
        hold_target = live_hold_dir / f"PlayAssistant_live_mapped_{int(datetime.now(timezone.utc).timestamp())}.exe"
        os.replace(portable_exe, hold_target)
        shutil.copy2(staged_portable_exe, portable_exe)
    print(f"[2/4] Standalone Single-File Portable EXE staged: {staged_portable_exe} ({portable_mb} MB)")

    if not build_setup:
        cand_manifest = {
            "ok": True,
            "candidate_only": True,
            "version": expected_engine_ver,
            "release_build_id": release_build_id,
            "staging_dir": str(stage_dir),
            "portable_exe": str(staged_portable_exe),
            "portable_size_mb": portable_mb,
            "portable_sha256": portable_sha,
            "setup_exe": None,
            "public_release_zip": None,
        }
        (stage_dir / "CANDIDATE_BUILD_MANIFEST.json").write_text(
            json.dumps(cand_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[SKIP-SETUP] Candidate-only build isolated in {stage_dir} (Release ZIP untouched)")
        return cand_manifest

    from build_tools.build_installer import (
        compile_bootstrapper_exe,
        create_payload_zip,
        find_csc_compiler,
    )

    csc = find_csc_compiler()
    cs_source = ROOT / "build_tools" / "installer_bootstrap.cs"
    uninst_ver_file = stage_dir / "uninstaller_version.txt"
    uninst_ver_file.write_text(
        f"{expected_engine_ver}\nrelease_build_id={release_build_id}\n",
        encoding="utf-8",
    )

    staged_uninstaller = stage_native_pkg_dir / "Uninstall_PlayAssistant.exe"
    compile_bootstrapper_exe(
        csc_path=csc,
        cs_source=cs_source,
        ico_path=ico_path,
        version_txt=uninst_ver_file,
        out_exe=staged_uninstaller,
        uninstaller_only=True,
    )
    uninst_sha = _sha256_file_upper(staged_uninstaller)
    uninst_size = staged_uninstaller.stat().st_size
    uninst_mb = round(uninst_size / (1024 * 1024), 2)

    # Embed version, release_build_id, and expected payload file sizes & SHA-256s in PlayAssistantVersion.txt
    # BEFORE PlayAssistantPayload.zip (keeping PlayAssistantPayload.zip as the final PE resource for ZIP tools!)
    setup_ver_file = stage_dir / "native_installer_version.txt"
    setup_ver_file.write_text(
        f"{expected_engine_ver}\n"
        f"release_build_id={release_build_id}\n"
        f"file=PlayAssistant.exe|{portable_size}|{portable_sha}\n"
        f"file=Uninstall_PlayAssistant.exe|{uninst_size}|{uninst_sha}\n",
        encoding="utf-8",
    )

    payload_zip = stage_dir / "native_installer_payload.zip"
    create_payload_zip(stage_native_pkg_dir, payload_zip)

    staged_setup_exe = stage_dir / "PlayAssistant_Native_Setup.exe"
    compile_bootstrapper_exe(
        csc_path=csc,
        cs_source=cs_source,
        ico_path=ico_path,
        version_txt=setup_ver_file,
        out_exe=staged_setup_exe,
        payload_zip=payload_zip,
        uninstaller_only=False,
    )
    probe = subprocess.run(
        [str(staged_setup_exe), "--self-test"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if probe.returncode != 0:
        raise RuntimeError(
            f"PlayAssistant_Native_Setup.exe --self-test failed: {probe.stdout} {probe.stderr}"
        )
    self_test_json = json.loads((probe.stdout or "{}").strip())
    if not self_test_json.get("ok") or self_test_json.get("release_build_id") != release_build_id:
        raise RuntimeError(f"Setup --self-test identity mismatch: {self_test_json}")

    setup_size = staged_setup_exe.stat().st_size
    setup_mb = round(setup_size / (1024 * 1024), 2)
    setup_sha = _sha256_file_upper(staged_setup_exe)
    print(f"[3/4] Single-File Native Setup Installer verified: {staged_setup_exe} ({setup_mb} MB)")

    native_pkg_dir = dist_dir / "PlayAssistant_Native"
    native_pkg_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(staged_portable_exe, native_pkg_dir / "PlayAssistant.exe")
    shutil.copy2(staged_uninstaller, native_pkg_dir / "Uninstall_PlayAssistant.exe")
    uninstaller_exe_path = dist_dir / "Uninstall_PlayAssistant.exe"
    shutil.copy2(staged_uninstaller, uninstaller_exe_path)
    setup_exe_path = dist_dir / "PlayAssistant_Native_Setup.exe"
    shutil.copy2(staged_setup_exe, setup_exe_path)

    summary = {
        "ok": True,
        "version": expected_engine_ver,
        "release_build_id": release_build_id,
        "staging_dir": str(stage_dir),
        "portable_exe": str(portable_exe),
        "portable_size_mb": portable_mb,
        "portable_sha256": portable_sha,
        "setup_exe": str(setup_exe_path),
        "setup_size_mb": setup_mb,
        "setup_sha256": setup_sha,
        "uninstaller_exe": str(uninstaller_exe_path),
        "uninstaller_size_mb": uninst_mb,
        "uninstaller_sha256": uninst_sha,
        "setup_self_test": self_test_json,
    }
    trust_manifest = {
        "schema": "play_assistant.build_trust_manifest.v1",
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": expected_engine_ver,
        "release_build_id": release_build_id,
        "artifacts": {
            "PlayAssistant.exe": {
                "size_bytes": portable_size,
                "size_mb": portable_mb,
                "sha256": portable_sha,
            },
            "PlayAssistant_Native_Setup.exe": {
                "size_bytes": setup_size,
                "size_mb": setup_mb,
                "sha256": setup_sha,
            },
            "Uninstall_PlayAssistant.exe": {
                "size_bytes": uninst_size,
                "size_mb": uninst_mb,
                "sha256": uninst_sha,
            },
        },
        "transparency_attestation": {
            "obfuscated_or_packed": False,
            "offline_first": True,
            "zero_game_api_required": True,
            "zero_ads_zero_telemetry": True,
            "memory_read_or_write": False,
            "dll_injection_or_dx_hook": False,
            "packet_inspection": False,
            "input_automation_or_macro": False,
            "combat_assist_features": False,
            "compositor_backends": [
                "gdi_sprite_pool",
                "gdi_layered",
                "gdi_single",
                "dcomp_layered",
                "dcomp_d3d11",
            ],
            "capture_backends": ["dxgi_duplication_hold", "dxgi_duplication", "gdi_bitblt"],
            "input_adapters": [
                "dxgi_duplication_hold",
                "gdi_bitblt_fallback",
                "file_locres_readonly",
            ],
        },
    }
    staged_trust_path = stage_dir / "BUILD_TRUST_MANIFEST.json"
    staged_trust_path.write_text(
        json.dumps(trust_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    shutil.copy2(staged_trust_path, dist_dir / "BUILD_TRUST_MANIFEST.json")

    # [4/4] Assemble & verify Clean Public Distribution Bundle in isolated staging BEFORE publishing to dist/!
    shutil.copy2(staged_portable_exe, stage_pub_dir / "PlayAssistant.exe")
    shutil.copy2(staged_setup_exe, stage_pub_dir / "PlayAssistant_Native_Setup.exe")
    # P0 Safety: NEVER place Uninstall_PlayAssistant.exe in the portable Release ZIP root!
    # The uninstaller belongs strictly inside the dedicated directory installed by PlayAssistant_Native_Setup.exe.
    shutil.copy2(staged_trust_path, stage_pub_dir / "BUILD_TRUST_MANIFEST.json")

    user_guide = fr"""======================================================================
 Play Assistant v{base_ver}-native — 처음 쓰는 분을 위한 완벽 사용설명서 (KO)
 (한국어 / English / 简体中文 / 日本語 지원 · 순수 로컬 어시스턴트)
 [English User Guide: See USER_GUIDE_EN.txt in this folder]
======================================================================

[0] 이 프로그램은 무엇인가요?
  HUNGER 파밍 중 "이 템 지금 퀘스트에 필요한가? 팔아도 되나? 스킨·직업 재료인가?
  내 상인 평판 기준 얼마고, 지금 어디로 가야 하지?"를 알트탭 없이 게임 화면 위에 바로 알려주는 무료 보조 툴입니다.
  - 게임 메모리·파일·패킷·매크로·전투 개입 ZERO (오직 화면 UI 픽셀만 인식하는 로컬 보조 도구)
  - 계정·광고·개인 데이터 외부 전송 없음 (단, 지하 던전 지도 타일 최초 조회·MetaForge 수동 갱신·
    최신 버전 확인 버튼을 직접 누를 때만 공개 데이터를 받아 내 PC에 로컬 캐시합니다.)
  - 모든 개인 데이터(프로필·창고·퀘스트·숙련·북마크)는 내 PC(%LOCALAPPDATA%)에만 저장됩니다.

----------------------------------------------------------------------
[1] 설치 및 최초 시작 (3분 세팅 순서)
----------------------------------------------------------------------
  1) 실행 및 제거 방법 (택 1)
     - 권장(설치형): PlayAssistant_Native_Setup.exe 실행
       → 설치 첫 화면에서 언어 선택 (한국어 / English / 简体中文 / 日本語)
       → 관리자 권한·Windows 업데이트 대기 없이 1~2초 내 즉시 설치 (Windows OCR이 없는 PC에서도 설치 차단 없음!)
       → 바탕화면 아이콘 생성 · 시작 메뉴 & Windows 제거기 등록
       → 기존 버전 덮어쓰기 설치 시 창고·퀘스트·프로필·평판·학습 아이콘 100% 유지 (포트 4173→39421 자동 전환)
       → 설치형 제거: Windows [설정 → 설치된 앱 → Play Assistant 제거] 또는
         시작 메뉴 'Play Assistant Uninstall' 실행 (설치기가 만든 앱 파일만 안전 정리·개인 DB 보존)
     - 무설치(휴대용): PlayAssistant.exe 만 원하는 폴더에 두고 바로 더블클릭
       → 무설치형 제거: 프로그램 종료 후 풀어 둔 PlayAssistant.exe 파일만 직접 삭제하면 끝!
     ※ 개인 무료 툴이라 Windows 파란 경고창(SmartScreen)이 뜨면 [추가 정보] → [실행] 클릭.
        (동봉된 BUILD_TRUST_MANIFEST.json 에서 SHA-256 해시 확인 가능)

  2) 게임 화면 모드 설정 (필수!)
     - 게임 그래픽 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 설정하세요.
     - 독점 전체화면(Fullscreen)에서는 Windows 정책상 오버레이가 안 뜨거나 프레임이 떨어질 수 있습니다.

  3) 한글패치 사용 중이라면 (선택 · 최초 1회 · C~Z 드라이브 자동 감지!)
     - 실행 후 첫 화면 퀵 셋업 또는 대시보드(http://127.0.0.1:39421) 좌하단 [⚙ 설정] → [데이터 & 한글패치 가져오기]
     - 스팀(C/D/E~Z 드라이브 전체) 설치본 Game.locres와 다운로드 폴더의 한글패치 .zip
       (한글 전용 / 한영 병기 2폴더 동봉 ZIP 포함)을 자동 감지하고 선택된 파일·경로를 표시합니다.
     - [다운로드·스팀 자동 세팅] 또는 [파일 직접 선택 (.zip/.locres)]으로 1클릭 연결하세요.

  4) 바로 게임 시작 가능! 필요한 기능만 원할 때 선택 스캔하세요 (908종 전체 아이템 & 주요 아이콘 352종 사전 내장)
     - 창고(F4)를 단 한 번도 스캔하지 않고 바로 레이드에 들어가도 현재 화면의 실시간 가방(Live Bag)·금고 인식만으로
       아이템 가치·보호·가방 교체 추천과 지도·나침반 보조를 100% 정상 사용할 수 있습니다!
     ① [F4] → [Shift+F4] (선택 · 창고 재고 합산 시):
        창고에 모아 둔 보유량까지 합산해 계산하고 싶을 때만 창고를 열고 스크롤(약 2줄 겹치게)하며 F4 몇 번 → 마지막에 Shift+F4를 누르세요.
     ② [F5] (선택 · 진행 퀘스트 추적 시):
        일지(Journal) 4개 탭 또는 오른쪽 위 퀘스트 추적기가 보일 때 F5를 누르면 진행 중인 의뢰와 지도 핀을 자동 동기화합니다.
     ③ [[]  (선택 · 직업·숙련·외형 재료 연동 시):
        - [직업] 탭에서 '[' → 장착 2직업·레벨 자동 저장
        - [숙련(해골)] 화면에서 각 계열(기교·신체·생존·근접 전투·총기술)에 마우스를 올린 채 '['
          → 각 계열의 '할당된 포인트' 자동 기록 (또는 대시보드 [4. 캐릭터 & 성장]에서 [−/+]로 1포인트씩 수정)
        - 세부 숙련 탭·외형(스킨) 도안·샤토 제작대에서 '[' → 보유 스킬·스킨·제작 재료 연동
        ※ 숙련 트리는 기본 빈 상태입니다! [5. 숙련 플래너]에서 나만의 트리를 직접 찍어 저장하거나
           원하는 참고 프리셋을 선택해 주세요. Lv.100 프레스티지 영구 계승 7티어 스킬(0pt)도 지원합니다!

----------------------------------------------------------------------
[2] 기능별 상세 안내 — 어디서 무엇을 할 수 있나요?
----------------------------------------------------------------------
  ① 인게임 파밍 판단 (스마트/상세 프리셋 · 금/실/동 색상 가격 · 5대 필수 품목군 무설정 자동 보호)
     아이템에 마우스를 올리거나 창고·가방·상자·상점을 열면 내 퀘스트·창고·직업·스킨·상인 평판 기준으로 바로 알려줍니다.
     - [스마트(Smart · 기본)]: 화면을 가리지 않도록 꼭 챙길 템에만 좌상단 코너 표시(◤+ 획득 / ◤! 확인 / 자물쇠 보호)와
       1~2줄 요약 카드만 깔끔하게 띄우며, [Alt]를 누르는 동안 전체 5줄 상세 카드를 펼칩니다.
       (가방이 100% 꽉 찼을 때는 바꿔야 할 가방 슬롯 1칸(⇄)만 집중 강조!)
     - [상세(Detailed · 전체 테두리)]: 대시보드 [⚙ 설정] 상단에서 [상세] 프리셋을 고르면 아래 전체 색깔 테두리가 항상 표시됩니다.
       · 초록/빨강 [Q!] : 지금 진행 중인 퀘스트에 당장 부족한 필수 아이템 (최우선!)
       · 주황 [미] : 나중에 나올 후속 퀘스트 재료 (이미 깬 선행 퀘스트는 자동 제외)
       · 보라 [스] : 내가 등록한 외형(스킨) 제작에 필요한 재료
       · 청록 [직] : 장착한 2개 직업(다음 등급 승급 포함) 제작·정제 재료
       · 파랑 [₩]  : 1칸당 판매가가 높은 고가 아이템 (100동=1실, 100실=1금 금·실·동 동전 색상 표시)
     - [5대 필수 품목군 자동 보호]: 별도 제외 설정 없이도 아래 5가지 필수 품목(+기준가 0동 미확인 품목)은
       인게임 가방 '버리기 1순위'·가방 포화 교체 희생 후보·창고 안전 정리·귀환 정산 '바로 판매'에서 자동 보호됩니다!
       (1) 탄약 전종  (2) 회복·의료품 전종  (3) 수리·방어 도구(방어판·집게류) 전종
       (4) 일일·주간·반복 포함 전체 퀘스트 품목  (5) 미장착 직업 포함 전체 제작·정제·외형 재료 및 도안

  ② 퀘스트 자동 동기화 [F5] & 출격 브리핑 (대시보드 1번 탭)
     - 일지(J) 4개 탭(진행/완료/진행 시간제한/완료한 시간제한 퀘스트) 또는 우측 추적기에서 F5를 누르면
       진행·완료 여부가 자동 구분되며, 이미 통과한 48개 스토리 선행 의뢰와 완료 일퀘도 자동 정리됩니다.
     - 48개 스토리·탐험 체인 전체 한국어 공략 요약과 함께 [출격 브리핑] 탭에 "추천 원정 맵 · 챙길 열쇠 · 부족 아이템"이 정리됩니다.

  ③ 창고 이어붙이기 스캔 [F4 → Shift+F4] · 상인 평판 매입가 · 귀환 정산 (2번 탭)
     - 창고를 열고 스크롤을 내리며 F4를 반복하면 겹치는 줄을 자동 정렬해 한 장의 '창고 미러 보드'로 이어붙여 줍니다.
     - '?'로 뜬 미인식 칸은 미러 보드에서 1번만 클릭해 아이템을 알려주면 아이콘이 영구 학습됩니다(Shift+F4로 DB 최종 저장).
     - [상인 평판 매입가 연동] 상단 바에서 샤토 상인 5인(엘루아즈·루이·피로·레이노·스위트 씨)의
       평판 등급(I~V단계, +0%~+20%)을 맞추면 인게임 호버 가격·가방 교체·귀환 정산·창고 정리에 자동 반영됩니다!
       (평판 기준 예상가와 직접 기록한 상인 매입가는 출처가 구분 표시되며, 주기별 80%~120% 변동폭은 참고 범위입니다.)
     - 레이드 탈출 후 가방 템을 [퀘스트 제출 / 창고 보관 / 안전 판매(+예상 수익) / 확인 필요]로 자동 분류해 줍니다(5대 보호품 자동 보호).

  ④ 레이드 지도 [M] · 잔상 없는 즉시 종료 · 보스런/전술 핀 [Alt+G] · 60fps 상단 나침반 · 다층 스쿼드 공유 (3번 탭)
     - M으로 지도를 열면 내 위치(빨간 화살표)·진행 퀘스트 핀·북마크가 자동 표시되며, M 재입력 또는 Esc로 닫는 즉시
       지도 핀·호버 잔상만 즉시 사라지고 1인칭 3D 상단 나침반 길안내와 내 핑·동선은 끊김 없이 그대로 이어집니다!
     - 지도가 열린 상태에서 [Alt+G]를 누르면 인게임 지도 위에 [부족 재료 → 보스 스폰(61곳) → 탈출구(38)·스폰(50) →
       열쇠·잠금(78)·금고(161) → 바닥 도안·전리품(341) → 위험 함정(180) → 약초 → 광석 → 섬유·화약 → 지름길·모닥불 → 숨김] 10종을 순환합니다!
     - 지도 위에서 [마우스 휠클릭] 또는 [Alt+T]로 임시 핑(최대 24곳)을 찍으면, 1인칭 이동 중 화면 상단 나침반 아래에
       내 핑·진행 스토리·일퀘 방향과 거리(m)·탈출구(◇↗ ###M) 위치 보정이 매끄러운 60fps 2단 분리로 표시됩니다(Alt+C로 필터 전환).
     - [Alt+B] 영구 거점 북마크 · [Alt+Shift+B] 내 채집 장소(❖) 영구 저장 · 핀 위에서 [Delete] / [Alt+X]로 삭제.
     - 대시보드 [퀘스트 & 지도] 탭에서 지하 던전(납골당/별채 북부 지하 포함/구덩이) 층별 지도, 아이템 드롭 위치 검색,
       지상·지하 다층 최단 동선 계산 및 최대 24곳 다층 스쿼드 동선 공유 코드(PA-ROUTE:v1:) 복사·불러오기를 지원합니다.

  ⑤ 외형(스킨) · 숙련 · 직업 · 샤토 제작 통합 스캔 [[] (4번 탭)
     '[' 키 하나로 현재 열린 화면을 자동 판별해 3가지로 동작합니다:
     - [외형/스킨 화면] 만들고 싶은 스킨 도안의 필요 재료가 보일 때 '[' → [스] 보라 테두리 등록!
     - [직업/능력/숙련/경험치 탭] 열린 상태에서 '[' → 레벨·경험치·2직업·실제 스킬 랭크(0~5) 자동 동기화!
     - [샤토 제작/정제대] 레시피가 보일 때 '[' → 직업 레벨과 제작 재료 등록 → [직] 청록 테두리 활성화!

  ⑥ 커스텀 숙련 플래너 & 인게임 스킬 순서 오버레이 (5번 탭)
     - 대시보드 좌측 [숙련 플래너] 탭에서 5계열 스킬을 좌클릭(+1)/우클릭(-1)으로 미리 짜서 저장하면(PA-BUILD 코드 공유 가능),
       인게임 숙련 탭에서 '[' 키를 눌렀을 때 다음에 찍을 스킬 순서를 화면 위에 바로 띄워줍니다.

  ⑦ 6방향 빠른 휠 [\] · 즉시 숨김 [F6] · AI 코파일럿 [Ctrl+K] · 화면 크기 조절
     - [\] (설정에서 마우스 측면 버튼 MB4/MB5 변경 가능)을 꾹 누르고 방향만 밀어 떼면 클릭 없이 6대 기능 즉시 실행.
     - [F6] 한 번으로 교전 직전 모든 오버레이 즉시 완전 숨김 / 복구.
     - [Ctrl+K] AI 코파일럿으로 최단 동선 나침반 세팅·맞춤 숙련 트리 조립·신규 아이템 등록 지원(1클릭 되돌리기).
     - 대시보드 모든 패널과 창고 미러 보드 테두리를 엑셀 칸처럼 드래그해 크기 조절(더블클릭 초기화).

----------------------------------------------------------------------
[3] 단축키 한눈에 보기 & 자주 묻는 팁
----------------------------------------------------------------------
  - F4             : 창고·가방 스캔 (스크롤 내리며 반복 시 자동 이어붙이기 · 선택 기능)
  - Shift + F4     : 스캔한 창고 재고를 내 DB에 저장
  - F5             : 일지 4탭 / 우측 퀘스트 추적기 자동 동기화
  - [              : 직업·숙련·경험치·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 안내
  - M / Esc        : 지도 열면 핀 자동 표시 / 닫는 즉시 지도 잔상 제거 (Alt+] 자동/수동 전환)
  - Alt + G        : (지도 열린 중) 부족 재료·보스(61)·탈출구·금고·도안·함정·채집·지름길 10종 순환
  - 휠클릭 / Alt+T  : 지도 위 이번 판 임시 핑 찍기/해제 (노드 위 자동 스냅 · 최대 24곳 · 상단 60fps 나침반 연동)
  - Alt + B        : 영구 북마크 저장 (Alt+Shift+B : 내 채집 장소 ❖ 저장) · Delete / Alt+X : 커서 위 핀 삭제
  - Alt + C        : 상단 나침반 표시 전환 (내 핑만 → 스토리 → 일퀘/주간 → 전체 2단 분리)
  - Alt 홀드       : 스마트 모드에서 5줄 전체 상세 호버 카드 펼치기 (Alt + / 홀드 : 단축키 요약 바 보기)
  - \ (역슬래시)   : 클릭 없는 6방향 빠른 액션 휠 (마우스 측면 버튼 변경 가능)
  - Alt + V        : 상단 나침반 잠깐 보기 (Peek 모드 사용 시)
  - F6             : 모든 인게임 오버레이 즉시 완전 숨김 / 다시 켜기

  ※ [꿀팁] 스크린샷·OBS 녹화에 가격·테두리 오버레이를 같이 찍고 싶다면?
     대시보드(http://127.0.0.1:39421) → [⚙ 설정] → [녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시] 체크!

----------------------------------------------------------------------
[4] 버그 제보 · 개선 의견 · 무결성
----------------------------------------------------------------------
  - 앱 우상단 / 출격 브리핑 / 설정의 [제보] 버튼에서 이메일·디스코드·진단정보 1클릭 복사 가능
  - 이메일  : gasigogi14@gmail.com
  - 디스코드: thirty30.
  - 안전 안내: 메모리·파일 개입이 없는 순수 화면 인식 전용 도구이나, 모든 서드파티 도구와
              마찬가지로 게임사 정책 변동 가능성은 감안하여 개인 판단하에 사용해 주세요.
"""
    (stage_pub_dir / "사용설명서.txt").write_text(user_guide, encoding="utf-8")

    user_guide_en = fr"""======================================================================
 Play Assistant v{base_ver}-native — Complete English User Guide (EN)
 (Supports English / 한국어 / 简体中文 / 日本語 · 100% Local Companion)
 [한국어 사용설명서: 폴더 내 사용설명서.txt 를 참고하세요]
======================================================================

[0] What Is Play Assistant?
  Play Assistant is a 100% free, local, pure-Rust click-through overlay & companion
  for HUNGER so you never need to Alt-Tab mid-raid to check:
  "Is this item needed for an active or upcoming quest? Is it a skin or profession
  material? What is its Gold/Silver/Copper value at my Trader Reputation rank?
  If my bag is full, which slot should I swap? Where is my quest, boss, vault, or extract?"
  - ZERO memory read/write, ZERO DLL injection, ZERO packet inspection, ZERO macros,
    and ZERO combat assistance (strictly reads visible UI pixels on your monitor).
  - ZERO accounts, ZERO ads, and ZERO personal telemetry. All personal data (profiles,
    stash, quests, masteries, bookmarks) stays on your PC (%LOCALAPPDATA%).
    (Network requests occur only when viewing uncached underground dungeon WebP tiles
    for the first time, clicking manual MetaForge sync, or clicking Check for Updates.)

----------------------------------------------------------------------
[1] Installation & 3-Minute Quick Start
----------------------------------------------------------------------
  1) Install or Run Portable (Choose One)
     - Recommended (Installer): Run PlayAssistant_Native_Setup.exe
       -> Pick English (or 한국어 / 简体中文 / 日本語) on the first screen.
       -> Installs in 1-2 seconds with no admin UAC prompt and no Windows OCR hang.
       -> Creates Desktop & Start Menu shortcuts and registers Windows Uninstall.
       -> Updating: Run the new Setup.exe over your existing install — 100% of your
          Stash, Quests, Profiles, Trader Reputations & learned icons are preserved!
       -> Uninstall (Installed): Windows [Settings -> Installed Apps -> Play Assistant]
          or Start Menu 'Play Assistant Uninstall' (removes app files cleanly; keeps personal DB).
     - Portable (Zero-Install): Place PlayAssistant.exe in any folder and double-click.
       -> Uninstall (Portable): Quit the app and delete PlayAssistant.exe.
     * Note: If Windows blue SmartScreen appears (standard for free indie tools without
       a paid commercial EV certificate), click [More info] -> [Run anyway].
       Exact SHA-256 hashes are listed in BUILD_TRUST_MANIFEST.json.

  2) Set HUNGER Display Mode (Required!)
     - In HUNGER Graphics Settings, set Display Mode to [Borderless Windowed].
     - Exclusive Fullscreen blocks Windows layered overlays and can cause frame drops.

  3) Optional Localization .locres / Patch Link (Only if using a custom .locres mod)
     - Standard English HUNGER needs zero extra setup (all 908 items, 48 quest chains,
       61 boss spawns & 9,100+ calibrated pins are built right in).
     - If you use a community .locres/.zip mod, open Dashboard (http://127.0.0.1:39421)
       -> [Settings] to auto-detect Steam (C-Z drives) or select a .zip/.locres in 1 click.

  4) Ready to Raid Immediately! Optional Personal Sync Keys (~352 icons pre-embedded)
     - Live Bag First: Even if you NEVER scan your Stash (F4), live recognition of your
       on-screen Bag and Safe Pocket gives you 100% working loot protection, full-bag
       swap advice, quest tracking, and compass navigation right away!
     (1) [F4] -> [Shift+F4] (Optional — Include Saved Stash Stock):
         Open Stash, scroll gradually (~2 overlapping rows per step) pressing F4, then
         press Shift+F4 to commit your Stash stock to your local DB.
     (2) [F5] (Optional — Sync Active Quests):
         Press F5 with your Journal (any of the 4 tabs) or top-right Quest Tracker visible
         to sync active quests and auto-filter completed story prerequisites & timed dailies.
     (3) [[]  (Left Bracket — Sync Professions, Masteries, Skins & Chateau Crafting):
         - On [Professions] tab -> auto-saves your 2 equipped professions & levels.
         - On [Masteries] skeleton (hover branch for allocated points) / skill / XP tabs
           -> syncs level, XP, and actual skill ranks (0-5).
         - On [Cosmetics/Skins] with required materials visible -> tracks [S] purple mats.
         - On [Chateau Workbench/Refining] with recipe visible -> tracks [P] teal mats.
         * Note: The Mastery Planner starts blank! Open [Tab 5: Mastery Planner] to click
           together your own build (supports presets & Lv.100 Prestige Tier-7 0pt skills).

----------------------------------------------------------------------
[2] Core Features Guide (v{base_ver}-native)
----------------------------------------------------------------------
  (1) In-Game Loot Verdicts (Smart/Detailed Presets, Gold/Silver/Copper & 5 Auto-Protected Groups)
      - [Smart Preset (Default)]: Draws clean top-left corner markers (◤+ Acquire /
        ◤! Verify Count / Lock Protected) only on actionable slots plus a compact 1-2 line
        Gold/Silver/Copper card (100c = 1s, 100s = 1g). Hold [Alt] anytime for the full
        5-line breakdown! When your bag is 100% full, highlights ONLY the 1 bag slot to swap (⇄).
      - [Detailed Preset]: Switch in [Settings] for classic full borders:
        * Green/Red [Q!] : Active quest shortage (Top Priority!)
        * Orange    [F]  : Future follow-up quest item (passed prerequisites excluded)
        * Purple    [S]  : Tracked Cosmetic / Skin crafting material
        * Teal      [P]  : Equipped 2 Professions crafting/refining material
        * Blue      [$]  : High value-per-slot loot
      - [Automatic Zero-Config Protection for 5 Essential Groups]:
        Without manual exclusion setup, these 5 essential groups (+ unpriced 0c items) are
        automatically protected and excluded from "Drop #1", full-bag swap sacrifices,
        Stash Cleanup disposal, and Post-Raid Triage "Safe to Sell":
        1. Ammunition  2. Healing & Medical items  3. Repair & Armor tools (plates/pincers)
        4. All Quest items (incl. unaccepted dailies/weeklies)
        5. All Crafting, Refining & Cosmetic materials + Recipes/Blueprints

  (2) Quest Auto-Sync [F5] & Pre-Raid Briefing (Dashboard Tab 1)
      - Syncs Journal / top-right tracker with zero F9/F10 conflict, includes full English
        walkthrough tips for all 48 quest chains, and summarizes recommended expedition map,
        required keys, and missing quest items on Tab 1.

  (3) Scroll-Stitched Stash Mirror [F4 -> Shift+F4], Trader Rep Pricing & Triage (Tab 2)
      - Auto-stitches scrolled stash captures into one duplicate-free Stash Board. Click any
        unrecognized '?' cell once to permanently teach its icon.
      - [Chateau 5-Trader Reputation Pricing]: Set Ranks I-V (+0% to +20%) for Eloise, Louis,
        Piro, Reynauld & Mr. Sweet to update hover prices, bag swaps, triage & cleanup live
        (separates Recorded Quotes vs. Rep Estimates + 80%-120% vendor cycle roll range).
      - [Post-Raid Triage]: Classifies extracted loot into Turn-In / Keep / Safe to Sell / Verify.

  (4) Raid Map [M], Instant Zero-Afterimage Close, Boss/Tactical Pins [Alt+G], 60fps Compass & Squad Share (Tab 3)
      - Press M to see your live red arrow, active quest pins & bookmarks. Pressing M again
        or Esc immediately hides ONLY the map pins/hover with zero ghosting while keeping
        your 3D first-person Top Compass guidance, active pings & route seamlessly intact!
      - Press [Alt+G] while M map is open to cycle 10 tactical layers: [Missing Mats ->
        Boss Spawns (61) -> Extractions (38) & Spawns (50) -> Keys/Doors (78)/Vaults (161) ->
        Loose World Recipes/Weapons (341) -> Hazard Traps (180) -> Herbs -> Ores ->
        Fibers/Powder -> Shortcuts & Campfires -> Hidden].
      - [Middle-Click] or [Alt+T] on the map places up to 24 waypoints synced to the smooth,
        monotonic-paced 60fps 2-Row Top Compass HUD with live extraction beacon (◇↗ ###M)
        triangulation (press [Alt+C] to filter My Pings / Story / Daily-Weekly / All 2-Row Split).
      - Dashboard Tab 3 includes multi-floor dungeon maps (Sarlat Undercroft, Jacques Folly
        incl. northern rooms, The Pit), item drop search, multi-floor shortest route optimizer,
        and 24-stop [PA-ROUTE:v1:] squad route share codes!

  (5) One-Key [[] Scanner & Custom 5-Branch Mastery Planner (Tabs 4 & 5)
      - Left-Click (+1) / Right-Click (-1) tiles in [Tab 5: Mastery Planner] (supports presets,
        Lv.100 Prestige Tier-7 0pt skills, [-/+] 1pt owned-skill edits & PA-BUILD share codes),
        then press '[' on the in-game Masteries screen for a live numbered next-skill overlay!

  (6) Clickless 6-Way Radial Wheel [\], Instant Hide [F6], AI Copilot [Ctrl+K] & Resizable Panels
      - Hold [\] (remappable to mouse side buttons MB4/MB5), flick & release for 6 core actions.
      - Press [F6] to hide/restore all overlays instantly before combat.
      - Press [Ctrl+K] in Dashboard for natural-language route/build/item commands (1-click undo).
      - Drag any Dashboard panel splitter or Stash Mirror border like Excel cells (double-click resets).

----------------------------------------------------------------------
[3] One-Page Hotkey Cheatsheet & Streaming Tip
----------------------------------------------------------------------
  - F4 / Shift+F4  : Scroll-stitch Stash scan / save Stash to local DB (optional)
  - F5             : Auto-sync Quests from Journal (4 tabs) / top-right tracker
  - [              : Unified scan (Professions, Masteries, XP, Skins, Crafting) + skill order overlay
  - M / Esc        : Show map pins / instantly clear map overlay while keeping 3D Top Compass (Alt+] auto/manual)
  - Alt + G        : (M map open) Cycle 10 tactical layers (Missing Mats, Bosses, Extracts, Vaults, Recipes, Traps, Gathering)
  - Middle-Click / Alt+T : Place/clear temporary raid waypoint (up to 24 stops, synced to 60fps Top Compass)
  - Alt + B        : Save permanent bookmark (Alt+Shift+B : personal gathering spot ❖) · Delete / Alt+X : remove pin
  - Alt + C        : Cycle Top Compass filter (My Pings -> Story -> Daily/Weekly -> All 2-Row Split)
  - Hold Alt       : Expand full 5-line hover card in Smart mode (Hold Alt + / : peek hotkey bar)
  - \ (Backslash)  : Clickless 6-way radial action wheel (remappable to MB4/MB5)
  - Alt + V / F6   : Peek Top Compass (Peek mode) / instantly hide or restore all overlays

  * [Tip] Want overlays visible in Screenshots or OBS recordings?
    Open Dashboard (http://127.0.0.1:39421) -> [Settings] -> enable [Show overlay in screen recording / OBS]!

----------------------------------------------------------------------
[4] Feedback, Bug Reports & Integrity
----------------------------------------------------------------------
  - Click [Feedback] in the top-right bar, Briefing tab, or Settings for 1-click contact & diagnostics copy.
  - Email   : gasigogi14@gmail.com
  - Discord : thirty30.
  - Fair-Play Notice: Purely local screen-UI reader with zero memory or game-file intrusion.
    As with any third-party overlay, studio policy may change; please use at your own discretion.
"""
    (stage_pub_dir / "USER_GUIDE_EN.txt").write_text(user_guide_en, encoding="utf-8")

    staged_release_zip = stage_dir / f"PlayAssistant_v{base_ver}_Release.zip"
    forbidden_exts = {".db", ".sqlite", ".sqlite3", ".locres", ".pak", ".env", ".log", ".png", ".jpg", ".mp4"}
    with zipfile.ZipFile(staged_release_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(stage_pub_dir.iterdir()):
            if item.suffix.lower() in forbidden_exts:
                raise RuntimeError(f"Blocked forbidden file in public release: {item.name}")
            zf.write(item, arcname=item.name)

    # Archive any pre-existing same-version Release ZIP before atomic swap so prior candidates are never silently lost!
    release_zip = dist_dir / f"PlayAssistant_v{base_ver}_Release.zip"
    if release_zip.is_file():
        prev_sha8 = _sha256_file_upper(release_zip)[:8]
        arch_dir = ROOT / "build" / "archive_candidates" / f"v{base_ver}_{prev_sha8}"
        arch_dir.mkdir(parents=True, exist_ok=True)
        arch_zip = arch_dir / release_zip.name
        if not arch_zip.is_file():
            shutil.copy2(release_zip, arch_zip)

    pub_dir = dist_dir / f"PlayAssistant_Public_v{base_ver}"
    if pub_dir.exists():
        shutil.rmtree(pub_dir)
    shutil.copytree(stage_pub_dir, pub_dir)
    shutil.copy2(staged_release_zip, release_zip)

    zip_mb = round(release_zip.stat().st_size / (1024 * 1024), 2)
    zip_sha = _sha256_file_upper(release_zip)
    summary["public_release_dir"] = str(pub_dir)
    summary["public_release_zip"] = str(release_zip)
    summary["public_release_zip_mb"] = zip_mb
    summary["public_release_zip_sha256"] = zip_sha
    (stage_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (dist_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"[4/4] Public Distribution Release ZIP ready: {release_zip} "
        f"({zip_mb} MB · Build ID: {release_build_id})"
    )
    return summary


if __name__ == "__main__":
    no_setup = "--no-setup" in sys.argv
    build_pure_native_executables(build_setup=not no_setup)
