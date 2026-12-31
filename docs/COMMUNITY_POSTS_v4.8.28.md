# HUNGER Play Assistant v4.8.28 — 4개국어 공개 배포 안내글 (KO / EN / ZH-CN / JA)

> 작성일: 2026-12-30 · 대상 버전: **v4.8.28-native**
> 배포 파일: `dist/PlayAssistant_v4.8.28_Release.zip` (`PlayAssistant_Native_Setup.exe` + `PlayAssistant.exe` + `BUILD_TRUST_MANIFEST.json` + `사용설명서.txt`)

---

## 1. 한국어 (디시인사이드 헝거 마이너 갤러리 / 국내 커뮤니티용)

### 추천 제목
`[정보/팁] 헝거 플레이 어시스턴트 v4.8.28 배포 (상단 HUD 민감도·탈출핀 보정 + 상인 평판별 매입가 + 9,100개 맵핀/보스런 + 3단 금·실·동 가격)`

### 본문
```text
■ 이 프로그램이 뭔가요? (10초 요약)
헝거 파밍하다가
- "이 템 지금 퀘스트에 필요한 건가? 팔아도 되나?"
- "이미 깬 퀘스트 템인가, 나중에 또 필요한 템인가?"
- "내가 만들려던 스킨(외형)이나 직업 재료인가?"
- "내 상인 평판 기준으로 얼마에 팔리고, 가방 꽉 찼을 때 뭘 버려야 이득이지?"
- "지금 가야 할 퀘스트·보스런·탈출구가 어느 방향 몇 m 남았지?"
매번 알트탭해서 찾아보는 게 불편해서 게임 화면 위에 바로 띄워주도록 만든 100% 무료·로컬 보조 툴입니다.

- Python 설치·회원가입·광고 ZERO (순수 Rust 단일 실행 엔진)
- 게임 메모리 읽기/쓰기·DLL 인젝션·패킷 분석·매크로·전투 보조 기능 일절 없음 (오직 화면 UI만 인식)

■ v4.8.28 주요 업데이트 요약
- [상단 나침반 HUD 정밀 보정] 너무 예민하게 흔들리던 상단 HUD에 방향 일관성 필터와 실제 나침반 폭 정렬을 적용해 정지 시 떨림은 잡고 화면 회전은 지연 없이 따라오도록 개선했습니다. 탈출구(◇↗ ###M) 삼각측량 위치·거리 보정도 크롭 지도 비율까지 반영해 더 정확해졌습니다.
- [상인 평판 매입가 연동] 2번 탭(창고 & 루팅)이나 아이템 상세창에서 샤토 상인 5인(엘루아즈·루이·피로·레이노·스위트 씨)의 평판 등급(I~V단계, +0%~+20%)을 맞추면 인게임 가격 카드·가방 교체·귀환 정산·창고 정리에 바로 반영됩니다(80%~120% 상인 주기 변동폭 함께 표시).
- [3단 동화 색상 표시] 100동 = 1실, 100실 = 1금 기준으로 금·실·동 동전 색상에 맞춰 가격이 표시됩니다.
- [전술 맵핀·보스런·지하 던전 전수 보정] 3개 맵 지상 + 지하 6층의 보스 스폰(61곳)·탈출구(38곳)·잠금문/금고·채집 노드·퀘스트 핀(203곳) 좌표를 픽셀 단위로 전수 교정했습니다(인게임 M 지도에서 Alt+G로 전환).
- [퀘스트·오버레이 안정성 점검] 수동 지도(]) 자동 닫힘, 툴팁에 가려진 빈 가방 칸 100% 포화 오판 방지, F6 숨김 중 안내 토스트 표시, 개별 퀘스트 리셋 버그 수정, 4개국어(한/영/중/일) 번역을 전수 점검했습니다.

■ 처음 쓰시는 분 3분 세팅 (딱 4단계)
1) 압축 해제 후 [PlayAssistant_Native_Setup.exe] 실행 (무설치는 PlayAssistant.exe 바로 실행)
   ※ 게임 화면 모드는 반드시 [전체 창 화면 (Borderless Windowed)]으로 맞춰주세요!
   ※ 한글패치 사용 시 대시보드(http://127.0.0.1:39421) 좌하단 [⚙ 설정]에서 자동 감지 또는 ZIP/locres 연결 (최초 1회)
2) 인게임 일지(J) 또는 우측 퀘스트 목록에서 [F5] → 내 진행 퀘스트 자동 연동
3) 창고 열고 스크롤 내리며 [F4] 몇 번 → 마지막에 [Shift + F4] → 창고 재고 기억 (안 해도 실시간 가방 기준 추천 정상 작동!)
4) 직업/숙련/만들고 싶은 스킨 재료/샤토 제작대에서 [[ 키] → 직업·스킨·숙련 재료 등록 끝!

■ 필수 단축키 요약
- F4 / Shift+F4 : 창고·가방 스크롤 스캔 / DB 반영
- F5            : 진행·완료 퀘스트 자동 동기화
- [             : 직업·숙련·외형(스킨)·샤토 제작 통합 스캔
- M / Alt+G     : 지도 핀 자동 표시 / 채집·보스·탈출구·금고 노드 순환
- 휠클릭 / Alt+T : 지도 위 내 핑 찍기·해제 (Delete / Alt+X 삭제)
- Alt + C       : 상단 나침반 표시 전환 (전체 2단 분리 / 내 핑 / 스토리 / 일퀘)
- \ (역슬래시)  : 클릭 없는 6방향 빠른 액션 휠
- F6            : 모든 인게임 오버레이 즉시 숨김 / 다시 켜기

※ 스크린샷/OBS에 오버레이도 같이 찍고 싶다면 [⚙ 설정] → [녹화·화면공유에 오버레이 표시]를 켜세요.
※ 기존 버전 사용자는 Setup.exe를 그대로 덮어쓰면 창고·퀘스트·학습 아이콘 데이터가 100% 보존됩니다.
※ 버그 제보·의견: 앱 내 [제보] 버튼 / 디스코드 thirty30. / 댓글
```

