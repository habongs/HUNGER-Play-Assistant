// Zero-dependency 4-Language i18n Engine (KO / EN / ZH-CN / JA) for Play Assistant (`v4.8.0`).
// Supports both explicit `t(key, vars)` lookups and fast post-render DOM translation for subviews.

const STORAGE_KEY = "pa.ui_language.v1";

export const SUPPORTED_LANGS = [
  { code: "ko", label: "한국어", short: "KR", native: "한국어" },
  { code: "en", label: "English", short: "EN", native: "English" },
  { code: "zh", label: "简体中文", short: "中文", native: "简体中文" },
  { code: "ja", label: "日本語", short: "JP", native: "日本語" },
];

export function normalizeLang(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (s === "en" || s.startsWith("en-") || s.startsWith("en_")) return "en";
  if (s === "zh" || s.startsWith("zh-") || s.startsWith("zh_")) return "zh";
  if (s === "ja" || s === "jp" || s.startsWith("ja-") || s.startsWith("ja_")) return "ja";
  if (s === "ko" || s.startsWith("ko-") || s.startsWith("ko_")) return "ko";
  return "ko";
}

let currentLang = (() => {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved) return normalizeLang(saved);
  } catch (_) {}
  return "ko";
})();

export function getLang() {
  return currentLang;
}

export function setLang(lang) {
  const norm = normalizeLang(lang);
  currentLang = norm;
  try {
    localStorage.setItem(STORAGE_KEY, norm);
  } catch (_) {}
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.lang = norm === "zh" ? "zh-CN" : norm;
  }
  return norm;
}

