# PlayAssistant Native Capture & Overlay Engine Protocol (`pa_overlay_ipc.v1`)

이 문서는 **`안 B` (네이티브 캡처·오버레이 사이드카 분리)**와 **`안 C` (타 게임 범용 완전 네이티브 멀티게임 엔진)**를 단일 아키텍처로 잇는 언어 중립·게임 비종속(Game-Agnostic) 엔진 계약을 정의합니다.

---

## 1. 설계 불변 원칙

1. **Single-Screen First**: 게임 모니터 단 한 화면 위에서 프레임 손실(`>25ms` 스터터 0회)과 시선 이탈 없이 모든 인게임 오버레이가 동작해야 합니다.
2. **100% Game-Agnostic**: 이 엔진 계층에는 `"hunger"`, `"tarkov"`, 퀘스트, 아이템, 숙련 등 특정 게임 도메인이 존재하지 않습니다. 오직 대상 창 핸들(`hwnd`), 캡처 영역(`CaptureRoiSpec`), 오버레이 레이어(`LayerSpec`), 픽셀 공유메모리(`PASM`)만 다룹니다.
3. **`안 B → 안 C` 무손실 진화**:
   - **`안 B` (현재)**: 호스트 프로세스(Python 백엔드)가 `pa_overlay_sidecar.exe`를 자식 프로세스로 기동하고 `stdin/stdout` JSON-Lines 제어 채널 + Win32 Named Shared Memory(`PASM`) Zero-Copy 픽셀 버퍼로 통신합니다.
   - **`안 C` (최종)**: Tauri v2 / 순수 Rust 멀티게임 본체(`pa-app`)가 `pa-protocol`, `pa-capture`, `pa-compositor` 크레이트를 인프로세스 라이브러리로 직접 링크하여 Python/Tkinter/PyInstaller를 완전히 대체합니다.

---

## 2. `PASM` 공유메모리 바이너리 레이아웃 (64-Byte Aligned Header)

모든 캡처 프레임 및 오버레이 ARGB 스프라이트 버퍼는 Win32 Named File Mapping (`Local\PA_Shm_<pid>_<slot>`) 위의 **64바이트 고정 헤더(`PASM`) + Raw 픽셀 바이트**로 교환됩니다 (`struct.Struct("<4s7I4Q")`, C/Rust `#[repr(C)]` 패딩 0바이트).

| Offset | Type | Field | 설명 |
|---:|---|---|---|
| `0..4` | `[u8; 4]` | `magic` | 고정 `"PASM"` (`0x4D534150` LE) |
| `4..8` | `u32` | `version` | 프로토콜 버전 (`1`) |
| `8..12` | `u32` | `pixel_format` | `1 = BGRA32_PREMUL` (레이어 표면), `2 = BGR24` (캡처 ROI), `3 = BGRX32` |
| `12..16` | `u32` | `width` | 픽셀 너비 |
| `16..20` | `u32` | `height` | 픽셀 높이 |
| `20..24` | `u32` | `stride` | 행당 바이트 수 (`BGRA32 = width * 4`, `BGR24 = width * 3`) |
| `24..28` | `u32` | `payload_len` | 오프셋 `64` 이후 유효 픽셀 바이트 길이 (`stride * height`) |
| `28..32` | `u32` | `flags` | `bit 0 = READY`, `bit 1 = FRESH_CHANGE` |
| `32..40` | `u64` | `seq` | 단조 증가 시퀀스 번호 (쓰기 완료 후 갱신, 변경 감지 키) |
| `40..48` | `u64` | `hash64` | 픽셀 버퍼 64비트 FNV-1a 빠른 지문 |
| `48..56` | `u64` | `timestamp_us` | 단조 클록 마이크로초 타임스탬프 |
| `56..64` | `u64` | `reserved` | 예약 (`0`) |
| `64..` | `[u8]` | `pixels` | Raw 픽셀 데이터 (`payload_len` 바이트) |

