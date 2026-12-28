# HUNGER Play Assistant v4.8.0 — 국가별 추천 커뮤니티 & 4개국어 홍보/사용 안내글

> 작성일: 2026-12-28 · 대상 버전: **v4.8.0-native** (한국어 / English / 简体中文 / 日本語 · 기본 포트 `39421` · 인앱 제보 버튼 포함)
>
> **스크린샷 촬영 꿀팁 (`capture_visible`):**
> 기존 글에서 *"아이템 가격이 뜨는 오버레이는 캡처가 안 되네요"* 하셨던 부분은 기본 프라이버시 보호(`WDA_EXCLUDEFROMCAPTURE`) 때문입니다.
> 대시보드(`http://127.0.0.1:39421`) 좌하단 **`[⚙ 설정]` → `녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시` 체크**를 켜고 저장하시면, **아이템 가격 카드·테두리·나침반 HUD가 그대로 찍힌 언어별 스크린샷**을 깔끔하게 캡처하실 수 있습니다! (언어별 촬영 시 상단 언어 드롭다운 또는 출격 브리핑 언어 버튼으로 `한국어 / English / 简体中文 / 日本語`를 바꿔가며 찍으시면 됩니다.)

---

## 0. 국가별 가장 활성화된 HUNGER 커뮤니티 추천 & 게시 가이드

| 지역/언어 | 1순위 (가장 활발) | 2·3순위 추천 커뮤니티 | 게시 시 핵심 포인트 |
| :--- | :--- | :--- | :--- |
| **한국 (KO)** | **디시인사이드 헝거(HUNGER) 마이너 갤러리**<br>`https://gall.dcinside.com/mgallery/board/lists?id=hungernapolen` | • 스팀 한국어 가이드/토론<br>• 국내 헝거 디스코드 채널 | `[정보/팁]` 말머리 권장. 솔직한 개발 계기 + `F5`/`[`/`F4`/`M` 실사용법 + SmartScreen 안내 + EA 제작자 감사 인사 유지. |
| **영미권/글로벌 (EN)** | **Reddit `r/GOODFUNHUNGER`**<br>`https://www.reddit.com/r/GOODFUNHUNGER/` | • **Steam Community Hub (HUNGER Discussions / Guides)**<br>• **Official Good Fun Corporation Discord** (`#community-tools` 등 규칙 확인 후 게시) | 영미권 유저는 **EAC 안전성(메모리 미접근/오픈소스 구조/SHA-256 해시/오프라인)**에 가장 민감합니다. 맨 위에 *"100% screen-capture only, zero memory reading / DLL injection / macros"*를 명확히 강조하세요. |
| **중국어권 (ZH-CN)** | **小黑盒 (HeyBox) — HUNGER 社区**<br>앱/웹 내 `HUNGER` 게임 커뮤니티 (중국 스팀 익스트랙션 유저 밀집 1위) | • **哔哩哔哩 (Bilibili)** 专栏/短演示视频 (`#HUNGER` `#撤离射击`)<br>• **NGA 玩家社区** (Steam/综合游戏区)<br>• **百度贴吧** (`HUNGER游戏吧`) | 중국 유저는 Google Drive 접속이 어렵습니다. 가능하면 **GitHub Releases** 또는 **蓝奏云 / 夸克网盘 / 123云盘** 미러 링크를 함께 제공하면 반응이 훨씬 좋습니다. |
| **일본 (JA)** | **Steam 日本語ガイド (Guides) & スレッド**<br>HUNGER 스팀 커뮤니티 일본어 가이드 탭 | • **note.com** (`#HUNGER` 攻略記事)<br>• **X (Twitter)** (`#HUNGER` `#PlayHUNGER` 짧은 요약+영상+링크)<br>• **5ch** (PCゲーム / 脱出シューター系スレ) | 일본 유저는 **스크린샷이 풍부한 단계별 가이드**와 **면책·보안 명시(ウイルス誤検知/SmartScreen対処・メモリ非介入)**를 매우 신뢰합니다. Steam 가이드 + X 홍보 조합이 가장 효과적입니다. |