const DICT = {
  ko: {
    "nav.briefing": "출격 브리핑",
    "nav.briefing.sub": "어느 맵으로 갈지 3초 판단 · 퀘스트 묶음 · 필수 열쇠 · 부족 파밍품",
    "nav.stash": "창고 & 루팅",
    "nav.stash.sub": "창고 정리 계산 · 실시간 스캔 · 아이템/장비 통합 검색",
    "nav.quests": "퀘스트 & 지도",
    "nav.quests.sub": "NPC 스토리 체인(#1→#10) · 인터랙티브 지도 · 1클릭 핀 위치 보정",
    "nav.quests.nomap": "퀘스트 · 목표",
    "nav.quests.nomap.sub": "진행 중 퀘스트 · 납품/해금 목표 상태 관리",
    "nav.growth": "캐릭터 & 성장",
    "nav.growth.sub": "경험치 · 능력 · 직업 · 외형(스킨) · 추천 빌드 현황",
    "nav.planner": "숙련 플래너",
    "nav.planner.sub": "5계열 사각 타일 가상 스킬 투자 · Lv.10→100 커스텀 트리 · 인게임 [ 오버레이 직결",
    "sidebar.profile_label": "활성 캐릭터 프로필",
    "sidebar.delete": "삭제",
    "sidebar.hub": "게임 전환 · 안전 고지",
    "sidebar.settings": "설정 · 고급",
    "sidebar.feedback": "버그 제보 / 피드백",
    "sidebar.connecting": "127.0.0.1 연결 중...",
    "sidebar.disconnected": "연결 끊김",
    "sidebar.mode.integrated": "통합 실행",
    "sidebar.mode.api": "로컬 API",
    "sidebar.hint.views": "화면",
    "sidebar.hint.search": "검색",
    "sidebar.hint.settings": "설정",
    "topbar.ai": "✦ AI 명령",
    "topbar.f5": "F5 퀘스트 동기화",
    "topbar.refresh": "새로고침",
    "brief.lang_bar_title": "표시 언어 (Language)",
    "brief.lang_saved": "표시 언어를 {lang}로 변경했습니다.",
    "brief.feedback_btn": "🐛 제보 / 피드백",
    "brief.kicker": "PRE-RAID TACTICAL BRIEFING",
    "brief.rec_prefix": "후보 원정지: {map}",
    "brief.rec_empty": "원정지 선택 대기 (진행 의뢰 0건)",
    "brief.ai_route": "✦ AI 최적 동선 → HUD 세팅",
    "brief.reset_daily": "🔄 일퀘 리셋 ({n})",
    "brief.open_map": "지도 & 의뢰 열기",
    "brief.most_quests": "진행 의뢰 최다",
    "brief.active_quests": "진행 퀘스트 {n}건",
    "brief.shortages": "부족 품목 {n}종",
    "brief.keys_cnt": "열쇠 {n}종",
    "brief.objectives_title": "{map} · 이번 판 목표 ({n}건)",
    "brief.map_key_hint": "인게임 지도에서 ] 로 바로 표시",
    "brief.no_quests": "이 원정 맵에 활성화된 퀘스트가 없습니다.<br/>인게임 일지나 추적기에서 <kbd>F5</kbd>를 눌러 동기화하세요.",
    "brief.keys_title": "챙겨야 할 열쇠",
    "brief.no_keys": "이 맵의 현재 진행 퀘스트에 필요한 전용 열쇠가 없습니다.",
    "brief.loot_title": "우선 파밍 품목",
    "brief.no_loot": "이 맵에서 추가로 수집할 퀘스트 부족 품목이 없습니다.",
    "brief.stash_title": "창고 여유 칸 현황",
    "brief.stash_meta": "{used} / {cap}칸 사용 · 여유 {free}칸",
    "brief.open_stash": "창고 정리 열기",
    "brief.unpin": "✕ 해제",
    "brief.view_pin": "지도 핀 보기",
    "brief.tip_label": "실전 팁:",
    "brief.key_ready": "지참 확인 (휴대 {carried} · 창고 {stash})",
    "brief.key_stash": "창고에서 챙기기 (창고 {stash} · 휴대 0)",
    "brief.key_unknown": "소지 미확인",
    "brief.need_more": "부족 +{n}",
    "brief.stock_fmt": "창고 {s} · 가방 {b} / 필요 {r}",
    "brief.onboard_title": "처음 오셨나요? 30초 세팅 가이드",
    "brief.onboard_close": "가이드 닫기",
    "brief.onboard_s1_t": "1. 프로필 · 직업 · 외형 스캔",
    "brief.onboard_s1_d": "게임 내 능력/숙련/직업/외형/샤토 제작 화면에서 [ 키를 누르면 자동 동기화됩니다.",
    "brief.onboard_s2_t": "2. 아이템 DB ({n}종 등록됨)",
    "brief.onboard_s2_d": "908종 전체 카탈로그가 준비되었습니다. 한글패치(.locres)나 업데이트 파일도 언제든 연결할 수 있습니다.",
    "brief.onboard_auto": "자동 감지 · 1클릭 세팅",
    "brief.onboard_pick": "파일 선택 (.json/.zip/.locres)",
    "brief.reopen_onboard": "⚙ 초기 설정 · 한패 확인",
    "brief.onboard_s3_t": "3. 핵심 단축키 & 라디얼 휠",
    "brief.onboard_s3_d": "\\ (또는 마우스 측면) 라디얼 휠 · F4 창고 · F5 퀘스트 · F6 숨김 · [ 성장/외형 · M 지도",
    "fb.title": "버그 제보 · 기능 피드백",
    "fb.kicker": "FEEDBACK & BUG REPORT",
    "fb.subtitle": "사용 중 불편한 점, 오인식, 개선 아이디어가 있다면 이메일이나 디스코드로 보내주세요. 본 프로그램의 비개입·오프라인 원칙을 해치지 않는 선에서 다음 패치에 적극 반영하겠습니다.",
    "fb.email_label": "개발자 이메일 (1클릭 복사)",
    "fb.copy_email": "📋 이메일 주소 복사",
    "fb.open_mail": "✉ 메일 앱 열기",
    "fb.discord_label": "디스코드 (Discord DM)",
    "fb.copy_discord": "📋 디스코드 ID 복사",
    "fb.diag_label": "자동 진단 정보 (개인 창고·계정 정보 미포함)",
    "fb.copy_diag": "📋 진단 정보 복사",
    "fb.tip_capture": "💡 스크린샷 팁: 인게임 오버레이(가격·테두리)까지 캡처해 제보하려면 좌하단 [⚙ 설정]에서 '녹화·화면공유에 오버레이 표시'를 잠시 켜주세요.",
    "fb.copied_email": "이메일 주소({val})를 클립보드에 복사했습니다!",
    "fb.copied_discord": "디스코드 ID({val})를 클립보드에 복사했습니다!",
    "fb.copied_diag": "진단 정보를 클립보드에 복사했습니다!",
    "fb.close": "닫기",
    "settings.lang_section": "표시 언어 (Display Language)",
    "settings.lang_desc": "한국어 · English · 简体中文 · 日本語 즉시 전환 (웹 대시보드 + 인게임 HUD 동시 반영)",
    "qstatus.in_progress": "진행 중",
    "qstatus.pinned": "추적기 고정",
    "qstatus.satisfied": "목표 충족",
    "qstatus.ready_to_turn_in": "제출 대기",
    "qstatus.completed": "완료",
    "qstatus.reference_candidate": "참고 후보",
    "qstatus.excluded": "제외",
  },
  en: {
    "nav.briefing": "Raid Briefing",
    "nav.briefing.sub": "3-second map picker · Active quest bundle · Required keys · Priority loot",
    "nav.stash": "Stash & Looting",
    "nav.stash.sub": "Stash cleanup planner · Live F4 scroll-stitching scan · Item & gear search",
    "nav.quests": "Quests & Map",
    "nav.quests.sub": "NPC Story Chains (#1→#10) · Interactive Expedition & Dungeon Maps · 1-Click Pin Calibration",
    "nav.quests.nomap": "Quests & Goals",
    "nav.quests.nomap.sub": "Active quest progress & turn-in tracker",
    "nav.growth": "Character & Growth",
    "nav.growth.sub": "XP · Abilities · Professions · Cosmetics (Skins) · Recommended Builds",
    "nav.planner": "Mastery Planner",
    "nav.planner.sub": "Interactive 5-Branch Tile Planner · Lv.10→100 Custom Tree · Direct In-Game [ Overlay",
    "sidebar.profile_label": "Active Character Profile",
    "sidebar.delete": "Delete",
    "sidebar.hub": "Switch Game · Safety",
    "sidebar.settings": "Settings",
    "sidebar.feedback": "Report Bug / Feedback",
    "sidebar.connecting": "Connecting 127.0.0.1...",
    "sidebar.disconnected": "Disconnected",
    "sidebar.mode.integrated": "Native App",
    "sidebar.mode.api": "Local API",
    "sidebar.hint.views": "Tabs",
    "sidebar.hint.search": "Search",
    "sidebar.hint.settings": "Settings",
    "topbar.ai": "✦ AI Copilot",
    "topbar.f5": "F5 Sync Quests",
    "topbar.refresh": "Refresh",
    "brief.lang_bar_title": "Display Language",
    "brief.lang_saved": "Display language switched to {lang}.",
    "brief.feedback_btn": "🐛 Bug Report / Feedback",
    "brief.kicker": "PRE-RAID TACTICAL BRIEFING",
    "brief.rec_prefix": "Recommended Map: {map}",
    "brief.rec_empty": "Select Expedition Map (0 active quests)",
    "brief.ai_route": "✦ AI Optimal Route → Compass HUD",
    "brief.reset_daily": "🔄 Reset Dailies ({n})",
    "brief.open_map": "Open Map & Quests",
    "brief.most_quests": "Most Active Quests",
    "brief.active_quests": "{n} Active Quests",
    "brief.shortages": "{n} Needed Items",
    "brief.keys_cnt": "{n} Keys",
    "brief.objectives_title": "{map} · Raid Objectives ({n})",
    "brief.map_key_hint": "Press M or ] in-game to overlay pins",
    "brief.no_quests": "No active quests on this map.<br/>Open your in-game Journal or HUD tracker and press <kbd>F5</kbd> to sync.",
    "brief.keys_title": "Required Keys to Bring",
    "brief.no_keys": "No dedicated keys required for your active quests on this map.",
    "brief.loot_title": "Priority Loot to Collect",
    "brief.no_loot": "No remaining quest item shortages on this map.",
    "brief.stash_title": "Stash Free Space",
    "brief.stash_meta": "{used} / {cap} slots used · {free} free",
    "brief.open_stash": "Open Stash Cleanup",
    "brief.unpin": "✕ Dismiss",
    "brief.view_pin": "Show Pin",
    "brief.tip_label": "Field Tip:",
    "brief.key_ready": "Equipped (Carried {carried} · Stash {stash})",
    "brief.key_stash": "Take from Stash (Stash {stash} · Carried 0)",
    "brief.key_unknown": "Not in Stock",
    "brief.need_more": "Need +{n}",
    "brief.stock_fmt": "Stash {s} · Bag {b} / Req {r}",
    "brief.onboard_title": "First time here? 30-Second Quick Start",
    "brief.onboard_close": "Dismiss Guide",
    "brief.onboard_s1_t": "1. Scan Profile, Jobs & Skins",
    "brief.onboard_s1_d": "Press [ in-game on Abilities, Masteries, Professions, Cosmetics, or Chateau Crafting to auto-sync.",
    "brief.onboard_s2_t": "2. Item Database ({n} items ready)",
    "brief.onboard_s2_d": "Full 908-item catalog is preloaded. You can also import updated JSON or localization files anytime.",
    "brief.onboard_auto": "Auto-Detect · 1-Click Setup",
    "brief.onboard_pick": "Select File (.json/.zip/.locres)",
    "brief.reopen_onboard": "⚙ Quick Setup · Patch Info",
    "brief.onboard_s3_t": "3. Core Hotkeys & Radial Wheel",
    "brief.onboard_s3_d": "\\ (or side mouse) Radial · F4 Stash · F5 Quests · F6 Hide · [ Growth/Skins · M Map",
    "fb.title": "Bug Report & Feedback",
    "fb.kicker": "FEEDBACK & BUG REPORT",
    "fb.subtitle": "Found an OCR misread, layout issue, or have a feature suggestion? Copy the developer email or Discord ID below. All suggestions respecting our offline, zero-memory-access policy are welcome!",
    "fb.email_label": "Developer Email (1-Click Copy)",
    "fb.copy_email": "📋 Copy Email",
    "fb.open_mail": "✉ Open Mail App",
    "fb.discord_label": "Discord DM",
    "fb.copy_discord": "📋 Copy Discord ID",
    "fb.diag_label": "Diagnostic Summary (Zero personal stash/account data)",
    "fb.copy_diag": "📋 Copy Diagnostics",
    "fb.tip_capture": "💡 Screenshot Tip: To include in-game price/border overlays in screenshots or OBS, toggle ON 'Show Overlay in Recordings / Screenshots' under Settings.",
    "fb.copied_email": "Copied email ({val}) to clipboard!",
    "fb.copied_discord": "Copied Discord ID ({val}) to clipboard!",
    "fb.copied_diag": "Copied diagnostic info to clipboard!",
    "fb.close": "Close",
    "settings.lang_section": "Display Language",
    "settings.lang_desc": "Instant switch between Korean, English, Simplified Chinese, and Japanese (Web + In-Game HUD)",
    "qstatus.in_progress": "In Progress",
    "qstatus.pinned": "Pinned",
    "qstatus.satisfied": "Satisfied",
    "qstatus.ready_to_turn_in": "Ready to Turn In",
    "qstatus.completed": "Completed",
    "qstatus.reference_candidate": "Upcoming / Ref",
    "qstatus.excluded": "Excluded",
  },
  zh: {
    "nav.briefing": "出击简报",
    "nav.briefing.sub": "3秒决定出击地图 · 进行中任务汇总 · 必带钥匙 · 紧缺物资",
    "nav.stash": "仓库与搜刮",
    "nav.stash.sub": "仓库整理计算 · F4 实时滚动拼接扫描 · 物品/装备搜索",
    "nav.quests": "任务与地图",
    "nav.quests.sub": "NPC 剧情任务链 (#1→#10) · 交互式大地图与地牢多层地图 · 一键坐标校准",
    "nav.quests.nomap": "任务与目标",
    "nav.quests.nomap.sub": "进行中任务与提交目标管理",
    "nav.growth": "角色与成长",
    "nav.growth.sub": "经验 · 技能 · 双副职业 · 外观(皮肤)材料 · 推荐构筑",
    "nav.planner": "熟练度规划器",
    "nav.planner.sub": "5系方块天赋模拟加点 · Lv.10→100 自定义路线 · 游戏内 [ 悬浮窗直连",
    "sidebar.profile_label": "当前角色存档",
    "sidebar.delete": "删除",
    "sidebar.hub": "切换游戏 · 安全说明",
    "sidebar.settings": "设置",
    "sidebar.feedback": "反馈与报错",
    "sidebar.connecting": "正在连接 127.0.0.1...",
    "sidebar.disconnected": "连接断开",
    "sidebar.mode.integrated": "原生运行",
    "sidebar.mode.api": "本地 API",
    "sidebar.hint.views": "页面",
    "sidebar.hint.search": "搜索",
    "sidebar.hint.settings": "设置",
    "topbar.ai": "✦ AI 助手",
    "topbar.f5": "F5 同步任务",
    "topbar.refresh": "刷新",
    "brief.lang_bar_title": "界面语言 (Language)",
    "brief.lang_saved": "界面语言已切换为 {lang}。",
    "brief.feedback_btn": "🐛 反馈 / 报错",
    "brief.kicker": "PRE-RAID TACTICAL BRIEFING",
    "brief.rec_prefix": "推荐出击地图：{map}",
    "brief.rec_empty": "等待选择地图（当前 0 个进行中任务）",
    "brief.ai_route": "✦ AI 最优路线 → 同步至指南针",
    "brief.reset_daily": "🔄 重置日常 ({n})",
    "brief.open_map": "打开地图与任务",
    "brief.most_quests": "当前任务最多",
    "brief.active_quests": "进行中任务 {n}项",
    "brief.shortages": "紧缺物品 {n}种",
    "brief.keys_cnt": "钥匙 {n}种",
    "brief.objectives_title": "{map} · 本局目标 ({n}项)",
    "brief.map_key_hint": "游戏内按 M 或 ] 直接显示标记",
    "brief.no_quests": "该地图暂无进行中的任务。<br/>请在游戏内任务日志或追踪界面按 <kbd>F5</kbd> 同步。",
    "brief.keys_title": "本局需携带钥匙",
    "brief.no_keys": "该地图当前进行中的任务无需专用钥匙。",
    "brief.loot_title": "优先搜刮物品",
    "brief.no_loot": "该地图暂无其他紧缺的任务物品。",
    "brief.stash_title": "仓库空间状态",
    "brief.stash_meta": "已用 {used} / {cap} 格 · 剩余 {free} 格",
    "brief.open_stash": "打开仓库整理",
    "brief.unpin": "✕ 取消",
    "brief.view_pin": "查看地图点位",
    "brief.tip_label": "实战提示：",
    "brief.key_ready": "已携带（随身 {carried} · 仓库 {stash}）",
    "brief.key_stash": "请从仓库取出（仓库 {stash} · 随身 0）",
    "brief.key_unknown": "库存未确认",
    "brief.need_more": "还缺 +{n}",
    "brief.stock_fmt": "仓库 {s} · 背包 {b} / 需要 {r}",
    "brief.onboard_title": "初次使用？30秒快速上手指南",
    "brief.onboard_close": "关闭引导",
    "brief.onboard_s1_t": "1. 扫描角色、职业与外观",
    "brief.onboard_s1_d": "在游戏内能力/熟练度/职业/外观/城堡制作界面按 [ 键即可自动识别同步。",
    "brief.onboard_s2_t": "2. 物品数据库（已内置 {n} 种）",
    "brief.onboard_s2_d": "已内置 908 种完整物品库，也可随时导入更新文件或本地化补丁。",
    "brief.onboard_auto": "自动检测 · 一键配置",
    "brief.onboard_pick": "选择文件 (.json/.zip/.locres)",
    "brief.reopen_onboard": "⚙ 初始设置 · 补丁状态",
    "brief.onboard_s3_t": "3. 核心快捷键与轮盘",
    "brief.onboard_s3_d": "\\ (或鼠标侧键) 快捷轮盘 · F4 仓库 · F5 任务 · F6 隐藏 · [ 成长/外观 · M 地图",
    "fb.title": "问题反馈与功能建议",
    "fb.kicker": "FEEDBACK & BUG REPORT",
    "fb.subtitle": "如遇到识别异常、界面显示问题或有功能建议，欢迎通过邮箱或 Discord 联系开发者。只要不违背离线无内存侵入原则，都会在后续版本中积极更新！",
    "fb.email_label": "开发者邮箱（一键复制）",
    "fb.copy_email": "📋 复制邮箱地址",
    "fb.open_mail": "✉ 打开邮件客户端",
    "fb.discord_label": "Discord 私信",
    "fb.copy_discord": "📋 复制 Discord ID",
    "fb.diag_label": "环境诊断信息（不含任何个人仓库/账号隐私）",
    "fb.copy_diag": "📋 复制诊断信息",
    "fb.tip_capture": "💡 截图提示：如需连同游戏内价格/边框悬浮窗一起截图或录屏，请在左下角 [⚙ 设置] 中临时开启“在录屏/截图中显示悬浮窗”。",
    "fb.copied_email": "已复制邮箱地址（{val}）到剪贴板！",
    "fb.copied_discord": "已复制 Discord ID（{val}）到剪贴板！",
    "fb.copied_diag": "已复制诊断信息到剪贴板！",
    "fb.close": "关闭",
    "settings.lang_section": "界面语言 (Display Language)",
    "settings.lang_desc": "一键切换韩语 / 英语 / 简体中文 / 日语（网页仪表盘 + 游戏内 HUD 同步生效）",
    "qstatus.in_progress": "进行中",
    "qstatus.pinned": "追踪置顶",
    "qstatus.satisfied": "数量已满",
    "qstatus.ready_to_turn_in": "可提交",
    "qstatus.completed": "已完成",
    "qstatus.reference_candidate": "后续任务",
    "qstatus.excluded": "已忽略",
  },
  ja: {
    "nav.briefing": "出撃ブリーフィング",
    "nav.briefing.sub": "出撃マップを3秒判断 · 進行中クエスト · 必須鍵 · 優先回収品",
    "nav.stash": "倉庫 & ルート",
    "nav.stash.sub": "倉庫整理計算 · F4スクロール連結スキャン · アイテム・装備検索",
    "nav.quests": "クエスト & 地図",
    "nav.quests.sub": "NPCストーリー連鎖 (#1→#10) · 遠征/ダンジョン階層地図 · ピン補正",
    "nav.quests.nomap": "クエスト · 目標",
    "nav.quests.nomap.sub": "進行中クエスト・納品目標の管理",
    "nav.growth": "キャラ & 成長",
    "nav.growth.sub": "経験値 · アビリティ · 2職業 · 外見(スキン)素材 · おすすめビルド",
    "nav.planner": "熟練プランナー",
    "nav.planner.sub": "5系統スキルタイル仮想配分 · Lv.10→100 カスタムツリー · ゲーム内 [ HUD直結",
    "sidebar.profile_label": "使用中のキャラプロフィール",
    "sidebar.delete": "削除",
    "sidebar.hub": "ゲーム切替 · 安全案内",
    "sidebar.settings": "設定",
    "sidebar.feedback": "バグ報告・要望",
    "sidebar.connecting": "127.0.0.1 接続中...",
    "sidebar.disconnected": "切断されました",
    "sidebar.mode.integrated": "ネイティブ",
    "sidebar.mode.api": "ローカルAPI",
    "sidebar.hint.views": "画面",
    "sidebar.hint.search": "検索",
    "sidebar.hint.settings": "設定",
    "topbar.ai": "✦ AIコマンド",
    "topbar.f5": "F5 クエスト同期",
    "topbar.refresh": "更新",
    "brief.lang_bar_title": "表示言語 (Language)",
    "brief.lang_saved": "表示言語を {lang} に切り替えました。",
    "brief.feedback_btn": "🐛 バグ報告 / 要望",
    "brief.kicker": "PRE-RAID TACTICAL BRIEFING",
    "brief.rec_prefix": "おすすめ遠征マップ: {map}",
    "brief.rec_empty": "遠征マップ選択待ち（進行中クエスト 0件）",
    "brief.ai_route": "✦ AI最短ルート → コンパスHUD設定",
    "brief.reset_daily": "🔄 デイリーリセット ({n})",
    "brief.open_map": "地図 & クエストを開く",
    "brief.most_quests": "進行クエスト最多",
    "brief.active_quests": "進行中 {n}件",
    "brief.shortages": "不足アイテム {n}種",
    "brief.keys_cnt": "鍵 {n}種",
    "brief.objectives_title": "{map} · 今回の目標 ({n}件)",
    "brief.map_key_hint": "ゲーム内マップで M または ] キーで自動表示",
    "brief.no_quests": "このマップに進行中のクエストがありません。<br/>ゲーム内の日誌または右トラッカーで <kbd>F5</kbd> を押して同期してください。",
    "brief.keys_title": "持参すべき鍵",
    "brief.no_keys": "このマップの進行中クエストに必要な専用鍵はありません。",
    "brief.loot_title": "優先回収アイテム",
    "brief.no_loot": "このマップで追加収集が必要なクエスト不足品はありません。",
    "brief.stash_title": "倉庫の空きスロット状況",
    "brief.stash_meta": "{used} / {cap} マス使用 · 空き {free} マス",
    "brief.open_stash": "倉庫整理を開く",
    "brief.unpin": "✕ 解除",
    "brief.view_pin": "地図ピン表示",
    "brief.tip_label": "攻略ヒント:",
    "brief.key_ready": "携帯OK（所持 {carried} · 倉庫 {stash}）",
    "brief.key_stash": "倉庫から持ち出す（倉庫 {stash} · 所持 0）",
    "brief.key_unknown": "所持未確認",
    "brief.need_more": "不足 +{n}",
    "brief.stock_fmt": "倉庫 {s} · バッグ {b} / 必要 {r}",
    "brief.onboard_title": "初めての方へ · 30秒クイックスタート",
    "brief.onboard_close": "ガイドを閉じる",
    "brief.onboard_s1_t": "1. プロフィール・職業・外見スキャン",
    "brief.onboard_s1_d": "ゲーム内の能力・熟練・職業・外見・シャトー製作画面で [ キーを押すと自動同期されます。",
    "brief.onboard_s2_t": "2. アイテムDB（全 {n} 種収録済）",
    "brief.onboard_s2_d": "全908種カタログを内蔵済みです。更新JSONやローカライズファイルもいつでも追加できます。",
    "brief.onboard_auto": "自動検出 · ワンクリック設定",
    "brief.onboard_pick": "ファイル選択 (.json/.zip/.locres)",
    "brief.reopen_onboard": "⚙ 初期設定 · パッチ確認",
    "brief.onboard_s3_t": "3. 主要ショートカット & ラジアルホイール",
    "brief.onboard_s3_d": "\\ (またはサイドボタン) ホイール · F4 倉庫 · F5 クエスト · F6 非表示 · [ 成長/外見 · M 地図",
    "fb.title": "バグ報告・機能リクエスト",
    "fb.kicker": "FEEDBACK & BUG REPORT",
    "fb.subtitle": "誤認識や不具合、改善アイデアがあればメールまたはDiscordまでお送りください。オフライン・メモリ非干渉の方針を保ちつつ次回パッチに反映します。",
    "fb.email_label": "開発者メールアドレス（ワンクリックコピー）",
    "fb.copy_email": "📋 メールアドレスをコピー",
    "fb.open_mail": "✉ メールアプリを開く",
    "fb.discord_label": "Discord DM",
    "fb.copy_discord": "📋 Discord IDをコピー",
    "fb.diag_label": "診断情報（個人の倉庫・アカウント情報は一切含まれません）",
    "fb.copy_diag": "📋 診断情報をコピー",
    "fb.tip_capture": "💡 スクショのコツ：ゲーム内の価格・枠オーバーレイを含めて撮影したい場合は、左下の [⚙ 設定] で「録画・画面共有にオーバーレイを表示」をONにしてください。",
    "fb.copied_email": "メールアドレス（{val}）をコピーしました！",
    "fb.copied_discord": "Discord ID（{val}）をコピーしました！",
    "fb.copied_diag": "診断情報をコピーしました！",
    "fb.close": "閉じる",
    "settings.lang_section": "表示言語 (Display Language)",
    "settings.lang_desc": "韓国語 / English / 简体中文 / 日本語を即時切替（Webダッシュボード + ゲーム内HUD連動）",
    "qstatus.in_progress": "進行中",
    "qstatus.pinned": "トラッカー固定",
    "qstatus.satisfied": "必要数達成",
    "qstatus.ready_to_turn_in": "納品待ち",
    "qstatus.completed": "完了",
    "qstatus.reference_candidate": "今後の候補",
    "qstatus.excluded": "除外",
  },
};

