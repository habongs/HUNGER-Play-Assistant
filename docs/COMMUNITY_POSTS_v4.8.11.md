# HUNGER Play Assistant v4.8.11 — 4개국어 배포 안내문 & 패치노트 (KO / EN / ZH-CN / JA)

> 대상 버전: **v4.8.11-native** · 배포팩: `PlayAssistant_v4.8.11_Release.zip` (`11.96 MB`, SHA-256: `7D415D7B496ECA3376274053A28C8627E93C759D00A5E61507E4E86D263107DF` · `PlayAssistant_Native_Setup.exe` · `PlayAssistant.exe` · `BUILD_TRUST_MANIFEST.json` · `사용설명서.txt`)

---

## 1. 한국어 안내글 (디시인사이드 헝거 마이너 갤러리 · 국내 커뮤니티용)

### 추천 제목
`[정보/팁] 헝거 플레이 어시스턴트 v4.8.11 공유 (설치 OCR 멈춤·QHD 무기함 인식·지도 내장·한패 폴더 감지·나침반 경량화·숙련 1포인트 조절)`

### 본문

```text
헝거 플레이 어시스턴트 v4.8.11 공유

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
약 3주 넘게 실게임 테스트하면서 다듬었고, 최근 제보해 주신 설치 멈춤·QHD 무기함 인식·직업/제거 안전성 점검을 모두 반영해 v4.8.11로 업데이트했습니다.
쓰시면서 불편한 점이나 버그가 있으면 앱 안의 [제보] 버튼이나 디스코드(thirty30.) / 댓글로 알려주시면
이 툴의 근본(비전투·메모리 무개입·단일 화면 편의성)을 해치지 않는 선에서 다음 패치에 최대한 반영하겠습니다!

얼리엑세스 초기에 먼저 어시스턴트 툴을 만들어주신 분이 안 계셨다면 저도 이런 툴 만들 엄두를 못 냈을 겁니다.
큰 영감을 주신 EA 버전 제작자님께 진심으로 감사드립니다.

- Python 설치·회원가입·광고·개인 데이터 전송 ZERO (약 10MB 단일 파일 · 지하 던전 지도 첫 열람이나 수동 버전 확인 시에만 공개 데이터 조회)
- 게임 메모리 읽기/쓰기·파일 변조·매크로·전투 보조 기능 일절 없음 (오직 화면 UI만 인식)

==================================================
■ v4.8.11 주요 패치노트 (v4.8.2 이후 누적 변경사항)
==================================================
- [설치 해결] 'Windows OCR 미설치 감지' 때문에 설치가 멈추거나 고배율 화면에서 설치 버튼이 잘리던 문제 해결 (관리자 권한 없이 1~2초 즉시 설치)
- [QHD·창고] QHD 해상도 가로 무기 보관함·창고 슬롯 테두리 정렬 보정 및 지도 화면을 창고로 오인하던 현상 차단 (주요 파밍품·무기 352종 아이콘 기본 내장)
- [지도] 다른 PC에서 지도 탭이 검은 바탕에 핑만 뜨던 문제 및 손상된 캐시 자동 복구 (원정 지도 3종 기본 내장)
- [한글패치] C·D·E 등 여러 드라이브 스팀 경로, 한글/한영 2폴더 ZIP, 압축 풀어둔 패치 폴더까지 자동 탐색
- [가방 교체] 창고를 스캔하지 않았어도 레이드 중 화면의 실시간 가방 기준으로 버릴 템·교체 추천
- [퀘스트] 일지 '완료한 시간제한 퀘스트' 구분 및 우측 목록에서 사라진 완료 일퀘 자동 정리
- [나침반] 상단 나침반 표시 부하 경량화 + 내 위치 경과 시간 표시 + Alt+C로 내 핑 / 스토리 / 일퀘 / 전체 2단 분리
- [잔상·호버] 인벤토리 닫거나 이동 시 테두리 즉시 사라짐 + 늦게 뜨는 툴팁 자동 재확인
- [직업·숙련] 직업 '[' 스캔 부분 인식 시 나머지 직업 보존 & 중복 선택 실수 방지 / 안 찍은 스킬 오인식 해결 / 보유 스킬을 [− / +] 및 좌·우클릭으로 1포인트씩 개별 조절
- [설치·다국어] 설치 명세 일치 파일만 삭제하는 안전 제거기(Windows 설치된 앱 / 시작 메뉴) 적용 · 4개국어(한/영/중/일) 지원

==================================================
■ 자주 묻는 질문 (FAQ)
==================================================
Q1. 설치할 때 Windows 파란 경고창이 뜨거나, 예전에 'Windows OCR 미설치'라고 뜨면서 설치가 안 됐어요!
→ 파란 창은 개인 무료 툴이라 뜨는 일반 경고입니다. [추가 정보] → [실행]을 누르시면 됩니다.
→ v4.8.10~v4.8.11부터는 영문 언어팩이나 Windows OCR이 없는 윈도우에서도 멈춤·관리자 권한 없이 1~2초 만에 바로 설치됩니다! (무설치를 원하시면 동봉된 PlayAssistant.exe만 바로 실행하셔도 동일하게 작동합니다.)

Q2. 오버레이가 안 뜨거나 프레임이 떨어져요!
→ 게임 설정 → 화면 모드를 반드시 [전체 창 화면 (Borderless Windowed)]으로 맞춰주세요.
독점 전체화면에서는 Windows 특성상 오버레이가 가려지거나 렉이 걸립니다.

Q3. 스크린샷이나 OBS 녹화에 오버레이가 안 찍혀요!
→ 방송 보호 때문에 기본 숨김 상태입니다. 대시보드 [⚙ 설정] → [녹화·화면공유에 오버레이 표시]를 켜시면 바로 찍힙니다.

Q4. 업데이트하면 기존 데이터가 날아가나요? 삭제는 어떻게 하나요?
→ 새 버전 Setup.exe를 그대로 덮어쓰기 해도 창고·퀘스트·프로필 데이터는 그대로 유지됩니다.
→ 삭제하실 때는 Windows [설치된 앱] 또는 시작 메뉴의 [Play Assistant Uninstall]로 안전하게 제거하실 수 있습니다. (무설치판은 PlayAssistant.exe 파일만 지우면 됩니다.)

Q5. 안티치트(EAC) 제재 위험은 없나요?
→ 메모리 접근·파일 수정·매크로·전투 보조 기능은 단 한 줄도 없는 순수 화면 인식 도구입니다. 다만 모든 서드파티 툴과 마찬가지로 게임사 정책 변동 가능성은 감안하여 개인 판단하에 사용해 주세요.

==================================================
■ 처음 쓰시는 분은 딱 이 4단계만! (3분 세팅)
==================================================
[1단계] 설치 & 화면 모드 & 한글패치 (최초 1회)
- 압축 해제 후 [PlayAssistant_Native_Setup.exe] 실행 (무설치는 PlayAssistant.exe 바로 실행)
- 게임 화면 모드를 반드시 [전체 창 화면]으로 변경
- 한글패치 사용 중이면 대시보드(http://127.0.0.1:39421) 좌하단 [⚙ 설정]에서 한글패치 1클릭 연결

[2단계] 내 퀘스트 불러오기 (F5)
- 게임에서 [일지] 또는 오른쪽 위 퀘스트 목록이 보일 때 [F5]를 한 번 누릅니다.
- 진행 중인 퀘스트만 자동으로 등록되고, 이미 깬 퀘스트와 완료된 일퀘는 알아서 정리됩니다.

[3단계] 내 창고 불러오기 (F4 → Shift+F4 · 선택)
- 창고를 열고 스크롤을 조금씩 내리면서 [F4]를 몇 번 누른 뒤 [Shift + F4]로 저장합니다.
- 참고: 창고 스캔을 안 하고 레이드에 나가도, 현재 열린 가방만으로 교체·버리기 추천이 작동합니다.

[4단계] 직업·숙련·외형(스킨) 연동 ([ 키)
- [직업] 탭에서 '[' → 장착 중인 2개 직업이 즉시 자동 저장됩니다. (웹에서 저장 버튼 따로 안 눌러도 됨)
- [숙련] 해골 화면·세부 스킬 탭·[외형(스킨)] 도안 화면·[샤토 제작대]에서 '['를 누르면 알아서 화면을 구분해 자동 등록됩니다.

==================================================
■ 핵심 기능 한눈에 보기
==================================================
▶ 1. 인게임 파밍 판단 (호버 카드 & 색상 테두리)
아이템에 마우스를 올리거나 상자·창고·상점을 열면 내 퀘스트·직업·스킨 기준으로 색깔 테두리가 뜹니다.
· 초록 [Q!] / 빨강 [Q?] : 지금 진행 중인 퀘스트 필수 아이템 (최우선!)
· 주황 [미] : 나중에 나올 후속 퀘스트 재료 (이미 깬 퀘스트는 자동 제외)
· 보라 [스] : 내가 등록해 둔 외형(스킨) 제작 재료
· 청록 [직] : 장착한 2개 직업(다음 등급 포함) 제작·정제 재료
· 파랑 [₩] : 1칸당 판매가가 높은 고가 아이템
※ 가방이 꽉 찼을 때 새 템에 마우스를 올리면 뭘 버리고 챙겨야 이득인지 카드 하단에 바로 알려줍니다.

▶ 2. 퀘스트 스캔 (F5) & 출격 브리핑
- F5 한 번으로 진행/완료 퀘스트를 동기화하면, 대시보드 1번 탭에 지금 갈 추천 맵·챙길 열쇠·부족한 파밍품이 자동 정리됩니다.

▶ 3. 창고 미러 보드 (F4 → Shift+F4) & 귀환 정산
- 창고를 스크롤하며 F4로 찍으면 중복 없이 한 장의 창고 보드로 이어붙여 줍니다.
- 주요 파밍품·무기 352종은 기본 아이콘이 내장되어 있으며, 아직 내장되지 않은 품목이 '?'로 뜨면 보드에서 1번 클릭하거나 인게임에서 마우스를 한 번 올리면 학습되어 이후 자동 인식됩니다. (같은 양피지 그림을 공유하는 제작법 도안은 호버 시 제목을 읽어 구분합니다.)
- 탈출 후 가방 템을 제출/보관/판매로 자동 분류해 주고, 창고 정리 추천도 계산해 줍니다.

▶ 4. 레이드 지도 (M) · 상단 나침반 · 다층 지하 던전 · 드롭 검색
- 레이드 중 [M]을 누르면 내 위치(빨간 화살표)·퀘스트 핀·북마크가 자동으로 뜹니다.
- 지도에서 [휠클릭]이나 [Alt+T]로 임시 핑을 찍으면, 화면 상단 나침반에 방향과 남은 거리(m)가 실시간으로 표시됩니다.
- [Alt+C]로 상단 나침반에 띄울 종류를 [내 핑만 → 스토리 → 일퀘/주간 → 전체 2단]으로 바로 바꿀 수 있습니다.
- 대시보드 [퀘스트 & 지도] 탭에서 지하 던전 층별 지도, 아이템 드롭 위치 검색, 최단 동선 계산까지 지원합니다.

▶ 5. 커스텀 숙련 플래너 & 보유 스킬 1포인트 개별 조절
- 처음엔 깔끔하게 비어 있습니다. 대시보드 [숙련 플래너] 탭에서 원하는 목표 트리를 직접 찍어 저장하거나 참고 프리셋을 고를 수 있고, Lv.100 프레스티지 영구 계승 7티어 스킬도 지원합니다.
- 저장해 두면 인게임 숙련 탭에서 '['를 눌렀을 때 다음에 찍을 스킬 순서가 화면 위에 바로 표시됩니다.
- 현재 내 인게임 보유 스킬을 바꾸고 싶을 때도 전체를 날릴 필요 없이, [숙련 플래너 → 🎮 내 현재 인게임 보유 스킬 조절] 또는 [캐릭터 & 성장]에서 [− / +] 버튼이나 좌클릭(+1)·우클릭(−1)으로 1포인트씩 편하게 올리고 내릴 수 있습니다.

▶ 6. 기타 편의 기능
- 6방향 빠른 휠 (\): \ (또는 마우스 측면 버튼)을 누른 채 방향만 밀어 떼면 클릭 없이 주요 기능 실행
- 즉시 숨김 (F6): 교전 직전 F6 한 번으로 모든 오버레이 즉시 숨김 / 다시 켜기
- AI 코파일럿 (Ctrl+K) & 패널 크기 조절: 자연어로 동선/트리 세팅 가능, 대시보드 칸 크기도 자유 조절

==================================================
■ 단축키 한 장 요약표
==================================================
- F4             : 창고·가방 스캔 (스크롤 내리며 여러 번 누르면 자동 이어붙이기)
- Shift + F4     : 스캔한 창고 재고 저장
- F5             : 퀘스트 자동 동기화 (일지 / 우측 추적기 · 게임 F9/F10 무충돌)
- [              : 직업·숙련·경험치·외형(스킨)·샤토 제작 통합 스캔 & 숙련 순서 표시
- M              : 지도 열면 퀘스트·북마크 핀 자동 표시 (Alt+]로 자동/수동 전환)
- 휠클릭 / Alt+T  : 지도 위 이번 판 임시 핑 찍기/해제 (상단 나침반 연동)
- Alt + B        : 영구 북마크 저장 / 핀 위에서 Delete 또는 Alt+X로 삭제
- Alt + C        : 상단 나침반 표시 전환 (내 핑만 → 스토리 → 일퀘/주간 → 전체 2단)
- \ (역슬래시)   : 6방향 빠른 액션 휠 (설정에서 마우스 측면 버튼 변경 가능)
- Alt + V        : 상단 나침반 잠깐 보기 (Peek 모드 사용 시)
- F6             : 모든 인게임 오버레이 즉시 숨김 / 다시 켜기

==================================================
■ 다운로드 & 버그 제보
==================================================
- 다운로드 (v4.8.11): [v4.8.11 다운로드 링크 입력]
- 버그 제보 / 개선 의견:
  · 앱 우상단 [제보] 버튼 클릭
  · 디스코드: thirty30.
```