> **공통 첨부 추천 스크린샷 6장 (언어별로 같은 구도로 촬영 추천):**
> - `[이미지 1]` **설치 마법사 / 출격 브리핑 첫 화면** (4개국어 선택 바 + 추천 맵·열쇠·부족 아이템 카드)
> - `[이미지 2]` **인게임 아이템 호버 & 슬롯 테두리** (`[Q!]` 빨강 / `[미]` 주황 / `[스]` 보라 / `[직]` 청록 / `[₩]` 파랑 + 가격/창고/가방 카드 — *설정에서 `capture_visible` 켜고 촬영!*)
> - `[이미지 3]` **창고 스크롤 이어붙이기 미러 보드** (`F4` → `Shift+F4` 및 `?` 1클릭 학습 화면)
> - `[이미지 4]` **퀘스트 스캔 (`F5`) + 외형(스킨)·숙련·직업 스캔 (`[`)** (인게임 `[` 숙련 순서 오버레이 또는 외형 스캔 후 `[스]` 테두리)
> - `[이미지 5]` **레이드 지도 (`M`) + 60fps 상단 나침반 HUD** (임시 핑 `휠클릭/Alt+T` + 지하 던전 층별 지도)
> - `[이미지 6]` **6방향 빠른 액션 휠 (`\`) & 인앱 버그 제보 버튼**

---

## 1. 한국어 안내글 (디시인사이드 헝거 마이너 갤러리용 · 처음 보는 유저도 바로 이해하는 상세판)

### 추천 제목
`[정보/팁] 헝거 플레이 어시스턴트 v4.8.0 공유 (알트탭 없이 인게임 아이템 가치·퀘스트·외형·숙련·60fps 나침반 올인원 · 4개국어)`

### 본문 (복사해서 `[이미지 N]` 자리에 스크린샷과 다운로드 링크만 넣으세요)

```text
■ 이 프로그램이 뭔가요? (10초 요약)
헝거 파밍하다가
- "이 템 지금 퀘스트에 필요한 건가? 팔아도 되나?"
- "이미 깬 퀘스트 템인가, 나중에 또 필요한 템인가?"
- "내가 만들려던 스킨(외형)이나 직업 재료인가?"
- "가방 꽉 찼는데 뭘 버리고 이걸 챙겨야 이득이지?"
- "지금 가야 할 위치가 어느 방향이고 몇 m 남았지?"
매번 알트탭해서 헝거 컴패니언·메타포지 찾아보는 게 너무 귀찮고 개같아서,
게임 화면 위에 바로 답을 띄워주도록 직접 만든 100% 무료·로컬 보조 프로그램입니다!

불편해서 만들었지만 저도 가끔 헝거 컴패니언이랑 메타포지 같이 보긴 합니다. 100% 완벽하진 않아요.
약 3주 넘게 실게임 테스트하면서 다듬었고, 쓰시면서 불편한 점이나 버그가 있으면
앱 안의 [제보] 버튼이나 디스코드(thirty30.) / 이메일(gasigogi14@gmail.com) / 댓글로 알려주시면
이 툴의 근본(비전투·메모리 무개입·단일 화면 편의성)을 해치지 않는 선에서 다음 패치에 최대한 반영하겠습니다!

얼리엑세스 초기에 먼저 어시스턴트 툴을 만들어주신 분이 안 계셨다면 저도 이런 툴 만들 엄두를 못 냈을 겁니다.
큰 영감을 주신 EA 버전 제작자님께 진심으로 감사드립니다.

- Python 설치·회원가입·광고·외부 서버 통신 ZERO (단일 파일 약 7MB, 순수 Rust 네이티브)
- 게임 메모리 읽기/쓰기·DLL 인젝션·패킷 분석·매크로·전투 보조 기능 일절 없음 (오직 화면 UI 픽셀만 인식)

■ v4.8.0 주요 업데이트 (4.7.1 ~ 4.8.0 누적)
- [v4.8.0] 4개국어 공식 지원 (한국어 / English / 简体中文 / 日本語) — 설치 화면 & 첫 화면에서 바로 선택 가능 (인게임 HUD·나침반·빠른 휠까지 언어 동기화)
- [v4.8.0] 기본 로컬 포트를 4173 → 39421로 변경 (기존 v4.7.x 사용자는 새 Setup.exe 덮어쓰기 시 자동 전환)
- [v4.8.0] 앱 상단·출격 브리핑·설정에 [버그·의견 제보] 버튼 추가 (이메일·디스코드·진단정보 1클릭 복사)
- [v4.7.1~4.7.2] 신규 설치 시 908종 전체 아이템 DB 즉시 탑재 + QHD / 울트라와이드 / 4K 해상도 인식 전면 수정 완료

[이미지 1: 설치 화면 또는 출격 브리핑 첫 화면 (4개국어 선택 바 & 추천 파밍 맵/열쇠 요약)]

==================================================
■ 처음 쓰시는 분은 딱 이 4단계만 따라 하세요! (3분 컷)
==================================================
처음 켜면 기능이 많아 보이지만, 실제 사용 흐름은 아래 4단계가 전부입니다.

[1단계] 설치 & 게임 화면 모드 변경 (최초 1회)
- ZIP 압축 해제 후 [PlayAssistant_Native_Setup.exe] 실행 (무설치를 원하면 PlayAssistant.exe만 바로 실행)
- 게임 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 변경해 주세요.
- 한글패치 사용 중이라면 대시보드(http://127.0.0.1:39421) 좌하단 [⚙ 설정]에서 Game.locres 또는 한글패치 ZIP을 한 번만 연결해 주세요.

[2단계] 내 진행 퀘스트 알려주기 (F5 키)
- 게임에서 [일지(Journal)]를 열거나 오른쪽 위 퀘스트 목록이 보이는 상태에서 [F5]를 한 번 누릅니다.
- 프로그램이 지금 진행 중인 퀘스트를 자동으로 읽고, 이미 깬 옛날 퀘스트는 알아서 걸러줍니다.

[3단계] 내 창고에 뭐가 있는지 알려주기 (F4 → Shift+F4)
- 창고를 열고 스크롤을 조금씩 내리면서 [F4]를 몇 번 누른 뒤, 마지막에 [Shift + F4]를 누릅니다.
- 이제 프로그램이 내 창고·가방·금고에 어떤 템이 몇 개 있는지 기억하게 됩니다.

[4단계] 내 숙련·직업·스킨 재료 알려주기 ([ 키)
- 능력/숙련 탭에서 [ 키, 만들고 싶은 스킨(외형) 도안을 눌러 재료가 보일 때 [ 키, 샤토 제작대에서 [ 키를 누릅니다.
- 끝! 이제 레이드 나가서 아이템에 마우스만 올리거나 상자·지도만 열면 모든 정보가 자동으로 뜹니다.

==================================================
■ 각 기능별로 뭘 할 수 있나요? (초보자용 상세 가이드)
==================================================

▶ 기능 1. 알트탭 없는 인게임 파밍 판단 (호버 카드 & 색상별 슬롯 테두리)
창고·가방·필드 상자·상점을 열거나 아이템에 마우스를 올리면, 단순 시세가 아니라
"내 캐릭터의 현재 퀘스트·창고 보유량·직업·스킨"을 종합해서 색깔 테두리와 요약 카드를 바로 띄워줍니다.

  [테두리 색상 보는 법 — 이것만 외우면 파밍 끝!]
  · 빨간색 [Q!] : 지금 진행 중인 퀘스트에 당장 부족한 필수 아이템 (최우선!)
  · 주황색 [미] : 지금은 아니지만 나중에 나올 후속 퀘스트에 필요한 아이템 (이미 깬 선행 퀘스트는 자동 제외됨)
  · 보라색 [스] : 내가 등록해 둔 외형(스킨) 제작에 필요한 재료
  · 청록색 [직] : 내가 장착한 2개 직업(다음 등급 승급 재료 포함) 제작·정제 재료
  · 파란색 [₩]  : 퀘스트/재료는 아니지만 1칸당 판매가가 비싼 고가 아이템

  [가방이 꽉 찼을 때 교체 추천]
  - 레이드 중 가방이 가득 찼을 때 새 아이템에 마우스를 올리면,
    미리 기억해 둔 내 창고·가방·금고(안전 포켓) 수량을 비교해서
    "창고에 충분하니 패스" 또는 "가방의 ○○을 버리고 이걸 챙기세요"까지 카드 하단에 1줄로 알려줍니다.

[이미지 2: 인게임 아이템 호버 카드(단가·창고/가방 재고·교체 추천) & 색상별 슬롯 테두리]

--------------------------------------------------

▶ 기능 2. 퀘스트 자동 스캔 (F5) & '출격 브리핑' 화면 (보조 화면 1번 탭)
"그래서 지금 어느 맵 가서 무슨 열쇠 챙기고 뭘 파밍해야 하지?"를 한 화면에 정리해 주는 기능입니다.

  [사용 방법]
  - 인게임에서 [일지(Journal) 화면]을 열거나, 레이드/샤토 화면 [오른쪽 상단 퀘스트 추적기]가 보일 때 [F5]를 누르세요. (게임 기본 F9/F10과 충돌 없음)

  [스캔하면 자동으로 바뀌는 것들]
  1) 이미 완료해서 지나간 스토리 선행 퀘스트는 자동으로 걸러냅니다.
  2) 대시보드 [1번 탭: 출격 브리핑]에 "지금 갈 추천 원정 맵 / 챙겨야 할 열쇠 / 부족한 퀘스트 아이템 목록"이 자동 정리됩니다.
  3) 인게임 파밍 시 필요한 템에 [Q!]/[미] 테두리가 자동으로 켜지고, [M] 지도를 열면 해당 퀘스트 위치에 핀이 자동 표시됩니다.

--------------------------------------------------

▶ 기능 3. 창고 스크롤 이어붙이기 스캔 (F4 → Shift+F4) · 창고 미러 보드 · 귀환 정산 (2번 탭)
창고가 길어서 스크롤을 내려야 다 보이는 불편함을 해결하고, 탈출 후 정리를 자동화해 주는 기능입니다.

  [창고 미러 보드란?]
  - 창고를 열고 맨 위에서 [F4] → 휠로 조금 내리고 [F4] → 또 내리고 [F4]를 반복하면,
    겹치는 줄을 프로그램이 자동으로 맞춰서 중복 없이 한 장의 큰 창고 판(미러 보드)으로 이어붙여 보조 화면에 띄워줍니다.
  - 혹시 한글패치 오역 등으로 '?'로 뜬 칸이 있으면, 미러 보드에서 '?' 칸을 한 번만 클릭해서 실제 아이템을 선택해 주세요.
    아이콘이 즉시 영구 학습되어 다음부터는 자동으로 인식됩니다!
  - 확인이 끝나면 [Shift + F4]를 눌러 내 창고 DB에 최종 저장합니다. (직접 수동 수정해 둔 수량은 덮어쓰지 않고 보호됩니다.)

  [귀환 정산 & 창고 정리 계산기]
  - 레이드 탈출 후 가방에 든 템을 [퀘스트 제출 / 창고 보관 / 바로 판매(+예상 수익) / 확인 필요] 4칸으로 자동 분류해 줍니다.
  - 창고가 꽉 찼을 때 퀘스트·스킨·직업·잠금 템은 보호하고, "무엇을 처분해야 창고 칸이 가장 많이 확보되는지" 계산해 줍니다.

[이미지 3: F4 스크롤 이어붙이기 창고 미러 보드 & '?' 1클릭 아이콘 학습]

--------------------------------------------------

▶ 기능 4. 레이드 전체지도 (M) · 60fps 상단 나침반 · 다층 지하 던전 · 아이템 드롭 검색 (3번 탭)
지도 여닫는 횟수를 확 줄여주고, 원하는 아이템이 어디서 나오는지 동선까지 짜주는 기능입니다.

  [인게임 지도(M) & 60fps 상단 나침반 사용법]
  1) 레이드 중 [M]을 눌러 지도를 열면 내 현재 위치(빨간 화살표), 진행 퀘스트 핀, 영구 북마크가 자동 표시됩니다. (자동/수동 전환: Alt+])
  2) 가고 싶은 지점 위에서 [마우스 휠클릭] 또는 [Alt + T]를 누르면 이번 판 임시 핑이 찍힙니다.
  3) 지도를 닫고 1인칭으로 이동하면, 화면 맨 위 나침반 바로 아래에 목표 방향·남은 거리(m)·화면 밖 좌우 화살표(◀ / ▶)가 60fps로 실시간 따라옵니다!
  4) 자주 가는 꿀자리는 [Alt + B]로 영구 북마크 저장, 지우고 싶은 핀 위에서는 [Delete] 또는 [Alt + X]로 삭제.

  [보조 화면 '퀘스트 & 지도' 탭에서 할 수 있는 것]
  - 다층 지하 던전 지도: 사를라 지하 납골당 / 자크의 별채 / 구덩이 층별 지도와 열쇠·금고 스폰 위치 확인.
  - 아이템 드롭 위치 검색: 원하는 아이템 이름을 검색하면 "어느 컨테이너에서 몇 % 확률로 나오고, 맵 어느 구역에 몰려있는지" 지도에 점으로 표시해 줍니다.
  - 최단 파밍 동선 계산: 여러 퀘스트·아이템 지점을 고르면 가장 짧은 이동 순서를 자동 계산해서 인게임 나침반 경유지(①→②→③)로 한 번에 보낼 수 있습니다.