export function t(key, vars = null) {
  const table = DICT[currentLang] || DICT.ko;
  let str = table[key] ?? DICT.ko[key] ?? key;
  if (vars && typeof vars === "object") {
    for (const [k, v] of Object.entries(vars)) {
      str = str.replaceAll(`{${k}}`, String(v ?? ""));
    }
  }
  return str;
}

export function langDisplayName(code) {
  const found = SUPPORTED_LANGS.find((x) => x.code === normalizeLang(code));
  return found ? found.native : "한국어";
}

export function localizedMapName(mapId, nameKo, nameEn) {
  const mapNames = {
    jacques_bridge: { ko: "자크 다리", en: "Jacques Bridge", zh: "雅克桥 (Jacques Bridge)", ja: "ジャック橋 (Jacques Bridge)" },
    sarlat_farm: { ko: "사를라 농장", en: "Sarlat Farm", zh: "萨拉农场 (Sarlat Farm)", ja: "サルラ農場 (Sarlat Farm)" },
    sombre_forest: { ko: "어두운 숲", en: "Sombre Forest", zh: "阴郁森林 (Sombre Forest)", ja: "暗黒の森 (Sombre Forest)" },
  };
  const entry = mapNames[mapId];
  if (entry && entry[currentLang]) return entry[currentLang];
  if (currentLang === "ko") return nameKo || nameEn || mapId;
  return nameEn || nameKo || mapId;
}