---

## 2. English (`r/GOODFUNHUNGER` / Steam Guides)

### Title
`[Tool] HUNGER Play Assistant v4.8.28 — Free Local In-Game Loot Verdict, Trader Reputation Pricing, 60fps Compass HUD & Multi-Floor Dungeon Maps (Zero Memory Access)`

### Body
```text
What is Play Assistant?
A 100% free, local, pure-Rust native companion & click-through overlay (~11 MB single EXE, no Python/account/ads) built so you never have to Alt-Tab mid-raid to check:
- Active vs. future quest items (48-quest story DAG auto-excludes passed prerequisites)
- Equipped profession & tracked cosmetic (skin) crafting materials
- Exact Gold / Silver / Copper sell value (100c = 1s, 100s = 1g) scaled by your Chateau Trader Reputation (Ranks I–V, +0% to +20%, plus 80%–120% vendor cycle roll range)
- Full-bag swap advice ("drop X in bag to loot Y" — works Live-Bag-First even if you never scanned your stash)
- 60fps Top Compass HUD & M-Map tactical overlay (203 quest pins, 61 boss spawns, 38 extractions, key vaults, gathering nodes & z=4 multi-floor underground dungeons)

EAC & Fair-Play Safety:
- ZERO memory reading/writing, ZERO DLL injection, ZERO packet sniffing, ZERO input macros, and ZERO combat assistance. Reads screen UI pixels only. SHA-256 hashes included in BUILD_TRUST_MANIFEST.json.

What's New in v4.8.28:
- Smoother, Lock-Solid Top Compass HUD: Directional-consistency 1-Euro filter + Schmitt hysteresis + exact 580px hairline FOV alignment + anisotropic extraction-beacon (`◇↗ ###M`) triangulation. Zero jitter while standing still, instant response when turning.
- Per-Trader Reputation Sell Pricing: Set Ranks I–V for Eloise, Louis, Piro, Reynauld & Mr. Sweet in the Stash tab or Item Drawer to update hover cards, bag swap math, post-raid triage & stash cleanup immediately.
- Pixel-Calibrated Tactical & Boss Maps: 9,100+ spawn/tactical/boss/quest coordinates sub-pixel aligned across all 3 maps & 6 dungeon floors (cycle in-game with Alt+G while M map is open).
- State-Machine & 4-Language Polish: Tooltip-occluded empty bag slot guard, auto-closing manual `]` map, F6 toggle feedback toasts, single-quest reset fix, and full English / Korean / 简体中文 / 日本語 UI parity.

