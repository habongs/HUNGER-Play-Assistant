# HUNGER Play Assistant v4.8.32 — 국가별 추천 커뮤니티 & 4개국어(한·영·중·일) 홍보/사용 안내글

> 작성일: 2027-01-01 · 대상 버전: **v4.8.32-native** (한국어 / English / 简体中文 / 日本語 · 기본 포트 `39421` · `M`/`Esc` 지도 즉시 종료 & 60fps 상단 나침반 · 5대 필수품 자동 보호 · 상인 평판 매입가 · 보스런 61곳 & 24곳 다층 스쿼드 동선 공유 포함)
>
> **스크린샷 촬영 꿀팁 (`capture_visible`):**
> 기본 프라이버시 보호(`WDA_EXCLUDEFROMCAPTURE`) 때문에 오버레이는 캡처에서 제외됩니다.
> 대시보드(`http://127.0.0.1:39421`) 좌하단 **`[⚙ 설정]` → `녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시` 체크**를 켜고 저장하시면, **아이템 가격 카드·테두리·나침반 HUD가 그대로 찍힌 언어별 스크린샷**을 깔끔하게 캡처하실 수 있습니다!

---

## 0. 국가별 가장 활성화된 HUNGER 커뮤니티 추천 & 게시 가이드

| 지역/언어 | 1순위 (가장 활발) | 2·3순위 추천 커뮤니티 | 게시 시 핵심 포인트 |
| :--- | :--- | :--- | :--- |
| **한국 (KO)** | **디시인사이드 헝거(HUNGER) 마이너 갤러리**<br>`https://gall.dcinside.com/mgallery/board/lists?id=hungernapolen` | • 스팀 한국어 가이드/토론<br>• 국내 헝거 디스코드 채널 | `[정보/팁]` 말머리 권장. 솔직한 개발 계기 + 간결한 1줄 패치 핵심 + FAQ + 3분 컷 4단계 + `F5`/`[`/`F4`/`M`/`Alt+G`/`Alt+C` 실사용법 + EA 제작자 감사 인사 유지. |
| **영미권/글로벌 (EN)** | **Reddit `r/GOODFUNHUNGER`**<br>`https://www.reddit.com/r/GOODFUNHUNGER/` | • **Steam Community Hub (HUNGER Discussions / Guides)**<br>• **Official Good Fun Corporation Discord** (`#community-tools` 등 규칙 확인 후 게시) | 영미권 유저는 **EAC 안전성(메모리 미접근/SHA-256 해시/오프라인)**에 가장 민감합니다. 상단에 *"100% screen-capture only, zero memory reading / DLL injection / macros"*와 `BUILD_TRUST_MANIFEST.json`, `USER_GUIDE_EN.txt` 동봉을 강조하세요. |
| **중국어권 (ZH-CN)** | **小黑盒 (HeyBox) — HUNGER 社区**<br>앱/웹 내 `HUNGER` 게임 커뮤니티 (중국 스팀 익스트랙션 유저 밀집 1위) | • **哔哩哔哩 (Bilibili)** 专栏/短演示视频 (`#HUNGER` `#撤离射击`)<br>• **NGA 玩家社区** (Steam/综合游戏区)<br>• **百度贴吧** (`HUNGER游戏吧`) | 중국 유저는 Google Drive 접속이 어렵습니다. 가능하면 **GitHub Releases** 또는 **蓝奏云 / 夸克网盘 / 123云盘** 미러 링크를 함께 제공하면 반응이 훨씬 좋습니다. |
| **일본 (JA)** | **Steam 日本語ガイド (Guides) & スレッド**<br>HUNGER 스팀 커뮤니티 일본어 가이드 탭 | • **note.com** (`#HUNGER` 攻略記事)<br>• **X (Twitter)** (`#HUNGER` `#PlayHUNGER` 짧은 요약+영상+링크)<br>• **5ch** (PCゲーム / 脱出シューター系スレ) | 일본 유저는 **스크린샷이 풍부한 단계별 가이드**와 **면책·보안 명시(SmartScreen対処・メモリ非介入)**를 매우 신뢰합니다. Steam 가이드 + X 홍보 조합이 가장 효과적입니다. |