export function localizedItemName(item) {
  if (!item) return "";
  const ko = item.name_ko || item.ko || "";
  const en = item.name_en || item.en || "";
  if (currentLang === "ko") return ko || en;
  return en || ko;
}

export function localizedQuestStatusOptions() {
  return [
    ["in_progress", t("qstatus.in_progress")],
    ["pinned", t("qstatus.pinned")],
    ["satisfied", t("qstatus.satisfied")],
    ["ready_to_turn_in", t("qstatus.ready_to_turn_in")],
    ["completed", t("qstatus.completed")],
    ["reference_candidate", t("qstatus.reference_candidate")],
    ["excluded", t("qstatus.excluded")],
  ];
}

// Comprehensive phrase translation table for seamless full-UI localization across all subviews
// (stash_view, quests_map_view, growth_view, mastery_planner_ui, settings_drawer, ai_command_modal, hub, item_locations_ui)
const PHRASE_MAP = [
  // [Korean, English, Simplified Chinese, Japanese]
  ["인게임 오버레이 설정", "In-Game Overlay Settings", "游戏内悬浮窗设置", "ゲーム内オーバーレイ設定"],
  ["오버레이 허용 팩", "Overlay Allowed", "允许悬浮窗", "オーバーレイ許可"],
  ["보조 모니터 전용 팩", "2nd-Screen Only", "仅限副屏模式", "サブモニター専用"],
  ["오버레이 설정 저장", "Save Overlay Settings", "保存悬浮窗设置", "オーバーレイ設定を保存"],
  ["설정 저장", "Save Settings", "保存设置", "設定を保存"],
  ["녹화·화면공유(OBS/Windows 녹화)에 오버레이 표시", "Show Overlay in Recordings / Screenshots (OBS/Capture)", "在录屏/截图(OBS)中显示悬浮窗", "録画・画面共有(OBS/スクショ)にオーバーレイを表示"],
  ["내 직업 제작 재료 자동 보호", "Auto-Protect Equipped Profession Materials", "自动保护当前副职业制作材料", "装備中の職業クラフト素材を自動保護"],
  ["인게임 지도(M) 열 때 지도 오버레이 자동 표시", "Auto-Show Map Overlay when Opening Map (M)", "打开游戏地图(M)时自动显示标记悬浮窗", "ゲーム内地図(M)を開いた時にピンを自動表示"],
  ["상단 방향 HUD (나침반) 오버레이", "Top Compass HUD Overlay (60fps)", "顶部指南针方向 HUD（60fps）", "上部コンパスHUDオーバーレイ（60fps）"],
  ["창고 여유 칸 현황", "Stash Free Space", "仓库空间状态", "倉庫の空き状況"],
  ["창고 정리 열기", "Open Stash Cleanup", "打开仓库整理", "倉庫整理を開く"],
  ["창고 정리 · 칸수 계산", "Stash Cleanup & Slot Calculator", "仓库整理与格数计算", "倉庫整理・スロット計算"],
  ["창고 정리 추천", "Stash Cleanup Recommendations", "仓库整理建议", "倉庫整理おすすめ"],
  ["창고 미러 보드", "Stash Mirror Board", "仓库镜像面板", "倉庫ミラーボード"],
  ["실시간 스캔", "Live Scan", "实时扫描", "リアルタイムスキャン"],
  ["귀환 정산", "Post-Raid Triage", "撤离结算", "帰還精算"],
  ["출격 일지", "Raid Log", "出击记录", "出撃ログ"],
  ["전체 품목", "All Items", "全部物品", "全アイテム"],
  ["필수·부족", "Needed / Shortage", "任务紧缺", "必須・不足"],
  ["장비·제작법", "Gear & Recipes", "装备与配方", "装備・レシピ"],
  ["고가 품목", "High Value", "高价值物品", "高額アイテム"],
  ["보호·잠금", "Protected / Locked", "已锁定保护", "保護・ロック"],
  ["창고 보유", "In Stash", "仓库持有", "倉庫所持"],
  ["스토리 체인", "Story Chains", "剧情任务链", "ストーリー連鎖"],
  ["진행 중만", "Active Only", "仅进行中", "進行中のみ"],
  ["전체 (일간/주간 포함)", "All (incl. Dailies/Weeklies)", "全部（含日常/周常）", "すべて（デイリー/週間含む）"],
  ["완료·선행 퀘스트 펼치기", "Show Completed / Passed Quests", "展开已完成/前置任务", "完了・前提クエストを表示"],
  ["+ 영구 북마크", "+ Permanent Bookmark", "+ 永久书签", "+ 永久ブックマーク"],
  ["핀 위치 보정", "Calibrate Pin", "校准坐标", "ピン位置補正"],
  ["기본 좌표 복원", "Reset Coordinates", "恢复默认坐标", "初期座標に戻す"],
  ["지상 지도", "Surface Map", "地面地图", "地上マップ"],
  ["던전 지하 지도", "Dungeon Floors", "地牢多层地图", "ダンジョン階層図"],
  ["최단 동선 계산", "Calculate Shortest Route", "计算最短路线", "最短ルート計算"],
  ["경험치 · 프레스티지 현황", "XP & Prestige Status", "经验与声望状态", "経験値・プレステージ状況"],
  ["내 직업 (2슬롯 · 채집 + 제작) & 재료 연동", "My Professions (2 Slots: Gather + Craft) & Materials", "我的副职业（2槽：采集+制作）与材料联动", "マイ職業（2枠：採集＋製作）＆素材連動"],
  ["외형(스킨) 재료 추적기 · 도안 발견 & 레벨업 예정", "Cosmetic (Skin) Material Tracker · Discovered & Upcoming", "外观（皮肤）材料追踪 · 已发现图纸与升级解锁", "外見（スキン）素材トラッカー · 図面発見＆レベル解放"],
  ["2직업 동시 저장", "Save 2 Professions", "保存双职业", "2職業を同時保存"],
  ["🎯 목표 트리 계획 (좌클릭 +1 / 우클릭 −1)", "🎯 Plan Target Tree (L-Click +1 / R-Click −1)", "🎯 规划目标加点（左键+1 / 右键−1）", "🎯 目標ツリー計画（左+1 / 右−1）"],
  ["🎮 타일에서 보유 스킬 +/− 찍기 →", "🎮 Adjust Owned Skills (+/−) on Tiles →", "🎮 在方格中逐点增减已有技能 →", "🎮 タイルで所持スキルを+/−調整 →"],
  ["📥 인게임 스캔 스킬 불러오기", "📥 Load Scanned Skills", "📥 载入已扫描技能", "📥 スキャン済みスキルを読込"],
  ["숙련 플래너", "Mastery Planner", "熟练度规划器", "熟練プランナー"],
  ["빌드 저장", "Save Build", "保存构筑", "ビルド保存"],
  ["초기화", "Reset", "重置", "リセット"],
  ["적용", "Apply", "应用", "適用"],
  ["저장", "Save", "保存", "保存"],
  ["취소", "Cancel", "取消", "キャンセル"],
  ["닫기", "Close", "关闭", "閉じる"],
  ["삭제", "Delete", "删除", "削除"],
  ["새로고침", "Refresh", "刷新", "更新"],
  ["되돌리기", "Undo", "撤销", "元に戻す"],
  ["자크 다리", "Jacques Bridge", "雅克桥", "ジャック橋"],
  ["사를라 농장", "Sarlat Farm", "萨拉农场", "サルラ農場"],
  ["어두운 숲", "Sombre Forest", "阴郁森林", "暗黒の森"],
  ["필수 획득", "Must Loot", "必拿", "必須確保"],
  ["확인 필요", "Verify", "需确认", "要確認"],
  ["보관 권장", "Keep", "建议保留", "保管推奨"],
  ["판매 추천", "Safe to Sell", "建议出售", "売却候補"],
  ["고가", "High Value", "高价", "高額"],
  ["일반", "General", "普通", "一般"],
  ["진행 중", "In Progress", "进行中", "進行中"],
  ["완료", "Completed", "已完成", "完了"],
  ["참고 후보", "Upcoming", "后续参考", "今後候補"],
  ["제외", "Excluded", "忽略", "除外"],
  ["환경 자가진단", "Environment Preflight", "运行环境自检", "環境セルフチェック"],
  ["한글패치 번역 이력", "Localization Patch History", "本地化补丁记录", "翻訳パッチ履歴"],
  ["개인 데이터 백업 · 복원", "Personal Data Backup & Restore", "个人数据备份与恢复", "個人データバックアップ・復元"],
  ["데이터 백업 내보내기", "Export Backup", "导出备份", "バックアップ出力"],
  ["백업 가져오기", "Import Backup", "导入备份", "バックアップ復元"],
  ["개발자 모드", "Developer Mode", "开发者模式", "開発者モード"],
  ["레이아웃 초기화", "Reset Layouts", "重置布局", "レイアウト初期化"],
  ["저부하 갱신 & DB 최신화", "Low-Load Sync & DB Refresh", "低负载同步并更新数据库", "低負荷更新＆DB最新化"],
  ["MetaForge 커뮤니티 고신뢰 합의 분석 & 로컬 DB 최신화", "MetaForge Community Build Consensus & Local DB Sync", "MetaForge 社区高可信构筑共识与本地库同步", "MetaForge コミュニティ合意分析＆ローカルDB更新"],
  ["기교", "Cunning", "巧技", "技巧"],
  ["신체", "Physiology", "体格", "身体"],
  ["생존", "Survival", "生存", "生存"],
  ["근접 전투", "Arms", "近战", "近接戦闘"],
  ["총기술", "Martial", "枪械", "銃術"],
  ["창고", "Stash", "仓库", "倉庫"],
  ["가방", "Bag", "背包", "バッグ"],
  ["금고", "Safe Pocket", "安全箱", "金庫"],
  ["열쇠", "Keys", "钥匙", "鍵"],
  ["탈출구", "Extract", "撤离点", "脱出口"],
  ["잠금문", "Locked Door", "上锁门", "施錠扉"],
  ["채집 노드", "Gathering", "采集点", "採集ノード"],
  ["아이템", "Item", "物品", "アイテム"],
  ["수량", "Qty", "数量", "数量"],
  ["단가", "Price", "单价", "単価"],
  ["스택", "Stack", "堆叠", "スタック"],
  ["등급", "Tier", "评级", "ティア"],
  ["분류", "Category", "分类", "カテゴリ"],
  ["검색", "Search", "搜索", "検索"],
  ["설정", "Settings", "设置", "設定"],
  ["프로필", "Profile", "存档", "プロフィール"],
  ["레벨", "Level", "等级", "レベル"],
  ["프레스티지", "Prestige", "声望", "プレステージ"],
  ["직업", "Profession", "职业", "職業"],
  ["외형", "Cosmetics", "外观", "外見"],
  ["스킨", "Skins", "皮肤", "スキン"],
  ["퀘스트", "Quest", "任务", "クエスト"],
  ["지도", "Map", "地图", "地図"],
  ["북마크", "Bookmark", "书签", "ブックマーク"],
  ["상단 나침반 표시 필터", "Top Compass Filter", "顶部罗盘显示筛选", "上部コンパス表示フィルター"],
  ["인게임 4단계 순환", "4-mode in-game cycle", "游戏内4模式切换", "インゲーム4段階切替"],
  ["내 핑만 (기본 · 임시 핑 · 영구 북마크만 깔끔하게 표시)", "My Pings Only (Default · Clean temporary pins & bookmarks)", "仅我的标记 (默认 · 仅显示临时与永久标记)", "マイピンのみ (既定 · 一時ピン・永続ブックマークのみ)"],
  ["스토리 퀘스트만 (초록 Q!)", "Story Quests Only (Green Q!)", "仅主线任务 (绿色 Q!)", "ストーリークエストのみ (緑 Q!)"],
  ["일일 · 주간 · 반복 퀘스트만 (파랑)", "Daily / Weekly / Repeatable Only (Blue)", "仅日常 / 周常 / 重复任务 (蓝色)", "デイリー・週間・反復クエストのみ (青)"],
  ["전체 2단 분리 (1단 핑/스토리 · 2단 일퀘/주간)", "All 2-Row Split (Row 1 Pings/Story · Row 2 Daily)", "全部双行分层 (上行标记/主线 · 下行日常/周常)", "全体2段分離 (1段ピン/ストーリー・2段デイリー)"],
  ["사용자 직접 조합 (아래 체크박스 선택)", "Custom Mix (Select checkboxes below)", "自定义组合 (勾选下方项目)", "カスタム組合せ (下のチェックを選択)"],
  ["2종 이상 켜면 상단 나침반이 자동으로 2단 레인으로 분리되어 겹침 없이 표시됩니다.", "Enabling 2+ types automatically splits the top compass into 2 non-overlapping lanes.", "勾选2项及以上时，顶部罗盘会自动分为上下双行避免重叠。", "2種類以上オンにすると上部コンパスが自動で2段レーンに分離表示されます。"],
  ["일일 · 주간 · 반복 퀘스트", "Daily / Weekly / Repeatable", "日常 · 周常 · 重复任务", "デイリー・週間・反復"],
  ["스토리 퀘스트", "Story Quests", "主线任务", "ストーリークエスト"],
  ["내 핑", "My Pings", "我的标记", "マイピン"],
];