Quick 3-Minute Setup:
1. Run PlayAssistant_Native_Setup.exe (or portable PlayAssistant.exe) and set HUNGER to [Borderless Windowed].
2. Press [F5] on your Journal or HUD quest tracker to sync active quests.
3. (Optional) Open Stash, scroll & press [F4], then [Shift+F4] to save stash stock.
4. Press [[] on Professions, Mastery, Skins, or Chateau Crafting to track materials.
```

---

## 3. 简体中文 (小黑盒 HeyBox / Bilibili / Steam 中文社区)

### 标题
`【工具分享】HUNGER 免费本地战术助手 v4.8.28（免切屏悬浮物价·商人声望收购价联动·60帧防抖罗盘·多层地牢与Boss刷新点·原生简体中文）`

### 正文
```text
■ 工具简介
纯 Rust 编写的轻量级单文件本地辅助工具（无需安装 Python、无需注册、无广告、零内存读写/零注入/零宏/无任何战斗辅助，仅通过画面像素识别 UI）：
- 悬停即看：当前任务紧缺 [Q!]、后续任务、副职业材料、皮肤图纸材料、金/银/铜三阶彩色价格（100铜=1银，100银=1金）及满背包替换建议（无需强制扫仓库，实时读取当前背包即可精准判断）。
- v4.8.28 新增【庄园5位商人声望收购价联动】：支持设置 I~V 级声望（+0%~+20%）并显示 80%~120% 刷新周期浮动区间，自动同步至游戏内悬浮卡、撤离结算与仓库整理。
- v4.8.28 升级【60fps 顶部罗盘防抖与撤离信标校准】：采用方向一致性 1-Euro 滤波与真实准星宽度对齐，静止零抖动、转身零延迟，并结合画面撤离点（◇↗ ###M）实时校准位置与距离。
- 全地图亚像素精校：内置3张远征地图与6层地下城高清图层、203个任务点、61个Boss刷新点、38个撤离点及钥匙保险箱/采集点（游戏内打开 M 地图按 Alt+G 一键切换图层）。

■ 3分钟上手步骤
1. 解压运行 PlayAssistant_Native_Setup.exe（或免安装直接运行 PlayAssistant.exe），安装界面可直接选择【简体中文】；游戏画面请设为【无边框窗口化 (Borderless Windowed)】。
2. 打开任务日志或看到右上角任务追踪时按 [F5] 同步当前任务。
3. 打开仓库滚动并按几次 [F4]，最后按 [Shift+F4] 记录库存（可选）。
4. 在副职业、熟练度、外观图纸或庄园制作台界面按 [[] 同步材料需求即可开局！
```

---

## 4. 日本語 (Steam 日本語ガイド / X / コミュニティ向け)

### タイトル
`【無料ツール】HUNGER Play Assistant v4.8.28 — Alt+Tab不要のインゲーム価値判定・商人評判別買取価格・60fps防振コンパス・多層ダンジョン＆ボス周回マップ（日本語完全対応）`

### 本文
```text
■ 概要
レイド中にAlt+Tabで攻略サイトを開かずに「今のクエスト必須品か」「装備中の職業・追跡中スキンの素材か」「バッグ満杯時に何を捨てて拾うべきか」「目的地・ボス・脱出口の方角と残り距離」をゲーム画面上に直接表示する、純Rust製の無料ローカル補助ツールです。
- メモリ読取/書込・DLL注入・パケット解析・マクロ・戦闘補助は一切なし（画面UIピクセルのみ認識・SHA-256ハッシュ同梱）。

■ v4.8.28 主なアップデート
- 【上部コンパスHUDの揺れ抑制＆脱出ビーコン補正】方向一貫性1-Euroフィルター＋シュミットヒステリシス＋実ゲーム幅（580px）整合により、静止時の微細な揺れを抑えつつ視点回転には遅延なく追従します。脱出口（◇↗ ###M）からの位置・距離三角測量もさらに高精度化しました。
- 【シャトー商人5名の評判ランク（I〜V段階）買取価格連動】「倉庫＆ルート」タブやアイテム詳細から商人ごとの評判（+0%〜+20%・周期変動80%〜120%）を設定すると、ホバー価格・バッグ入替・帰還精算・倉庫整理に即時反映されます。
- 【金・銀・銅3段階カラー通貨＆全マップ9,100+ピン精密補正】100銅=1銀・100銀=1金の硬貨色表示、3マップ＋地下6階層のボス出現61箇所・クエスト203箇所・鍵金庫・採集ノードをサブピクセル補正（Mマップ中にAlt+Gで切替）。

■ 使い始めの4ステップ（3分）
1. PlayAssistant_Native_Setup.exe（ポータブル版は PlayAssistant.exe）を起動して【日本語】を選択し、ゲーム側を必ず【ボーダーレスウィンドウ】に設定します。
2. ジャーナルまたは右上クエスト表示中に [F5] で進行クエストを同期。
3. 倉庫をスクロールしながら [F4] → 最後に [Shift+F4] で倉庫在庫を保存（未スキャンでもリアルタイムバッグ基準で動作します）。
4. 職業・熟練・スキン図面・シャトー製作台で [[] キーを押せば準備完了です！
```
