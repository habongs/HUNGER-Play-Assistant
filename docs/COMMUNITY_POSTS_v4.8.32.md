# HUNGER Play Assistant v4.8.32 — 국가별 추천 커뮤니티 & 한글·영문(+중·일) 배포 안내문

> 작성일: 2027-01-01 · 대상 버전: **v4.8.32-native** (한국어 / English / 简体中文 / 日本語 · 기본 포트 `39421`)  
> 배포 파일: `dist/PlayAssistant_v4.8.32_Release.zip` (`PlayAssistant_Native_Setup.exe` · `PlayAssistant.exe` · `BUILD_TRUST_MANIFEST.json` · `사용설명서.txt` · `USER_GUIDE_EN.txt`)
>
> **스크린샷 촬영 팁 (`capture_visible`):**  
> 기본 방송 프라이버시 보호(`WDA_EXCLUDEFROMCAPTURE`) 때문에 오버레이는 일반 캡처에서 제외됩니다.  
> 대시보드(`http://127.0.0.1:39421`) 좌하단 **`[⚙ 설정]` → `녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시` 체크**를 켜면 아이템 가격 카드·테두리·상단 나침반 HUD가 그대로 찍힙니다!

---

## 1. 한국어 배포 안내문 (디시인사이드 헝거 마이너 갤러리 / 국내 커뮤니티용 · 사용자 기본 골조 유지판)

### 추천 제목
`[정보/팁] 헝거 플레이 어시스턴트 v4.8.32 공유 (M/Esc 지도 잔상 제거·60fps 나침반 추종 개선·5대 필수품 처분/정산 자동 보호·상인 평판 매입가·보스런/다층 스쿼드 동선)`

### 본문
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

- Python 설치·회원가입·광고·개인 데이터 외부 전송 ZERO (단일 파일 약 10.8MB, 순수 Rust 네이티브)
- 게임 메모리 읽기/쓰기·DLL 인젝션·패킷 분석·매크로·전투 보조 기능 일절 없음 (오직 화면 UI 픽셀만 인식)