---

## 2. English Guide (Reddit `r/GOODFUNHUNGER` / Steam Discussions & Guides / Discord · v4.8.11)

### Suggested Title
`[Free Tool] HUNGER Play Assistant v4.8.11 — 10MB Local Overlay (Instant Setup Fix, QHD Weapon Locker Alignment, Built-In Maps, Live Bag Swap & Per-Skill +/−)`

### Body

```text
HUNGER Play Assistant v4.8.11 Release

■ What Is This Tool? (10-Second Summary)
Ever find yourself looting in HUNGER and asking:
- "Do I need this item for an active quest right now, or can I sell it?"
- "Did I already finish that quest, or will I need this later?"
- "Is this a crafting material for my skin (cosmetic) or professions?"
- "My bag is full — what should I drop to pick this up for more value?"
- "Which direction is my target and how many meters away is it?"
Constantly Alt-Tabbing to HUNGER Companion and MetaForge got way too annoying,
so I built a 100% free, local assistant that shows the answers directly on your game screen!

It isn't 100% perfect — I still check HUNGER Companion and MetaForge from time to time myself.
I've been live-testing and refining it for over 3 weeks, and v4.8.11 packs in instant 1-second setup, QHD weapon locker slot alignment, and community safety/UX fixes.
If you run into bugs or have suggestions, feel free to reach out via the in-app [Feedback] button, Discord (thirty30.), or comments below.
As long as it stays true to the core principles (non-combat, zero memory access, single-screen convenience), I'll do my best to include it in upcoming patches!

Huge thank-you to the creator of the early EA Korean assistant tool — without their inspiration, I never would have started building this.

- Zero Python install, zero login, zero ads, zero personal data upload (~10 MB single file · runs locally by default; only fetches public data when first viewing dungeon maps or manually checking updates)
- Zero memory reading/writing, file modification, macros, or combat assistance (reads visible screen UI only)

==================================================
■ v4.8.11 Patch Notes (Cumulative Changes Since v4.8.2)
==================================================
- [Installer Fix] Fixed Setup stalling on missing Windows OCR packs or clipping buttons on High-DPI displays (installs in 1–2s without Admin)
- [QHD & Stash] Fixed QHD wide weapon locker / stash hairline alignment & prevented parchment maps from false-triggering stash grids (352 common item/weapon icons preloaded)
- [Maps] Fixed black/broken map screens on clean PCs and auto-recovers corrupt map cache files (all 3 expedition maps built in)
- [Localization] Auto-detects Steam installs across C/D/E+ drives, dual-folder translation ZIPs, and unpacked patch folders
- [Live Bag Swap] Even if you never scan your Stash, recommends what to drop/swap using your live on-screen bag in raid
- [Quests] Properly recognizes completed timed quests in the Journal and auto-clears finished dailies
- [Compass] Reduced top compass rendering overhead + position age tag + press Alt+C to cycle My Pings / Story / Daily / 2-Row Split
- [Ghosting & Hover] Instant border clear when closing inventory/moving + auto-retry on slow tooltips
- [Professions & Masteries] Partial '[' profession scans preserve your other slot & block duplicate slot selection / fixed false ranks on uninvested skills / adjust owned skills 1 point at a time via [− / +] or Left/Right-Click
- [Install & Languages] Manifest-verified uninstaller (Windows Installed Apps / Start Menu) · 4 languages (EN / KR / ZH / JP)

==================================================
■ Frequently Asked Questions (FAQ)
==================================================
Q1. Windows shows a blue SmartScreen warning, or Setup previously got stuck on "Missing Windows OCR"!
→ SmartScreen is standard for free indie tools without a paid certificate — click [More info] → [Run anyway].
→ Starting in v4.8.10+, Setup installs in 1–2 seconds with zero Admin prompt even if Windows OCR packs are missing! (Or just run portable PlayAssistant.exe directly.)

Q2. The overlay doesn't show up or my FPS drops!
→ Make sure HUNGER's display mode is set to [Borderless Windowed].
Exclusive Fullscreen blocks overlays or causes stutter on Windows.

Q3. The overlay doesn't appear in screenshots or OBS recordings!
→ It's hidden from capture by default for stream privacy. Open Dashboard [⚙ Settings] → enable [Show overlay in recordings / screen share] to capture it.

Q4. Will updating wipe my saved data? How do I uninstall?
→ Running the new Setup.exe over an existing install keeps 100% of your stash, quests, and profiles.
→ To uninstall cleanly, use Windows [Installed Apps] or the Start Menu [Play Assistant Uninstall] shortcut (for portable mode, just delete PlayAssistant.exe).

Q5. Is there any Anti-Cheat (EAC) risk?
→ Not a single line of memory access, file editing, macros, or combat assist — strictly screen UI reading. Still, as with any third-party overlay, developer policy can change, so please use at your own discretion.

==================================================
■ New User? Just Follow These 4 Steps! (3-Minute Setup)
==================================================
[Step 1] Install & Set Borderless Windowed (One-Time)
- Extract the ZIP and run [PlayAssistant_Native_Setup.exe] (or run portable PlayAssistant.exe directly) and pick English.
- Set HUNGER's display mode to [Borderless Windowed].
- (Optional) If you use a community translation patch, link it in 1 click under Dashboard (http://127.0.0.1:39421) → [⚙ Settings].

[Step 2] Sync Your Active Quests (F5)
- Open your in-game [Journal] or keep the top-right quest list visible and press [F5] once.
- Active quests sync automatically, and already-passed or completed dailies are cleaned up for you.

[Step 3] Sync Your Stash (F4 → Shift+F4 · Optional)
- Open your Stash, scroll down slightly pressing [F4] a few times, then press [Shift + F4] to save.
- Note: Even if you skip Stash scanning, live on-screen bag swap & drop tips still work automatically in raid!

[Step 4] Sync Professions, Masteries & Skins ([ Key)
- Press '[' on the [Professions] tab → your 2 equipped professions save automatically (no need to click Save on the web).
- Press '[' on the [Masteries] skull/sub-tree tabs, [Cosmetics] blueprint screen, or [Chateau Crafting] bench — it detects the screen automatically.

==================================================
■ Core Features at a Glance
==================================================
▶ 1. In-Game Loot Decisions (Hover Card & Color Borders)
Hover any item or open containers, stash, or traders to see color borders based on your quests, jobs, and skins:
· Green [Q!] / Red [Q?] : Required for an active quest right now (Top priority!)
· Orange [F] : Needed for a future quest (already-completed quests are excluded)
· Purple [S] : Crafting material for a tracked cosmetic (skin)
· Teal [P] : Crafting/refining material for your 2 equipped professions (including next tier)
· Blue [$] : High value-per-slot loot
※ When your bag is full, hovering a new item tells you at the bottom of the card what to drop and swap for maximum gain.

▶ 2. Quest Sync (F5) & Pre-Raid Briefing
- One press of F5 syncs active/completed quests and fills Dashboard Tab 1 with your recommended map, needed keys, and missing quest items.

▶ 3. Stash Mirror Board (F4 → Shift+F4) & Post-Raid Triage
- Scrolling your stash with F4 stitches everything into one duplicate-free Stash Board.
- 352 common items/weapons are preloaded; any remaining item showing '?' is learned permanently after 1 click on the board or 1 hover in-game (recipe scrolls share identical scroll art and use hover title OCR).
- After extracting, sorts bag loot into Turn-In / Keep / Sell and recommends which excess stacks free up the most stash slots.

▶ 4. Raid Map (M) · Top Compass · Multi-Floor Dungeons · Drop Search
- Press [M] in raid to automatically overlay your live red arrow, quest pins, and bookmarks.
- [Middle-Click] or press [Alt+T] on the map to drop a temporary ping — the top compass tracks direction and distance (m) live.
- Press [Alt+C] to switch the compass between [My Pings → Story → Daily/Weekly → All 2-Row Split].
- Dashboard [Quests & Map] also includes multi-floor dungeon maps, item drop search, and shortest farming route planning.

▶ 5. Custom Mastery Planner & Per-Skill +1 / −1 Adjustment
- Starts completely blank. Click tiles in Dashboard [Mastery Planner] to build your target tree (or load a preset), with Lv.100 Prestige permanent Tier 7 skill support.
- Once saved, pressing '[' on the in-game Masteries tab overlays numbered next-skill order directly on screen.
- Need to tweak your owned in-game skill ranks? Switch to [🎮 Edit My Owned In-Game Skills] in Mastery Planner (or use Character & Growth) and adjust any skill 1 point at a time with [− / +] buttons or Left-Click (+1) / Right-Click (−1).

▶ 6. Other Quality-of-Life Extras
- 6-Way Quick Wheel (\): Hold \ (or a mouse side button), flick toward an action, and release — no clicking needed.
- Instant Hide (F6): Hide or restore every overlay immediately with one tap before combat.
- AI Copilot (Ctrl+K) & Resizable Panels: Set routes/trees with natural language, and drag any dashboard divider to fit your monitor.

==================================================
■ One-Page Hotkey Cheatsheet
==================================================
- F4             : Scan Stash / Bag (scroll and repeat to auto-stitch)
- Shift + F4     : Save scanned Stash inventory
- F5             : Auto-sync Quests (Journal / right tracker · no F9/F10 conflict)
- [              : Auto-scan Professions, Masteries, XP, Skins & Crafting + Mastery order overlay
- M              : Auto-show Quest & Bookmark pins on map (Alt+] toggles auto/manual)
- Mid-Click/Alt+T: Drop / remove temporary raid ping (synced to top compass)
- Alt + B        : Save permanent bookmark / hover + Delete or Alt+X to remove
- Alt + C        : Switch top compass (My Pings → Story → Daily/Weekly → All 2-Row)
- \ (Backslash)  : 6-way quick wheel (remappable to mouse side buttons in Settings)
- Alt + V        : Peek top compass (when Peek mode is enabled)
- F6             : Instantly hide / restore all in-game overlays

==================================================
■ Download & Feedback
==================================================
- Download (v4.8.11): [Insert v4.8.11 Download Link]
- Bug Reports & Suggestions:
  · Click the [Feedback] button in the top-right of the app
  · Discord: thirty30.
```