// Sort longest Korean phrase first so longer compounds match before short tokens
const SORTED_PHRASES = [...PHRASE_MAP].sort((a, b) => b[0].length - a[0].length);

const LANG_COL = { ko: 0, en: 1, zh: 2, ja: 3 };

function translateTextChunk(text, col) {
  if (!text || col === 0) return text;
  // Skip pure ASCII strings fast
  if (!/[\uAC00-\uD7A3]/.test(text)) return text;
  let out = text;
  for (let i = 0; i < SORTED_PHRASES.length; i++) {
    const row = SORTED_PHRASES[i];
    if (out.includes(row[0])) {
      out = out.replaceAll(row[0], row[col]);
    }
  }
  return out;
}

const BADGE_I18N = {
  quest_essential: { ko: "Q!", en: "Q!", zh: "Q!", ja: "Q!" },
  "Q!": { ko: "Q!", en: "Q!", zh: "Q!", ja: "Q!" },
  quest_uncertain: { ko: "Q?", en: "Q?", zh: "Q?", ja: "Q?" },
  "Q?": { ko: "Q?", en: "Q?", zh: "Q?", ja: "Q?" },
  quest_ready: { ko: "제출", en: "OK", zh: "交", ja: "済" },
  "제출": { ko: "제출", en: "OK", zh: "交", ja: "済" },
  protected: { ko: "보", en: "LK", zh: "保", ja: "保" },
  "보": { ko: "보", en: "LK", zh: "保", ja: "保" },
  future_quest: { ko: "미", en: "F", zh: "后", ja: "後" },
  "미": { ko: "미", en: "F", zh: "后", ja: "後" },
  valuable: { ko: "₩", en: "$", zh: "¥", ja: "¥" },
  "₩": { ko: "₩", en: "$", zh: "¥", ja: "¥" },
  cosmetic: { ko: "스", en: "S", zh: "皮", ja: "外" },
  "스": { ko: "스", en: "S", zh: "皮", ja: "外" },
  profession: { ko: "직", en: "P", zh: "职", ja: "職" },
  "직": { ko: "직", en: "P", zh: "职", ja: "職" },
};