> **공통 첨부 추천 스크린샷 6장 (언어별로 같은 구도로 촬영 추천):**
> - `[이미지 1]` **설치 마법사 / 출격 브리핑 첫 화면** (4개국어 선택 바 + 추천 맵·열쇠·부족 아이템 카드)
> - `[이미지 2]` **인게임 아이템 호버 & 슬롯 표시** (스마트 코너 마커 `◤+` / 상세 테두리 + 금·실·동 색상 가격 & 상인 평판 매입가 카드 — *설정에서 `capture_visible` 켜고 촬영!*)
> - `[이미지 3]` **창고 스크롤 이어붙이기 미러 보드 & 귀환 정산** (`F4` → `Shift+F4`, `?` 1클릭 학습, 5대 필수품 자동 보호 정산 화면)
> - `[이미지 4]` **퀘스트 스캔 (`F5`) + 외형(스킨)·숙련·직업 스캔 (`[`)** (48개 스토리 체인 공략 요약 및 인게임 `[` 숙련 순서 오버레이)
> - `[이미지 5]` **레이드 지도 (`M`) + `Alt+G` 보스런/전술 핀 + 60fps 상단 나침반 HUD** (`Alt+C` 2단 분리 + 다층 지하 던전 & `PA-ROUTE:v1:` 스쿼드 공유)
> - `[이미지 6]` **6방향 빠른 액션 휠 (`\`) & 인앱 버그 제보 버튼**

---

## 1. 한국어 안내글 (디시인사이드 헝거 마이너 갤러리용 · v4.8.32 기준 최신본)

### 추천 제목
`[정보/팁] 헝거 플레이 어시스턴트 v4.8.32 공유 (M/Esc 지도 잔상 제거·60fps 나침반·5대 필수품 자동 보호·상인 평판 매입가·보스런/다층 스쿼드 동선 · 4개국어)`

### 본문 (`[이미지 N]` 자리에 스크린샷을 넣어 사용하세요)

```text
헝거 플레이 어시스턴트 v4.8.32 공유

이 프로그램이 뭔가요? (10초 요약)
헝거 파밍하다가
- "이 템 지금 퀘스트에 필요한 건가? 팔아도 되나?"
- "이미 깬 퀘스트 템인가, 나중에 또 필요한 템인가?"
- "내가 만들려던 스킨(외형)이나 직업 재료인가?"
- "내 상인 평판 기준으로 얼마에 팔리고, 가방 꽉 찼을 때 뭘 버려야 이득이지?"
- "지금 가야 할 퀘스트·보스런·잠금 금고·탈출구가 어느 방향 몇 m 남았지?"
매번 알트탭해서 헝거 컴패니언·메타포지 찾아보는 게 너무 귀찮고 개같아서,
게임 화면 위에 바로 답을 띄워주도록 직접 만든 100% 무료·로컬 보조 프로그램입니다!

불편해서 만들었지만 저도 가끔 헝거 컴패니언이랑 메타포지 같이 보긴 합니다. 100% 완벽하진 않아요.
약 3주 넘게 실게임 테스트하면서 다듬었고, 쓰시면서 불편한 점이나 버그가 있으면
앱 안의 [제보] 버튼이나 디스코드(thirty30.) / 댓글로 알려주시면
이 툴의 근본(비전투·메모리 무개입·단일 화면 편의성)을 해치지 않는 선에서 다음 패치에 최대한 반영하겠습니다!

얼리엑세스 초기에 먼저 어시스턴트 툴을 만들어주신 분이 안 계셨다면 저도 이런 툴 만들 엄두를 못 냈을 겁니다.
큰 영감을 주신 EA 버전 제작자님께 진심으로 감사드립니다.

- Python 설치·회원가입·광고·개인 데이터 외부 전송 ZERO (단일 파일 약 10.8MB, 순수 Rust 네이티브 · 한글/영문 설명서 동봉)
- 게임 메모리 읽기/쓰기·DLL 인젝션·패킷 분석·매크로·전투 보조 기능 일절 없음 (오직 화면 UI 픽셀만 인식)

■ v4.8.32 주요 업데이트 (핵심 한 줄 요약)
- [v4.8.32] M·Esc로 지도를 닫는 즉시 지도 핀·호버 잔상만 깔끔하게 사라지고 1인칭 상단 나침반 길안내는 그대로 이어지도록 수정
- [v4.8.32] 상단 나침반 HUD 갱신 타이밍 개선으로 화면 회전 시 훨씬 매끄럽게 따라오도록 개선 + 48개 스토리·탐험 체인 한국어 공략 요약 전체 수록 & 4개국어(한/영/중/일) 번역 전면 통일
- [v4.8.31~32] 탄약·회복템·수리/방어도구·전체 퀘스트템(일퀘 포함)·전체 제작/외형 재료 및 도안 5대 필수 품목을 버리기·가방 교체·창고 정리·귀환 정산 자동 판매에서 설정 없이 자동 보호
- [v4.8.29~30] 지상·지하 다층 최단 동선 계산 & 최대 24곳 다층 스쿼드 동선 공유 코드(PA-ROUTE:v1:) 지원 + 소형/노트북 창 지도 가시 영역 자동 확보 + 설치 무결성·자동 복구 강화
- [v4.8.28] 샤토 상인 5인(엘루아즈·루이·피로·레이노·스위트 씨) 평판 등급(I~V단계, +0%~+20%) 매입가 실시간 연동 + 상단 나침반 정지 떨림 억제 및 탈출구(◇↗ ###M) 위치·거리 보정
- [v4.8.24~27] 100동=1실·100실=1금 금·실·동 동전 색상 적용 + 3개 맵·지하 6층 9,100+개 전체 맵핀 픽셀 단위 위치 보정 + 보스런 스폰 61곳 & 전술 핀(인게임 M 지도 Alt+G 전환) 통합
- [v4.8.17~23] 상단 HUD 프레임 드랍 해결 + 화면 안 가리는 스마트/미니멀/상세 프리셋(Alt 누르면 상세 펼침) + 창고 미스캔 상태에서도 실시간 가방·금고만으로 파밍/교체 추천 100% 작동

==================================================
■ 처음 쓰실 때 자주 묻는 질문 (FAQ)
==================================================
Q1. 설치 파일 실행할 때 Windows 파란 경고창(SmartScreen)이 떠요! (예전에 OCR 미설치로 안 깔렸어요!)
→ 유료 상용 인증서가 없는 개인 무료 툴이라 뜨는 일반 경고입니다. [추가 정보] → [실행]을 누르시면 됩니다. (ZIP 안의 BUILD_TRUST_MANIFEST.json에서 SHA-256 해시 확인 가능)
→ Windows OCR 언어팩이 없는 PC에서도 멈춤이나 관리자 권한 없이 1~2초 만에 바로 설치됩니다!

Q2. 인게임 오버레이가 안 뜨거나 프레임이 떨어져요!
→ 게임 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 맞춰주세요.
독점 전체화면에서는 Windows 정책상 오버레이가 가려지거나 프레임 저하가 생깁니다.

Q3. 아이템 가격 오버레이가 스크린샷이나 OBS 녹화에 안 찍혀요!
→ 기본 설정은 방송/녹화 프라이버시 보호 때문에 오버레이가 캡처에서 제외되어 있습니다.
가격 카드·테두리가 같이 찍히게 하려면 대시보드 [⚙ 설정] → [녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시]를 켜시면 바로 찍힙니다!

Q4. 예전 버전에서 업데이트하면 내 창고·퀘스트 데이터 날아가나요? 삭제는 어떻게 하나요?
→ 아니요! 새 버전 Setup.exe를 그대로 덮어쓰기 실행해도 기존 창고·퀘스트·프로필·학습 아이콘 데이터는 100% 그대로 유지됩니다. (포트 4173 → 39421도 자동 전환)
→ 삭제할 때는 Windows [설치된 앱] 또는 시작 메뉴의 [Play Assistant Uninstall]로 깔끔하게 제거할 수 있습니다. (무설치판은 PlayAssistant.exe만 지우면 끝!)

Q5. 안티치트(EAC) 제재 위험은 없나요?
→ 게임 메모리 읽기/쓰기, DLL 인젝션, 패킷 분석, 매크로, 전투 보조 기능은 단 한 줄도 없습니다. 오직 화면 UI만 읽는 100% 로컬 도구입니다. 다만 모든 서드파티 오버레이와 마찬가지로 게임사 정책 변동 가능성은 감안하여 개인 판단하에 사용해 주세요.

==================================================
■ 처음 쓰시는 분은 딱 이 4단계만 따라 하세요! (3분 컷)
==================================================
처음 켜면 기능이 많아 보이지만, 실제 사용 흐름은 아래 4단계가 전부입니다.

[1단계] 설치 & 게임 화면 모드 변경 (최초 1회)
- ZIP 압축 해제 후 [PlayAssistant_Native_Setup.exe] 실행 (무설치를 원하면 PlayAssistant.exe만 바로 실행)
- 게임 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 변경해 주세요.
- 한글패치 사용 중이라면 첫 화면 퀵 셋업(또는 좌하단 [⚙ 설정])에서 [다운로드·스팀 자동 세팅]을 누르면 C~Z 드라이브 스팀 경로와 한글/한영 2폴더 ZIP까지 알아서 찾아 연결해 줍니다.

[2단계] 내 진행 퀘스트 알려주기 (F5 키)
- 게임에서 [일지(Journal)]를 열거나 오른쪽 위 퀘스트 목록이 보이는 상태에서 [F5]를 한 번 누릅니다.
- 프로그램이 지금 진행 중인 퀘스트를 자동으로 읽고, 이미 깬 옛날 선행 퀘스트와 완료한 일퀘는 알아서 걸러줍니다.

[3단계] 내 창고에 뭐가 있는지 알려주기 (F4 → Shift+F4 · 선택)
- 창고를 열고 스크롤을 조금씩(2줄 정도 겹치게) 내리면서 [F4]를 몇 번 누른 뒤, 마지막에 [Shift + F4]를 누릅니다.
- 참고: 창고 스캔을 한 번도 안 하고 레이드에 바로 나가도, 현재 화면에 열린 실시간 가방·금고만으로 파밍/교체 추천이 100% 정상 작동합니다!

[4단계] 내 숙련·직업·스킨 재료 알려주기 ([ 키)
- 직업 탭에서 [ 키(자동 저장), 능력/숙련 탭에서 [ 키, 만들고 싶은 스킨(외형) 도안을 눌러 재료가 보일 때 [ 키, 샤토 제작대에서 [ 키를 누릅니다.
- 끝! 이제 레이드 나가서 아이템에 마우스만 올리거나 상자·지도만 열면 모든 정보가 자동으로 뜹니다.

==================================================
■ 각 기능별로 뭘 할 수 있나요? (초보자용 상세 가이드)
==================================================

▶ 기능 1. 알트탭 없는 인게임 파밍 판단 (스마트/상세 프리셋 & 금·실·동 가격 & 5대 필수품 자동 보호)
창고·가방·필드 상자·상점을 열거나 아이템에 마우스를 올리면, 단순 시세가 아니라
"내 캐릭터의 현재 퀘스트·창고 보유량·직업·스킨·상인 평판"을 종합해서 금/실/동 색상 가격(100동=1실, 100실=1금)과 함께 바로 답을 띄워줍니다.
- 기본값인 [스마트(Smart)] 모드에서는 화면을 가리지 않도록 꼭 챙길 템에만 좌상단 코너 마커(◤+ 챙기기 / ◤! 확인 / 자물쇠 보호)와 1~2줄 요약 카드만 깔끔하게 띄우며, [Alt] 키를 누르는 동안 전체 상세 정보를 펼칩니다.
- 모든 분류 테두리를 항상 다 보고 싶다면 대시보드 [⚙ 설정] 맨 위에서 [상세(Detailed)] 프리셋을 선택하세요!

[상세 모드 테두리 색상 보는 법 — 이것만 외우면 파밍 끝!]
· 초록/빨강 [Q!] : 지금 진행 중인 퀘스트에 당장 부족한 필수 아이템 (최우선!)
· 주황색 [미] : 지금은 아니지만 나중에 나올 후속 퀘스트에 필요한 아이템 (이미 깬 선행 퀘스트는 자동 제외됨)
· 보라색 [스] : 내가 등록해 둔 외형(스킨) 제작에 필요한 재료
· 청록색 [직] : 내가 장착한 2개 직업(다음 등급 승급 재료 포함) 제작·정제 재료
· 파란색 [₩] : 퀘스트/재료는 아니지만 1칸당 판매가가 비싼 고가 아이템

[가방 만석 교체 추천 & 5대 필수 품목 자동 보호]
- 레이드 중 가방이 가득 찼을 때 새 아이템에 마우스를 올리면, 바꿔야 할 가방 속 슬롯 1칸(⇄)만 집중 강조해 주고 "가방의 ○○을 버리고 이걸 챙기세요 (+N실 N동)"까지 1줄로 알려줍니다.
- [탄약 / 회복템 / 수리·방어 도구 / 일퀘 포함 전체 퀘스트템 / 전체 제작·외형 재료 및 도안] 5가지 필수 품목은 버리기·교체 추천이나 귀환 정산 자동 판매에 절대 노출되지 않도록 자동 보호됩니다!

--------------------------------------------------
▶ 기능 2. 퀘스트 자동 스캔 (F5) & '출격 브리핑' 화면 (보조 화면 1번 탭)
"그래서 지금 어느 맵 가서 무슨 열쇠 챙기고 뭘 파밍해야 하지?"를 한 화면에 정리해 주는 기능입니다.
- 인게임에서 [일지(Journal) 화면]을 열거나, 레이드/샤토 화면 [오른쪽 상단 퀘스트 추적기]가 보일 때 [F5]를 누르세요. (게임 기본 F9/F10과 충돌 없음)
- 이미 지나간 선행 퀘스트와 완료 일퀘는 자동 제외되며, 48개 스토리·탐험 체인 전체 한국어 공략 요약과 함께 [1번 탭: 출격 브리핑]에 추천 원정 맵 / 챙길 열쇠 / 부족 아이템이 정리되고 [M] 지도에 퀘스트 핀이 표시됩니다.

--------------------------------------------------
▶ 기능 3. 창고 스크롤 이어붙이기 스캔 (F4 → Shift+F4) · 상인 평판 매입가 · 귀환 정산 (2번 탭)
- 창고를 열고 스크롤을 내리며 [F4]를 몇 번 누르면 겹치는 줄을 자동으로 맞춰 한 장의 큰 창고 판(미러 보드)으로 이어붙여 줍니다. '?' 미인식 칸은 클릭 한 번으로 실제 아이템을 선택하면 아이콘이 영구 학습되며, [Shift + F4]로 최종 저장합니다.
- [샤토 상인 5인 평판 매입가 연동] 상단 평판 바에서 엘루아즈·루이·피로·레이노·스위트 씨의 평판 등급(I~V단계, +0%~+20%)을 설정하면 인게임 호버 카드·가방 교체·귀환 정산·창고 정리에 즉시 반영됩니다(기록 매입가와 평판 기준 예상가 출처 구분 및 80%~120% 상인 주기 변동폭 참고 표시).
- [귀환 정산 & 창고 정리 계산기] 레이드 탈출 후 가방 템을 [퀘스트 제출 / 창고 보관 / 바로 판매(+예상 수익) / 확인 필요]로 자동 분류해 주며, 5대 필수 보호품은 자동 판매에서 안전하게 제외됩니다.

--------------------------------------------------
▶ 기능 4. 레이드 전체지도 (M) · 즉시 잔상 제거 · 보스런/전술 핀 (Alt+G) · 60fps 상단 나침반 · 스쿼드 공유 (3번 탭)
1) 레이드 중 [M]을 눌러 지도를 열면 내 현재 위치(빨간 화살표), 진행 퀘스트 핀, 영구 북마크가 자동 표시되며, [M] 재입력 또는 [Esc]로 닫는 즉시 지도 핀·호버 잔상만 사라지고 1인칭 상단 나침반 길안내는 그대로 이어집니다.
2) 지도가 열린 상태에서 [Alt + G]를 누르면 인게임 지도 위에 [부족 재료 → 보스 스폰(61곳) → 탈출구(38)·시작스폰(50) → 열쇠·잠금문(78)·금고(161) → 바닥 고정 도안·전리품(341) → 위험 함정(180) → 약초·광석·섬유 채집 → 파괴 지름길·모닥불 → 숨김] 10종을 즉시 순환합니다!
3) 가고 싶은 지점 위에서 [마우스 휠클릭] 또는 [Alt + T]로 임시 핑(최대 24곳)을 찍으면, 1인칭 이동 중 화면 상단 나침반 아래에 목표 방향·남은 거리(m)·좌우 화살표(◀ / ▶)와 탈출구(◇↗ ###M) 삼각측량 보정이 60fps로 매끄럽게 따라옵니다.
4) 자주 가는 꿀자리는 [Alt + B] 영구 북마크, 내 채집 포인트는 [Alt + Shift + B] 영구 채집 장소(❖) 저장, 핀 삭제는 [Delete] 또는 [Alt + X].
5) [Alt + C]로 상단 나침반 표시를 [내 핑만 → 스토리 → 일퀘/주간 → 전체 2단 분리]로 즉시 전환할 수 있으며, 대시보드 [3번 탭]에서 다층 지하 던전 지도·아이템 드롭 검색·지상/지하 최단 동선 계산·24곳 다층 스쿼드 동선 공유 코드(PA-ROUTE:v1:)까지 지원합니다.

--------------------------------------------------
▶ 기능 5. 외형(스킨) · 숙련 · 직업 · 샤토 제작 통합 스캔 ([ 키 하나로 3화면 자동 판별!) (4번 탭)
- (A) 샤토 [외형/스킨] 화면에서 만들고 싶은 스킨의 재료 목록이 보일 때 [ 키 → 보라색 [스] 재료 자동 등록!
- (B) [직업 / 능력 / 숙련 / 경험치] 탭에서 [ 키 → 장착 2직업·레벨·할당 포인트·실제 스킬 랭크(0~5) 즉시 동기화!
- (C) [샤토 제작/정제대] 레시피 재료가 보일 때 [ 키 → 청록색 [직] 제작 재료 자동 등록!

--------------------------------------------------
▶ 기능 6. 커스텀 숙련 플래너 & 인게임 스킬 순서 오버레이 (보조 화면 5번 탭)
- 처음에는 임의로 스킬이 찍혀 있지 않고 깔끔하게 비어 있습니다.
- [5번 탭: 숙련 플래너]에서 5계열(기교·신체·생존·근접·총기술) 스킬 타일을 좌클릭(+1) / 우클릭(-1)해서 나만의 스킬 트리를 찍고 저장하세요(추천 프리셋, Lv.100 프레스티지 영구 계승 7티어 스킬, 보유 스킬 [−/+] 1포인트 수정, PA-BUILD 코드 공유 지원).
- 인게임 [숙련] 탭을 열고 [ 키를 누르면 다음에 어떤 스킬을 찍어야 하는지 순서 번호가 게임 화면 위에 바로 오버레이로 뜹니다!

--------------------------------------------------
▶ 기능 7. 클릭 없는 6방향 빠른 액션 휠 (\) · 즉시 숨김 (F6) · AI 코파일럿 (Ctrl+K) · 자유 화면 조절
- 6방향 빠른 액션 휠 (\): \ (설정에서 마우스 측면 버튼 MB4/MB5 변경 가능)을 꾹 누른 채 원하는 방향으로 밀었다 떼면 클릭 없이 6가지 핵심 기능을 바로 실행합니다.
- 즉시 완전 숨김 (F6): 교전 직전 F6 한 번으로 모든 인게임 오버레이를 즉시 숨기고 다시 켤 수 있습니다(Alt + / 홀드 시 단축키 바 표시).
- AI 전술 코파일럿 (Ctrl+K): 자연어로 최단 동선 세팅·맞춤 숙련 트리 조립·신규 아이템 추가를 미리보기 후 실행합니다(1클릭 되돌리기 지원).
- 엑셀식 패널 크기 조절: 대시보드의 모든 패널 경계선과 창고 미러 보드 테두리를 드래그해 자유롭게 늘리고 줄일 수 있습니다(더블클릭 초기화).

==================================================
■ 단축키 한 장 요약표
==================================================
- F4 / Shift+F4  : 창고·가방 스크롤 이어붙이기 스캔 / 내 DB에 저장 (선택)
- F5             : 일지 / 우측 퀘스트 추적기 자동 동기화 (게임 F9/F10 무충돌)
- [              : 직업·숙련·경험치·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 오버레이
- M / Esc        : 지도 열면 핀 자동 표시 / 닫는 즉시 지도 잔상 제거 (Alt+] 자동/수동 전환)
- Alt + G        : (지도 열린 중) 부족 재료·보스·탈출구·금고·도안·함정·채집·지름길 10종 순환
- 휠클릭 / Alt+T  : 지도 위 이번 판 임시 핑 찍기/해제 (최대 24곳 · 60fps 상단 나침반 연동)
- Alt + B        : 영구 북마크 추가 (Alt+Shift+B : 내 채집 장소 ❖ 저장) / Delete·Alt+X로 삭제
- Alt + C        : 상단 나침반 필터 4단계 순환 (내 핑만 → 스토리 → 일퀘/주간 → 전체 2단 분리)
- \ (역슬래시)   : 클릭 없는 6방향 빠른 액션 휠 (설정에서 마우스 측면 버튼 변경 가능)
- Alt + V / Alt + / : 상단 나침반 잠깐 보기(Peek) / 누르는 동안 단축키 안내 보기
- F6             : 모든 인게임 오버레이 즉시 완전 숨김 / 다시 켜기

==================================================
■ 다운로드 & 버그 제보
==================================================
- 다운로드 (v4.8.32-native): [구글 드라이브 / 배포 링크 입력 — dist\PlayAssistant_v4.8.32_Release.zip]
- 버그 제보 / 개선 의견:
  · 앱 우상단 [제보] 버튼 클릭 (이메일·디스코드·진단정보 1클릭 복사)
  · 디스코드: thirty30.
```

---

## 2. English Showcase Post (Reddit `r/GOODFUNHUNGER` / Steam Discussions & Guides / Discord · `v4.8.32-native`)

### Suggested Title
`[Tool / Free] HUNGER Play Assistant v4.8.32 — Pure-Rust Local Overlay (Loot Verdicts, Auto-Protected Essentials, Trader Rep Pricing, Boss Runs, Multi-Floor Dungeons & Smooth 60fps Compass HUD · EN/KR/ZH/JP · Zero Memory Access)`

### Post Body (Copy & paste; insert your screenshots where desired)

```markdown
### What Is This Tool? (10-Second Summary)
Ever find yourself looting in HUNGER and asking:
- *"Do I need this item for an active quest right now, or is it safe to sell?"*
- *"Did I already finish that prerequisite quest, or will I need this for a later storyline quest?"*
- *"Is this a crafting material for my tracked skin (cosmetic) blueprint or my 2 professions?"*
- *"How much does this sell for at my Trader Reputation rank, and with a full bag, what should I drop to pick this up?"*
- *"Which direction and how many meters away is my quest pin, boss spawn, key vault, or open extraction?"*

Constantly Alt-Tabbing to check HUNGER Companion and MetaForge mid-raid drove me crazy, so I built a **100% free, local, offline companion overlay** that displays the answers directly on your game screen!

I still check HUNGER Companion and MetaForge occasionally — it's not 100% magic — but I've been refining and live-testing it for over 3 weeks. If you run into bugs or have feature ideas, please let me know via the in-app **[Feedback]** button, **Discord (`thirty30.`)**, or comments below. I'll keep improving it as long as it stays faithful to the core rules (non-combat, zero memory intrusion, single-screen convenience).

Huge thank-you to the creator of the early EA Korean assistant tool — without their inspiration, I never would have started building this.

- **Zero Python install, zero login, zero ads, zero personal data uploads** (~10.8 MB single pure-Rust native executable; full `USER_GUIDE_EN.txt` included in the ZIP)
- **Zero memory reading/writing, zero DLL injection, zero packet inspection, zero macros, zero combat assists** (strictly reads visible UI pixels on your screen)

### What's New in v4.8.32 (Cumulative Highlights)
- **[v4.8.32] Instant Zero-Afterimage `M` / `Esc` Map Close** — Pressing `M` or `Esc` to close the map immediately hides map pins and map hover cards on that exact tick while keeping your 3D first-person Top Compass guidance, active pings, and routes seamlessly running.
- **[v4.8.32] Smooth Monotonic-Paced 60fps Top Compass & Unified 4-Language Localization** — Upgraded compass presentation pacing for silky-smooth camera turns, completed all 48 quest-chain walkthrough summaries, and unified every overlay, M-Map pin, and cadence tag (`Daily / Weekly / Monthly / Repeatable`) across English, Korean, Simplified Chinese, and Japanese.
- **[v4.8.31–32] Automatic Zero-Config Protection for 5 Essential Item Groups** — **Ammunition, Healing/Medical items, Repair/Armor tools, All Quest items (including dailies), and All Crafting/Cosmetic materials & Recipes** are automatically excluded from *"Drop #1"* suggestions, full-bag swap sacrifices, Stash Cleanup disposal, and Post-Raid Triage *"Safe to Sell"*.
- **[v4.8.29–30] Multi-Floor Dungeon Route Optimizer & 24-Stop Squad Share (`PA-ROUTE:v1:`)** — Computes shortest routes across surface + underground dungeon floors, shares up to 24 multi-floor waypoints via `PA-ROUTE:v1:` codes, auto-folds map controls on `1366×768` compact screens, and verifies atomic installer integrity.
- **[v4.8.28] Chateau 5-Trader Reputation (`Ranks I–V`) Live Sell Pricing & Extraction Beacon Triangulation** — Scales Gold/Silver/Copper prices by your Eloise, Louis, Piro, Reynauld & Mr. Sweet reputation (`+0%` to `+20%`, clearly distinguishing Recorded Quotes vs. Rep Estimates + `80%–120%` cycle range) and locks compass heading/distance using on-screen `◇↗ ###M` extraction beacons.
- **[v4.8.24–27] 3-Tier Gold/Silver/Copper Coin Colors + 9,100+ Pixel-Calibrated Pins & 61 Boss Spawns** — `100c = 1s, 100s = 1g` colored prices, plus 61 Boss Spawns, 38 Extractions, 78 Locked Doors, 161 Key Vaults, 341 Loose World Recipes/Weapons, and 180 Hazard Traps (`Alt+G` in-game while `M` map is open).
- **[v4.8.17–23] Zero-Stutter HUD Engine + Clean `Smart / Minimal / Detailed` Presets + `Live Bag First`** — Works 100% from your live on-screen bag & safe pocket even if you never scan your stash.

==================================================
### Frequently Asked Questions (FAQ)
==================================================
**Q1. Windows shows a blue SmartScreen warning when running the installer!**
→ This is a standard warning for free indie tools without a paid EV code-signing certificate. Click **More info → Run anyway** (you can verify exact SHA-256 hashes in `BUILD_TRUST_MANIFEST.json` inside the ZIP). Installs in 1–2 seconds with no admin prompt and no Windows OCR hang.

**Q2. The in-game overlay doesn't show up or my FPS drops!**
→ Set HUNGER's display mode to **Borderless Windowed**. Exclusive Fullscreen blocks Windows layered overlays and causes FPS/stutter issues by OS design.

**Q3. Item price cards don't appear in screenshots or OBS recordings!**
→ By default, overlays are excluded from screen capture (`WDA_EXCLUDEFROMCAPTURE`) for streaming privacy. To include overlays in screenshots or OBS, open the Dashboard (`http://127.0.0.1:39421`) → **Settings (`⚙`)** → enable **"Show overlay in screen recording / OBS"**.

**Q4. Will updating wipe my stash or quest data? How do I uninstall?**
→ Simply run the new `Setup.exe` over your existing install — all Stash, Quest, Profile, Trader Reputation, and learned icon data are 100% preserved (port `4173 → 39421` migrates automatically). To uninstall, use Windows **Installed Apps → Play Assistant** (or simply delete `PlayAssistant.exe` if using portable mode).

**Q5. Is there any Anti-Cheat (EAC) risk?**
→ There is not a single line of memory reading/writing, DLL injection, packet analysis, macros, or combat assistance. It is a 100% local UI-reading tool. Still, as with any third-party overlay, developer policy can change — please use at your own discretion.

==================================================
### New User? Just Follow These 4 Steps! (3-Minute Quick Start)
==================================================
It looks packed at first glance, but actual setup is only 4 quick steps:

**Step 1 — Install & Set Borderless Windowed (One-Time)**
- Extract the ZIP and run **`PlayAssistant_Native_Setup.exe`** (or run portable **`PlayAssistant.exe`** directly without installing). Select **English** on the setup screen.
- In HUNGER settings, change Display Mode to **Borderless Windowed**.

**Step 2 — Tell It Your Active Quests (`F5`)**
- Open your in-game **Journal (`J`)** (or have the **top-right Quest Tracker** visible) and press **`F5`** once.
- Active quests sync automatically, and already-completed storyline prerequisites & timed dailies are automatically filtered out.

**Step 3 — (Optional) Tell It What's in Your Stash (`F4` → `Shift+F4`)**
- Open your Stash, scroll down gradually (**overlapping ~2 rows each time**) while pressing **`F4`**, then press **`Shift + F4`** to save.
- *Note (`Live Bag First`):* Even if you skip Stash scanning completely, live recognition of your on-screen Bag and Safe Pocket gives you 100% working loot protection and swap recommendations in raid!

**Step 4 — Sync Your Professions, Masteries & Cosmetic Blueprints (`[`)**
- Press **`[`** on your Professions tab, Masteries tab, while viewing a Cosmetic (Skin) blueprint's required materials, and on a Chateau crafting recipe.
- Done! Head into a raid and simply hover items or open containers/maps — everything appears automatically.

==================================================
### Feature-by-Feature Beginner Guide
==================================================

#### ▶ Feature 1. Zero Alt-Tab In-Game Loot Decisions (Smart/Detailed Presets, Gold/Silver/Copper Colors & 5 Protected Groups)
Hover any item or open Stash / Bag / Field Containers / Traders to see instant verdicts calculated from **your active quests, live bag & safe pocket, saved stash counts, equipped professions, skin goals, and trader reputation**:

- **`Smart` Preset (Default):** Draws clean top-left corner markers (**`◤+` Acquire / `◤!` Verify / `🔒` Protected**) only on actionable items plus a compact 1–2 line Gold/Silver/Copper verdict (`100c = 1s, 100s = 1g`). Hold **`Alt`** anytime to expand the full 5-line breakdown! When your bag is 100% full, background clutter hides and **only the single best bag slot to swap (`⇄`)** lights up.
- **`Detailed` Preset (Switch anytime in `[⚙ Settings]`):** Always shows classic color-coded borders:
  - **Green / Red `[Q!]`**: Required right now for an active quest — **top priority!**
  - **Orange `[F]`**: Needed for a **Future** upcoming quest (passed prerequisites auto-excluded!)
  - **Purple `[S]`**: Crafting material for a tracked **Skin / Cosmetic**
  - **Teal `[P]`**: Crafting/refining material for your 2 equipped **Professions** (incl. next-tier upgrades)
  - **Blue `[$]`**: High sell-value-per-slot loot
- **Automatic Protection for 5 Essential Groups:** **Ammunition, Healing/Medical items, Repair/Armor tools, All Quest items (incl. dailies), and All Crafting/Cosmetic materials & Recipes** are automatically excluded from disposal suggestions, full-bag swap sacrifices, Stash Cleanup, and Post-Raid Triage auto-sell!

--------------------------------------------------

#### ▶ Feature 2. Quest Auto-Sync (`F5`) & Pre-Raid Briefing (Dashboard Tab 1)
Answers *"Which map should I run, what keys do I bring, and what items am I missing?"* on a single screen.
- Open your in-game **Journal** or keep the **top-right Quest Tracker** visible and press **`F5`** (zero conflict with game `F9`/`F10`).
- Includes complete walkthrough tips for all **48 story & exploration quest chains**, updates **Tab 1: Pre-Raid Briefing** (recommended map, required keys, missing items), and drops active quest pins on the `M` map.

--------------------------------------------------

#### ▶ Feature 3. Scroll-Stitched Stash Mirror (`F4` → `Shift+F4`), Trader Reputation Pricing & Post-Raid Triage (Tab 2)
- **Stash Mirror Board:** Scroll through your Stash (~2 overlapping rows per step) pressing **`F4`** to auto-stitch one duplicate-free Stash Board. Click any **`?`** cell once to permanently teach its icon, then press **`Shift + F4`** to save.
- **Chateau 5-Trader Reputation (`Ranks I–V`) Live Pricing:** Set Ranks `I–V` (`+0%` to `+20%`) for Eloise, Louis, Piro, Reynauld, and Mr. Sweet to update hover cards, bag swap math, triage profit, and stash cleanup immediately (clearly separating Recorded Quotes vs. Rep Estimates + `80%–120%` vendor cycle roll range).
- **Post-Raid Triage & Stash Cleanup:** Sorts extracted bag loot into **Quest Turn-In / Stash / Safe to Sell (+Est. Profit) / Verify** while keeping all 5 essential protected groups safe (`Deposit Keep-Only` & `1-Click Undo` included).

--------------------------------------------------

#### ▶ Feature 4. Raid Map (`M`), Instant Map Close, `Alt+G` Boss/Tactical Pins, 60fps 2-Row Compass & Squad Share (Tab 3)
1. Press **`M`** in raid to overlay your live red player arrow, active quest pins, and bookmarks (`Alt+]` toggles auto/manual). Pressing **`M` again or `Esc`** clears the map overlay instantaneously with zero ghosting while keeping your 3D first-person Top Compass guidance intact!
2. While the `M` map is open, press **`Alt + G`** to cycle 10 tactical layers: **`Missing Materials → Boss Spawns (61) → Extractions (38) & Spawns (50) → Keys, Locked Doors (78) & Vaults (161) → Loose World Recipes/Weapons (341) → Hazard Traps (180) → Herbs → Ores → Fibers/Powder → Shortcuts & Campfires → Hidden`**.
3. **Middle-Click** or press **`Alt + T`** on the map to place up to **24 temporary waypoints** — move in first-person and the **60fps Top Compass HUD** tracks bearing, distance (`m`), off-screen arrows (`◀ / ▶`), and live `◇↗ ###M` extraction-beacon triangulation!
4. Save permanent bookmarks with **`Alt + B`** (personal gathering spots `❖` with **`Alt + Shift + B`**); hover + **`Delete`** / **`Alt + X`** to remove.
5. Press **`Alt + C`** to cycle **`My Pings → Story → Daily/Weekly → All (2-Row Split)`**. Use **Tab 3 (`Quests & Map`)** for multi-floor underground dungeons (Sarlat Undercroft / Jacques Folly / The Pit), item drop search, multi-floor shortest routes, and **24-stop `PA-ROUTE:v1:` squad share codes**.

--------------------------------------------------

#### ▶ Feature 5. One-Key `[` Scanner for Cosmetics, Masteries, Professions & Chateau Crafting (Tab 4)
Pressing **`[` (left bracket)** automatically detects which menu is open:
- **(A) Cosmetic / Skin Materials (`[S]` Purple):** Click a skin so its required materials list is visible and press **`[`**.
- **(B) Professions / Abilities / Masteries / XP:** Press **`[`** to sync equipped 2 professions/levels, character XP, branch points, and actual 5-branch Mastery ranks (`0–5`).
- **(C) Chateau Crafting / Refining (`[P]` Teal):** Press **`[`** with a workbench recipe visible to track crafting materials.

--------------------------------------------------

#### ▶ Feature 6. Custom 5-Branch Mastery Planner & In-Game Next-Skill Overlay (Tab 5)
1. Starts completely blank (never pre-fills random skills). Open **Tab 5: Mastery Planner** and **Left-Click (`+1`) / Right-Click (`-1`)** tiles across all 5 branches to plan your build (supports presets, **Lv.100 Prestige Tier-7 `0pt` skills**, `[− / +]` single-point edits on owned skills, and `PA-BUILD` share codes).
2. Open the in-game **Masteries** tab and press **`[`** — numbered priority badges appear right on your game screen showing which skill to take next!

--------------------------------------------------

#### ▶ Feature 7. Clickless 6-Way Radial Wheel (`\`), Instant Hide (`F6`), AI Copilot (`Ctrl+K`) & Resizable UI
- **6-Way Radial Wheel (`\`):** Hold **`\`** (remappable to `MB4`/`MB5`), flick toward any of the 6 core actions, and release — zero clicking.
- **Instant Full Hide (`F6`):** Hide or restore every in-game overlay immediately before combat (`Hold Alt + /` to peek hotkeys).
- **AI Tactical Copilot (`Ctrl+K`):** Natural-language route building, Mastery tree assembly, and custom patch item entry with preview + 1-click undo.
- **Excel-Style Resizable Panels:** Drag any panel divider or Stash Mirror border in the dashboard (`http://127.0.0.1:39421`) to fit your monitor (double-click to reset).

==================================================
### One-Page Hotkey Cheatsheet
==================================================
- `F4` / `Shift + F4` — Scroll-stitch Stash scan / save Stash inventory to local DB (optional)
- `F5` — Auto-sync active Quests from Journal / top-right tracker (no `F9`/`F10` conflict)
- `[` — Auto-scan Professions, Masteries, XP, Cosmetics & Chateau Crafting + Mastery order overlay
- `M` / `Esc` — Overlay map pins / instantly clear map overlay while keeping 3D Top Compass (`Alt+]` auto/manual)
- `Alt + G` — *(While `M` map is open)* Cycle 10 tactical/boss/vault/recipe/trap/gathering layers
- `Middle-Click / Alt+T` — Drop / remove temporary raid waypoint (up to 24 stops, synced to 60fps Top Compass)
- `Alt + B` / `Alt + Shift + B` — Save permanent bookmark / gathering spot (`❖`); hover + `Delete` or `Alt+X` to delete
- `Alt + C` — Cycle top compass HUD filter (`My Pings → Story → Daily/Weekly → All 2-Row Split`)
- `Hold Alt` / `Hold Alt + /` — Expand 5-line hover card (`Smart` preset) / peek hotkey cheat bar
- `\` (Backslash) — Clickless 6-way radial action wheel (remappable to `MB4`/`MB5`)
- `Alt + V` / `F6` — Peek top compass HUD (`Peek` mode) / instantly hide or restore all overlays

==================================================
### Download & Feedback
==================================================
- **Download (`v4.8.32-native`):** `[Insert Release Link — dist/PlayAssistant_v4.8.32_Release.zip]`
- **Bug Reports & Suggestions:**
  - Click the **[Feedback]** button in the top-right of the app (1-click copy for Discord & diagnostics)
  - **Discord:** `thirty30.`
```

---

## 3. 简体中文社区发布帖 (小黑盒 HeyBox / B站专栏 / NGA / 百度贴吧 · `v4.8.32-native`)

### 推荐标题
`【自制免费工具】HUNGER 局内悬浮窗助手 v4.8.32 分享（官方简中｜M/Esc秒关地图零残影｜60帧丝滑双行罗盘｜5大必需品自动防误卖｜商人声望物价｜Boss与多层地牢24点路线分享）`

### 正文
```markdown
### 这是什么工具？（10 秒速览）
平时玩《HUNGER》搜刮时不用再反复 Alt+Tab 切出去查网页了——这是一款 **100% 免费、纯本地离线** 的纯 Rust 原生悬浮窗辅助工具（单文件约 10.8MB，免装 Python、免登录、无广告、**零内存读写/零 DLL 注入/零抓包/零宏/无任何战斗辅助**，仅识别屏幕可见 UI 像素）。

### v4.8.32 核心更新亮点
- **[v4.8.32] `M` / `Esc` 秒关地图零残影 & 保留 3D 顶部罗盘导航** — 按 `M` 或 `Esc` 关闭地图瞬间仅隐藏地图标点与地图悬停卡，第一人称 3D 顶部罗盘指引与路线无缝继续运行。
- **[v4.8.32] 60fps 顶部罗盘单调帧率调度 & 4 语言完全统一** — 大幅提升视角转动时的罗盘丝滑跟随度，补齐全 48 条任务链完整攻略摘要，并统一局内罗盘、`M` 地图、悬停卡与熟练度扫描的简中/韩/英/日 4 语言翻译。
- **[v4.8.31~32] 5 大类必需品免设置自动防误卖/防丢弃** — **弹药、医疗回复品、护甲板/修理工具、全部任务物品（含日常/周常）、全部制作/外观材料与配方图纸**自动从满包丢弃替换建议、仓库安全清理和撤离结算【建议出售】中排除保护！
- **[v4.8.28~30] 庄园 5 位商人声望（I~V级）实时收购价联动 + 跨层地牢最短路线 & `PA-ROUTE:v1:` 24 点小队分享码**
- **[v4.8.24~27] 金/银/铜三阶彩色物价（100铜=1银，100银=1金）+ 9,100+ 亚像素精校标点 & 61 处 Boss 刷新点（`M` 地图按 `Alt+G` 切换 10 类图层）**

### 3 分钟 4 步上手
1. 解压运行 **`PlayAssistant_Native_Setup.exe`**（或绿色单文件 **`PlayAssistant.exe`**）选择 **简体中文**，并将游戏显示模式设为 **【无边框窗口模式 (Borderless Windowed)】**。
2. 打开游戏 **任务日志 (`J`)** 或右上角追踪栏可见时按 **`F5`** 同步当前任务。
3. *(可选)* 打开仓库边滚轮边按几次 **`F4`**，最后按 **`Shift + F4`** 保存仓库库存（不扫仓库也可凭实时背包 100% 正常工作！）。
4. 在职业、熟练度、外观图纸或庄园制作台按 **`[`** 同步材料需求即可进图！（反馈请点应用右上角 **【反馈】** 或 Discord: `thirty30.`）
```

---

## 4. 日本語ガイド投稿 (Steam 日本語ガイド / note.com / X 告知用 · `v4.8.32-native`)

### おすすめタイトル
`【無料ツール】HUNGER プレイアシスタント v4.8.32 配布（日本語完全対応・純Rust製｜M/Escマップ残像ゼロ消去・60fps 2段コンパス・5大必需品の誤売却自動保護・商人評判価格・ボス61箇所＆多層ダンジョン共有）`

### 本文
```markdown
### これは何のツール？（10秒まとめ）
『HUNGER』のレイド中に Alt+Tab なしで「進行中/後続クエスト必須品か」「外見スキン・2職業の素材か」「商人評判ランク基準の金/銀/銅価格と満杯バッグの入れ替え候補」「目的地・ボス・金庫・脱出口の方角と残り距離」をゲーム画面上に直接表示する **100%無料・完全ローカル動作の純 Rust ネイティブ補助ツール** です（Python不要・登録不要・広告なし・**メモリ読み書き/DLL注入/マクロ/戦闘補助は一切ゼロ**）。

### v4.8.32 主なアップデート
- **[v4.8.32] `M` / `Esc` マップ終了時の残像即時消去＆3D上部コンパス維持** — マップを閉じた瞬間にマップピン残像だけを即座に隠し、1人称画面の上部コンパス誘導とルートを途切れず維持します。
- **[v4.8.32] 60fps 上部コンパスの追従スケジュール改善＆4言語完全統一** — 視点回転時の滑らかな追従性を向上し、全48クエストチェーン攻略要約とコンパス・Mマップ・ホバーカードの4言語（日本語/韓国語/英語/簡体字）表記を完全統一しました。
- **[v4.8.31〜32] 5大必需品グループの設定不要・自動保護** — **弾薬・回復医療品・防具プレート/修理工具・全クエスト品（デイリー含む）・全製作/スキン素材＆設計図**を、廃棄候補・満杯バッグ入替犠牲・倉庫整理・帰還精算の自動売却から自動的に保護します！
- **[v4.8.28〜30] シャトー商人5名の評判ランク（I〜V）買取価格連動 ＋ 多層ダンジョン最短ルート＆最大24地点の `PA-ROUTE:v1:` ルート共有コード**
- **[v4.8.24〜27] 金・銀・銅3段階カラー通貨（100銅=1銀・100銀=1金）＋ 全9,100+精密補正ピン＆ボス出現61箇所（`M`マップ中に `Alt+G` で10種切替）**

### 初めての方の3分・4ステップ導入
1. **`PlayAssistant_Native_Setup.exe`**（ポータブル版は **`PlayAssistant.exe`**）を起動して **日本語** を選択し、ゲーム画面設定を必ず **［ボーダーレスウィンドウ］** に変更します。
2. ゲーム内ジャーナル（`J`）または右上クエスト表示中に **`F5`** で進行クエストを同期します。
3. *(任意)* 倉庫をスクロールしながら **`F4`** → 最後に **`Shift + F4`** で倉庫在庫を保存します（未スキャンでもリアルタイムバッグ認識だけで100%動作します！）。
4. 職業・熟練・スキン設計図・シャトー製作台で **`[`** を押せば準備完了です！（不具合報告・ご要望はアプリ内 **［報告］** ボタンまたは Discord: `thirty30.` まで）
```

---

## 5. X (Twitter) / Discord ショート告知テンプレート (`v4.8.32-native`)

**English (X / Discord):**
> Released **HUNGER Play Assistant v4.8.32** — pure-Rust, 100% local & offline single-screen overlay (zero memory access/macros, EN/KR/ZH/JP).
> - Instant zero-afterimage `M`/`Esc` map close + silky 60fps 2-row Top Compass HUD
> - Auto-protects Ammo, Meds, Repair/Armor tools, All Quest items & All Crafting/Skin mats/recipes from disposal & auto-sell
> - Chateau Trader Rep (`I–V`) Gold/Silver/Copper pricing, 61 Boss Spawns (`Alt+G`), multi-floor dungeons & 24-stop `PA-ROUTE:v1:` squad share! #HUNGER #PlayHUNGER

**简体中文 (小黑盒 / 群聊短推):**
> 《HUNGER》免费纯离线局内悬浮窗助手 **v4.8.32** 发布！（纯 Rust、零内存读写、官方简体中文）
> ・`M`/`Esc` 秒关地图零残影 + 60fps 丝滑双行顶部罗盘 + 48 条任务链完整攻略
> ・弹药/医疗/护甲修理/全部任务品/全部制作外观材料与图纸 5 大类自动防误卖保护
> ・商人声望金银铜收购价 + 61 处 Boss/钥匙金库 (`Alt+G`) + 多层地牢 24 点小队路线分享！

**日本語 (X 短文告知):**
> 『HUNGER』向け無料ローカルオーバーレイ **Play Assistant v4.8.32** 公開！（純Rust・メモリ非介入・日本語完全対応）
> ・`M`/`Esc` マップ残像ゼロ即時消去＆さらに滑らかになった60fps 2段コンパスHUD
> ・弾薬・回復・修理防具・全クエスト品・全製作/スキン素材＆設計図の5大必需品を誤売却から自動保護
> ・商人評判別の金銀銅価格・ボス出現61箇所(`Alt+G`)・多層ダンジョン24地点ルート共有対応！ #HUNGER #PlayHUNGER