---

## 3. 简体中文发布帖 (小黑盒 HeyBox / B站专栏 / NGA / 百度贴吧 · v4.8.11)

### 推荐标题
`【自制免费工具】HUNGER 饥饿战境 局内悬浮窗助手 v4.8.11 分享（安装卡OCR修复·2K武器柜校准·内置地图·罗盘减负·熟练度逐点加减）`

### 正文

```text
HUNGER 局内悬浮窗助手 v4.8.11 分享

■ 这是什么工具？（10 秒速览）
玩《HUNGER》搜刮的时候经常会纠结：
- “这个东西现在做任务用不用得上？能不能直接卖？”
- “这个任务是不是已经做完了，还是以后后续任务还要囤？”
- “这是我想做的皮肤（外观）或者职业材料吗？”
- “背包满了，扔掉哪件换这个最赚？”
- “我现在要去的任务点在哪个方向，还有多少米？”
每次都 Alt+Tab 切出去查 HUNGER Companion 和 MetaForge 实在太烦了，
所以我自己写了一款 100% 免费、本地运行的辅助工具，直接把答案悬浮显示在游戏画面上！

它也不是 100% 万能的，我自己偶尔也会配合 HUNGER Companion 和 MetaForge 一起看。
经过 3 周多的实机测试与打磨，这次结合安装卡 Windows OCR、2K 武器柜识别校准与安全性加固推出了 v4.8.11。
使用中有任何 Bug 或建议，欢迎点应用里的【反馈】按钮、加 Discord (thirty30.) 或在评论区留言，
只要不违背核心底线（非战斗、不读内存、单屏便捷），我都会尽量在后续版本里更新！

也要真心感谢抢先体验初期做出第一版韩服助手的大佬，没有他的启发我也不会做出这个工具。

- 免装 Python · 免登录 · 无广告 · 零个人数据上传（约 10MB 单文件 · 默认纯本地运行，仅首次打开地下城地图或手动检查更新时拉取公开数据）
- 零内存读写 · 零文件修改 · 零宏/战斗辅助（仅识别屏幕可见 UI）

==================================================
■ v4.8.11 主要更新日志（v4.8.2 后累计修复）
==================================================
- [安装修复] 解决提示“未安装 Windows OCR”导致安装卡住及高分屏安装按钮被裁切的问题（免管理员 1~2 秒极速安装）
- [2K·仓库] 校准 2K 分辨率横向武器柜与仓库格子定位，并防止羊皮纸地图误判为仓库（内置 352 种常用物品/武器图标）
- [地图] 修复其他电脑打开地图页签黑屏裂图及缓存损坏恢复问题（3 张远征地图已直接内置）
- [补丁识别] 自动扫描 C/D/E 等多盘 Steam 路径、双目录翻译补丁 ZIP 以及已解压的补丁文件夹
- [背包换装] 即使不扫描仓库，进图开箱也会按当前屏幕里的实时背包推荐丢弃和换装
- [任务] 精准区分日志中“已完成的限时任务”，并自动清理追踪栏里消失的已完成日常
- [罗盘] 降低开启顶部罗盘时的渲染负担 + 显示位置更新时间 + 按 Alt+C 切换【我的标记 / 主线 / 日常 / 全部双行】
- [残影·悬停] 关闭背包或移动时边框立即消失，并自动重试延迟弹出的物品提示框
- [职业·熟练度] 职业 '[' 部分识别自动保留另一栏职业 & 防止重复选择同一职业 / 修复未点技能误判 / 支持用 [− / +] 或左右键每次 1 点微调当前已点技能
- [安装·多语言] 严格按安装清单清理的安全卸载器（Windows 已安装的应用 / 开始菜单） · 支持中/韩/英/日 4 种语言

==================================================
■ 常见问题（FAQ）
==================================================
Q1. 安装时弹出 Windows 蓝色提示，或者之前提示“未安装 Windows OCR”装不上怎么办？
→ 蓝窗是个人免费工具的常规提醒，点【更多信息】→【仍要运行】即可。
→ v4.8.10+ 起即使电脑未装英文或 OCR 语言包，也无需管理员权限、1~2 秒即可直接装好！（也可直接双击绿色单文件 PlayAssistant.exe 运行。）

Q2. 悬浮窗不显示，或者开了之后掉帧？
→ 游戏设置 → 显示模式请务必设为【无边框窗口 (Borderless Windowed)】。
独占全屏模式下 Windows 会遮挡悬浮窗或导致卡顿。

Q3. 普通截图或 OBS 录屏里拍不到价格悬浮窗？
→ 默认为了直播隐私保护开启了防录屏隐藏。在仪表盘【⚙ 设置】→ 勾选【在录屏/画面共享中显示悬浮层】即可拍到。

Q4. 更新会清空以前的数据吗？怎么卸载？
→ 直接运行新版 Setup.exe 覆盖安装，原有的仓库、任务、角色档案都会完整保留。
→ 卸载请在 Windows【已安装的应用】或开始菜单点击【Play Assistant Uninstall】安全移除（绿色单文件版直接删除 PlayAssistant.exe 即可）。

Q5. 会不会触发反作弊（EAC）？
→ 没有任何内存读写、文件修改、宏或战斗辅助，纯本地识别屏幕画面。但和所有第三方悬浮窗工具一样，官方政策未来可能变动，请自行评估后使用。

==================================================
■ 第一次用只需这 4 步！（3 分钟上手）
==================================================
[第 1 步] 安装 & 窗口模式（仅首次）
- 解压后运行【PlayAssistant_Native_Setup.exe】（绿色免安装可直接运行 PlayAssistant.exe），首屏选择简体中文。
- 游戏画面模式务必改为【无边框窗口】。
- （可选）如果装了社区翻译补丁，可在仪表盘 (http://127.0.0.1:39421) 左下角【⚙ 设置】一键关联。

[第 2 步] 同步当前任务（F5）
- 打开游戏【任务日志】或让右上角任务列表显示出来，按一次【F5】。
- 自动登记进行中任务，并自动清理已通过的主线和已完成的日常。

[第 3 步] 同步仓库库存（F4 → Shift+F4 · 可选）
- 打开仓库边往下滚动边按几次【F4】，最后按【Shift + F4】保存。
- 提示：就算不扫仓库直接进图，也会按当前实时背包给你推荐该扔哪件、该换哪件。

[第 4 步] 同步职业 · 熟练度 · 外观（[ 键）
- 在【职业】页按 '[' → 当前装备的 2 个职业会立刻自动保存（无需再去网页点保存按钮）。
- 在【熟练度】界面、【外观（皮肤）】图纸界面或【庄园工作台】按 '['，程序会自动识别当前页面并登记。

==================================================
■ 核心功能一览
==================================================
▶ 1. 无需切屏的局内搜刮判断（悬停卡片 & 彩色边框）
把鼠标移到物品上或打开箱子/仓库/商店，工具会按你的任务、职业和外观需求亮起彩色边框：
· 绿 [Q!] / 红 [Q?] ：当前进行中任务急需物品（最高优先！）
· 橙 [后] ：后续任务提前要囤的物品（已完成任务会自动剔除）
· 紫 [皮] ：你登记过的外观（皮肤）制作材料
· 青 [职] ：当前双职业（含下一阶段晋升）制作/精炼材料
· 蓝 [¥] ：单格价值高的高价战利品
※ 背包满格时鼠标移到新物品上，卡片底部会直接提示扔掉哪件换这个最赚。

▶ 2. 任务扫描（F5）& 出击简报
- 按一次 F5 同步任务后，仪表盘第 1 页签会自动整理推荐去的地图、要带的钥匙和缺少的任务品。

▶ 3. 仓库镜像看板（F4 → Shift+F4）& 撤离结算
- 滚动仓库按 F4 会自动去重拼成一张完整的仓库大看板。
- 已内置 352 种常用物品/武器图标；未收录物品若显示 '?'，在看板里点选一次或局内悬停一次即可永久记住（共用卷轴图标的配方图纸通过悬停标题 OCR 区分）。
- 撤离后自动将背包战利品分成提交/保管/出售，并可帮你计算最省空间的清仓方案。

▶ 4. 局内地图（M）· 顶部罗盘 · 多层地下城 · 掉落搜索
- 进图按【M】自动叠加你的红色位置箭头、任务点和永久书签。
- 在地图上按【中键】或【Alt+T】插临时标点，屏幕顶部罗盘就会实时提示方向和剩余距离（米）。
- 按【Alt+C】随时在【仅我的标记 → 主线 → 日常/周常 → 全部双行】间切换显示。
- 副屏【任务与地图】页签还支持多层地下城地图、物品掉落位置搜索和最短搜刮路线规划。

▶ 5. 自定义熟练度规划器 & 逐点加减已拥有技能
- 初始默认干净空白，可在副屏【熟练度规划器】自由点出目标加点树（或自选参考预设），并支持 100 级声望永久保留 7 阶技能。
- 保存后在游戏熟练度界面按 '['，下一步该点哪个技能的序号会直接显示在画面上。
- 如果想手动调整自己游戏内已点的技能等级，无需全部清空，切换到【🎮 调整我当前已点技能】或在【角色与成长】里用 [− / +] 按钮、左键(+1)/右键(−1) 逐点微调即可。

▶ 6. 其他实用小功能
- 6 向快捷轮盘（\）：长按 \（或鼠标侧键）朝方向轻甩松手即可免点击触发常用功能
- 一键隐藏（F6）：接战前按一下 F6 瞬间隐藏/恢复全部悬浮窗
- AI 战术副驾（Ctrl+K）& 自由调窗：支持用自然语言生成路线/加点方案，仪表盘所有边框均可自由拖动缩放

==================================================
■ 快捷键一页速查表
==================================================
- F4             ：扫描仓库/背包（边滚边按自动去重拼接）
- Shift + F4     ：保存扫描到的仓库库存
- F5             ：自动同步任务（日志 / 右侧追踪栏 · 不冲突游戏 F9/F10）
- [              ：一键扫描职业 / 熟练度 / 经验 / 外观 / 庄园制作 & 加点指引
- M              ：打开地图自动显示任务点与书签（Alt+] 切换自动/手动）
- 中键 / Alt+T   ：地图插/消本局临时标点（联动顶部罗盘）
- Alt + B        ：保存永久书签 / 指向标点按 Delete 或 Alt+X 删除
- Alt + C        ：切换顶部罗盘显示（我的标记 → 主线 → 日常/周常 → 全部双行）
- \（反斜杠）    ：6 向快捷轮盘（可在设置改绑鼠标侧键）
- Alt + V        ：临时查看顶部罗盘（开启 Peek 模式时）
- F6             ：瞬间隐藏 / 恢复所有局内悬浮窗

==================================================
■ 下载与反馈
==================================================
- 下载地址（v4.8.11）：[填入 v4.8.11 下载链接]
- Bug 反馈 / 建议：
  · 点击应用右上角【反馈】按钮
  · Discord：thirty30.
```