export function localizedBadge(tierOrBadge, lang = currentLang) {
  const raw = String(tierOrBadge || "").trim();
  if (!raw || raw === "neutral" || raw === "일반" || raw === "none") return "";
  const l = normalizeLang(lang);
  const entry = BADGE_I18N[raw];
  return entry ? entry[l] || raw : raw;
}

export function formatCurrencyLang(formattedText, lang = currentLang) {
  const s = String(formattedText ?? "");
  const l = normalizeLang(lang);
  if (l === "ko" || !s.includes("동")) return s;
  const sym = l === "en" ? "c" : l === "zh" ? "铜" : "銅";
  return s.replace(/(\d)동\b/g, `$1${sym}`).replace(/(\d)동(?![가-힣])/g, `$1${sym}`);
}

export function translateDomTree(rootEl, lang = currentLang) {
  const col = LANG_COL[normalizeLang(lang)] ?? 0;
  if (!rootEl || col === 0) return;
  try {
    const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const parent = node.parentElement;
      if (parent && (parent.tagName === "SCRIPT" || parent.tagName === "STYLE" || parent.dataset?.noI18n === "1")) {
        continue;
      }
      const orig = node.nodeValue;
      if (orig && /[\uAC00-\uD7A3]/.test(orig)) {
        const next = translateTextChunk(orig, col);
        if (next !== orig) node.nodeValue = next;
      }
    }
    rootEl.querySelectorAll("[placeholder], [title]").forEach((el) => {
      if (el.dataset?.noI18n === "1") return;
      const ph = el.getAttribute("placeholder");
      if (ph && /[\uAC00-\uD7A3]/.test(ph)) el.setAttribute("placeholder", translateTextChunk(ph, col));
      const tt = el.getAttribute("title");
      if (tt && /[\uAC00-\uD7A3]/.test(tt)) el.setAttribute("title", translateTextChunk(tt, col));
    });
  } catch (_) {}
}