■ v4.8.32 주요 업데이트 (최근 누적 핵심 요약)
- [v4.8.32] M·Esc로 지도를 닫는 즉시 지도 핀·호버 잔상만 깔끔하게 사라지고 1인칭 상단 나침반 길안내는 끊김 없이 그대로 유지되도록 개선
- [v4.8.32] 상단 나침반 HUD 갱신 타이밍 정밀화로 화면 회전 시 밀림 없이 훨씬 매끄럽게 따라오도록 개선 + 48개 스토리·탐험 체인 한국어 공략 요약 전체 수록 & 4개국어(한/영/중/일) 번역 전면 통일
- [v4.8.31~32] 탄약·회복템·수리/방어도구·전체 퀘스트템(일퀘 포함)·전체 제작/외형 재료 및 도안 5대 필수 품목을 가방 버리기·교체·창고 정리·귀환 정산 자동 판매에서 별도 설정 없이 자동 보호
- [v4.8.29~30] 지상·지하 다층 최단 동선 계산 & 최대 24곳 다층 스쿼드 동선 공유 코드(PA-ROUTE:v1:) 지원 + 소형/노트북 해상도 지도 가시 영역 자동 확보 + 설치 무결성·자동 복구 강화
- [v4.8.28] 샤토 상인 5인(엘루아즈·루이·피로·레이노·스위트 씨) 평판 등급(I~V단계, +0%~+20%) 매입가 실시간 연동 + 상단 나침반 정지 떨림 억제 및 탈출구(◇↗ ###M) 위치·거리 삼각측량 보정
- [v4.8.24~27] 100동=1실·100실=1금 금·실·동 동전 색상 적용 + 3개 맵·지하 6층 9,100+개 전체 맵핀 픽셀 단위 위치 보정 + 보스런 스폰 61곳 & 전술 핀(탈출구·금고·바닥 도안·함정·지름길, 인게임 M 지도 Alt+G 전환) 통합
- [v4.8.17~23] 상단 HUD 프레임 드랍 해결 + 화면 안 가리는 스마트/미니멀/상세 프리셋(Alt 누르면 상세 펼침) + 창고 미스캔 상태에서도 실시간 가방·금고만으로 파밍/교체 추천 100% 작동

==================================================
■ 처음 쓰실 때 자주 묻는 질문 (FAQ)
==================================================
Q1. 설치 파일 실행할 때 Windows 파란 경고창(SmartScreen)이 떠요! (예전에 OCR 미설치로 안 깔렸어요!)
→ 파란 창은 유료 상용 인증서가 없는 개인 무료 툴이라 뜨는 일반 경고입니다. [추가 정보] → [실행]을 누르시면 됩니다. (ZIP 안의 BUILD_TRUST_MANIFEST.json에서 SHA-256 해시 확인 가능)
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
- 한글패치 사용 중이라면 첫 화면 퀵 셋업(또는 좌하단 [⚙ 설정])에서 [다운로드·스팀 자동 세팅]을 누르면 C~Z 전체 드라이브 스팀 경로와 한글/한영 2폴더 ZIP까지 알아서 찾아 연결해 줍니다.

[2단계] 내 진행 퀘스트 알려주기 (F5 키)
- 게임에서 [일지(Journal)]를 열거나 오른쪽 위 퀘스트 목록이 보이는 상태에서 [F5]를 한 번 누릅니다.
- 지금 진행 중인 퀘스트를 자동으로 읽고, 이미 깬 옛날 선행 퀘스트와 완료한 일퀘는 알아서 걸러줍니다.

[3단계] 내 창고에 뭐가 있는지 알려주기 (F4 → Shift+F4 · 선택)
- 창고를 열고 스크롤을 조금씩(2줄 정도 겹치게) 내리면서 [F4]를 몇 번 누른 뒤, 마지막에 [Shift + F4]를 누릅니다.
- 참고: 창고 스캔을 한 번도 안 하고 레이드에 바로 나가도, 현재 화면에 열린 실시간 가방·금고만으로 파밍/교체 추천이 100% 정상 작동합니다!

[4단계] 내 숙련·직업·스킨 재료 알려주기 ([ 키)
- 직업 탭에서 [ 키(자동 저장), 능력/숙련 탭에서 [ 키, 만들고 싶은 스킨(외형) 도안 재료가 보일 때 [ 키, 샤토 제작대에서 [ 키를 누릅니다.
- 끝! 이제 레이드 나가서 아이템에 마우스만 올리거나 상자·지도만 열면 모든 정보가 자동으로 뜹니다.

==================================================
■ 각 기능별로 뭘 할 수 있나요? (초보자용 상세 가이드)
==================================================
▶ 기능 1. 알트탭 없는 인게임 파밍 판단 (호버 카드 & 금·실·동 가격 & 5대 필수품 자동 보호)
창고·가방·필드 상자·상점을 열거나 아이템에 마우스를 올리면, 단순 시세가 아니라
"내 캐릭터의 현재 퀘스트·창고 보유량·직업·스킨·상인 평판"을 종합해서 금/실/동 색상 가격과 함께 바로 답을 띄워줍니다.
- 기본값인 [스마트(Smart)] 모드에서는 화면을 어지럽히지 않도록 꼭 챙길 템에만 좌상단 코너 마커(◤+ 챙기기 / ◤! 확인 / 자물쇠 보호)와 1~2줄 요약 카드만 깔끔하게 띄우며, [Alt] 키를 누르는 동안 전체 상세 정보를 펼칩니다.
- 모든 분류 테두리를 항상 다 보고 싶다면 대시보드 [⚙ 설정] 맨 위에서 [상세(Detailed)] 프리셋을 선택하세요!

[상세 모드 테두리 색상 보는 법 — 이것만 외우면 파밍 끝!]
· 초록/빨강 [Q!] : 지금 진행 중인 퀘스트에 당장 부족한 필수 아이템 (최우선!)
· 주황색 [미] : 지금은 아니지만 나중에 나올 후속 퀘스트에 필요한 아이템 (이미 깬 선행 퀘스트는 자동 제외됨)
· 보라색 [스] : 내가 등록해 둔 외형(스킨) 제작에 필요한 재료
· 청록색 [직] : 내가 장착한 2개 직업(다음 등급 승급 재료 포함) 제작·정제 재료
· 파란색 [₩] : 퀘스트/재료는 아니지만 1칸당 판매가가 비싼 고가 아이템

[가방 만석 교체 추천 & 5대 필수 품목 자동 보호]
- 가방이 꽉 찼을 때 새 아이템에 마우스를 올리면 바꿔야 할 가방 속 슬롯 1칸(⇄)만 집중 강조해 주고 "가방의 ○○을 버리고 이걸 챙기세요 (+N실 N동)"까지 1줄로 알려줍니다.
- 특히 [탄약 / 회복템 / 수리·방어 도구 / 일퀘 포함 전체 퀘스트템 / 전체 제작·외형 재료 및 도안] 5가지 필수 품목은 버리기·교체 추천이나 귀환 정산 자동 판매에 절대 뜨지 않도록 자동 보호됩니다!
--------------------------------------------------
▶ 기능 2. 퀘스트 자동 스캔 (F5) & '출격 브리핑' 화면 (보조 화면 1번 탭)
"그래서 지금 어느 맵 가서 무슨 열쇠 챙기고 뭘 파밍해야 하지?"를 한 화면에 정리해 주는 기능입니다.
- 인게임에서 [일지(Journal) 화면]을 열거나 [오른쪽 상단 퀘스트 추적기]가 보일 때 [F5]를 누르세요. (게임 기본 F9/F10과 충돌 없음)
- 48개 스토리·탐험 체인 전체 한국어 공략 요약과 함께, 대시보드 [1번 탭: 출격 브리핑]에 추천 원정 맵 / 챙길 열쇠 / 부족한 아이템이 자동 정리되고 [M] 지도에 퀘스트 핀이 찍힙니다.
--------------------------------------------------
▶ 기능 3. 창고 스크롤 이어붙이기 (F4 → Shift+F4) · 상인 평판 매입가 · 귀환 정산 (2번 탭)
- 창고를 열고 스크롤을 내리며 [F4]를 몇 번 누르면 중복 없이 한 장의 큰 창고 판(미러 보드)으로 이어붙여 줍니다. '?' 미인식 칸은 클릭 한 번으로 아이템을 골라주면 영구 학습되며, [Shift + F4]로 DB에 저장합니다.
- [상인 평판 매입가 연동] 상단 평판 바에서 샤토 상인 5인(엘루아즈·루이·피로·레이노·스위트 씨)의 평판 등급(I~V단계, +0%~+20%)을 맞추면 인게임 가격·가방 교체·귀환 정산·창고 정리에 바로 반영됩니다(기록 매입가/평판 예상가 출처 구분 및 80%~120% 상인 주기 변동폭 함께 표시).
- [귀환 정산 & 창고 정리] 탈출 후 가방 템을 [퀘스트 제출 / 창고 보관 / 바로 판매(+예상 수익) / 확인 필요]로 자동 분류해 주며 5대 필수 보호품은 자동 판매에서 안전하게 제외됩니다.
--------------------------------------------------
▶ 기능 4. 레이드 지도 (M) · 잔상 없는 즉시 닫기 · 보스런 & 전술 핀 (Alt+G) · 60fps 상단 나침반 · 스쿼드 공유 (3번 탭)
1) 레이드 중 [M]을 눌러 지도를 열면 내 현재 위치(빨간 화살표), 진행 퀘스트 핀, 영구 북마크가 자동 표시되고, [M]이나 [Esc]로 지도를 닫는 즉시 지도 잔상만 사라지며 1인칭 상단 나침반 길안내는 그대로 유지됩니다!
2) 지도가 열린 상태에서 [Alt + G]를 누르면 인게임 지도 위에 [부족 재료 → 보스 스폰(61곳) → 탈출구·시작스폰 → 열쇠·잠금문·금고 → 바닥 고정 도안·전리품 → 위험 함정 → 약초·광석·섬유 채집 → 파괴 지름길·모닥불 → 숨김] 10종을 깔끔하게 전환할 수 있습니다.
3) 가고 싶은 지점 위에서 [마우스 휠클릭] 또는 [Alt + T]로 임시 핑(최대 24곳)을 찍으면, 1인칭 화면 상단 나침반 아래에 방향·남은 거리(m)·좌우 화살표(◀ / ▶)와 탈출구(◇↗ ###M) 위치 보정이 매끄럽게 따라옵니다.
4) [Alt + C]로 상단 HUD에 [내 핑만 / 스토리 / 일퀘·주간 / 전체 2단 분리] 중 원하는 것만 골라 볼 수 있으며, 대시보드 [3번 탭]에서 지하 던전 층별 지도·최단 동선 계산·24곳 다층 스쿼드 동선 코드(PA-ROUTE:v1:) 공유까지 지원합니다.
--------------------------------------------------
▶ 기능 5. 외형(스킨) · 숙련 · 직업 · 샤토 제작 통합 스캔 ([ 키 하나로 화면 자동 판별!) (4번 탭)
- 샤토 외형(스킨) 재료 화면에서 [ 키 → 보라색 [스] 재료 추적!
- 직업 / 능력 / 숙련 / 경험치 탭에서 [ 키 → 장착 2직업·레벨·숙련 포인트 즉시 자동 동기화!
- 샤토 제작·정제대 레시피 화면에서 [ 키 → 청록색 [직] 제작 재료 추적!
--------------------------------------------------
▶ 기능 6. 커스텀 숙련 플래너 & 인게임 스킬 순서 오버레이 (보조 화면 5번 탭)
- 처음에는 임의 스킬이 찍혀 있지 않고 비어 있습니다. [5번 탭: 숙련 플래너]에서 5계열 스킬 타일을 좌클릭(+1) / 우클릭(-1)해서 나만의 목표 트리를 저장하세요(프리셋, Lv.100 프레스티지 7티어 영구 스킬, 보유 스킬 [−/+] 1포인트 수정, PA-BUILD 공유 지원).
- 인게임 [숙련] 탭에서 [ 키를 누르면 다음에 찍을 스킬 순서 번호가 게임 화면 위에 바로 뜹니다!
--------------------------------------------------
▶ 기능 7. 클릭 없는 6방향 빠른 액션 휠 (\) · 즉시 숨김 (F6) · AI 코파일럿 (Ctrl+K) · 자유 화면 조절
- \ (역슬래시, 마우스 측면 버튼 변경 가능)을 누른 채 방향만 밀어 떼면 클릭 없이 6대 기능 즉시 실행.
- [F6] 한 번으로 교전 직전 모든 인게임 오버레이 즉시 숨김 / 복구 (단축키 안내는 Alt + / 홀드).
- [Ctrl+K] AI 코파일럿으로 최단 동선 세팅·숙련 트리 생성·신규 아이템 추가(1클릭 되돌리기 지원).
- 대시보드 모든 패널 경계선과 창고 미러 보드를 엑셀 칸처럼 드래그해 크기 조절(더블클릭 초기화).
==================================================
■ 단축키 한 장 요약표
==================================================
- F4 / Shift+F4 : 창고·가방 스크롤 이어붙이기 스캔 / 내 DB에 저장 (선택)
- F5 : 일지 / 우측 퀘스트 추적기 자동 동기화 (게임 F9/F10 무충돌)
- [ : 직업·숙련·경험치·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 오버레이
- M / Esc : 지도 핀 자동 표시 / 닫는 즉시 지도 잔상 제거 (Alt+] 자동/수동 전환)
- Alt + G : (지도 열린 중) 부족 재료·보스·탈출구·금고·도안·함정·채집·지름길 10종 순환
- 휠클릭 / Alt+T : 지도 위 임시 핑 찍기/해제 (노드 자동 스냅 · 최대 24곳 · 상단 나침반 연동)
- Alt + B : 영구 북마크 추가 (Alt+Shift+B : 내 채집 장소 ❖ 저장) / Delete·Alt+X 삭제
- Alt + C : 상단 나침반 표시 전환 (내 핑만 → 스토리 → 일퀘/주간 → 전체 2단 분리)
- \ (역슬래시) : 클릭 없는 6방향 빠른 액션 휠 (마우스 측면 버튼 변경 가능)
- Alt + V / Alt + / : 상단 나침반 잠깐 보기(Peek) / 누르는 동안 단축키 바 보기
- F6 : 모든 인게임 오버레이 즉시 완전 숨김 / 다시 켜기
==================================================
■ 다운로드 & 버그 제보
==================================================
- 다운로드 (v4.8.32-native): [배포 링크 입력 — dist\PlayAssistant_v4.8.32_Release.zip]
- 버그 제보 / 개선 의견:
  · 앱 우상단 [제보] 버튼 클릭 (이메일·디스코드·진단정보 1클릭 복사)
  · 디스코드: thirty30.
```

---

## 2. English Showcase & Complete Guide (`r/GOODFUNHUNGER` / Steam Guides / Discord · `v4.8.32-native`)

### Suggested Title
`[Tool / Free] HUNGER Play Assistant v4.8.32 — Pure-Rust Local Overlay (Loot Verdicts, Auto-Protected Essentials, Trader Rep Pricing, Boss Runs, Multi-Floor Dungeon Maps & Smooth 60fps Compass HUD · Zero Memory Access)`

### Post Body
```markdown
### What Is This Tool? (10-Second Summary)
Ever find yourself looting in HUNGER and asking:
- *"Do I need this item for an active quest right now, or is it safe to sell?"*
- *"Did I already pass that prerequisite quest, or will I need this for a future storyline quest?"*
- *"Is this a crafting material for my tracked cosmetic (skin) blueprint or my 2 professions?"*
- *"How much does it sell for at my Trader Reputation rank, and with a full bag, which slot should I swap out?"*
- *"Which direction and how many meters away is my quest pin, boss spawn, locked vault, or open extraction?"*

Constantly Alt-Tabbing to HUNGER Companion and MetaForge mid-raid drove me crazy, so I built a **100% free, local, offline companion overlay** that shows the answer directly on your game screen!

I still use HUNGER Companion and MetaForge alongside it occasionally — no tool is 100% magic — but after 3+ weeks of daily live-raid testing and community feedback, `v4.8.32` covers almost every raid decision without leaving your game screen. If you run into any bugs or have ideas, hit the in-app **[Feedback]** button, message **`thirty30.`** on Discord, or leave a comment below!

Huge thank-you to the creator of the early EA Korean assistant tool for the original inspiration.

- **Zero Python install, zero account/login, zero ads, zero personal data uploads** (~10.8 MB single pure-Rust native EXE; both `USER_GUIDE_EN.txt` and `사용설명서.txt` included in the ZIP)
- **Zero memory reading/writing, zero DLL injection, zero packet sniffing, zero macros, zero combat assists** (strictly reads visible UI pixels on your monitor)

### What's New in v4.8.32 (Key Highlights)
- **[v4.8.32] Instant Zero-Afterimage `M` / `Esc` Map Close** — Closing the map with `M` or `Esc` immediately clears map pins and hover cards on that exact tick while keeping your 3D first-person Top Compass guidance, active pings, and routes seamlessly running.
- **[v4.8.32] Smoother 60fps Top Compass Pacing & Unified 4-Language Localization** — Upgraded compass frame deadline pacing for silky-smooth camera turns, completed all 48 quest-chain walkthrough summaries, and unified every overlay/map/cadence label (`Daily / Weekly / Monthly / Repeatable`) across English, Korean, Simplified Chinese, and Japanese.
- **[v4.8.31–32] Automatic Zero-Config Protection for 5 Essential Item Groups** — **Ammunition, Healing/Medical items, Repair/Armor tools, All Quest items (including dailies), and All Crafting/Cosmetic materials & Recipes** are automatically excluded from *"Drop #1"* suggestions, full-bag swap sacrifices, Stash Cleanup disposal, and Post-Raid Triage *"Safe to Sell"*.
- **[v4.8.29–30] Multi-Floor Route Optimizer & 24-Stop Squad Share (`PA-ROUTE:v1:`)** — Computes shortest routes across surface + underground dungeon floors, shares up to 24 multi-floor stops via `PA-ROUTE:v1:` codes, auto-folds map toolbars on `1366×768` laptop screens, and verifies atomic installer integrity.
- **[v4.8.28] Chateau 5-Trader Reputation (`Ranks I–V`) Live Pricing & Extraction Beacon Triangulation** — Scales Gold/Silver/Copper sell values by your Eloise/Louis/Piro/Reynauld/Mr. Sweet reputation (`+0%` to `+20%`, clearly separating Recorded Quotes vs. Rep Estimates) and locks compass distance/heading using on-screen `◇↗ ###M` extraction beacons.
- **[v4.8.24–27] 3-Tier Gold/Silver/Copper Coin Colors + 9,100+ Pixel-Calibrated Pins & 61 Boss Spawns** — `100c = 1s, 100s = 1g` colored prices, plus all 61 Boss Spawns, 38 Extractions, 78 Locked Doors, 161 Key Vaults, 341 Loose World Recipes/Weapons, and 180 Hazard Traps (`Alt+G` in-game while `M` map is open).
- **[v4.8.17–23] Zero-Stutter HUD Engine + Clean `Smart / Minimal / Detailed` Presets + `Live Bag First`** — Works 100% from your live on-screen bag & safe pocket even if you never scan your stash.

==================================================
### Frequently Asked Questions (FAQ)
==================================================
**Q1. Windows shows a blue SmartScreen prompt when running Setup!**
→ Standard prompt for free indie tools without a paid commercial EV certificate. Click **More info → Run anyway** (verify exact SHA-256 hashes in `BUILD_TRUST_MANIFEST.json`). Installs in 1–2 seconds without admin rights or Windows OCR packs.

**Q2. The overlay doesn't appear or my FPS drops!**
→ Set HUNGER's Display Mode to **Borderless Windowed**. Exclusive Fullscreen blocks Windows layered overlays and causes frame pacing issues by OS design.

**Q3. Hover price cards don't show up in screenshots or OBS!**
→ Overlays are hidden from screen capture (`WDA_EXCLUDEFROMCAPTURE`) by default for streaming privacy. Enable **Dashboard (`http://127.0.0.1:39421`) → `[⚙ Settings]` → `Show overlay in screen recording / OBS`** to capture them.

**Q4. Will updating wipe my stash/quest progress? How do I uninstall?**
→ Running the new `Setup.exe` over an older version preserves 100% of your Stash, Quests, Profiles, and learned icons. Uninstall cleanly anytime via Windows **Installed Apps → Play Assistant** (for portable `PlayAssistant.exe`, simply delete the file).

**Q5. Any Anti-Cheat (EAC) risk?**
→ Zero memory access, zero DLL injection, zero packet sniffing, zero macros, and zero combat assistance — 100% local screen-pixel recognition only. As with all third-party overlays, game studio policies can evolve, so please use at your own discretion.

==================================================
### 3-Minute Quick Start (4 Simple Steps)
==================================================
1. **Install & Set Borderless Windowed:** Run `PlayAssistant_Native_Setup.exe` (or portable `PlayAssistant.exe`), pick **English**, and set HUNGER to **Borderless Windowed**.
2. **Sync Active Quests (`F5`):** Open your in-game **Journal (`J`)** or keep the top-right Quest Tracker visible and press **`F5`** once.
3. **(Optional) Scan Stash (`F4` → `Shift+F4`):** Scroll through your Stash (~2 overlapping rows per step) pressing **`F4`**, then **`Shift + F4`** to save. *(Even without scanning Stash, Live Bag & Safe Pocket recommendations work 100%!)*
4. **Sync Professions, Masteries & Skins (`[`):** Press **`[`** on your Professions tab, Masteries tab, tracked Cosmetic blueprint materials, and Chateau crafting recipes. Done!

==================================================
### Core Features at a Glance
==================================================
- **1. In-Game Loot Verdicts & Full-Bag Focus Mode:** `Smart` preset shows clean corner markers (`◤+` Acquire / `◤!` Verify / `🔒` Protected) and 1–2 line Gold/Silver/Copper cards (hold **`Alt`** for full 5-line details; switch to `Detailed` in Settings for classic `[Q!]`/`[F]`/`[S]`/`[P]`/`[$]` full borders). Automatically protects **Ammo, Meds, Repair/Armor tools, All Quest items, and All Crafting/Skin materials & Recipes** from disposal or auto-sell.
- **2. Quest Auto-Sync (`F5`) & Pre-Raid Briefing (Tab 1):** Auto-filters completed prerequisites across 48 quest chains and lists recommended expedition map, required keys, and missing items.
- **3. Scroll-Stitched Stash Mirror (`F4`), Trader Rep Pricing & Triage (Tab 2):** Auto-stitches scrolled stash captures, permanently learns any `?` icon in 1 click, scales prices by your 5 Chateau Traders' Reputation (`Ranks I–V`), and sorts post-raid loot into Turn-In / Stash / Safe to Sell.
- **4. Raid Map (`M`), `Alt+G` Tactical/Boss Layers, 60fps 2-Row Compass & Squad Share (Tab 3):** Instant `M`/`Esc` map close, `Alt+G` 10-layer tactical cycle (61 Bosses, 38 Extracts, 161 Vaults, 341 Loose Recipes/Weapons, Traps, Gathering), `Middle-Click`/`Alt+T` waypoints (up to 24), `Alt+C` 4-mode compass filter, multi-floor dungeon maps, and `PA-ROUTE:v1:` squad route codes.
- **5. One-Key `[` Growth/Skin/Recipe Scanner & Custom Mastery Planner (Tabs 4–5):** Left/Right-click 5-branch Mastery builder (blank by default, supports Lv.100 Prestige Tier-7 `0pt` skills & `PA-BUILD` share codes) + in-game numbered next-skill overlay when pressing `[`.
- **6. Clickless 6-Way Radial Wheel (`\`), Instant Hide (`F6`), AI Copilot (`Ctrl+K`) & Excel-Style Resizable Panels.**

==================================================
### One-Page Hotkey Cheatsheet
==================================================
- `F4` / `Shift + F4` — Scroll-stitch Stash scan / commit Stash to DB (optional)
- `F5` — Auto-sync Quests from Journal or top-right tracker
- `[` — Scan Professions, Masteries, XP, Cosmetics & Chateau Crafting + next-skill overlay
- `M` / `Esc` — Show map pins / instantly clear map overlay while keeping 3D Top Compass HUD (`Alt+]` auto/manual)
- `Alt + G` — *(Map open)* Cycle 10 tactical layers (Missing Mats, Bosses, Extracts, Vaults, Loose Recipes, Traps, Gathering)
- `Middle-Click / Alt+T` — Place/clear temporary waypoint (up to 24 stops, synced to 60fps Top Compass)
- `Alt + B` / `Alt + Shift + B` — Save permanent bookmark / permanent gathering spot (`❖`); `Delete` or `Alt+X` to remove
- `Alt + C` — Cycle Top Compass filter (`My Pings → Story → Daily/Weekly → All 2-Row Split`)
- `Hold Alt` / `Hold Alt + /` — Expand 5-line hover details (`Smart` mode) / peek hotkey cheat bar
- `\` (Backslash) — Clickless 6-way radial wheel (remappable to `MB4`/`MB5`)
- `Alt + V` / `F6` — Peek Top Compass (`Peek` mode) / instantly hide or restore all overlays

==================================================
### Download & Feedback
==================================================
- **Download (`v4.8.32-native`):** `[Insert Release Link — dist/PlayAssistant_v4.8.32_Release.zip]`
- **Feedback & Bug Reports:** In-app **`[Feedback]`** button or **Discord: `thirty30.`**
```

---

## 3. 简体中文发布帖摘要 (小黑盒 HeyBox / Bilibili / Steam 中文社区 · `v4.8.32-native`)

### 标题
`【免费纯本地工具】HUNGER 局内战术悬浮窗助手 v4.8.32（M/Esc秒关地图零残影·60帧丝滑双行罗盘·5大必需品自动防误卖·商人声望收购价·61处Boss与多层地牢24点小队路线分享·原生简中）`

### 正文
```text
■ 10秒简介
纯 Rust 原生单文件（约 10.8MB，免 Python、免登录、无广告、零内存读写/零注入/零宏/无任何战斗辅助，仅识别画面 UI 像素）：
- 【v4.8.32 核心更新】① 按 M 或 Esc 关闭地图瞬间清除地图标点残影，同时无缝保留 3D 顶部罗盘导航；② 升级顶部罗盘单调帧率调度，大幅提升视角转动跟随丝滑度；③ 子弹、医疗品、护甲板/修理工具、全部任务物品（含日常）、全部制作/外观材料与图纸 5 大类必需品免设置自动保护，绝不进入丢弃替换推荐与撤离自动出售；④ 全部 48 条任务链攻略与局内罗盘/地图/悬停卡 4 语言（简中/韩/英/日）100% 统一。
- 【核心功能】金/银/铜三阶彩色物价 + 庄园 5 位商人声望（I~V级）实时收购价联动；无需扫仓库即可凭实时背包精准推荐满包替换；内置 3 张地图与 6 层地下城 9,100+ 精校坐标、61 处 Boss 刷新点（M 地图按 Alt+G 切换 10 类战术图层）及 PA-ROUTE:v1: 24 点跨层小队路线分享码。
- 【3分钟上手】解压运行 PlayAssistant_Native_Setup.exe 选择【简体中文】，游戏设为【无边框窗口模式】→ 日志界面按 [F5] 同步任务 →（可选）仓库滚动按 [F4] 与 [Shift+F4] → 职业/熟练度/皮肤图纸界面按 [[] 即可开局！（反馈 Discord: thirty30.）
```

---

## 4. 日本語ガイド投稿要約 (Steam 日本語ガイド / note.com / X · `v4.8.32-native`)

### タイトル
`【無料ローカルツール】HUNGER Play Assistant v4.8.32 — M/Escマップ即時消去・60fps滑らか2段コンパス・5大必需品の誤売却自動保護・商人評判買取価格・ボス周回＆多層ダンジョン24地点ルート共有（日本語完全対応）`

### 本文
```text
■ 概要（メモリ非介入・完全ローカル動作）
単一ファイル約10.8MBの純Rust製オーバーレイ補助ツールです（Python不要・登録不要・広告なし・メモリ読取/書込・DLL注入・マクロ・戦闘補助は一切ゼロ）。
- 【v4.8.32 主な更新】① MまたはEscでマップを閉じた瞬間にマップピン残像だけを即時消去し、3D画面の上部コンパス誘導をそのまま維持；② 上部コンパスHUDのフレーム更新スケジューラ改善により視点回転時の追従がさらに滑らかに；③ 弾薬・回復薬・防具プレート/修理工具・全クエスト品（デイリー含む）・全製作/スキン素材＆設計図の5大必需品を設定不要で自動保護（廃棄提案・バッグ入替犠牲・帰還精算の自動売却から完全除外）；④ 全48クエスト攻略要約とコンパス/Mマップ/ホバー表示の4言語（日/韓/英/中）翻訳を完全統一。
- 【主要機能】100銅=1銀・100銀=1金の硬貨カラー表示＋シャトー商人5名の評判ランク（I〜V）買取価格連動、倉庫未スキャンでもリアルタイムバッグ認識だけで満杯入替を提案、全9,100+精密補正ピン＆ボス出現61箇所（Mマップ中にAlt+Gで10種切替）＆最大24地点の多層ダンジョンルート共有コード（PA-ROUTE:v1:）対応。
- 【3分導入】PlayAssistant_Native_Setup.exe で【日本語】を選択し、ゲーム画面を【ボーダーレスウィンドウ】に設定 → [F5] クエスト同期 →（任意）[F4]/[Shift+F4] 倉庫保存 → [[] 職業・熟練・スキン素材スキャンで完了！（報告・要望 Discord: thirty30.）
```