---

## 4. 日本語ガイド投稿 (Steam 日本語ガイド / note.com / X · v4.8.11)

### おすすめタイトル
`【無料ツール】HUNGER プレイアシスタント v4.8.11 配布（Windows OCR停止修正・QHD武器庫認識・地図内蔵・コンパス軽量化・熟練1pt個別調整）`

### 本文

```text
HUNGER プレイアシスタント v4.8.11 配布

■ これは何のツール？（10秒まとめ）
『HUNGER』のファーム中、こんな風に迷うことはありませんか？
- 「このアイテム、今のクエストで必要？売っていい？」
- 「もう終わったクエスト用？それとも今後のクエストで使う？」
- 「作りたかったスキン（外見）や職業の素材だったっけ？」
- 「バッグが一杯だけど、何を捨ててこれを拾えば得？」
- 「今向かうべき場所はどっち方向であと何m？」
毎回 Alt+Tab で HUNGER Companion や MetaForge を調べ直すのが本当に面倒だったので、
ゲーム画面の上に直接答えを表示する 100%無料・ローカル動作の補助ツールを自作しました！

もちろん 100% 完璧ではなく、私自身もたまに HUNGER Companion や MetaForge を併用しています。
3週間以上実プレイで磨き上げ、インストール時の停止修正・QHD武器庫枠補正・安全性強化を反映して v4.8.11 に更新しました。
使いづらい点やバグがあれば、アプリ内の［報告］ボタンや Discord (thirty30.) ／コメント欄で教えてください。
このツールの基本方針（非戦闘・メモリ非介入・1画面完結）を守りつつ、今後のアップデートに反映していきます！

アーリーアクセス初期に最初のアシスタントツールを作ってくださった制作者様がいなければ、私も作ろうとは思えませんでした。心より感謝いたします。

- Python不要・アカウント登録不要・広告なし・個人データ送信ゼロ（約10MB単一ファイル・基本は完全ローカル動作、地下ダンジョン地図の初回表示や手動更新確認時のみ公開データを取得）
- ゲームメモリの読み書き・ファイル改変・マクロ・戦闘補助は一切なし（画面UIのみ認識）

==================================================
■ v4.8.11 主なパッチノート（v4.8.2 からの累積変更点）
==================================================
- [導入修正] 「Windows OCR 未導入」表示でセットアップが止まる問題や高DPI画面でのボタン切れを解消（管理者権限不要で1〜2秒導入）
- [QHD・倉庫] QHD解像度の横長武器保管庫・倉庫枠位置を精密補正し、地図画面の倉庫誤認を防止（主要素材・武器352種のアイコン内蔵）
- [地図] 他のPCで地図タブが黒画面になる問題および破損キャッシュの自動復旧に対応（3大遠征マップを標準内蔵）
- [パッチ対応] C/D/E など複数ドライブの Steam フォルダ、2フォルダ構成パッチ ZIP、展開済みパッチフォルダまで自動検出
- [バッグ入替] 倉庫をスキャンしていなくても、レイド中のリアルタイムバッグを基準に捨てる品・交換先を提案
- [クエスト] ジャーナルの「完了済み時間制限クエスト」を判別し、右側リストから消えた完了デイリーを自動整理
- [コンパス] 上部コンパス表示時の描画負荷を軽量化 ＋ 位置経過時間の表示 ＋ Alt+C でマイピン／ストーリー／デイリー／全体2段切替
- [残像・ホバー] インベントリ閉鎖・移動時の枠即時消去、遅れて出るツールチップの自動再確認
- [職業・熟練] 職業 '[' スキャン片方認識時も他方スロットを保持＆重複選択ミス防止 ／ 未取得スキルの誤認識解消 ／ 所持スキルを［− / +］や左右クリックで1ポイントずつ個別調整
- [導入・多言語] インストール明細一致ファイルのみ削除する安全な削除機能（Windows インストールされているアプリ／スタートメニュー） · 4言語（日/韓/英/中）対応

==================================================
■ よくある質問（FAQ）
==================================================
Q1. インストール時に青い警告画面が出たり、以前「Windows OCR 未導入」と出て進みませんでした！
→ 青い警告は個人無料ツールのため出る一般的な画面です。［詳細情報］→［実行］を押してください。
→ v4.8.10+ からは Windows OCR 言語パックがない環境でも管理者権限不要・1〜2秒で即インストールできます！（単体起動版 PlayAssistant.exe をそのまま実行しても動作します。）

Q2. オーバーレイが表示されない／FPSが落ちます！
→ ゲーム設定 → 画面モードを必ず［ボーダーレスウィンドウ (Borderless Windowed)］にしてください。
排他フルスクリーンでは Windows の仕様上オーバーレイが隠れたり重くなります。

Q3. スクリーンショットや OBS 録画にオーバーレイが映りません！
→ 配信保護のため初期状態では非表示です。ダッシュボード［⚙ 設定］→［録画・画面共有にオーバーレイを表示］をオンにすると映ります。

Q4. 更新するとデータは消えますか？削除方法は？
→ 新しい Setup.exe をそのまま上書き実行しても、倉庫・クエスト・プロフィールデータはそのまま維持されます。
→ 削除する際は Windows の［インストールされているアプリ］またはスタートメニューの［Play Assistant Uninstall］から安全に削除できます（単体起動版は PlayAssistant.exe を削除するだけです）。

Q5. アンチチート（EAC）の危険はありませんか？
→ メモリ介入・ファイル改変・マクロ・戦闘補助は一切ない純粋な画面認識ツールです。ただし全てのサードパーティ製オーバーレイと同様、公式ポリシー変更の可能性は踏まえご自身の判断でご利用ください。

==================================================
■ 初めての方はこの4ステップだけ！（3分設定）
==================================================
[ステップ 1] 導入＆画面モード設定（初回のみ）
- ZIP を展開して［PlayAssistant_Native_Setup.exe］を実行（単体起動は PlayAssistant.exe）し、日本語を選択。
- ゲーム画面モードを必ず［ボーダーレスウィンドウ］に変更。
- （任意）有志翻訳パッチをお使いの場合はダッシュボード (http://127.0.0.1:39421) 左下［⚙ 設定］から1クリック連携。

[ステップ 2] クエストを読み込む（F5）
- ゲーム内で［ジャーナル］または右上のクエスト一覧が見えている状態で［F5］を1回押します。
- 進行中クエストだけ自動登録され、クリア済みや終わったデイリーは自動で整理されます。

[ステップ 3] 倉庫を読み込む（F4 → Shift+F4 · 任意）
- 倉庫を開いて少し下にスクロールしながら［F4］を数回押し、最後に［Shift + F4］で保存します。
- ※ 倉庫スキャンをせずにレイドへ出ても、今開いているバッグだけで入れ替え・捨て候補の提案は動きます。

[ステップ 4] 職業・熟練・外見（スキン）連携（[ キー）
- ［職業］タブで '[' → 装備中の2職業が即座に自動保存されます（Web側で保存ボタンを押す必要はありません）。
- ［熟練］スカル画面・詳細タブ・［外見］設計図・［シャトー製作台］で '[' を押すと、画面を自動判別して登録してくれます。

==================================================
■ 主な機能まとめ
==================================================
▶ 1. ゲーム内ファーム判断（ホバーカード＆色分け枠）
アイテムにカーソルを合わせたり箱・倉庫・商人を開くと、自分のクエスト・職業・スキンに合わせて色枠が表示されます。
· 緑 [Q!] / 赤 [Q?] ：今進行中のクエストに必須のアイテム（最優先！）
· 橙 [後] ：今後の後続クエストで使う素材（クリア済みクエストは自動除外）
· 紫 [外] ：登録しておいた外見（スキン）の製作素材
· 青緑 [職] ：装備中の2職業（次ランク含む）の製作・精製素材
· 青 [¥] ：1枠あたりの売却価格が高い高額品
※ バッグが一杯の時に新アイテムへカーソルを合わせると、何を捨てて拾えば得かカード最下段にすぐ表示されます。

▶ 2. クエストスキャン（F5）＆ 出撃ブリーフィング
- F5 1回で進行／完了クエストを同期すると、ダッシュボード1番タブに推奨マップ・必要な鍵・不足素材が自動でまとまります。

▶ 3. 倉庫ミラーボード（F4 → Shift+F4）＆ 帰還精算
- 倉庫をスクロールしながら F4 を押すと、重複なしで1枚の大きな倉庫ボードに結合してくれます。
- 主要素材・武器352種のアイコンを内蔵しており、未登録で '?' になる枠もボード上で1回クリックするかゲーム内で一度カーソルを合わせれば学習され次回から自動認識されます（共通巻物絵の設計図はホバー時タイトルOCRで判別）。
- 脱出後のバッグ中身を提出／保管／売却へ自動分類し、倉庫整理のおすすめも計算します。

▶ 4. レイド地図（M）· 上部コンパス · 多層地下ダンジョン · ドロップ検索
- レイド中に［M］を押すと、現在地（赤矢印）・クエストピン・ブックマークが自動表示されます。
- 地図上で［中クリック］や［Alt+T］を押して一時ピンを立てると、画面上部のコンパスに方向と残り距離（m）がリアルタイム表示されます。
- ［Alt+C］で上部コンパスの表示を［マイピンのみ → ストーリー → デイリー/週間 → 全体2段］へすぐ切り替えられます。
- ダッシュボード［クエスト＆地図］タブで地下ダンジョン階層図、ドロップ場所検索、最短ルート計算も使えます。

▶ 5. カスタム熟練プランナー＆所持スキル1ポイント個別調整
- 最初はきれいな空白状態です。ダッシュボード［熟練プランナー］タブで目標ツリーをクリックして保存でき（プリセット読込も可）、Lv.100 プレステージの7ティア永続継承にも対応しています。
- 保存しておくと、ゲーム内熟練タブで '[' を押した時に次に取るスキル順が画面上へ直接表示されます。
- 現在のゲーム内所持スキルを調整したい時も一括リセットする必要はなく、［熟練プランナー → 🎮 現在のゲーム内所持スキル調整］や［キャラ＆成長］で［− / +］ボタンまたは左クリック(+1)・右クリック(−1)で1ポイントずつ増減できます。

▶ 6. その他の便利機能
- 6方向クイックホイール（\）：\（またはマウスサイドボタン）長押し＋方向移動だけでクリック不要操作
- 即時非表示（F6）：戦闘直前に F6 1回ですべてのオーバーレイを瞬時に隠す／再表示
- AIコパイロット（Ctrl+K）＆パネル伸縮：自然言語でルートやツリーを設定でき、ダッシュボード枠サイズも自由調整

==================================================
■ ショートカット早見表
==================================================
- F4             ：倉庫・バッグスキャン（スクロールしながら複数回で自動結合）
- Shift + F4     ：スキャンした倉庫在庫を保存
- F5             ：クエスト自動同期（ジャーナル／右トラッカー · ゲーム F9/F10 非競合）
- [              ：職業・熟練・経験値・外見・シャトー製作一括スキャン＆熟練順案内
- M              ：マップ表示時にクエスト・ブックマークピン自動表示（Alt+] 自動/手動）
- 中クリック/Alt+T：マップ上に今回限りの一時ピン設置／解除（上部コンパス連動）
- Alt + B        ：永続ブックマーク保存 ／ ピン上で Delete または Alt+X で削除
- Alt + C        ：上部コンパス切替（マイピンのみ → ストーリー → デイリー/週間 → 全体2段）
- \（バックスラッシュ）：6方向クイックホイール（設定でサイドボタンに変更可能）
- Alt + V        ：上部コンパス一時表示（Peek モード使用時）
- F6             ：全オーバーレイ即時非表示／再表示

==================================================
■ ダウンロード・不具合報告
==================================================
- ダウンロード（v4.8.11）：[v4.8.11 ダウンロードリンクを入力]
- 不具合報告・ご要望：
  · アプリ右上の［報告］ボタンをクリック
  · Discord：thirty30.
```
