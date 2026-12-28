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


def build_pure_native_executables(*, build_setup: bool = True) -> dict:
    ico_path = ensure_exe_icon_file(ROOT / "build" / "play_assistant.ico")
    staged_maps = stage_embedded_map_assets()
    print(f"[0/3] Staged {staged_maps} embedded expedition map JPEG assets (build/map_assets/)")
    cargo = find_cargo()
    manifest_toml = ROOT / "native_engine" / "Cargo.toml"

    print("[1/3] Compiling 7-crate Pure Rust workspace (--release, LTO, embedded web_ui + games + .ico)...")
    res = subprocess.run(
        [str(cargo), "build", "--manifest-path", str(manifest_toml), "--release"],
        cwd=str(ROOT),
    )
    if res.returncode != 0:
        raise RuntimeError(f"cargo build --release failed (exit code {res.returncode})")

    rel_dir = ROOT / "native_engine" / "target" / "release"
    built_app = rel_dir / "PlayAssistant.exe"
    built_sidecar = rel_dir / "pa_overlay_sidecar.exe"
    if not built_app.is_file():
        raise FileNotFoundError(f"Expected compiled binary not found: {built_app}")

    bin_dir = ROOT / "build" / "bin"
    dist_dir = ROOT / "dist"
    native_pkg_dir = dist_dir / "PlayAssistant_Native"
    bin_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)
    native_pkg_dir.mkdir(parents=True, exist_ok=True)

    # Deploy sidecar + portable single-file PlayAssistant.exe
    if built_sidecar.is_file():
        shutil.copy2(built_sidecar, bin_dir / "pa_overlay_sidecar.exe")

    portable_exe = dist_dir / "PlayAssistant.exe"
    for dst in (
        portable_exe,
        native_pkg_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistant.exe",
        bin_dir / "PlayAssistantNative.exe",
    ):
        shutil.copy2(built_app, dst)

    portable_mb = round(portable_exe.stat().st_size / (1024 * 1024), 2)
    print(f"[2/3] Standalone Single-File Portable EXE ready: {portable_exe} ({portable_mb} MB)")

    setup_exe_path: Path | None = None
    uninstaller_exe_path: Path | None = None
    setup_mb = 0.0
    if build_setup:
        from build_tools.build_installer import (
            compile_bootstrapper_exe,
            create_payload_zip,
            find_csc_compiler,
        )

        csc = find_csc_compiler()
        cs_source = ROOT / "build_tools" / "installer_bootstrap.cs"
        ver_file = ROOT / "build" / "native_installer_version.txt"
        base_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").is_file() else "4.2.0"
        ver_file.write_text(f"{base_ver}-native\n", encoding="utf-8")

        uninstaller_exe = native_pkg_dir / "Uninstall_PlayAssistant.exe"
        compile_bootstrapper_exe(
            csc_path=csc,
            cs_source=cs_source,
            ico_path=ico_path,
            version_txt=ver_file,
            out_exe=uninstaller_exe,
            uninstaller_only=True,
        )
        uninstaller_exe_path = dist_dir / "Uninstall_PlayAssistant.exe"
        shutil.copy2(uninstaller_exe, uninstaller_exe_path)
        payload_zip = ROOT / "build" / "native_installer_payload.zip"
        create_payload_zip(native_pkg_dir, payload_zip)

        setup_exe_path = dist_dir / "PlayAssistant_Native_Setup.exe"
        compile_bootstrapper_exe(
            csc_path=csc,
            cs_source=cs_source,
            ico_path=ico_path,
            version_txt=ver_file,
            out_exe=setup_exe_path,
            payload_zip=payload_zip,
            uninstaller_only=False,
        )
        probe = subprocess.run(
            [str(setup_exe_path), "--self-test"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if probe.returncode != 0:
            raise RuntimeError(f"PlayAssistant_Native_Setup.exe --self-test failed: {probe.stdout}")
        setup_mb = round(setup_exe_path.stat().st_size / (1024 * 1024), 2)
        print(f"[3/3] Single-File Native Setup Installer ready: {setup_exe_path} ({setup_mb} MB)")

    def _sha256(p: Path) -> str:
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest().upper()

    base_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").is_file() else "4.5.0"
    portable_sha = _sha256(portable_exe)
    setup_sha = _sha256(setup_exe_path) if (setup_exe_path and setup_exe_path.is_file()) else None
    uninst_sha = (
        _sha256(uninstaller_exe_path)
        if (uninstaller_exe_path and uninstaller_exe_path.is_file())
        else None
    )
    uninst_mb = (
        round(uninstaller_exe_path.stat().st_size / (1024 * 1024), 2)
        if (uninstaller_exe_path and uninstaller_exe_path.is_file())
        else 0.0
    )
    summary = {
        "ok": True,
        "version": f"{base_ver}-native",
        "portable_exe": str(portable_exe),
        "portable_size_mb": portable_mb,
        "portable_sha256": portable_sha,
        "setup_exe": str(setup_exe_path) if setup_exe_path else None,
        "setup_size_mb": setup_mb,
        "setup_sha256": setup_sha,
        "uninstaller_exe": str(uninstaller_exe_path) if uninstaller_exe_path else None,
        "uninstaller_size_mb": uninst_mb,
        "uninstaller_sha256": uninst_sha,
    }
    (dist_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    trust_manifest = {
        "schema": "play_assistant.build_trust_manifest.v1",
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": f"{base_ver}-native",
        "artifacts": {
            "PlayAssistant.exe": {
                "size_bytes": portable_exe.stat().st_size,
                "size_mb": portable_mb,
                "sha256": portable_sha,
            },
            **(
                {
                    "PlayAssistant_Native_Setup.exe": {
                        "size_bytes": setup_exe_path.stat().st_size,
                        "size_mb": setup_mb,
                        "sha256": setup_sha,
                    }
                }
                if (setup_exe_path and setup_exe_path.is_file())
                else {}
            ),
            **(
                {
                    "Uninstall_PlayAssistant.exe": {
                        "size_bytes": uninstaller_exe_path.stat().st_size,
                        "size_mb": uninst_mb,
                        "sha256": uninst_sha,
                    }
                }
                if (uninstaller_exe_path and uninstaller_exe_path.is_file())
                else {}
            ),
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
            "compositor_backends": ["dcomp_d3d11", "gdi_layered"],
            "capture_backends": ["dxgi_duplication", "gdi_bitblt"],
            "input_adapters": ["dxgi_duplication", "gdi_bitblt_fallback", "file_locres_readonly"],
        },
    }
    (dist_dir / "BUILD_TRUST_MANIFEST.json").write_text(
        json.dumps(trust_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # [4/4] Clean Public Distribution Bundle (`dist/PlayAssistant_Public_vX.Y.Z/` + Release ZIP)
    # Strictly contains ONLY public binaries, transparency manifest, and consumer Quick-Start guide
    # (0 personal DB, 0 third-party `.locres`/`.zip`, 0 logs, 0 screenshots).
    pub_dir = dist_dir / f"PlayAssistant_Public_v{base_ver}"
    if pub_dir.exists():
        shutil.rmtree(pub_dir)
    pub_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(portable_exe, pub_dir / "PlayAssistant.exe")
    if setup_exe_path and setup_exe_path.is_file():
        shutil.copy2(setup_exe_path, pub_dir / "PlayAssistant_Native_Setup.exe")
    # P0 Safety: NEVER place Uninstall_PlayAssistant.exe in the portable Release ZIP root!
    # The uninstaller belongs strictly inside the dedicated directory installed by PlayAssistant_Native_Setup.exe.
    shutil.copy2(dist_dir / "BUILD_TRUST_MANIFEST.json", pub_dir / "BUILD_TRUST_MANIFEST.json")

    user_guide = fr"""======================================================================
 Play Assistant v{base_ver}-native — 처음 쓰는 분을 위한 완벽 사용설명서
 (한국어 / English / 简体中文 / 日本語 지원 · 로컬 어시스턴트)
======================================================================

[0] 이 프로그램은 무엇인가요?
  HUNGER 파밍 중 "이 템 퀘스트에 필요한가? 팔아도 되나? 스킨·직업 재료인가?
  지금 어디로 가야 하지?"를 알트탭 없이 게임 화면 위에 바로 알려주는 무료 보조 툴입니다.
  - 게임 메모리·파일·패킷·전투 개입 ZERO (오직 화면 UI만 인식하는 로컬 보조 도구)
  - 계정·광고·개인 데이터 외부 전송 없음 (단, 지하 던전 지도 타일 최초 조회·MetaForge 수동 갱신·
    최신 버전 확인 버튼을 누를 때만 공개 데이터를 받아 내 PC에 로컬 캐시합니다.)
  - 모든 개인 데이터(프로필·창고·퀘스트)는 내 PC(%LOCALAPPDATA%)에만 저장됩니다.

----------------------------------------------------------------------
[1] 설치 및 최초 시작 (3분 세팅 순서)
----------------------------------------------------------------------
  1) 실행 및 제거 방법 (택 1)
     - 권장(설치형): PlayAssistant_Native_Setup.exe 실행
       → 설치 첫 화면에서 언어 선택 (한국어 / English / 简体中文 / 日本語)
       → 관리자 권한·Windows 업데이트 대기 없이 1~2초 내 즉시 설치 (Windows OCR이 없는 PC에서도 설치 차단 없음!)
       → 바탕화면 아이콘 생성 · 시작 메뉴 & Windows 제거기 등록
       → 기존 버전 덮어쓰기 설치 시 창고·퀘스트·프로필 100% 유지 (포트 4173→39421 자동 전환)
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
     - 실행 후 대시보드(http://127.0.0.1:39421) 좌하단 [⚙ 설정] → [데이터 & 한글패치 가져오기]
     - 스팀(C/D/E~Z 드라이브 전체) 설치본 Game.locres와 다운로드 폴더의 한글패치 .zip
       (한글 / 한영 병기 2폴더 동봉 ZIP 포함)을 자동 감지합니다.
     - [스팀·다운로드 자동 적용] 또는 [파일 직접 선택 (.zip/.locres)]으로 1클릭 연결하세요.

  4) 게임 들어가서 딱 3가지만 스캔하면 세팅 끝! (기본 주요 아이템 ~300종 아이콘 사전 내장)
     ① [F5] : 일지(Journal) 또는 오른쪽 위 퀘스트 목록이 보일 때 1회 → 내 진행 퀘스트 등록
     ② [F4] → [Shift+F4] : 창고 열고 스크롤 내리며 F4 몇 번, 끝나면 Shift+F4 → 내 창고 재고 등록
        (주요 아이템 아이콘 특징 벡터가 기본 내장되어 첫날부터 대부분 자동 인식됩니다!)
     ③ [[]  : 캐릭터 초기 세팅 및 외형·직업 연동
        - [직업] 탭에서 '[' → 장착 2직업·레벨 자동 저장
        - [숙련(해골)] 화면에서 각 계열(기교·신체·생존·근접 전투·총기술)에 마우스를 올린 채 '['
          → 각 계열의 '할당된 포인트' 자동 기록 (또는 대시보드 [4. 캐릭터 & 성장]에서 직접 입력)
        - 세부 숙련 탭·외형(스킨) 도안·샤토 제작대에서 '[' → 보유 스킬·스킨·제작 재료 연동
        ※ 숙련 트리는 기본 빈 상태입니다! [5. 숙련 플래너]에서 나만의 트리를 직접 찍어 저장하거나
           원하는 참고 프리셋을 선택해 주세요. Lv.100 프레스티지 영구 계승 7티어 스킬(0pt)도 지원합니다!

----------------------------------------------------------------------
[2] 기능별 상세 안내 — 어디서 무엇을 할 수 있나요?
----------------------------------------------------------------------
  ① 인게임 파밍 판단 (호버 카드 & 색상별 슬롯 테두리)
     아이템에 마우스를 올리거나 창고·가방·상자·상점을 열면 아래 색상 테두리가 자동 표시됩니다.
     · 빨강 [Q!] : 지금 진행 중인 퀘스트에 당장 부족한 필수 아이템 (최우선!)
     · 주황 [미] : 나중에 나올 후속 퀘스트 재료 (이미 깬 선행 퀘스트는 자동 제외)
     · 보라 [스] : 내가 등록한 외형(스킨) 제작에 필요한 재료
     · 청록 [직] : 장착한 2개 직업(다음 등급 승급 포함) 제작·정제 재료
     · 파랑 [₩]  : 1칸당 판매가가 높은 고가 아이템
     ※ 창고를 미리 스캔하지 않았더라도! 레이드 중 상자·가방을 열면 화면에 보이는
        '현재 실시간 가방'의 빈칸·스택 합치기·실제 슬롯 가치(단가×수량)를 자동 계산해
        "기존 스택 합치기 / 가방 'OO'(120동) 버리고 획득(+380동) / 버리기 1순위 후보"를 바로 알려줍니다.

  ② 퀘스트 자동 동기화 [F5] & 출격 브리핑 (대시보드 1번 탭)
     - 일지(J) 4개 탭(진행/완료/진행 시간제한/완료한 시간제한 퀘스트) 또는 우측 추적기에서 F5를 누르면
       진행·완료 여부가 자동 구분되며, 우측 추적기에서 사라진 완료 일퀘도 자동 정리됩니다.
     - 대시보드 [출격 브리핑] 탭에 "지금 갈 추천 원정 맵 · 챙길 열쇠 · 부족 아이템"이 자동 정리되며,
       M 지도를 열면 진행 퀘스트 위치 핀이 자동으로 찍힙니다.

  ③ 창고 이어붙이기 스캔 [F4 → Shift+F4] · 창고 미러 보드 · 귀환 정산 (2번 탭)
     - 창고를 열고 스크롤을 내리며 F4를 반복하면 겹치는 줄을 자동 정렬해 중복 없이
       한 장의 큰 '창고 미러 보드'로 이어붙여 줍니다.
     - '?'로 뜬 미인식 칸은 미러 보드에서 1번만 클릭해 아이템을 알려주면 아이콘이 영구 학습됩니다.
     - 확인 후 Shift+F4를 누르면 내 DB에 최종 저장됩니다(수동 수정 수량 보호).
     - 레이드 탈출 후 가방 템을 [제출 / 보관 / 판매(+예상 수익)]으로 자동 분류해 줍니다.

  ④ 레이드 전체지도 [M] · 60fps 상단 나침반 · 다층 지하 던전 · 드롭 검색 (3번 탭)
     - M으로 지도를 열면 내 위치(빨간 화살표)·진행 퀘스트 핀·북마크가 자동 표시됩니다(Alt+] 자동/수동).
     - 지도 위에서 [마우스 휠클릭] 또는 [Alt+T]로 임시 핑을 찍으면, 1인칭 이동 중
       화면 상단 나침반 아래에 방향·거리(m)·화면 밖 좌우 화살표(◀/▶)가 60fps로 따라옵니다.
     - [Alt+B] 영구 북마크 저장 · 핀 위에서 [Delete] 또는 [Alt+X]로 삭제.
     - 대시보드 [퀘스트 & 지도] 탭에서 지하 던전(납골당/별채/구덩이) 층별 지도,
       아이템 드롭 확률·스폰 위치 검색, AI 최단 파밍 동선 계산까지 지원합니다.

  ⑤ 외형(스킨) · 숙련 · 직업 · 샤토 제작 통합 스캔 [[] (4번 탭)
     '[' 키 하나로 현재 열린 화면을 자동 판별해 3가지로 동작합니다:
     - [외형/스킨 화면] 만들고 싶은 스킨 도안을 클릭해 필요 재료가 보일 때 '[' → [스] 보라 테두리 등록!
     - [능력/숙련/직업 탭] 열린 상태에서 '[' → 레벨·경험치·2직업·실제 스킬 랭크(0~5) 자동 동기화!
     - [샤토 제작/정제대] 레시피가 보일 때 '[' → 직업 레벨과 제작 재료 등록 → [직] 청록 테두리 활성화!

  ⑥ 커스텀 숙련 플래너 & 인게임 스킬 순서 오버레이 (5번 탭)
     - 대시보드 좌측 [숙련 플래너] 탭에서 5계열 스킬을 좌클릭(+1)/우클릭(-1)으로 미리 짜서 저장하면,
       인게임 숙련 탭에서 '[' 키를 눌렀을 때 다음에 찍을 스킬 순서를 화면 위에 바로 띄워줍니다.

  ⑦ 6방향 빠른 휠 [\] · 즉시 숨김 [F6] · AI 코파일럿 [Ctrl+K] · 화면 크기 조절
     - [\] (설정에서 마우스 측면 버튼 MB4/MB5 변경 가능)을 꾹 누르고 방향만 밀어 떼면
       클릭 없이 F6 숨김 / F5 퀘스트 / ] 지도 / F4 스캔 / [ 성장 / Shift+F4 저장 6기능 즉시 실행.
     - [F6] 한 번으로 교전 직전 모든 오버레이 즉시 완전 숨김 / 복구.
     - [Ctrl+K] AI 코파일럿으로 최단 동선 나침반 세팅·맞춤 숙련 트리 조립·신규 아이템 등록 지원.
     - 대시보드 모든 패널과 창고 미러 보드 테두리를 엑셀 칸처럼 드래그해 크기 조절(더블클릭 초기화).

----------------------------------------------------------------------
[3] 단축키 한눈에 보기 & 자주 묻는 팁
----------------------------------------------------------------------
  - F4             : 창고·가방 스캔 (스크롤 내리며 반복 시 자동 이어붙이기)
  - Shift + F4     : 스캔한 창고 재고를 내 DB에 저장
  - F5             : 일지 / 우측 퀘스트 추적기 자동 동기화
  - [              : 능력·숙련·경험치·직업·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 안내
  - M              : 지도 열면 퀘스트·북마크 핀 자동 표시 (Alt+] 자동/수동 전환)
  - 휠클릭 / Alt+T  : 지도 위 이번 판 임시 핑 찍기/해제 (상단 60fps 나침반 연동)
  - Alt + B        : 영구 북마크 저장 · Delete / Alt+X : 커서 위 핀 삭제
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
    (pub_dir / "사용설명서.txt").write_text(user_guide, encoding="utf-8")

    release_zip = dist_dir / f"PlayAssistant_v{base_ver}_Release.zip"
    if release_zip.exists():
        release_zip.unlink()
    forbidden_exts = {".db", ".sqlite", ".sqlite3", ".locres", ".pak", ".env", ".log", ".png", ".jpg", ".mp4"}
    with zipfile.ZipFile(release_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(pub_dir.iterdir()):
            if item.suffix.lower() in forbidden_exts:
                raise RuntimeError(f"Blocked forbidden file in public release: {item.name}")
            zf.write(item, arcname=item.name)
    zip_mb = round(release_zip.stat().st_size / (1024 * 1024), 2)
    zip_sha = _sha256(release_zip)
    summary["public_release_dir"] = str(pub_dir)
    summary["public_release_zip"] = str(release_zip)
    summary["public_release_zip_mb"] = zip_mb
    summary["public_release_zip_sha256"] = zip_sha
    (dist_dir / "NATIVE_BUILD_MANIFEST.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[4/4] Public Distribution Release ZIP ready: {release_zip} ({zip_mb} MB)")
    return summary


if __name__ == "__main__":
    no_setup = "--no-setup" in sys.argv
    build_pure_native_executables(build_setup=not no_setup)