[이미지 5: 레이드 지도(M) 퀘스트·임시 핑 오버레이 + 60fps 상단 나침반 HUD]

--------------------------------------------------

▶ 기능 5. 외형(스킨) · 숙련 · 직업 · 샤토 제작 통합 스캔 ([ 키 하나로 3화면 자동 판별!) (4번 탭)
키보드 '[' (대괄호 열기) 키는 지금 열려 있는 인게임 화면이 무엇인지 알아서 판별해 아래 3가지로 동작합니다.

  (A) 외형(스킨) 재료 스캔하는 법 — [스] 보라 테두리 활성화!
  1) 샤토에서 [외형 / 스킨 제작·해금 화면]을 엽니다.
  2) 도안을 얻었거나 만들고 싶은 스킨을 클릭해서 [필요 재료 목록이 화면에 보이는 상태]로 둡니다.
  3) 그 상태에서 [ 키를 한 번 누르면 해당 스킨에 필요한 재료와 수량이 자동 등록됩니다!
  4) 이후 레이드 파밍할 때 그 재료에 보라색 [스] 테두리가 자동으로 뜹니다. (이미 완성한 스킨은 대시보드 [캐릭터 & 성장 → 외형]에서 완료 체크하면 자동 해제)

  (B) 능력 · 숙련 · 경험치 · 직업 스캔 — 내 캐릭터 상태 동기화!
  - 인게임 [능력 / 숙련 / 경험치 / 직업] 탭을 연 상태에서 [ 키를 누르면 캐릭터 레벨, 현재 경험치, 장착 2직업·등급, 그리고 내가 실제로 찍은 5계열 스킬 랭크(0~5)가 자동 동기화됩니다.

  (C) 샤토 제작 / 정제대 레시피 스캔 — [직] 청록 테두리 활성화!
  - 샤토 제작대·정제 화면에서 레시피 재료가 보이는 상태로 [ 키를 누르면 해당 직업 레벨과 필요 재료가 등록되어, 파밍 시 청록색 [직] 테두리로 자동 표시됩니다.

--------------------------------------------------

▶ 기능 6. 커스텀 숙련 플래너 & 인게임 스킬 순서 오버레이 (보조 화면 5번 탭)
"레벨업 했는데 다음 스킬 뭐 찍기로 했더라?" 할 때 알트탭 없이 게임 안에서 바로 보는 기능입니다.

  [사용 방법]
  1) 대시보드 좌측 메뉴 [5번 탭: 숙련 플래너]를 열고 5계열(기교·신체·생존·근접·총기술) 스킬 타일을 좌클릭(+1) / 우클릭(-1)해서 나만의 스킬 트리를 찍고 저장합니다. (추천 프리셋 불러오기 & PA-BUILD 코드로 친구와 공유 가능)
  2) 이제 인게임 [숙련] 탭을 열고 [ 키를 누르면, 하위 카테고리(기교·신체·생존 등) 안에서 다음에 어떤 스킬을 찍어야 하는지 순서 번호가 게임 화면 위에 바로 오버레이로 뜹니다!

[이미지 4: F5 퀘스트 스캔 및 '[' 인게임 숙련 순서 오버레이 / 외형 스캔 화면]

--------------------------------------------------

▶ 기능 7. 클릭 없는 6방향 빠른 액션 휠 (\) · 즉시 숨김 (F6) · AI 코파일럿 (Ctrl+K) · 자유 화면 조절
  - 6방향 빠른 액션 휠 (\): 키보드 \ (역슬래시, 설정에서 마우스 측면 버튼 MB4/MB5 등으로 변경 가능)를 꾹 누른 채 마우스를 원하는 방향으로 살짝 밀었다 떼면, 클릭 없이 [F6 숨김 / F5 퀘스트 / ] 지도 핀 / F4 창고스캔 / [ 숙련·외형 / Shift+F4 저장] 6가지를 바로 실행합니다.
  - 즉시 완전 숨김 (F6): 교전 직전이나 화면이 거슬릴 때 F6 한 번으로 모든 인게임 오버레이를 즉시 숨기고 다시 켤 수 있습니다.
  - AI 전술 코파일럿 (Ctrl+K): 대시보드에서 "사를라 농장 최단 동선 나침반에 세팅해줘", "생존 메타 Lv.45 숙련 트리 짜줘", "신규 아이템 추가해줘"처럼 한국어로 지시하면 미리보기 확인 후 자동 반영해 줍니다(1클릭 되돌리기 지원 · 전투/메모리 기능은 원천 차단).
  - 엑셀식 패널 크기 조절: 대시보드(http://127.0.0.1:39421)의 모든 패널 경계선과 창고 미러 보드 테두리를 엑셀 칸처럼 드래그해서 내 모니터에 맞게 자유롭게 늘리고 줄일 수 있습니다(경계선 더블클릭 시 초기화).

[이미지 6: 클릭 없는 6방향 빠른 액션 휠(\) & 인앱 버그 제보 창]

==================================================
■ 처음 쓰실 때 자주 묻는 질문 (FAQ)
==================================================
Q1. 설치 파일 실행할 때 Windows 파란 경고창(SmartScreen)이 떠요!
  → 유료 상용 인증서가 없는 개인 무료 툴이라 뜨는 일반 경고입니다.
     [추가 정보] → [실행]을 누르시면 됩니다. (ZIP 안의 BUILD_TRUST_MANIFEST.json에서 SHA-256 해시 확인 가능)

Q2. 인게임 오버레이가 안 뜨거나 프레임이 떨어져요!
  → 게임 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 맞춰주세요.
     독점 전체화면에서는 Windows 정책상 오버레이가 가려지거나 프레임 저하가 생깁니다.

Q3. 아이템 가격 오버레이가 스크린샷이나 OBS 녹화에 안 찍혀요!
  → 기본 설정은 방송/녹화 프라이버시 보호 때문에 오버레이가 캡처에서 제외되어 있습니다.
     가격 카드·테두리가 같이 찍히게 하려면 대시보드 [⚙ 설정] → [녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시]를 켜시면 바로 찍힙니다!

Q4. 예전 버전(v4.7.x)에서 업데이트하면 내 창고·퀘스트 데이터 날아가나요?
  → 아니요! 새 버전 Setup.exe를 그대로 덮어쓰기 실행해도 기존 창고·퀘스트·프로필·학습 아이콘 데이터는 100% 그대로 유지됩니다. (포트 4173 → 39421도 자동 전환)

Q5. 안티치트(EAC) 제재 위험은 없나요?
  → 게임 메모리 읽기/쓰기, DLL 인젝션, 패킷 분석, 매크로, 전투 보조 기능은 단 한 줄도 없습니다. 오직 화면 UI만 읽는 100% 오프라인 도구입니다. 다만 모든 서드파티 오버레이와 마찬가지로 게임사 정책 변동 가능성은 감안하여 개인 판단하에 사용해 주세요.

==================================================
■ 단축키 한 장 요약표
==================================================
- F4             : 창고·가방 스캔 (스크롤 내리며 여러 번 누르면 자동 이어붙이기)
- Shift + F4     : 스캔한 창고 재고를 내 DB에 저장
- F5             : 일지 / 우측 퀘스트 추적기 자동 동기화 (게임 F9/F10 무충돌)
- [              : 능력·숙련·경험치·직업·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 오버레이
- M              : 지도 열면 퀘스트·북마크 핀 자동 표시 (Alt+]로 자동/수동 전환)
- 휠클릭 / Alt+T  : 지도 위 이번 판 임시 핑 찍기/해제 (60fps 상단 나침반 연동)
- Alt + B        : 영구 북마크 추가 / 핀 위에서 Delete 또는 Alt+X로 삭제
- \ (역슬래시)   : 클릭 없는 6방향 빠른 액션 휠 (설정에서 마우스 측면 버튼 변경 가능)
- Alt + V        : 상단 나침반 잠깐 보기 (Peek 모드 사용 시)
- F6             : 모든 인게임 오버레이 즉시 완전 숨김 / 다시 켜기

==================================================
■ 다운로드 & 버그 제보
==================================================
- 다운로드 (v4.8.0-native): [여기에 다운로드 링크 삽입]
- 버그 제보 / 개선 의견:
  · 앱 우상단 [제보] 버튼 클릭 (이메일·디스코드·진단정보 1클릭 복사)
  · 이메일: gasigogi14@gmail.com
  · 디스코드: thirty30.
```

---

## 2. English Showcase Post (Reddit `r/GOODFUNHUNGER` / Steam Discussions & Guides / Discord)

### Suggested Title
`[Tool / Free] HUNGER Play Assistant v4.8.0 — 7MB Native Rust Local Overlay (Quest/Cosmetic/Mastery/Stash Scanner + 60fps Compass HUD · EN/KR/ZH/JP · Zero Memory Access)`

### Post Body (Copy & paste; replace `[Image N]` and the download link)

```markdown
### Why I built this
I got tired of constantly Alt-Tabbing between HUNGER, HUNGER Companion, and MetaForge mid-raid just to check if an item was needed for a quest, cosmetic blueprint, profession upgrade, or worth keeping. So I spent 3+ weeks building and live-testing a lightweight **100% local, offline, screen-reading-only** companion overlay.

It's not 100% magic — I still check HUNGER Companion and MetaForge occasionally — but it eliminates almost all Alt-Tabbing during raids and stash management. Huge shoutout to the original Korean EA assistant creator who gave me the initial inspiration to build this.

**Quick Specs & Safety First:**
- **~7 MB single pure-Rust native executable** (no Python, no login, no ads, no external server, no telemetry).
- **Zero memory reading/writing, zero DLL injection, zero packet sniffing, zero macros, zero combat aids.** Strictly reads visible UI pixels on your screen (Windows OCR + icon matching) and stores all personal data locally on your PC.
- **v4.8.0 Highlights:** Full **4-language support** (English / 한국어 / 简体中文 / 日本語 — selectable during Setup and on the Briefing screen), updated local port to `39421` (auto-migrated from `4173`), built-in 1-click **Feedback / Bug Report** button, plus all v4.7.1–v4.7.2 fixes (full 908-item catalog preloaded + full QHD / Ultrawide / 4K vision & HUD scaling).

`[Image 1: Briefing screen with 4-language switcher, recommended raid map, keys to bring, and quest item shortages]`

---

### Key Features

1. **In-Game Hover & Slot Borders Based on *YOUR* Character State**
   - Hover any item or open Stash / Bag / Container / Trader to see color-coded borders and price/inventory cards right on screen:
     - **Green/Red `[Q!]` / `[Q?]`** Active Quest item
     - **Orange `[F]`** Upcoming Future Quest item (passed story prerequisites are automatically filtered out!)
     - **Purple `[S]`** Cosmetic / Skin crafting material you registered
     - **Teal `[P]`** Equipped 2-Profession material (including next-tier upgrade materials)
     - **Blue `[$]`** High value-per-slot loot (prices shown in Copper `c`, e.g. `250c`, `1,250c/slot`)
   - **Full-Bag Smart Swap Advice:** When your bag is full, hovering a new item compares it against your saved Stash / Bag / Safe Pocket counts and tells you whether to swap it in or skip it.

`[Image 2: In-game hover verdict card & color-coded slot borders]`

2. **60fps Top Compass HUD + Multi-Floor Dungeon Maps + Optimal Loot Route**
   - Press `M` in raid to automatically overlay your live red player arrow, active quest pins, and permanent bookmarks.
   - **Middle-click (or `Alt+T`)** anywhere on the map to drop a temporary raid ping — when you close the map, the **60fps top compass HUD** tracks bearing, distance (`m`), and off-screen left/right arrows (`◀ / ▶`).
   - Includes multi-floor maps for **Sarlat Catacombs / Jacques Folly / The Pit**, key & safe spawn locations, and shortest farming route calculation.

3. **Resizable Companion Dashboard + Scroll-Stitched Stash Mirror + 5-Branch Mastery Planner**
   - Drag any panel border like Excel cells to customize your layout on a 2nd monitor (or use single-screen overlay only).
   - Plan your custom 5-branch Mastery tree in the dashboard, then press `[` on the in-game Masteries tab to see an on-screen order guide of which skill to pick next.

---

### Detailed How-To Walkthrough

#### 1) Quest Auto-Sync (`F5`)
- Open your **in-game Journal** (or simply have the **top-right Quest Tracker HUD** visible) and press **`F5`**.
- The tool scans your active quests, automatically filters out earlier completed storyline prerequisites, updates your Briefing screen (recommended map, keys needed, missing items), lights up `[Q!]` / `[Later]` loot borders, and auto-pins active quest spots on the `M` map.

#### 2) Cosmetics (Skins), Masteries, Professions & Chateau Crafting (`[`)
Pressing **`[` (left bracket)** auto-detects which screen you are viewing and syncs it:
- **Scanning Cosmetics / Skins:** Open the **Cosmetics / Skin crafting screen** in the Chateau, click a skin blueprint so its **required materials list is visible on screen**, and press **`[`**. Those materials are registered immediately and will show **purple `[Skin]` borders** while looting! (Mark completed skins in the Dashboard → *Growth & Crafting → Cosmetics* tab.)
- **Scanning Abilities / Masteries / XP / Professions:** Open your **Masteries / Abilities tab** and press **`[`**. It syncs your character level, XP, equipped 2 professions & ranks, and real skill ranks (`0–5`). If you saved a build in the **Mastery Planner**, pressing `[` also displays an **in-game overlay telling you which skills to level next** inside each sub-branch!
- **Scanning Chateau Crafting / Refining:** Open a recipe at a Chateau workbench and press **`[`**. Profession level & recipe ingredients are synced so needed crafting items light up with **teal `[Prof]` borders**.

`[Image 4: Quest scan (F5) and '[' Mastery Planner / Cosmetic scan overlay]`

#### 3) Scroll-Stitching Stash Scan (`F4` → `Shift+F4`)
- Open your Stash and press **`F4`** at the top, then scroll down bit by bit pressing **`F4`** each time.
- Overlapping rows are stitched automatically into one duplicate-free **Stash Mirror Board**.
- If any icon shows `?`, click it once in the Mirror Board to teach it — it will be recognized automatically from then on.
- Press **`Shift+F4`** to commit your stash counts to the local DB (manual edits are protected).

`[Image 3: Scroll-stitched Stash Mirror Board & 1-click '?' icon learning]`

#### 4) Map Overlay (`M`), Temporary Pings & 60fps Compass HUD
- Open map with **`M`** (toggle auto/manual pin display with **`Alt+]`**).
- **Middle-click or `Alt+T`** on the map to set/clear a raid waypoint tracked live at **60fps** on the top compass HUD.
- **`Alt+B`** adds a permanent bookmark; hover a pin and press **`Delete` or `Alt+X`** to remove it.

`[Image 5: In-game Map overlay with quest pins & 60fps top compass HUD]`

#### 5) Clickless 6-Way Radial Wheel (`\`) & Instant Hide (`F6`)
- Hold **`\`** (remappable to mouse side buttons `MB4`/`MB5` or `~` in Settings), flick your mouse toward any of the 6 actions (`F6 Hide / F5 Quests / ] Map Pins / F4 Stash / [ Growth / Shift+F4 Save`), and release — no clicking needed.
- Press **`F6`** anytime to **instantly hide/restore** all in-game overlays with zero latency.

`[Image 6: Clickless 6-way radial wheel (\) & built-in Feedback dialog]`

---

### Quick Setup (1 Minute)
1. Extract the ZIP and run **`PlayAssistant_Native_Setup.exe`** (or run portable **`PlayAssistant.exe`** directly).
   - Pick **English** right on the installer wizard (or switch anytime on the Briefing screen / topbar).
   - *Note:* Because this is a free indie tool without a paid EV code-signing certificate, Windows SmartScreen may show a warning. Click **More info → Run anyway** (you can verify SHA-256 checksums in the included `BUILD_TRUST_MANIFEST.json`).
2. **Important Game Display Setting:** Set HUNGER to **Borderless Windowed** mode (Exclusive Fullscreen blocks Windows layered overlays and can cause FPS drops).
3. **Optional Tip (Screenshots / OBS Capture):** Overlays are hidden from screen capture by default (`WDA_EXCLUDEFROMCAPTURE`) for streaming privacy. If you want overlays visible in screenshots or OBS, open `http://127.0.0.1:39421` → **Settings (`⚙`)** → enable **"Show overlay in screen recording / OBS"**.

---

### Core Hotkeys
| Key | Action |
| :--- | :--- |
| `F4` | Scan Stash / Bag (scroll down & repeat to auto-stitch) |
| `Shift + F4` | Save scanned Stash counts to local DB |
| `F5` | Auto-sync active Quests from Journal / HUD tracker |
| `[` | Sync Abilities, Masteries, XP, Professions, Cosmetics (Skins) & Chateau Crafting (+ Mastery overlay) |
| `M` | Auto-show Quest & Bookmark pins on map (`Alt+]` toggles auto/manual) |
| `Middle-Click` / `Alt+T` | Set / clear temporary raid ping (live 60fps top compass HUD) |
| `Alt + B` / `Del` (`Alt+X`) | Add permanent bookmark / Delete hovered pin |
| `\` (Backslash) | Clickless 6-way radial action wheel (remappable to MB4/MB5) |
| `Alt + V` | Peek top compass HUD (when Peek mode is enabled) |
| `F6` | Instantly hide / show all in-game overlays |

---

### Download & Feedback
- **Download (`v4.8.0-native`):** `[Insert Download Link Here]`
- **Upgrading:** Just run the new `Setup.exe` over your existing install — your Stash, Quests, and Profiles are 100% preserved (port automatically migrates `4173 → 39421`).
- **Bug Reports & Suggestions:** Use the in-app **Feedback** button (1-click copy), or reach me directly:
  - **Discord:** `thirty30.`
  - **Email:** `gasigogi14@gmail.com`
- **Disclaimer:** This is a 100% external screen-recognition tool with zero memory/file intervention. However, as with any third-party overlay, developer policy can change — please use at your own discretion.
```

---

## 3. 简体中文社区发布帖 (小黑盒 HeyBox / B站专栏 / NGA / 百度贴吧)

### 推荐标题
`【自制免费工具】HUNGER 饥饿战境 实用局内悬浮窗助手 v4.8.0（官方支持简体中文｜7MB纯Rust无内存读取｜任务/外观/熟练度/仓库扫描 + 60帧顶部罗盘）`

### 正文（复制后替换 `[配图 N]` 和下载链接即可）

```markdown
### 写在前面
平时玩《HUNGER》刷图时，总要切屏去看 HUNGER Companion 和 MetaForge 查任务物品、价格和路线，频繁 Alt+Tab 实在太折磨人了，于是花了一段时间自己写了个**纯本地离线悬浮窗助手**。
不敢说 100% 完美（我自己偶尔也会开网页对照一下），但经过 3 周多实战测试，日常搜刮、清仓、跑图已经基本不用切屏了！感谢早期韩服 EA 版本助手作者带来的灵感。

**v4.8.0 更新亮点 & 安全说明：**
- **原生 4 语言支持（简体中文 / 한국어 / English / 日本語）**：安装向导和首页「出击简报」均可一键切换，局内悬浮卡片、顶部罗盘、6 向轮盘全部同步中文显示。
- **单文件约 7MB（纯 Rust 原生编译）**：免装 Python、无广告、免登录、不联网上传数据，个人仓库/任务记录 100% 仅保存在自己电脑本地。
- **绝不触碰游戏内存**：无内存读写、无 DLL 注入、无抓包、无宏/战斗辅助，仅通过截屏识别界面文字与图标。
- **v4.8.0 新特性**：本地服务端口调整为 `39421`（旧版覆盖安装自动迁移），新增应用内 **【反馈/报错】** 按钮（一键复制联系邮箱与诊断信息），并完整包含 v4.7.1~4.7.2 的 **908 种全物品库** 及 **2K / 带鱼屏 / 4K 分辨率识别优化**。

`[配图 1：安装界面或首页“出击简报”（顶部 4 语言切换 + 推荐地图/必备钥匙/缺口物品一览）]`

---

### 核心功能一览

1. **无需切屏，局内直接按“个人进度”标注物品价值**
   - 鼠标悬停物品，或打开仓库/背包/箱子/商店时，直接在格子上显示彩色边框与单价/库存卡片：
     - **绿色/红色 `[Q!]` / `[Q?]`** 当前进行中任务急需
     - **橙色 `[后]`** 后续任务提前囤货（已完成的前置主线会自动过滤！）
     - **紫色 `[皮]`** 你登记过的皮肤/外观制作材料
     - **青色 `[职]`** 当前双职业升级及下一阶所需材料
     - **蓝色 `[¥]`** 高单格价值战利品（单价按游戏铜币显示，如 `250铜` / `1,250铜/格`）
   - **满包智能换装提示**：背包满格时，鼠标移到新物品上会自动结合你已保存的仓库/背包/安全箱库存，直接告诉你“扔掉哪个换它最赚”或“仓库够用了直接跳过”。

`[配图 2：局内鼠标悬停估值卡片 + 彩色格子边框实机效果]`

2. **60fps 顶部罗盘导航 + 多层地下城地图 + 最优搜刮路线**
   - 按 `M` 打开地图自动叠加你的红色位置箭头、当前任务点与永久书签。
   - 地图上 **鼠标中键（或 `Alt+T`）** 插临时标点，关闭地图后第一人称跑图时，**屏幕顶部罗盘会以 60 帧实时显示方向、距离（米）以及视野外左右箭头（`◀ / ▶`）**。
   - 内置萨拉特地下墓穴 / 雅克别院 / 深坑等多层地下地图、钥匙与保险箱刷新点，以及 AI 最短路线规划。

3. **自由拖拽副屏面板 + 滚动拼接仓库看板 + 五系熟练度规划器**
   - 所有网页仪表盘面板支持像 Excel 表格一样拖边框自由调整大小。
   - 在仪表盘【熟练度规划器】里提前点好构筑方案，回到游戏按 `[` 即可在技能树界面直接悬浮提示下一步该点哪个技能。

---

### 保姆级功能使用教程（看懂这几步就能完全上手！）

#### ① 任务自动同步（`F5`）—— 怎么扫描？
- 在游戏里打开 **任务日志（Journal）界面**，或者在右侧 **任务追踪栏** 可见的状态下，按一下 **`F5`**。
- 程序会自动识别你当前正在进行的任务并写入本地库：
  - 已做过的前置任务自动剔除；
  - 当前任务物品亮起红色 `[Q!]`，后续任务亮起橙色 `[后续]`；
  - 首页「出击简报」自动刷新推荐地图、必备钥匙与缺口数量，按 `M` 地图自动显示任务标点。

#### ② 外观（皮肤）/ 熟练度 / 职业 / 庄园制作一键扫描（`[` 键）—— 怎么扫？
只需按 **`[`（左方括号）** 一个键，工具会自动识别当前所在的游戏界面并分 3 种场景同步：
- **扫描外观/皮肤材料**：在庄园打开 **外观/皮肤制作解锁界面**，点开任意你已获得图纸或想做的皮肤，确保 **所需材料清单显示在屏幕上**，然后按 **`[` 键**！工具会自动登记该皮肤所需材料与数量，以后进图搜刮遇到这些材料就会自动亮起 **紫色 `[外观]` 边框**！（做完后在仪表盘【成长·制作 → 外观】勾选完成即可取消高亮）
- **扫描能力/熟练度/经验/职业 + 局内加点提示**：打开游戏 **能力/熟练度页签** 后按 **`[` 键**，自动同步角色等级、经验、双职业等级以及 5 大系真实技能点数（`0~5`）。如果你提前在仪表盘【熟练度规划器】里保存了构筑，按 `[` 还会直接在局内悬浮标出各子分类（技巧、体能、生存等）**下一步该点什么技能**！
- **扫描庄园制作台配方**：在制作/精炼界面显示配方时按 **`[` 键**，自动同步职业等级与配方原料，局内自动亮起 **青色 `[职业]` 边框**。

`[配图 4：F5 任务扫描及 '[' 熟练度规划 / 外观材料高亮效果]`

#### ③ 仓库滚动拼接扫描（`F4` → `Shift+F4`）
1. 打开游戏仓库，在顶部按一次 **`F4`**；
2. 鼠标滚轮慢慢往下滚，每滚一屏按一次 **`F4`**，程序会自动去重并拼接成一张完整的「仓库镜像看板」；
3. 如果因汉化差异出现 `?` 未识别图标，在看板里点一下 `?` 选一次正确物品即可**永久记住图标**；
4. 确认无误后按 **`Shift+F4`** 保存到本地库存（你手动改过的数量受保护不会被覆盖）。

`[配图 3：F4 滚动拼接仓库看板 & '?' 一键教认图标]`

#### ④ 地图标点（`M`）与 60 帧顶部罗盘
- 按 `M` 开图自动显示任务点与书签（`Alt+]` 切换自动/手动）。
- 地图上 **中键点击或 `Alt+T`** 放/删本局临时标点（实时联动顶部 60fps 罗盘）。
- **`Alt+B`** 添加永久书签，鼠标指向标点按 **`Delete` 或 `Alt+X`** 删除。

`[配图 5：局内地图任务标点 + 60fps 顶部罗盘导航实景]`

#### ⑤ 零点击 6 向快捷轮盘（`\`）与一键彻底隐藏（`F6`）
- 按住 **`\`**（反斜杠，可在设置中改为鼠标侧键 `MB4/MB5` 或 `~`），轻甩鼠标到目标方向松手即可触发 6 大常用功能，全程无需点击。
- 接战前或想清爽看画面时，按 **`F6`** 瞬间彻底隐藏/恢复全部局内悬浮层。

`[配图 6：6 向快捷轮盘（\）与内置反馈窗口]`

---

### 1 分钟安装与必看设置
1. 解压压缩包后运行 **`PlayAssistant_Native_Setup.exe`**（免安装也可直接运行同目录的 **`PlayAssistant.exe`**）。
   - 安装向导第一屏即可直接选择 **简体中文**。
   - *提示*：个人免费工具没有购买昂贵的商业数字签名，Windows SmartScreen 可能会弹出蓝色提示，点 **“更多信息” → “仍要运行”** 即可（压缩包附带 `BUILD_TRUST_MANIFEST.json` 可核对 SHA-256 哈希）。
2. **游戏显示模式（非常重要！）**：请务必将游戏画面设为 **【无边框窗口模式 (Borderless Windowed)】**，独占全屏下 Windows 机制会限制悬浮层并可能掉帧。
3. **小技巧（想用截图/OBS 录到悬浮窗？）**：默认为了直播隐私开启了防录屏保护（`WDA_EXCLUDEFROMCAPTURE`），所以普通截图看不到价格悬浮框。如果需要截图分享或 OBS 录屏展示，打开仪表盘 `http://127.0.0.1:39421` 左下角 **【⚙ 设置】**，勾选 **“在录屏/画面共享（OBS/Windows 录屏）中显示悬浮层”** 即可完整截出！

---

### 核心快捷键速查
- `F4`：扫描仓库/背包（边滚轮边多次按可自动去重拼接）
- `Shift + F4`：将扫描到的仓库库存写入本地数据库
- `F5`：自动同步日志 / 右侧任务追踪栏中的进行中任务
- `[`：一键扫描能力/熟练度/经验/职业/外观（皮肤）/庄园制作 + 显示加点顺序
- `M`：打开地图自动叠加任务点与书签（`Alt+]` 切换自动/手动）
- `中键 / Alt+T`：地图插本局临时标点（联动 60fps 顶部罗盘）
- `Alt + B` / `Delete`(`Alt+X`)：添加永久书签 / 删除指向标点
- `\`：6 向免点击快捷轮盘（支持改绑鼠标侧键）
- `Alt + V`：临时偷看顶部罗盘（开启 Peek 模式时）
- `F6`：一键瞬间隐藏 / 显示所有局内悬浮窗

---

### 下载与反馈
- **下载地址（v4.8.0-native）**：`[此处填入下载链接，建议附 GitHub Release 或国内网盘分流]`
- **覆盖升级**：直接运行新版 `Setup.exe` 覆盖安装即可，原有仓库/任务/角色配置 100% 保留（端口自动从 `4173` 升级至 `39421`）。
- **Bug 反馈与建议**：点击应用内 **【反馈】** 按钮一键复制联系方式，或直接联系：
  - **Discord**：`thirty30.`
  - **邮箱**：`gasigogi14@gmail.com`
- **免责声明**：本工具为纯外部画面识别辅助，绝不读写游戏内存或修改文件，但与所有第三方悬浮窗工具一样，请留意官方政策变动并自行判断是否使用。
```

---

## 4. 日本語ガイド投稿 (Steam 日本語ガイド / note.com / X 告知用)

### おすすめタイトル
`【無料ツール】HUNGER プレイアシスタント v4.8.0（日本語対応・7MB純Rust製｜クエスト/外見/熟練度/倉庫スキャン＆60fpsコンパスHUD・メモリ非介入）`

### 本文（コピーして `[画像 N]` とダウンロードリンクを差し替えてください）

```markdown
### はじめに
『HUNGER』のレイド中に HUNGER Companion や MetaForge を何度も Alt+Tab で切り替えて確認するのが面倒すぎて、ゲーム画面の上でそのまま判断できる **完全ローカル・オフライン動作の軽量オーバーレイツール** を自作しました。
100% 完璧というわけではなく、私自身もたまにサイトを併用していますが、3週間以上の実プレイ検証を重ねて日常のファーム・倉庫整理・マップ移動のストレスを大幅に減らせる形まで仕上がっています。開発のきっかけをくださった初期EA版アシスタント作者様に心より感謝いたします。

**v4.8.0 の特徴と安全性について：**
- **4言語に正式対応（日本語 / 한국어 / English / 简体中文）**：インストーラー初回画面およびトップ画面（出撃ブリーフィング）からいつでも切替可能。ゲーム内HUD・コンパス・6方向ホイールも日本語に連動します。
- **約7MBの単一 Rust ネイティブ実行ファイル**：Python不要・ログイン不要・広告なし・外部サーバー通信なし。個人データ（プロフィール・倉庫・クエスト）はすべてローカルPC内のみに保存されます。
- **メモリ介入・戦闘補助は一切ゼロ**：ゲームメモリの読み書き、DLLインジェクション、パケット解析、マクロ、戦闘支援機能は一切含まれません。画面に表示されたUIのみを認識する外部オーバーレイ専用です。
- **v4.8.0 更新点**：ローカルポートを `39421` に変更（旧v4.7.xからの上書き更新で自動移行）、アプリ内ワンクリック **「フィードバック・報告」** ボタン追加、v4.7.1〜4.7.2 の全908種アイテムDB収録＆QHD/ウルトラワイド/4K解像度最適化を完全統合。

`[画像 1：出撃ブリーフィング画面（4言語切替バー・おすすめマップ・持参すべき鍵・不足アイテム一覧）]`

---

### 主な機能

1. **Alt+Tab なしで「自分の進行状況」に応じたアイテム価値を即座に表示**
   - アイテムにカーソルを合わせるか、倉庫・バッグ・コンテナ・商人を開くと色分け枠と単価・在庫カードが表示されます：
     - **緑/赤 `[Q!]` / `[Q?]`** 進行中クエストの必要アイテム
     - **橙 `[後]`** 後続クエスト用アイテム（クリア済みの前提ストーリーは自動除外）
     - **紫 `[外]`** 登録した外見（スキン）製作素材
     - **青緑 `[職]`** 装備中2職業の必要素材（次ランク昇格素材を含む）
     - **青 `[¥]`** スロット効率の高い高額アイテム（単価はゲーム内通貨の銅表記 `250銅` / `1,250銅/枠`）
   - **満杯バッグ入れ替えアドバイス**：バッグが一杯の時、登録済みの倉庫・バッグ・金庫（セーフポケット）在庫をもとに「何を捨てて拾うべきか／倉庫に十分あるのでスルーか」を自動提案します。

`[画像 2：ゲーム内ホバー評価カード＆色分けスロット枠]`

2. **60fps 上部コンパスHUD ＋ 多層地下ダンジョン地図 ＋ 最短ルート計算**
   - `M` でマップを開くと現在地（赤矢印）・進行中クエストピン・ブックマークを自動表示。
   - マップ上で **中クリック（または `Alt+T`）** して一時ピンを打つと、マップを閉じた後の1人称移動中に **上部コンパスHUDが方角・距離（m）・画面外左右矢印（`◀ / ▶`）を60fpsでリアルタイム追従** します。
   - サルラ地下納骨堂・ジャックの別棟・ピットの階層別マップ、鍵・金庫スポーン位置、最短回収ルート計算にも対応。

3. **ドラッグでサイズ自在のサブモニター画面 ＋ スクロール結合倉庫ボード ＋ 5系統熟練プランナー**
   - すべてのパネルはExcelのように枠線ドラッグで自由にサイズ調整可能。
   - 事前に「熟練プランナー」でスキル構成を保存しておくと、ゲーム内熟練タブで `[` を押した際に**次に取るべきスキル順をゲーム画面上に直接オーバーレイ案内**します。

---

### 機能別・詳しい使い方ガイド

#### ① クエスト自動同期（`F5`）のやり方
- ゲーム内で **ジャーナル（クエスト一覧）画面** を開くか、右上の **クエストトラッカーHUD** が見えている状態で **`F5`** を押します。
- 進行中クエストを自動読み取りし、通過済みの前提クエストを除外。ブリーフィング画面（推奨マップ・鍵・不足アイテム）、アイテム枠（`[Q!]`/`[今後]`）、`M` マップ上のクエストピンが一括更新されます。

#### ② 外見（スキン）・熟練度・職業・シャトー製作の一括スキャン（`[` キー）
**`[`（左角括弧）** キー1つで、現在開いているゲーム画面を自動判別して3パターンで動作します：
- **外見（スキン）素材のスキャン方法**：シャトーで **外見・スキン製作画面** を開き、手に入れた設計図や作りたいスキンをクリックして **必要素材リストが表示された状態で `[` キー** を押してください。必要素材と個数が自動登録され、レイド中に該当素材へ **紫色の `[外見]` 枠** が付くようになります！（製作完了後はダッシュボード「成長・製作 → 外見」で完了チェック可能）
- **能力・熟練度・経験値・職業スキャン＆育成ガイド表示**：ゲーム内の **能力／熟練度タブ** を開いて **`[` キー** を押すと、レベル・経験値・2職業ランク・5系統の実スキルランク（`0〜5`）が自動同期されます。熟練プランナーを保存済みなら、各サブカテゴリ内で**次に取得すべきスキル順がゲーム画面上にオーバーレイ表示**されます！
- **シャトー製作レシピスキャン**：製作台・精製画面でレシピを表示した状態で **`[` キー** を押すと職業レベルとレシピ素材が登録され、**青緑色の `[職業]` 枠** でファーム対象が一目瞭然になります。

`[画像 4：F5クエスト同期および '[' 熟練度・外見スキャン連携画面]`

#### ③ 倉庫・バッグのスクロール結合スキャン（`F4` → `Shift+F4`）
1. 倉庫を開いて一番上で **`F4`** を押し、少しずつ下にスクロールしながら **`F4`** を繰り返し押します。
2. 重複行を自動で揃えて1枚の「倉庫ミラーボード」に結合してくれます。
3. `?` 表示になったアイコンがあれば、ミラーボード上で1回クリックしてアイテムを選ぶだけで**即座に学習**し、次回から自動認識されます。
4. 確認後に **`Shift+F4`** を押すとローカルDBへ保存されます（手動編集済みの数量は保護されます）。

`[画像 3：F4 スクロール結合倉庫ボード＆ '?' ワンクリック学習]`

#### ④ レイドマップ（`M`）＋ 一時ピン ＋ 60fps 上部コンパスHUD
- `M` でマップを開くとピンを自動表示（`Alt+]` で自動／手動切替）。
- マップ上で **中クリックまたは `Alt+T`** で一時ピン設置・解除 → 上部60fpsコンパスに即連動。
- **`Alt+B`** で永続ブックマーク追加、ピンにカーソルを合わせて **`Delete` または `Alt+X`** で削除。

`[画像 5：マップピン表示＋60fps上部コンパスHUD]`

#### ⑤ クリック不要の6方向アクションホイール（`\`）＆ 即時完全非表示（`F6`）
- **`\`** キー（設定でマウスサイドボタン `MB4/MB5` 等に変更可能）を長押ししてカーソルを方向へ動かすだけで、クリックなしに主要6機能を呼び出せます。
- 交戦直前や画面をすっきりさせたい時は **`F6`** 1回で全オーバーレイを瞬時に完全非表示／再表示できます。

`[画像 6：6方向アクションホイール（\）＆ アプリ内フィードバック画面]`

---

### インストール・初期設定（約1分）
1. ZIPを展開して **`PlayAssistant_Native_Setup.exe`** を実行してください（ポータブル版の **`PlayAssistant.exe`** 単体起動も可能）。
   - インストーラー最初の画面で **日本語** を選択できます。
   - ※ 有料の電子署名がない個人無料ツールのため、Windows SmartScreen の警告が出る場合があります。「詳細情報」→「実行」で起動できます（同梱の `BUILD_TRUST_MANIFEST.json` で SHA-256 ハッシュ検証可能）。
2. **ゲーム画面モード設定（重要！）**：必ず **「ボーダーレスウィンドウ（仮想フルスクリーン）」** に設定してください。排他フルスクリーンでは Windows 仕様上オーバーレイによるフレーム低下が起きる場合があります。
3. **小技（スクリーンショットや OBS にオーバーレイを映したい時）**：配信プライバシー保護のため初期状態ではキャプチャ除外（`WDA_EXCLUDEFROMCAPTURE`）が有効です。スクショやOBSに価格カード・枠を映したい場合は、ダッシュボード（`http://127.0.0.1:39421`）左下の **「⚙ 設定」→「録画・画面共有（OBS/Windows録画）にオーバーレイを表示」** をオンにしてください！

---

### 主要ショートカット一覧
- `F4`：倉庫・バッグスキャン（スクロールしながら連打で自動結合）
- `Shift + F4`：スキャン結果をローカルDBに保存
- `F5`：ジャーナル／右上クエストトラッカー自動同期
- `[`：能力・熟練度・経験値・職業・外見（スキン）・製作一括スキャン＆熟練順案内
- `M`：マップ表示時にクエスト・ブックマークピン自動表示（`Alt+]` 自動/手動切替）
- `中クリック / Alt+T`：一時ピン設置・解除（60fpsコンパス連動）
- `Alt + B` / `Delete`(`Alt+X`)：永続ブックマーク追加／ピン削除
- `\`：クリック不要の6方向アクションホイール（サイドボタン変更可）
- `Alt + V`：コンパス一時表示（Peekモード時）
- `F6`：全ゲーム内オーバーレイ即時完全非表示／再表示

---

### ダウンロード・不具合報告
- **ダウンロード（v4.8.0-native）**：`[ここにダウンロードリンクを記載]`
- **アップデート方法**：新しい `Setup.exe` をそのまま上書き実行しても既存の倉庫・クエスト・プロフィールデータはすべて維持されます（ポート `4173 → 39421` も自動移行）。
- **不具合報告・ご要望**：アプリ右上の **「報告」** ボタンからワンクリックコピー、または下記までご連絡ください。
  - **Discord**：`thirty30.`
  - **メール**：`gasigogi14@gmail.com`
- **免責事項**：ゲームメモリやファイルへ一切介入しない画面認識専用ツールですが、すべてのサードパーティ製ツールと同様に公式ポリシー変更の可能性をご理解のうえ自己責任にてご利用ください。
```

---

## 5. X (Twitter) 向けショート告知テンプレート (EN / JP)

**English (X / Discord short announcement):**
> Just released **HUNGER Play Assistant v4.8.0** — a 7MB pure-Rust, 100% local & offline overlay (zero memory reading/macros).
> - Now in **4 languages** (EN / KR / ZH-CN / JP)
> - Instant item borders (`[Q!]` Quests / `[Skin]` Cosmetics / `[Prof]` Professions / High Value)
> - `F5` Quest Sync, `[` Cosmetic & Mastery Planner overlay, `F4` scroll-stitched Stash, 60fps Top Compass HUD!
> Free download & full guide: `[Link]` #HUNGER #PlayHUNGER

**日本語 (X 短文告知):**
> 『HUNGER』向けの軽量ローカルオーバーレイツール **Play Assistant v4.8.0** を公開しました！（約7MB・Rust製・メモリ非介入・完全オフライン）
> ・**日本語含む4言語**に対応（インストール時から選択可）
> ・`F5` クエスト同期 / `[` 外見素材＆熟練プランナー表示 / `F4` 倉庫スキャン / 60fps上部コンパスHUD
> 詳細＆ダウンロード：`[リンク]` #HUNGER #PlayHUNGER