---

## 3. 기하학적 캡처 친화도 (`AffinityPolicy::AutoDisjoint`)

Windows 11 24H2 DWM에서 `WDA_EXCLUDEFROMCAPTURE (0x11)` 창은 보호 표면 재합성(Protected Recomposition) 경로를 유발할 수 있습니다. 이를 최소화하면서 자가 캡처 무한 루프를 100% 차단하기 위해 컴포지터는 레이어별 `affinity_policy`를 실시간 계산합니다:

- `"none"` → 항상 `WDA_NONE (0x00)`
- `"exclude"` → 항상 `WDA_EXCLUDEFROMCAPTURE (0x11)`
- `"auto_disjoint"` *(기본 권장)*:
  - 현재 활성 등록된 모든 `CaptureRoiSpec` 사각형과 `LayerSpec` 사각형의 화면 교집합을 검사합니다.
  - **교집합이 0 (`disjoint`)** 이면 `WDA_NONE (0x00)` 적용 (예: 상단 나침반 캡처 스트립 `y < baseline + 5` vs 하단 방향 핀 오버레이 `y >= baseline + 6`).
  - **1픽셀이라도 겹치면 (`intersects`)** 즉시 `WDA_EXCLUDEFROMCAPTURE (0x11)`로 승격 (예: 인벤토리 슬롯 테두리, 호버 카드, 지도 핀).

---

## 4. JSON-Lines 제어 명령 (`stdin` → Sidecar, `stdout` ← Sidecar)

1. `{"id": 1, "cmd": "ping"}`
   - 응답: `{"id": 1, "ok": true, "event": "pong", "protocol": "pa_overlay_ipc.v1", "engine_kind": "...", "pid": 1234}`
2. `{"id": 2, "cmd": "set_capture_rois", "rois": [{"roi_id": "compass_strip", "x": 537, "y": 8, "w": 845, "h": 50}]}`
   - 활성 캡처 영역 목록을 갱신하고 모든 `"auto_disjoint"` 레이어의 `DisplayAffinity`를 즉시 재계산합니다.
3. `{"id": 3, "cmd": "capture_roi", "roi_id": "compass_strip", "x": 537, "y": 8, "w": 845, "h": 50, "expected_hwnd": 65536, "shm_name": "Local\\PA_Cap_1", "shm_capacity": 262144}`
   - Python GIL 밖 네이티브 스레드에서 영구 재사용 `CreateDIBSection` + `BitBlt(SRCCOPY)`로 캡처하여 `shm_name`에 `BGR24`로 기록합니다.
   - 응답: `{"id": 3, "ok": true, "seq": 12, "w": 845, "h": 50, "stride": 2535, "hash64": 9918273, "same": false, "elapsed_us": 1420}`
4. `{"id": 4, "cmd": "upsert_layer", "layer_id": "compass_hud", "x": 520, "y": 62, "w": 880, "h": 48, "opacity": 245, "visible": true, "affinity_policy": "auto_disjoint", "shm_name": "Local\\PA_Surf_compass", "seq": 7}`
   - 전용 Win32 UI 메시지 스레드에서 클릭 통과 `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST` 창을 생성/갱신합니다. `seq`가 직전 업로드와 같으면 픽셀 재업로드 없이 `SetWindowPos` 위치/투명도만 갱신합니다.
   - 응답: `{"id": 4, "ok": true, "hwnd": 394812, "effective_affinity": 0, "uploaded": true}`
5. `{"id": 5, "cmd": "set_layer_visible", "layer_id": "compass_hud", "visible": false}`
6. `{"id": 6, "cmd": "hide_all"}`
7. `{"id": 7, "cmd": "destroy_layer", "layer_id": "compass_hud"}`
8. `{"id": 8, "cmd": "get_stats"}`
9. `{"id": 9, "cmd": "shutdown"}`
