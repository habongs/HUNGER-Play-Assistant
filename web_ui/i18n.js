// Zero-dependency 4-Language i18n Engine (KO / EN / ZH-CN / JA) for Play Assistant (`v4.8.32`).
// Supports both explicit `t(key, vars)` lookups (backed by `ui_messages.json`) and fast post-render DOM translation.
import { UI_MESSAGES } from "./ui_messages.js";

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

for (const [msgKey, entry] of Object.entries(UI_MESSAGES || {})) {
  if (!entry || typeof entry !== "object") continue;
  for (const code of ["ko", "en", "zh", "ja"]) {
    if (typeof entry[code] === "string" && entry[code].length > 0) {
      DICT[code][msgKey] = entry[code];
    }
  }
}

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

export function localizedMapName(mapId, nameKo, nameEn, lang = currentLang) {
  const l = normalizeLang(lang);
  const mapNames = {
    jacques_bridge: { ko: "자크 다리", en: "Jacques Bridge", zh: "雅克桥", ja: "ジャック橋" },
    sarlat_farm: { ko: "사를라 농장", en: "Sarlat Farm", zh: "萨尔拉农场", ja: "サルラ農場" },
    sombre_forest: { ko: "어두운 숲", en: "Sombre Forest", zh: "幽暗森林", ja: "ソンブルの森" },
  };
  const entry = mapNames[mapId];
  if (entry && entry[l]) return entry[l];
  if (l === "ko") return nameKo || nameEn || mapId;
  if (nameKo && !/[\uAC00-\uD7A3]/.test(String(nameKo))) return nameKo;
  return nameEn || nameKo || mapId;
}

function cleanNonBlank(val) {
  const s = String(val ?? "").trim();
  return s.length > 0 ? s : "";
}

export function localizedItemName(item, lang = currentLang) {
  if (!item) return "";
  const l = normalizeLang(lang);
  const ko = cleanNonBlank(item.name_ko) || cleanNonBlank(item.ko);
  const en = cleanNonBlank(item.name_en) || cleanNonBlank(item.en);
  const zh = cleanNonBlank(item.name_zh) || cleanNonBlank(item.zh);
  const ja = cleanNonBlank(item.name_ja) || cleanNonBlank(item.ja);
  const rawName = cleanNonBlank(item.name);
  const direct = rawName && !/[\uAC00-\uD7A3]/.test(rawName) ? rawName : "";
  const fallbackId = cleanNonBlank(item.item_id) || cleanNonBlank(item.id);
  if (l === "ko") return ko || rawName || en || fallbackId;
  if (l === "zh") return zh || direct || en || ko || fallbackId;
  if (l === "ja") return ja || direct || en || ko || fallbackId;
  return en || direct || ko || fallbackId;
}

export function pickLangField(obj, base, lang = currentLang) {
  if (!obj || typeof obj !== "object") return "";
  const l = normalizeLang(lang);
  const direct = obj[base];
  if (l === "ko") {
    return obj[`${base}_ko`] || obj[`${base}_ko_patch`] || direct || obj[`${base}_en`] || "";
  }
  const target = obj[`${base}_${l}`];
  if (target) return target;
  if (direct && !/[\uAC00-\uD7A3]/.test(String(direct))) return direct;
  return obj[`${base}_en`] || direct || obj[`${base}_ko`] || "";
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
  ["추천 동선 · 예상 거리", "Recommended Route · Est. Distance", "推荐路线 · 预估距离", "推奨ルート・予想距離"],
  ["추천 탈출구:", "Recommended Extract:", "推荐撤离点:", "推奨脱出地点:"],
  ["기록 매입가", "Recorded Quote", "实录收购价", "記録買取価"],
  ["평판 기준 예상가", "Rep. Est. Payout", "声望基准预估价", "評判基準予想価"],
  ["평판 예상가", "Rep. Estimate", "声望预估价", "評判予想価"],
  ["기본 기준가", "Catalog Base", "基础原价", "基本基準価"],
  ["기본 원가", "Catalog Base", "基础原价", "基本原価"],
  ["주기 변동폭", "Cycle Range", "周期波动范围", "周期変動幅"],
  ["보스런 설정 저장됨", "Boss Run setting saved", "头目速刷设置已保存", "ボス周回設定を保存しました"],
  ["저장 여부를 확인할 수 없습니다", "Could not verify save status", "无法确认保存状态", "保存状態を確認できません"],
  ["타일 다시 불러오기", "Retry Floor Tiles", "重新加载地牢瓦片", "地下タイルを再読込"],
  ["지도로 바로 이동", "Jump to Map", "跳转至地图", "地図へ移動"],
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
  ["보스런 (보스 스폰)", "Boss Run (Boss Spawns)", "Boss速刷 (Boss刷新点)", "ボス周回 (ボス出現地点)"],
  ["지하 보스 스폰", "Dungeon Boss Spawn", "地下Boss刷新点", "地下ボス出現地点"],
  ["보스 스폰", "Boss Spawns", "Boss刷新点", "ボス出現地点"],
  ["보스런", "Boss Run", "Boss速刷", "ボス周回"],
  ["탈출구·스폰", "Extracts & Spawns", "撤离点与出生点", "脱出口・スポーン"],
  ["시작 스폰", "Player Spawns", "出生点", "開始スポーン"],
  ["열쇠·잠금·금고", "Keys, Locks & Vaults", "钥匙·上锁·保险箱", "鍵・施錠・金庫"],
  ["열쇠 금고·무기고", "Key Vaults & Armories", "钥匙保险箱·军械库", "鍵付き金庫・武器庫"],
  ["바닥 도안·전리품", "World Loose Loot & Recipes", "地面图纸与散落战利品", "床置き図面・戦利品"],
  ["위험 함정", "Hazard Traps", "危险陷阱", "危険罠"],
  ["파괴 지름길·모닥불", "Breakables & Campfires", "可破坏捷径与篝火", "破壊ショートカット・焚き火"],
  ["파괴 지름길", "Breakable Shortcuts", "可破坏捷径", "破壊ショートカット"],
  ["모닥불", "Campfires", "篝火", "焚き火"],
  ["특수·퀘스트", "Special & Quests", "特殊与任务点", "特殊・クエスト"],
  ["던전 상자", "Dungeon Chests", "地下城宝箱", "ダンジョン宝箱"],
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
  // Trader Reputation & Economy (`v4.8.28`)
  ["⚖ 상인 평판 매입가 연동", "⚖ Trader Reputation Sell-Price Sync", "⚖ 商人声望收购价联动", "⚖ 商人評判買取価格連動"],
  ["평판 I~V단계(+0~+20%)가 인게임 호버·가방 교체·귀환 정산·창고 정리에 자동 반영됩니다", "Ranks I–V (+0–+20%) auto-update in-game hover cards, bag swap, triage & stash cleanup", "声望 I~V 级 (+0~+20%) 自动同步至游戏内悬浮卡、背包替换、撤离结算与仓库整理", "評判 I〜V段階 (+0〜+20%) がゲーム内ホバー・バッグ入替・帰還精算・倉庫整理に自動反映されます"],
  ["I단계 기본 (+0%)", "Rank I Base (+0%)", "I级 基础 (+0%)", "I段階 基本 (+0%)"],
  ["기준: 자동 최고가", "Base: Auto Best", "基准: 自动最高价", "基準: 自動最高値"],
  ["기준: ", "Base: ", "基准: ", "基準: "],
  ["아이템 판매가 계산 시 기준으로 삼을 상인", "Reference trader used when computing item sell value", "计算物品出售价值时参考的基准商人", "売却価格計算の基準にする商人"],
  ["샤토 상인 평판별 예상 매입가 (80%~120% 변동폭)", "Chateau Trader Reputation Payouts (80%–120% Cycle Roll)", "庄园商人声望预计收购价（80%~120%周期浮动）", "シャトー商人評判別の予想買取価格（80%〜120%周期変動）"],
  ["평판 I~V단계마다 +5%씩 매입가가 오르며, 상인 갱신 주기마다 80%~120% 주사위 배율이 곱해집니다.", "Each Reputation Rank (I–V) adds +5% sell value, multiplied by an 80%–120% vendor cycle roll.", "声望每升一级（I~V）收购价 +5%，每次商人刷新周期还会乘以 80%~120% 随机倍率。", "評判 I〜V段階ごとに買取価格が+5%上昇し、商人更新周期ごとに80%〜120%のランダム倍率が掛かります。"],
  ["원가 ", "Base ", "原价 ", "原価 "],
  ["최고가", "Best", "最高价", "最高値"],
  ["전문", "Specialty", "专精", "専門"],
  ["기본", "Base", "基础", "基本"],
  // Stash & Mirror Board & Triage
  ["보조 모니터 창고 격자 미러 보드", "2nd-Screen Stash Grid Mirror Board", "副屏仓库网格镜像面板", "サブモニター倉庫グリッドミラーボード"],
  ["보조 모니터 미러 보드가 꺼져 있습니다.", "2nd-screen mirror board is turned off.", "副屏镜像面板已关闭。", "サブモニターミラーボードはオフです。"],
  ["? 도움말", "? Help", "? 帮助", "? ヘルプ"],
  ["1페이지 새로 스캔", "Rescan Page 1", "重新扫描第1页", "1ページ目を新規スキャン"],
  ["현재 창고 상단을 1페이지로 새로 스캔", "Scan the top of your current stash as Page 1", "将当前仓库顶部作为第1页重新扫描", "現在の倉庫上部を1ページ目として新規スキャン"],
  ["+ 스크롤 이어붙이기 (F4)", "+ Stitch Scroll (F4)", "+ 滚动拼接 (F4)", "+ スクロール連結 (F4)"],
  ["창고를 아래로 스크롤한 뒤 눌러 겹친 행을 자동 제거하고 이어붙이기", "Scroll down in your stash and press to stitch rows without duplicates", "向下滚动仓库后点击，自动去除重叠行并拼接", "倉庫を下にスクロールして押すと重複行を自動除去して連結"],
  ["✔ 창고 DB 반영", "✔ Commit to Stash DB", "✔ 写入仓库数据库", "✔ 倉庫DBに反映"],
  ["누적된 미러 보드 비우기", "Clear stitched mirror board", "清空已拼接的镜像面板", "累積ミラーボードをクリア"],
  ["크기: 기본", "Size: Normal", "尺寸: 标准", "サイズ: 標準"],
  ["크기: 크게", "Size: Large", "尺寸: 放大", "サイズ: 大"],
  ["격자 셀 크기 기본(1.25×) / 크게 전환", "Toggle grid cell size Normal (1.25×) / Large", "切换网格大小 标准(1.25×) / 放大", "グリッドセルサイズ 標準(1.25×) / 大 切替"],
  ["켜기", "Enable", "开启", "オン"],
  ["끄기", "Disable", "关闭", "オフ"],
  ["퀘스트 부족", "Quest Shortage", "任务紧缺", "クエスト不足"],
  ["🔒 잠금", "🔒 Locked", "🔒 已锁定", "🔒 ロック"],
  ["? 미등록", "? Unknown", "? 未识别", "? 未登録"],
  ["(클릭 학습)", "(Click to Teach)", "(点击学习)", "(クリック学習)"],
  ["추후퀘", "Future Quest", "后续任务", "今後クエ"],
  ["✦ AI 창고 정리 추천", "✦ AI Stash Cleanup Advice", "✦ AI 仓库整理建议", "✦ AI 倉庫整理おすすめ"],
  ["🧩 미학습(?) 아이콘 1클릭 영구 학습", "🧩 1-Click Permanent Teach for Unknown (?) Icon", "🧩 未识别(?)图标一键永久学习", "🧩 未学習(?)アイコン1クリック永久学習"],
  ["아이템을 검색해 선택하면 같은 아이콘 전체와 인게임 오버레이가 즉시 인식됩니다.", "Search and pick the item once to permanently recognize this icon everywhere.", "搜索并选择物品后，相同图标与游戏内悬浮窗将立即永久识别。", "アイテムを検索して選択すると同一アイコンとゲーム内オーバーレイが即座に永久認識されます。"],
  ["아이템 한글/영문명 검색 (예: 아편, 묵주, 주머니, 열쇠...)", "Search item name (e.g., Opium, Rosary, Pouch, Key...)", "搜索物品名称（如：鸦片、念珠、袋子、钥匙...）", "アイテム名検索（例：アヘン、ロザリオ、ポーチ、鍵...）"],
  ["2글자 이상 입력하면 일치하는 카탈로그 아이템 후보가 표시됩니다.", "Type 2+ characters to see matching catalog items.", "输入2个以上字符显示匹配物品。", "2文字以上入力すると一致するアイテム候補が表示されます。"],
  ["아이템 셀 클릭: 상세 서랍 · ", "Click cell: Item Drawer · ", "点击格子: 物品详情 · ", "セルクリック: 詳細ドロワー · "],
  ["? 썸네일 셀 클릭: 1클릭 영구 학습", "Click ? cell: 1-Click Teach", "点击 ? 格: 一键学习", "? セルクリック: 1クリック学習"],
  [" · 호버: 판정/단가/보관잠금", " · Hover: Verdict / Price / Lock", " · 悬停: 判定/单价/锁定", " · ホバー: 判定/単価/ロック"],
  ["상세 열기", "Open Detail", "打开详情", "詳細を開く"],
  ["🔓 잠금 해제", "🔓 Unlock", "🔓 解锁", "🔓 ロック解除"],
  ["🔒 보관 잠금", "🔒 Lock Item", "🔒 锁定保护", "🔒 保管ロック"],
  ["🧩 이 아이콘 학습하기", "🧩 Teach This Icon", "🧩 学习此图标", "🧩 このアイコンを学習"],
  ["보관 잠금됨", "Locked", "已锁定保护", "保管ロック中"],
  ["점유", "Used", "占用", "使用"],
  ["식별", "ID'd", "已识别", "識別"],
  ["실시간 창고·가방 스캔 & 안전 정리 계산기", "Live Stash/Bag Scan & Safe Cleanup Calculator", "实时仓库/背包扫描与安全整理计算器", "リアルタイム倉庫・バッグスキャン＆安全整理計算機"],
  ["창고 스캔", "Scan Stash", "扫描仓库", "倉庫スキャン"],
  ["가방 스캔", "Scan Bag", "扫描背包", "バッグスキャン"],
  ["스캔 반영", "Commit Scan", "写入扫描", "スキャン反映"],
  ["스캔 되돌리기", "Undo Scan", "撤销扫描", "スキャン取消"],
  ["창고 칸수", "Stash Slots", "仓库格数", "倉庫枠数"],
  ["가방 칸수", "Bag Slots", "背包格数", "バッグ枠数"],
  ["화면 사용", "Observed Used", "画面已用", "画面使用枠"],
  ["목표 여유", "Target Free", "目标空余", "目標空き枠"],
  ["미래 퀘스트 보호", "Protect Future Quests", "保护后续任务物品", "今後のクエスト保護"],
  ["고가 보호", "Protect High-Value", "保护高价物品", "高額品保護"],
  ["장비 다중 칸(2×1)", "Multi-Slot Gear (2×1)", "多格装备 (2×1)", "複数枠装備 (2×1)"],
  ["완전 스택만 처분", "Full Stacks Only", "仅清理满堆叠", "最大スタックのみ処分"],
  ["계산", "Calculate", "计算", "計算"],
  ["안전 정리 추천", "Safe Cleanup Item", "安全清理建议", "安全整理おすすめ"],
  ["처분", "Dispose", "清理", "処分"],
  ["남김", "Keep", "保留", "残す"],
  ["확보", "Freed", "腾出", "確保"],
  ["기준가", "Est. Price", "参考价", "基準価格"],
  ["사유", "Reason", "原因", "理由"],
  ["루팅 판단", "Loot Verdict", "拾取判定", "ルート判定"],
  ["품목", "Item", "物品", "品目"],
  ["기존", "Prev", "原有", "既存"],
  ["스캔", "Scanned", "扫描", "スキャン"],
  ["상태", "Status", "状态", "状態"],
  ["갱신", "Updated", "更新", "更新"],
  ["동일", "Same", "相同", "同一"],
  ["안전하게 처분할 수 있는 초과 스택이 부족합니다.", "Not enough safe surplus stacks to dispose.", "没有足够可安全清理的多余堆叠。", "安全に処分できる余剰スタックが不足しています。"],
  ["목표 여유 칸을 충족 중입니다.", "Target free stash space is already met.", "已满足目标空余格数。", "目標の空き枠数を満たしています。"],
  ["아이템 한글·영문 검색 (/)", "Search items in KO / EN (/)", "搜索物品名称 (/)", "アイテム名検索 (/)"],
  ["전체 분류", "All Categories", "全部分类", "全カテゴリ"],
  ["출격 통계", "Raid Stats", "出击统计", "出撃統計"],
  ["스캔·정리 도구 접기", "Hide Scan & Cleanup Tools", "收起扫描与整理工具", "スキャン・整理ツールを閉じる"],
  ["창고 스캔 · 정리", "Stash Scan & Cleanup", "仓库扫描与整理", "倉庫スキャン・整理"],
  ["Q! 퀘스트 필수", "Q! Active Quest", "Q! 当前任务必需", "Q! クエスト必須"],
  ["미래 퀘스트", "Future Quests", "后续任务", "今後のクエスト"],
  ["무기·방어구·제작법", "Weapons · Armor · Recipes", "武器·护甲·配方", "武器・防具・レシピ"],
  ["필터 초기화", "Reset Filters", "重置筛选", "フィルター初期化"],
  ["◀ 이전", "◀ Prev", "◀ 上一页", "◀ 前へ"],
  ["다음 ▶", "Next ▶", "下一页 ▶", "次へ ▶"],
  ["조건에 맞는 아이템이 없습니다.", "No items match your current filter.", "没有符合筛选条件的物品。", "条件に一致するアイテムがありません。"],
  ["₩ 예상 수익 초안 저장", "₩ Save Est. Revenue Draft", "₩ 保存预计收益草稿", "₩ 予想収益下書き保存"],
  ["탈출 · 보관품만 창고 반출", "Extracted · Deposit Keep Only", "撤离 · 仅存入保留物品", "脱出 · 保管品のみ倉庫へ"],
  ["탈출 · 전체 반출", "Extracted · Deposit All", "撤离 · 全部存入仓库", "脱出 · すべて倉庫へ"],
  ["사망 · 금고만 보존", "Died · Keep Safe Pocket Only", "阵亡 · 仅保留安全箱", "死亡 · 金庫のみ保持"],
  ["사망 · 가방 손실 정산", "Died · Settle Bag Loss", "阵亡 · 结算背包损失", "死亡 · バッグ損失精算"],
  ["↩ 원정 정산 되돌리기", "↩ Undo Raid Settlement", "↩ 撤销撤离结算", "↩ 遠征精算を元に戻す"],
  ["탈출 시 제출 가능", "Turn-In Ready on Extract", "撤离后可交付", "脱出時に納品可能"],
  ["목표·의뢰 보존", "Keep for Quests / Targets", "任务/目标保留", "目標・依頼で保管"],
  ["판매 가능 잉여", "Safe Surplus to Sell", "可安全出售盈余", "売却可能な余剰"],
  ["판단 보류 (확인 필요)", "Hold (Verify Needed)", "暂缓处理（需确认）", "判断保留（要確認）"],
  ["✓ 탈출 성공 시 예측", "✓ If Extracted Successfully", "✓ 成功撤离预计", "✓ 脱出成功時の予測"],
  ["가방 총 가치:", "Total Bag Value:", "背包总价值:", "バッグ総価値:"],
  ["추가 충족되는 진행 의뢰 없음", "No additional active quests completed", "无新增达成的进行中任务", "追加達成される進行中クエストなし"],
  ["⚠ 지금 사망 시 손실 위험", "⚠ At-Risk Loss If Killed Now", "⚠ 当前阵亡损失风险", "⚠ 今死亡した場合の損失リスク"],
  ["가방 손실:", "Bag Loss:", "背包损失:", "バッグ損失:"],
  ["사망 시 소실되는 의뢰·잠금 핵심품 없음", "No quest or locked items at risk on death", "阵亡不会损失任务或锁定核心物品", "死亡時に失われるクエスト・ロック品なし"],
  ["🔒 금고 이동 최우선 추천:", "🔒 Top Safe-Pocket Move Priority:", "🔒 优先移入安全箱建议:", "🔒 金庫移動の最優先おすすめ:"],
  ["출격 손익 기록 · 지역별 생존/수익 통계", "Raid P&L Log · Survival & Profit by Map", "出击盈亏记录 · 各地图生存率与收益统计", "出撃損益記録 · マップ別生存率・収益統計"],
  ["생존율:", "Survival:", "生存率:", "生存率:"],
  ["누적 순이익:", "Total Net:", "累计净收益:", "累計純利益:"],
  ["평균 순이익:", "Avg Net:", "场均净收益:", "平均純利益:"],
  ["최고 수익 지역:", "Best Map:", "最高收益地区:", "最高収益マップ:"],
  ["출격 기록 저장", "Save Raid Log", "保存出击记录", "出撃記録を保存"],
  ["탈출", "Extracted", "撤离", "脱出"],
  ["사망", "Died", "阵亡", "死亡"],
  ["지역", "Map", "地区", "地域"],
  ["출격", "Runs", "出击", "出撃"],
  ["탈출/사망", "Ext/Died", "撤离/阵亡", "脱出/死亡"],
  ["생존율", "Survival", "生存率", "生存率"],
  ["누적 순이익", "Total Net", "累计净利", "累計純利益"],
  ["판당 평균", "Avg / Run", "场均净利", "1戦平均"],
  // Item Detail Drawer (`app.js`)
  ["원정 위험 분리 상태", "Raid Risk Split", "远征风险分离状态", "遠征リスク分離状態"],
  ["창고 확정", "Stash Safe", "仓库稳存", "倉庫確定"],
  ["금고 보호", "Safe Pocket", "安全箱保护", "金庫保護"],
  ["가방 위험", "Bag At-Risk", "背包风险", "バッグ危険"],
  ["예약", "Reserved", "预留", "予約"],
  ["탈출 성공 시 총", "Total if Extracted:", "成功撤离总计", "脱出成功時の合計"],
  ["사망 시 가방", "Bag lost on death:", "阵亡损失背包", "死亡時のバッグ損失"],
  ["상인 실매입가 기록 (시세·칸당 가치 반영)", "Manual Trader Quote Override", "手动记录商人实际收购价", "商人実買取価格の記録（相場・枠単価反映）"],
  ["기록된 상인 매입가가 없습니다.", "No manual trader quotes recorded.", "暂无手动记录的商人收购价。", "記録された商人買取価格はありません。"],
  ["상인/거래처명", "Trader Name", "商人名称", "商人名"],
  ["기록", "Record", "记录", "記録"],
  ["동화 단위 입력 (100동 = 1실 · 100실 = 1금)", "Enter in Copper (100c = 1s · 100s = 1g)", "按铜币输入 (100铜 = 1银 · 100银 = 1金)", "銅貨単位で入力 (100銅 = 1銀 · 100銀 = 1金)"],
  ["수동 재고 · 금고 · 보호 설정", "Manual Stock · Safe Pocket · Lock Settings", "手动库存 · 安全箱 · 锁定设置", "手動在庫・金庫・保護設定"],
  ["창고 (확정 보관)", "Stash (Confirmed)", "仓库（稳存）", "倉庫（確定保管）"],
  ["가방 (사망 시 손실)", "Bag (Lost on Death)", "背包（阵亡损失）", "バッグ（死亡時消失）"],
  ["금고 (사망 보호)", "Safe Pocket (Protected)", "安全箱（阵亡保护）", "金庫（死亡時保護）"],
  ["개인 목표", "Personal Target", "个人目标", "個人目標"],
  ["해제", "Clear", "清除", "解除"],
  ["개인 보호 (처분 제외)", "Lock Item (Exclude from Cleanup)", "个人锁定保护（排除清理）", "個人保護（処分除外）"],
  ["제작법 등록 완료", "Recipe Learned", "已学会配方", "レシピ習得済み"],
  ["인식 아이콘 교정", "Vision Icon Calibration", "图标识别校准", "認識アイコン補正"],
  ["아이콘이 잘못 인식될 때 기억을 초기화하면 다음 마우스 호버 시 새로 학습합니다.", "Resetting learned templates lets the engine re-learn this icon on your next in-game hover.", "当图标识别有误时重置记忆，下次游戏内悬停将重新学习。", "誤認識時に記憶をリセットすると次回ゲーム内ホバー時に再学習します。"],
  ["이 아이템 아이콘 다시 학습", "Reset & Re-Learn Icon", "重新学习此物品图标", "このアイテムのアイコンを再学習"],
  ["오인식 이동", "Reassign Templates", "转移误识模板", "誤認識テンプレート移動"],
  ["불러오는 중...", "Loading...", "加载中...", "読み込み中..."],
  ["로딩 중...", "Loading...", "加载中...", "読み込み中..."],
  ["미등록", "Unset", "未登记", "未登録"],
  ["자동", "Auto", "自动", "自動"],
  // Quests & Map (`quests_map_view.js`, `item_locations_ui.js`)
  ["🔄 일퀘 리셋", "🔄 Reset Dailies", "🔄 重置日常", "🔄 デイリーリセット"],
  ["🔄 주간 리셋", "🔄 Reset Weeklies", "🔄 重置周常", "🔄 週間リセット"],
  ["↩ 되돌리기", "↩ Undo", "↩ 撤销", "↩ 元に戻す"],
  ["선행 자동 완료", "Auto-Completed Prereq", "前置自动完成", "前提自動完了"],
  ["+ 내 핑 (임시)", "+ My Ping (Temp)", "+ 临时标记", "+ マイピン（一時）"],
  ["❖ 채집 장소 찍기", "❖ Mark Gather Spot", "❖ 标记采集点", "❖ 採取ポイント追加"],
  ["원본 배율", "100% Reset", "原始比例", "等倍に戻す"],
  ["● 스토리", "● Story", "● 主线", "● ストーリー"],
  ["● 반복", "● Repeatable", "● 重复/日常", "● 反復"],
  ["● 내 핑", "● My Ping", "● 我的标记", "● マイピン"],
  ["💀 보스 스폰", "💀 Boss Spawn", "💀 Boss刷新点", "💀 ボス出現"],
  ["❖ 채집·노드 (인게임 Alt+G / Alt+Shift+B)", "❖ Gather/Nodes (In-Game Alt+G / Alt+Shift+B)", "❖ 采集/节点 (游戏内 Alt+G / Alt+Shift+B)", "❖ 採集・ノード (ゲーム内 Alt+G / Alt+Shift+B)"],
  ["▲ 내 위치", "▲ My Pos", "▲ 我的位置", "▲ 現在地"],
  ["호버 삭제(Del/Alt+X)", "Hover Delete (Del/Alt+X)", "悬停删除 (Del/Alt+X)", "ホバー削除 (Del/Alt+X)"],
  ["🌿 인게임 M 지도 채집·파밍 노드 · 아이템 검색 · 던전 레이어", "🌿 In-Game M-Map Gather/Loot Nodes · Item Search · Dungeon Layers", "🌿 游戏内 M 地图采集/掉落节点 · 物品搜索 · 地牢图层", "🌿 ゲーム内M地図 採集・ドロップノード・アイテム検索・ダンジョン層"],
  ["접기/펼치기 ▾", "Toggle ▾", "展开/收起 ▾", "開閉 ▾"],
  ["🗺️ 층 전환:", "🗺️ Floor:", "🗺️ 楼层切换:", "🗺️ 階層切替:"],
  ["🏰 층·전술 마커:", "🏰 Tactical Markers:", "🏰 楼层战术标记:", "🏰 階層・戦術マーカー:"],
  ["🔍 던전 확대", "🔍 Focus Dungeon", "🔍 放大地牢", "🔍 ダンジョン拡大"],
  ["◈ HUD 임시 핑", "◈ HUD Temp Ping", "◈ HUD 临时标记", "◈ HUD一時ピン"],
  ["🧺 다중 선택 담기", "🧺 Add to Route Basket", "🧺 加入多选路线篮", "🧺 ルート選択に追加"],
  ["★ 영구 북마크", "★ Save Bookmark", "★ 永久书签", "★ 永久ブックマーク"],
  ["위치 이동", "Relocate", "移动位置", "位置移動"],
  ["임시 전체 지우기", "Clear All Temp Pings", "清空全部临时标记", "一時ピンを全削除"],
  ["연속 찍기 유지", "Keep Continuous Mode", "保持连续标记", "連続追加を維持"],
  ["전 캐릭 공용", "Shared Across Profiles", "全角色共享", "全キャラ共有"],
  ["완료 · 닫기", "Done · Close", "完成 · 关闭", "完了・閉じる"],
  ["실전 팁:", "Field Tip:", "实战提示:", "実戦ヒント:"],
  ["이 지도에 표시할 핀이 없습니다.", "No pins to display on this map.", "此地图暂无可显示的标记。", "このマップに表示するピンはありません。"],
  ["📍 획득처 · 드롭 확률 · 파밍 지도", "📍 Drop Sources · Odds · Farming Maps", "📍 获取途径 · 掉率 · 刷取地图", "📍 入手先・ドロップ率・ファーミング地図"],
  ["🧭 최단 동선 최적화 → HUD 핑", "🧭 Optimize Shortest Route → HUD Pings", "🧭 最短路线优化 → HUD 标记", "🧭 最短ルート最適化 → HUDピン"],
  ["◈ 선택 순서대로 HUD 핑", "◈ HUD Pings in Picked Order", "◈ 按选择顺序生成 HUD 标记", "◈ 選択順にHUDピン追加"],
  ["★ 영구 북마크 저장", "★ Save as Permanent Bookmarks", "★ 保存为永久书签", "★ 永久ブックマーク保存"],
  ["최단 동선 적용됨:", "Shortest Route Applied:", "已应用最短路线:", "最短ルート適用済み:"],
  ["추천 탈출구:", "Recommended Extract:", "推荐撤离点:", "推奨脱出口:"],
  ["모두 지우기", "Clear All", "全部清空", "すべてクリア"],
  ["비우기", "Clear", "清空", "クリア"],
  // Growth & Mastery Planner (`growth_view.js`, `mastery_planner_ui.js`)
  ["내 캐릭터 숙련 초기 세팅 · 5계열 할당 포인트 & 보유 스킬 개별 조절", "Initial Mastery Setup · 5-Branch Points & Per-Skill (+/-) Ranks", "角色熟练度初始设置 · 5系已分配点数与已有技能逐点调整", "キャラ熟練初期設定 · 5系統割当ポイント＆所持スキル個別調整"],
  ["5계열 할당 포인트 저장", "Save 5-Branch Points", "保存5系点数", "5系統割当ポイントを保存"],
  ["프레스티지 계승 스킬 저장", "Save Prestige Carryover Skill", "保存转生继承技能", "プレステージ継承スキルを保存"],
  ["내 숙련 계획 (기본 빈 상태 · 직접 설계 또는 참고 프리셋 선택)", "My Mastery Plan (Blank by Default · Design Custom or Pick Reference Preset)", "我的熟练度计划（默认空白 · 自定义规划或选择参考预设）", "マイ熟練計画（初期空白 · 自作設計または参考プリセット選択）"],
  ["현재 활성 숙련 계획: 미설정", "Active Mastery Plan: None", "当前启用熟练计划：未设置", "現在の有効熟練計画：未設定"],
  ["활성 계획 해제 (빈 상태로)", "Clear Active Plan (Set Blank)", "取消启用计划（恢复空白）", "有効計画を解除（空白に戻す）"],
  ["🧩 숙련 플래너 (목표 트리 설계) →", "🧩 Open Mastery Planner →", "🧩 打开熟练度规划器 →", "🧩 熟練プランナーを開く →"],
  ["⚔ 선호 무기 맞춤 스위치 (양손 vs 한손 근접 · 장총 vs 권총 분리 적용)", "⚔ Preferred Weapon Switch (2H vs 1H Melee · Long Gun vs Pistol)", "⚔ 偏好武器切换（双手 vs 单手近战 · 长枪 vs 手枪独立适配）", "⚔ 好みの武器スイッチ（両手 vs 片手近接・長銃 vs 拳銃を個別適用）"],
  ["저부하 수집 & 합의 분석", "Low-Load Sync & Consensus", "低负载同步与共识分析", "低負荷取得＆合意分析"],
  ["도안 발견", "Schematic Found", "已获图纸", "図面発見"],
  ["레벨업 예정", "Level Unlock", "升级解锁", "レベル解放予定"],
  ["원정/상점 발견", "Raid / Vendor Drop", "远征/商人获取", "遠征/商人発見"],
  ["제작 완료", "Crafted", "已制作", "製作完了"],
  ["지금 제작 가능!", "Ready to Craft!", "现在可制作！", "今すぐ製作可能！"],
  ["🎮 커스텀 숙련 플래너 (네모 타일 클릭 · Lv.10→100 가상 시뮬레이터)", "🎮 Custom Mastery Planner (Tile Simulator · Lv.10→100)", "🎮 自定义熟练度规划器（方格点击 · Lv.10→100 模拟器）", "🎮 カスタム熟練プランナー（タイルクリック · Lv.10→100 シミュレーター）"],
  ["💾 내 커스텀 빌드 저장 & 인게임 [ 오버레이 적용", "💾 Save Custom Build & Apply to In-Game [ Overlay", "💾 保存自定义构筑并应用至游戏内 [ 悬浮窗", "💾 カスタムビルドを保存してゲーム内 [ オーバーレイに適用"],
  ["이 커스텀 빌드 삭제", "Delete Custom Build", "删除此自定义构筑", "このカスタムビルドを削除"],
  ["참고 프리셋 불러오기 (선택)...", "Load Reference Preset (Optional)...", "载入参考预设（可选）...", "参考プリセットを読込（任意）..."],
  ["🔗 코드 복사", "🔗 Copy Code", "🔗 复制代码", "🔗 コードコピー"],
  ["📥 코드 입력", "📥 Import Code", "📥 导入代码", "📥 コード入力"],
  ["✦ AI 맞춤 트리 자동 조립", "✦ AI Custom Tree Builder", "✦ AI 自动组装天赋树", "✦ AI カスタムツリー自動構築"],
  // Briefing & Onboarding & Settings & AI Modal
  ["Smart 모드 적용 (권장)", "Apply Smart Mode (Recommended)", "启用 Smart 模式（推荐）", "Smartモードを適用（推奨）"],
  ["기존 설정 유지", "Keep Current Mode", "保持当前设置", "現在の設定を維持"],
  ["스팀·다운로드 자동 적용", "Auto-Detect Steam & Downloads", "自动检测 Steam 与下载目录", "Steam・ダウンロード自動適用"],
  ["파일 직접 선택 (.zip/.locres/.json)", "Pick File (.zip/.locres/.json)", "手动选择文件 (.zip/.locres/.json)", "ファイルを直接選択 (.zip/.locres/.json)"],
  ["내장 핵심 시드 로드", "Load Built-in Seed DB", "载入内置核心数据库", "内蔵コアシード読込"],
  ["한영 병기판 (권장 · OCR 최강)", "Korean + English Bilingual (Recommended · Best OCR)", "韩英双语版（推荐 · OCR 最准）", "韓英併記版（推奨・OCR最高精度）"],
  ["한글 전용판", "Korean-Only Patch", "纯韩文补丁", "韓国語専用版"],
  ["오버레이 정보량 프리셋 (1클릭 적용)", "Overlay Density Preset (1-Click)", "悬浮窗信息密度预设（一键应用）", "オーバーレイ情報量プリセット（1クリック適用）"],
  ["오버레이 패널 색상 스킨 (정보량과 독립)", "Overlay Color Theme (Independent of Density)", "悬浮窗配色主题（独立于信息量）", "オーバーレイ配色スキン（情報量と独立）"],
  ["아이템 호버 카드 정보량", "Item Hover Card Detail Level", "物品悬停卡片信息量", "アイテムホバーカード情報量"],
  ["3D 전투 중 상단 나침반 표시 방식", "Top Compass Mode in 3D Raid", "3D 战斗中顶部罗盘显示模式", "3D戦闘中の上部コンパス表示方式"],
  ["가방 포화(100%) Focus Mode", "Full-Bag (100%) Swap Focus Mode", "满背包 (100%) 替换聚焦模式", "バッグ満杯(100%) フォーカスモード"],
  ["오버레이 설정 적용", "Apply Overlay Settings", "应用悬浮窗设置", "オーバーレイ設定を適用"],
  ["PC 간 개인 데이터 1클릭 백업 · 복원 (JSON)", "1-Click Personal Data Backup & Restore Across PCs (JSON)", "跨电脑个人数据一键备份与恢复 (JSON)", "PC間の個人データ1クリックバックアップ・復元 (JSON)"],
  ["개인 데이터 JSON 다운로드", "Download Backup JSON", "下载个人数据备份 JSON", "個人データJSONダウンロード"],
  ["백업 JSON 파일 선택 복원", "Restore from Backup JSON", "选择备份 JSON 文件恢复", "バックアップJSONを選択して復元"],
  ["안전 병합 복원 (권장 · 양쪽 PC 통합)", "Safe Merge Restore (Recommended · Merge PCs)", "安全合并恢复（推荐 · 合并双端数据）", "安全マージ復元（推奨・両PC統合）"],
  ["전체 덮어쓰기 복원 (백업 상태로 교체)", "Full Overwrite Restore (Replace with Backup)", "完全覆盖恢复（替换为备份状态）", "完全上書き復元（バックアップ状態に置換）"],
  ["앱 관리 · 화면 레이아웃 · 업데이트", "App Management · Layout · Updates", "应用管理 · 界面布局 · 更新检查", "アプリ管理・画面レイアウト・アップデート"],
  ["🖥 바탕화면 아이콘", "🖥 Desktop Shortcut", "🖥 创建桌面快捷方式", "🖥 デスクトップアイコン"],
  ["↺ 화면 크기 초기화", "↺ Reset Panel Sizes", "↺ 重置面板尺寸", "↺ 画面サイズ初期化"],
  ["🌐 최신 버전 확인", "🌐 Check for Updates", "🌐 检查最新版本", "🌐 最新バージョン確認"],
  ["🎮 게임 전환 · 안전 고지", "🎮 Switch Game · Safety Notice", "🎮 切换游戏 · 安全告知", "🎮 ゲーム切替・安全告知"],
  ["🛠 개발자 전용 (일반 사용자 화면 숨김)", "🛠 Developer Tools (Hidden for Regular Users)", "🛠 开发者专用（普通用户隐藏）", "🛠 開発者専用（一般ユーザー非表示）"],
  ["개발자 모드 끄기", "Turn Off Developer Mode", "关闭开发者模式", "開発者モードをオフ"],
  ["✦ AI 전술 코파일럿 (미등록 템 보완 · 방향 추천 · 설정 수정)", "✦ AI Tactical Copilot (Register Items · Raid Advice · Settings)", "✦ AI 战术副驾（补充未登记物品 · 路线建议 · 修改设置）", "✦ AI 戦術コパイロット（未登録品補完・方針提案・設定変更）"],
  ["실행 (무료 · 오프라인 · Ctrl+Enter)", "Run (Free · Offline · Ctrl+Enter)", "执行（免费 · 离线 · Ctrl+Enter）", "実行（無料・オフライン・Ctrl+Enter）"],
  ["연동 설정 저장", "Save AI Connection", "保存 AI 连接设置", "連携設定を保存"],
  ["게임 선택 및 안티치트 · 계정 안전 고지", "Game Selection & Anti-Cheat Safety Notice", "游戏选择与反作弊安全说明", "ゲーム選択およびアンチチート・安全告知"],
  // v4.8.29 Complete Quests, Map, Dungeon, Loot Search, Growth, Planner & Settings Coverage
  ["진행 중인 일간 · 주간 · 탐험 의뢰", "Active Daily · Weekly · Exploration Quests", "进行中的日常 · 周常 · 探索委托", "進行中のデイリー・週間・探索クエスト"],
  ["🔄 일퀘 전체 리셋", "🔄 Reset All Dailies", "🔄 重置全部日常", "🔄 デイリー全リセット"],
  ["주간/월간 리셋", "Reset Weeklies/Monthlies", "重置周常/月常", "週間/月間リセット"],
  ["반복 · 기타 퀘스트", "Repeatable & Other Quests", "重复与其他任务", "反復・その他クエスト"],
  ["표시할 퀘스트가 없습니다. 상단", "No quests to display. Click", "暂无可显示的任务，请点击顶部", "表示するクエストがありません。上部の"],
  ["를 눌러 주세요.", "above to sync.", "进行同步。", "を押してください。"],
  ["🗺 인게임 M 지도 노드:", "🗺 In-Game M-Map Nodes:", "🗺 游戏内 M 地图节点:", "🗺 ゲーム内M地図ノード:"],
  ["인게임 표시 ON", "In-Game ON", "游戏内显示 ON", "ゲーム内表示 ON"],
  ["인게임 표시 OFF", "In-Game OFF", "游戏内显示 OFF", "ゲーム内表示 OFF"],
  ["부족 재료", "Missing Mats", "紧缺材料", "不足素材"],
  ["약초·향신료", "Herbs & Spices", "草药·香料", "薬草・香辛料"],
  ["광석·채광", "Ores & Mining", "矿石·采矿", "鉱石・採掘"],
  ["섬유·화약·기계", "Fiber · Powder · Mech", "纤维·火药·机械", "繊維・火薬・機械"],
  ["채집장소 저장", "Save Gather Spot", "保存采集点", "採集場所保存"],
  ["🎯 개별 채집·파밍 노드", "🎯 Item & Gather Node Search", "🎯 单项采集/掉落搜索", "🎯 個別採集・ドロップ検索"],
  ["보스 전리품·채집물·열쇠 검색 후 클릭하면 인게임 M 지도에 바로 표시 (예: 야수의 발, 역청피부, 라벤더, 금광석...)", "Search boss loot, herbs, ores or keys and click to pin on Web + In-Game M-Map (e.g. Lavender, Gold Ore...)", "搜索头目掉落、草药、矿石或钥匙，点击即可同步显示在网页与游戏内 M 地图", "ボス戦利品・薬草・鉱石・鍵を検索し、クリックでWeb＋ゲーム内M地図に即時表示"],
  ["📥 스쿼드 코드", "📥 Squad Code", "📥 小队代码", "📥 分隊コード"],
  ["🔗 스쿼드 공유 코드", "🔗 Copy Squad Code", "🔗 复制小队代码", "🔗 分隊共有コード"],
  ["+ HTML 추가", "+ Add HTML", "+ 导入 HTML", "+ HTML追加"],
  ["지도에 추가", "Pin on Map", "添加至地图", "地図に追加"],
  ["선택 해제", "Clear Selection", "取消选择", "選択解除"],
  ["열쇠 스폰", "Key Spawns", "钥匙刷新点", "鍵スポーン"],
  ["전설 금고", "Legendary Vaults", "传奇宝库", "伝説金庫"],
  ["층 이동", "Floor Access", "跨层通道", "階層移動"],
  ["입구", "Entrance", "入口", "入口"],
  ["MetaForge 레이어", "MetaForge Layers", "MetaForge 图层", "MetaForge レイヤー"],
  ["MF 퀘스트", "MF Quests", "MF 任务", "MF クエスト"],
  ["지상 핀 표시 중", "Surface Pins: ON", "地面标记: 显示", "地上ピン: 表示中"],
  ["지상 핀 숨김", "Surface Pins: OFF", "地面标记: 隐藏", "地上ピン: 非表示"],
  ["지상 (Surface)", "Surface", "地面", "地上"],
  ["지상", "Surface", "地面", "地上"],
  ["내 핑 · 거점", "My Ping · Base", "我的标记 · 据点", "マイピン・拠点"],
  ["채집 · 자원", "Gathering · Resource", "采集 · 资源", "採集・資源"],
  ["파밍 · 상자", "Loot · Container", "搜刮 · 宝箱", "探索・宝箱"],
  ["열쇠 · 잠금", "Key · Lock", "钥匙 · 上锁", "鍵・施錠"],
  ["주요 아이템 · 위험", "Key Item · Hazard", "关键物品 · 危险", "重要品・危険"],
  ["퀘스트 지점", "Quest Objective", "任务地点", "クエスト地点"],
  ["★ 영구 북마크 위치 이동 — 지도를 클릭해 새 위치를 지정하세요", "★ Relocate Permanent Bookmark — Click a new spot on the map", "★ 移动永久书签 — 请在地图上点击新位置", "★ 永久ブックマーク移動 — 地図をクリックして新しい位置を指定"],
  ["❖ 내 채집 장소 직접 찍기 — 이름을 적고 지도를 클릭해 여러 군데 연속 추가하세요 (인게임 M 지도에 즉시 표시)", "❖ Mark Custom Gather Spots — Enter a name and click the map repeatedly (shown immediately on In-Game M-Map)", "❖ 标记自定义采集点 — 输入名称并在地图上连续点击添加（游戏内 M 地图同步显示）", "❖ 採集場所を直接記録 — 名前を入力して地図を連続クリック（ゲーム内M地図に即時表示）"],
  ["★ 영구 북마크 추가 — 정보를 입력하고 지도를 클릭해 찍으세요", "★ Add Permanent Bookmark — Enter details and click on the map", "★ 添加永久书签 — 输入信息并在地图上点击位置", "★ 永久ブックマーク追加 — 情報を入力して地図をクリック"],
  ["채집물 이름 (예: 라벤더 군락, 금광석 바위 · 비워두면 '내 채집 장소')", "Resource name (e.g. Lavender Patch, Gold Vein · optional)", "采集物名称（如：薰衣草丛、金矿石 · 可留空）", "採集物名（例：ラベンダー群落、金鉱石 · 空欄可）"],
  ["북마크 이름 (예: 여관 부인, 열쇠 상자)", "Bookmark name (e.g. Key Chest, Boss Gate)", "书签名称（如：钥匙箱、头目房）", "ブックマーク名（例：鍵箱、ボス部屋）"],
  ["메모 (선택 · 예: 바위 뒤 2개 고정 스폰)", "Memo (optional · e.g. 2 fixed spawns behind rock)", "备注（可选 · 如：岩石后固定2处刷新）", "メモ（任意 · 例：岩の裏に2箇所固定湧き）"],
  ["◈ 이번 세션 임시 북마크 추가 — 지도를 클릭해 찍으세요 (SQLite 미저장 · 상단 방향 HUD 즉시 표시)", "◈ Add Session Temp Ping — Click the map (Session-only · shown immediately on Top Compass HUD)", "◈ 添加本局临时标记 — 点击地图即可（不写库 · 顶部罗盘立即显示）", "◈ 今セッション一時ピン追加 — 地図をクリック（DB非保存・上部コンパスHUDに即時表示）"],
  ["임시 북마크 이름 (비워두면 임시 #1 자동 지정)", "Temp ping label (leave blank for auto #1)", "临时标记名称（留空自动编号 #1）", "一時ピン名（空欄で自動 #1）"],
  ["아직 영구 북마크가 없습니다. [+ 영구 북마크] 버튼이나 인게임 지도에서", "No permanent bookmarks yet. Use [+ Permanent Bookmark] or press", "暂无永久书签。可点击 [+ 永久书签] 或在游戏内地图按", "永久ブックマークはまだありません。[+ 永久ブックマーク] またはゲーム内地図で"],
  ["(설정에서 휠클릭·B·; 등 변경 가능)로 바로 찍을 수 있습니다.", "in-game on the map (rebindable in Settings).", "直接标记（可在设置中改键）。", "で直接追加できます（設定で変更可）。"],
  ["계정 공용 영구 북마크", "Account-Wide Bookmark", "全角色共享永久书签", "アカウント共通ブックマーク"],
  ["현재 캐릭터 전용", "Current Profile Only", "仅当前角色", "現在のキャラ専用"],
  ["게임 시작 준비 완료 ✓", "Ready to Play ✓", "准备就绪，开始游戏 ✓", "ゲーム開始準備完了 ✓"],
  ["✓ 2. 캐릭터 · 퀘스트 1키 동기화", "✓ 2. 1-Key Profile & Quest Sync", "✓ 2. 角色与任务一键同步", "✓ 2. キャラ・クエスト1キー同期"],
  ["일지에서", "Press", "在任务日志按", "日誌で"],
  ["(퀘스트), 숙련/직업/외형 화면에서", "(Quests), or on Mastery/Jobs/Skins press", "(任务)，在熟练度/职业/外观界面按", "(クエスト)、熟練/職業/外見画面で"],
  [", 창고에서", ", and in Stash press", "，在仓库按", "、倉庫で"],
  ["만 누르면 끝납니다.", "to auto-sync.", "即可完成同步。", "を押すだけで完了します。"],
  ["✓ 3. 인게임 오버레이 표시 방식", "✓ 3. In-Game Overlay Style", "✓ 3. 游戏内悬浮窗显示风格", "✓ 3. ゲーム内オーバーレイ表示方式"],
  ["미니멀 (1줄)", "Minimal (1-Line)", "极简（单行）", "ミニマル（1行）"],
  ["스마트 (권장)", "Smart (Recommended)", "智能（推荐）", "スマート（推奨）"],
  ["상세 (전체)", "Detailed (Full)", "详细（完整）", "詳細（全体）"],
  ["미니멀 (숙련자 · 1줄)", "Minimal (Veteran · 1-Line)", "极简（老手 · 单行）", "ミニマル（熟練者・1行）"],
  ["스마트 (권장 · 상황별 자동)", "Smart (Recommended · Context-Aware)", "智能（推荐 · 情境自适应）", "スマート（推奨・状況別自動）"],
  ["상세 (전체 분류 · 4~5줄)", "Detailed (All Tiers · 4–5 Lines)", "详细（全分类 · 4~5行）", "詳細（全分類・4〜5行）"],
  ["필수 코너 마커 + 1~2줄 결론 칩 · 가방 포화 시 교체 1칸 집중(Alt 상세)", "Essential corner markers + 1–2 line verdict · Full-bag 1-slot swap focus (Hold Alt for detail)", "关键角标 + 1~2行结论卡片 · 满包时高亮最差替换格（按住 Alt 查看详情）", "必須コーナー印＋1〜2行結論チップ・満杯時は入替1枠を強調（Altで詳細）"],
  ["필수 슬롯 좌상단 모서리 + 1줄 호버 칩 · 목표 1개", "Top-left corner ticks + 1-line hover chip · Single top objective", "左上角极简角标 + 单行悬停芯片", "左上コーナー印＋1行ホバーチップ"],
  ["전체 분류 슬롯 프레임 + 4~5줄 상세 분석 카드", "Full color slot borders + 4–5 line detailed breakdown card", "全分类彩色边框 + 4~5行完整分析卡", "全分類スロット枠＋4〜5行詳細分析カード"],
  ["자동 (한영 병기 우선)", "Auto (Prefer Bilingual)", "自动（双语优先）", "自動（韓英併記優先）"],
  ["한영 병기판 (권장)", "Bilingual Patch (Recommended)", "韩英双语版（推荐）", "韓英併記版（推奨）"],
  ["다시 자동 감지", "Re-Run Auto-Detect", "重新自动检测", "自動検出を再実行"],
  ["이 파일로 변경", "Switch to Selected File", "切换为此文件", "このファイルに変更"],
  ["파밍 · 탈출형", "Loot & Extract", "搜刮撤离型", "ファーミング・脱出型"],
  ["전투 집중형", "Combat Focused", "战斗专精型", "戦闘集中型"],
  ["전투 특화형", "Combat Focused", "战斗专精型", "戦闘特化型"],
  ["생존 · 지속형", "Survival & Sustain", "生存续航型", "生存・持続型"],
  ["보관 · 운반형", "Carry & Hauler", "负重搬运型", "保管・運搬型"],
  ["채집 · 제작형", "Gather & Craft", "采集制作型", "採集・製作型"],
  ["선택 중", "Active", "当前选用", "選択中"],
  ["아직 등록된 보유 스킬이 없습니다. 인게임 숙련 탭에서", "No owned skills recorded yet. Press", "尚未记录已拥有技能。可在游戏内熟练度界面按", "登録済みの所持スキルがありません。ゲーム内熟練タブで"],
  ["필수 코어 6종 개별 랭크 수동 조절 및 채택률 펼쳐 보기", "Expand 6 Universal Core Skills (Manual Rank +/- & Adoption Stats)", "展开 6 项全角色必点核心技能（手动增减等级与采用率）", "共通必須コア6種の個別ランク調整・採用率を表示"],
  ["직업을 1개 이상 선택하거나 샤토 제작/정제 창에서", "Equip at least 1 profession or press", "请至少选择1个副职业，或在庄园制作/精炼界面按", "職業を1つ以上選択するか、シャトー製作/精錬画面で"],
  ["표시할 외형(스킨)이 없습니다. 인게임 외형(의상/가방/무기) 화면에서", "No cosmetics to display. Press", "暂无可显示的外观（皮肤）。在游戏内外观界面按", "表示する外見（スキン）がありません。ゲーム内外見画面で"],
  ["다시 추적", "Track Again", "重新追踪", "再追跡"],
  ["최고 등급", "Max Tier", "最高品阶", "最高ランク"],
  ["현재 조합 일치", "Matches Equipped Pair", "与当前双职业一致", "現在の組合せと一致"],
  ["클릭 동작 모드:", "Tile Click Mode:", "点击操作模式:", "クリック動作モード:"],
  ["↩ 1칸 취소", "↩ Undo 1 Pt", "↩ 撤销1点", "↩ 1pt戻す"],
  ["플래너 접기 ▲", "Collapse Planner ▲", "收起规划器 ▲", "プランナーを閉じる ▲"],
  ["숙련 플래너 열기 ▼", "Open Mastery Planner ▼", "展开熟练度规划器 ▼", "熟練プランナーを開く ▼"],
  ["★계승 해제", "★ Unset Carryover", "★ 取消继承", "★ 継承解除"],
  ["☆프레스티지 계승", "☆ Prestige Carryover", "☆ 转生继承", "☆ プレステージ継承"],
  ["설정을 불러오는 중...", "Loading settings...", "正在加载设置...", "設定を読み込み中..."],
  ["설정 · 개발자 모드", "Settings · Developer Mode", "设置 · 开发者模式", "設定・開発者モード"],
  ["정상", "OK", "正常", "正常"],
  ["참고", "Info", "提示", "参考"],
  ["오류", "Error", "错误", "エラー"],
  ["현재 활성", "Active Now", "当前启用", "現在有効"],
  ["다음 실행 적용", "Next Launch", "下次启动生效", "次回起動時適用"],
  ["전환 선택", "Switch", "切换", "切替"],
  ["템플릿", "Template", "模板", "テンプレート"],
  ["인게임", "In-Game", "游戏内", "ゲーム内"],
  ["순환", "Cycle", "切换", "切替"],
  ["축소", "Zoom Out", "缩小", "縮小"],
  ["확대", "Zoom In", "放大", "拡大"],
  ["출처", "Source", "来源", "出典"],
  ["필요 열쇠:", "Required Key:", "所需钥匙:", "必要鍵:"],
  ["좌표", "Coords", "坐标", "座標"],
  ["고도", "Alt", "高度", "高度"],
  ["방위", "Bearing", "方位", "方位"],
  ["전체", "All", "全部", "すべて"],
  // v4.8.17 ~ v4.8.30 Complete UI Phrase Coverage (Settings, UX Presets, Growth, Planner, Briefing, Map, Shell)
  ["주 탐색 메뉴", "Main Navigation", "主导航菜单", "メインナビゲーション"],
  ["현재 선택된 캐릭터 프로필 삭제 (최소 1개 프로필 유지)", "Delete selected character profile (at least 1 profile kept)", "删除当前选中的角色档案（至少保留1个）", "選択中のキャラクタープロフィールを削除（最低1件維持）"],
  ["버그 제보 · 기능 피드백 (이메일·디스코드 1클릭 복사)", "Bug Report & Feedback (1-click Email / Discord copy)", "问题反馈与建议（一键复制邮箱/Discord）", "不具合報告・フィードバック（メール・Discord 1クリックコピー）"],
  ["적용 게임 전환 및 안티치트 안전 고지 허브", "Switch Active Game Pack & Anti-Cheat Safety Hub", "切换游戏包与反作弊安全说明中心", "対応ゲーム切替・アンチチート安全告知ハブ"],
  ["오버레이 설정 · 프로필 · 고급/표본", "Overlay Settings · Profiles · Advanced", "覆盖层设置 · 档案 · 高级选项", "オーバーレイ設定・プロフィール・詳細"],
  ["AI 자연어 프로필·빌드·설정 명령 (Ctrl+K · 로컬 무료 / 무료 웹 브릿지 / API·Ollama)", "AI Natural-Language Copilot (Ctrl+K · Free Local / Free Web Bridge / API·Ollama)", "AI 自然语言助手（Ctrl+K · 本地免费 / 免费网页桥接 / API·Ollama）", "AI 自然言語コパイロット（Ctrl+K · 無料ローカル / 無料Webブリッジ / API·Ollama）"],
  ["활성 HUNGER 일지/우측 추적기 즉시 읽기 (F5 · 게임 F9/F10 무충돌)", "Sync active in-game Journal / Tracker immediately (F5 · no F9/F10 conflict)", "立即同步游戏内日志/右侧追踪器（F5 · 无 F9/F10 冲突）", "ゲーム内日誌・右側トラッカーを即時同期（F5・F9/F10競合なし）"],
  ["아이템 상세 정보", "Item Details", "物品详情", "アイテム詳細"],
  ["원정 준비 · 루팅 판단 · 퀘스트 지도 통합 컴패니언", "Pre-Raid Prep · Looting Verdict · Quest & Map Companion", "出击准备 · 搜刮判断 · 任务与地图一体化助手", "遠征準備・ルーティング判断・クエスト地図統合コンパニオン"],
  ["로컬 데이터를 불러오는 중...", "Loading local data...", "正在加载本地数据...", "ローカルデータを読み込み中..."],
  ["불러오는 중...", "Loading...", "正在加载...", "読み込み中..."],
  ["빌드 ID:", "Build ID:", "构建 ID:", "ビルドID:"],
  ["📋 빌드 ID 복사", "📋 Copy Build ID", "📋 复制构建 ID", "📋 ビルドIDコピー"],
  ["🔍 EXE 해시 진단", "🔍 Verify EXE Hash", "🔍 校验 EXE 哈希", "🔍 EXEハッシュ診断"],
  ["설치 기록:", "Install Record:", "安装记录:", "インストール記録:"],
  ["포터블/미설치", "Portable / Uninstalled", "便携版/未安装", "ポータブル/未インストール"],
  ["공식 배포본 확인 (수동 복구 설치) →", "View Official Release (Manual Repair Install) →", "查看官方发布版（手动修复安装）→", "公式配布版を確認（手動修復インストール）→"],
  ["다운로드 페이지 열기 →", "Open Download Page →", "打开下载页面 →", "ダウンロードページを開く →"],
  ["업데이트 확인 완료", "Update check complete", "更新检查完成", "アップデート確認完了"],
  ["개별 옵션 세부 조정 가능", "Individual options customizable below", "下方可微调各项子设置", "下で個別オプションの微調整が可能"],
  ["밀가루", "Flour", "面粉", "小麦粉"],
  ["낡은천", "Old Cloth", "旧布料", "古い布"],
  ["낡은 천", "Old Cloth", "旧布料", "古い布"],
  ["● 획득 +2 필요 ·", "● Loot · Need +2 ·", "● 拾取 · 还缺 +2 ·", "● 獲得 · +2必要 ·"],
  ["⇄ 교체 → 낡은 천 · +", "⇄ Swap → Old Cloth · +", "⇄ 替换 → 旧布料 · +", "⇄ 交換 → 古い布 · +"],
  ["초소형 1줄 칩 (결론·가격만 표시)", "Compact 1-Line Chip (Verdict & Price only)", "超紧凑 1 行提示（仅显示结论与价格）", "超小型1行チップ（結論・価格のみ表示）"],
  ["스마트 1~2줄 칩 (상황별 결론 + 가방 교체 · 권장)", "Smart 1–2 Line Chip (Context verdict + Bag swap · Recommended)", "智能 1~2 行提示（情境结论 + 背包替换 · 推荐）", "スマート1〜2行チップ（状況別結論＋バッグ交換・推奨）"],
  ["상세 4~5줄 카드 (전체 퀘스트·재고·상인 상시 표시)", "Detailed 4–5 Line Card (Always show all quests, stock & traders)", "详细 4~5 行卡片（常驻显示全部任务·库存·商人）", "詳細4〜5行カード（全クエスト・在庫・商人を常時表示）"],
  ["상세 분석 펼치기 홀드 키 (누르고 있는 동안에만 전체 4~5줄 상세 카드 표시)", "Detail Expand Hold Key (shows full 4–5 line card while held)", "按住展开详情卡按键（仅按住期间显示完整 4~5 行详情）", "詳細カード展開ホールドキー（押下中のみ全4〜5行カードを表示）"],
  ["Alt 누르는 동안 상세 카드 펼치기 (권장)", "Hold Alt to expand detailed card (Recommended)", "按住 Alt 展开详情卡（推荐）", "Alt 押下中に詳細カード展開（推奨）"],
  ["Shift 누르는 동안 상세 카드 펼치기", "Hold Shift to expand detailed card", "按住 Shift 展开详情卡", "Shift 押下中に詳細カード展開"],
  ["Ctrl 누르는 동안 상세 카드 펼치기", "Hold Ctrl to expand detailed card", "按住 Ctrl 展开详情卡", "Ctrl 押下中に詳細カード展開"],
  ["V 누르는 동안 상세 카드 펼치기", "Hold V to expand detailed card", "按住 V 展开详情卡", "V 押下中に詳細カード展開"],
  ["상세 펼치기 키 사용 안 함", "Disable detail hold key", "停用详情展开键", "詳細展開キーを使用しない"],
  ["슬롯 강조 표시 방식 (아이템 고유 등급 색상 보호)", "Slot Highlight Style (preserves native item rarity colors)", "格子高亮样式（保留物品原生品质底色）", "スロット強調表示方式（アイテム固有レアリティ色を保護）"],
  ["행동 중심 좌상단 모서리 마커 (필수 획득·잠금·주의만 · 권장)", "Action Corner Markers (Must-Loot, Lock & Caution only · Recommended)", "行动导向左上角标（仅必拿·锁定·注意 · 推荐）", "行動中心の左上コーナーマーカー（必須獲得・ロック・注意のみ・推奨）"],
  ["최소 모서리 마커 (진행 퀘스트 부족·잠금만)", "Minimal Corner Markers (Active quest shortage & Lock only)", "极简角标（仅进行中任务紧缺与锁定）", "最小コーナーマーカー（進行中クエスト不足・ロックのみ）"],
  ["전체 분류 사각 프레임 (Q!·미·₩·스·직 전체 표시)", "Full Category Frames (show all Q! · Fut · $ · Skin · Prof borders)", "全部分类方框（显示全部 Q!·后·¥·皮·职 边框）", "全分類フレーム（Q!・後・¥・外・職すべて表示）"],
  ["(외부 아이템 호버 시 배경 마커를 숨기고 획득 대상 1칸 + 교체 후보 1칸만 집중 강조)", "(Dims background markers when hovering loot to spotlight 1 target + 1 swap slot)", "（悬停外部战利品时隐藏背景标记，仅聚焦高亮 1 个目标格 + 1 个替换候选格）", "（外部アイテムホバー時は背景マーカーを抑え、獲得対象1枠＋交換候補1枠のみ集中強調）"],
  ["장착 직업 재료도 슬롯 모서리 강조", "Also highlight equipped profession materials on slots", "装备中的双职业材料也显示格子角标", "装着中職業の素材もスロット角で強調"],
  ["외형(스킨) 재료도 슬롯 모서리 강조", "Also highlight skin/cosmetic materials on slots", "外观（皮肤）材料也显示格子角标", "外見（スキン）素材もスロット角で強調"],
  ["외형 재료도 슬롯 모서리 강조", "Also highlight skin/cosmetic materials on slots", "外观材料也显示格子角标", "外見素材もスロット角で強調"],
  ["고가 판단 기준 (동/개 · 호버 시 표시)", "High-Value Threshold (copper/unit · shown on hover)", "高价判定阈值（铜/个 · 悬停提示）", "高額判定基準（銅/個・ホバー時表示）"],
  ["상세 모드 미래 퀘스트 불투명도", "Detailed Mode Future-Quest Border Opacity", "详细模式后续任务边框不透明度", "詳細モードの今後クエスト枠不透明度"],
  ["숙련([) 오버레이 불투명도 (우측 강화 버튼 비침범)", "Mastery ([) Overlay Opacity (never blocks upgrade buttons)", "专精 ([) 覆盖层不透明度（不遮挡右侧升级按钮）", "熟練([)オーバーレイ不透明度（右側の強化ボタン非干渉）"],
  [") 오버레이 불투명도 (우측 강화 버튼 비침범)", ") Overlay Opacity (never blocks upgrade buttons)", ") 覆盖层不透明度（不遮挡右侧升级按钮）", ") オーバーレイ不透明度（右側の強化ボタン非干渉）"],
  ["(기본 OFF = 슬롯·호버·지도·성장 캡처 숨김 / 상단 방향 HUD는 회전 프레임 보호용 직접 합성 유지)", "(Default OFF = hides slot/hover/map/growth from capture; Top HUD uses direct GDI sprites for zero turn stutter)", "（默认关闭 = 录屏隐藏格子/悬停/地图/成长层；顶部罗盘保持直接合成以保护视角转动帧率）", "（既定OFF＝スロット・ホバー・地図・成長を録画から除外／上部HUDは視点回転フレーム保護のため直接合成維持）"],
  ["(창고 정리·처분 후보 제외)", "(Excluded from stash cleanup & disposal suggestions)", "（从仓库清理与出售候选中排除）", "（倉庫整理・処分候補から除外）"],
  ["6방향 라디얼 휠 트리거 키 (클릭 없이 누르고 방향→떼기 · 마우스 측면 버튼 지원)", "6-Way Radial Wheel Trigger Key (hold, flick direction & release · mouse side buttons supported)", "6向快捷轮盘触发键（按住划向方向松开即触发 · 支持鼠标侧键）", "6方向ラジアルホイール起動キー（押して方向へ倒し離すだけ・マウスサイドボタン対応）"],
  ["로 인게임 자동/수동 전환)", " toggles Auto/Manual in-game)", " 可在游戏内切换自动/手动）", " でゲーム内自動/手動切替）"],
  ["(임시·영구 북마크 및 퀘스트 방향·거리 실시간 정렬)", "(Real-time bearing & distance for temp pings, bookmarks & active quests)", "（实时对齐临时/永久书签及任务方位与距离）", "（一時・永久ブックマークおよびクエストの方位・距離をリアルタイム整列）"],
  ["(임시 핑 · 영구 북마크)", "(Temp Pings & Permanent Bookmarks)", "（临时标点 · 永久书签）", "（一時ピン・永久ブックマーク）"],
  ["(나머지 경유지는 작은 기호로 중첩 방지 · 권장)", "(Shows secondary waypoints as compact dots to prevent overlap · Recommended)", "（其余途经点以小圆点显示以防重叠 · 推荐）", "（他の経由地は小さな点で重なり防止・推奨）"],
  ["(꺼두어도 작업 완료·오류 알림은 정상 표시됨)", "(Action completion & error toasts still appear even when off)", "（关闭后操作完成与错误提示仍正常显示）", "（オフでも完了・エラー通知は通常表示）"],
  ["2D 메뉴에서 단축키 바 상시 표시", "Always show Hotkey Bar on 2D menus", "在 2D 菜单界面常驻显示快捷键栏", "2Dメニューでショートカットバーを常時表示"],
  ["항상 펼침", "Always Expanded", "始终展开", "常時展開"],
  ["게임 네이티브 다크 양피지 (#181713 · 권장)", "Game-Native Dark Parchment (#181713 · Recommended)", "游戏原生深色羊皮纸（#181713 · 推荐）", "ゲームネイティブ濃色羊皮紙（#181713・推奨）"],
  ["1. 한글패치 연결", "1. Connect Localization Patch", "1. 连接汉化/韩文补丁", "1. 翻訳パッチ連携"],
  ["카탈로그)", "Catalog)", "目录）", "カタログ）"],
  ["미연결 · 기본 내장명", "Unlinked · Built-in Catalog", "未连接 · 内置默认名称", "未連携・内蔵基本名"],
  ["이 PC에서 한글패치 후보", "Detected localization patch candidates on this PC:", "在此电脑检测到本地化补丁候选", "このPCで翻訳パッチ候補"],
  ["감지됨 —", "detected —", "已检测 —", "検出 —"],
  ["[자동 감지]", "[Auto-Detect]", "[自动检测]", "[自動検出]"],
  ["를 누르거나 아래 목록에서 바로 선택하세요.", "or select directly from the list below.", "或直接从下方列表中选择。", "を押すか下のリストから直接選択してください。"],
  ["스팀 · 한영 병기", "Steam · KO/EN Bilingual", "Steam · 韩英双语", "Steam・韓英併記"],
  ["한영 병기", "KO/EN Bilingual", "韩英双语", "韓英併記"],
  ["한글 전용", "Korean Only", "纯韩文版", "韓国語単体"],
  ["영문 원본", "Original English", "英文原版", "英語原本"],
  ["창고를 열고", "Open your Stash and press", "打开仓库并按", "倉庫を開いて"],
  ["(또는 [1페이지 새로 스캔]) 후 아래로 스크롤해", "(or [Scan Page 1 Fresh]), then scroll down and press", "（或点击 [重新扫描第1页]），随后向下滚动并再次按", "（または［1ページ目を新規スキャン］）後、下へスクロールして"],
  ["를 다시 누르면 겹친 줄이 자동 제거되어 이어집니다.", "again to auto-deduplicate overlapping rows into one board.", "即可自动去除重叠行并拼接成完整仓库面板。", "をもう一度押すと重複行が自動除去されて連結されます。"],
  ["미학습 슬롯을 클릭하면 즉시 영구 학습됩니다.", "Click any '?' unlearned slot to teach its icon permanently.", "点击 '?' 未学习格子即可一键永久学习图标。", "'?' 未学習スロットをクリックすると即時永久学習されます。"],
  ["검색해서 계속 추가 가능 · 지도 점/H배지 클릭 시 다중 선택", "Search & stack multiple items · click map dots / H-badges to multi-select", "可连续搜索叠加多项 · 点击地图点位/H徽章加入多选篮", "検索して連続追加可能・地図の点/Hバッジクリックで複数選択"],
  ["지하 층 고해상도 지도 타일을 불러오지 못했습니다 (오프라인 또는 외부 타일 응답 지연 · 핀 좌표는 정상 표시 중).", "Could not load underground HD map tiles (offline or tile timeout · tactical pins remain accurate).", "未能加载地下层高清地图瓦片（离线或响应超时 · 标点坐标仍正常显示）。", "地下階層の高解像度タイルを読み込めませんでした（オフラインまたは応答遅延・ピン座標は正常表示中）。"],
  ["지하 층 타일 원본 정보가 등록되지 않아 윤곽선과 핀 좌표만 표시합니다 (지상 지도 3종은 기본 내장됨).", "No external tile source registered for this floor; showing corridor outline & pins (all 3 surface maps are built-in).", "该地下层未注册外部瓦片源，仅显示轮廓与标点（3张地面地图均已内置）。", "地下タイル元情報が未登録のため輪郭とピン座標のみ表示します（地上マップ3種は内蔵済み）。"],
  ["↻ 타일 다시 불러오기", "↻ Retry Failed Tiles", "↻ 重新加载失败瓦片", "↻ タイルを再読み込み"],
  ["현재 경험치", "Current XP", "当前经验值", "現在の経験値"],
  ["미동기화 (인게임 경험치 탭에서 [ 키 누르기)", "Not synced (press [ on the in-game XP tab)", "未同步（请在游戏内经验页按 [ 键）", "未同期（ゲーム内経験値タブで [ キーを押す）"],
  ["미동기화 (", "Not synced (", "未同步（", "未同期（"],
  ["경험치 탭에서 [ 키 누르기)", "press [ on XP tab)", "在经验页按 [ 键）", "経験値タブで [ キー）"],
  ["키로 능력·숙련·경험치·직업 통합 동기화", "key syncs Abilities, Mastery, XP & Professions together", "键一键同步能力·专精·经验·双职业", "キーで能力・熟練・経験値・職業を一括同期"],
  ["영구 계승 7티어 스킬 선택", "Select Prestige Permanent Tier-7 Carryover Skill", "选择转生永久继承的 7 阶技能", "永久継承Tier7スキルを選択"],
  ["후 Lv.1부터 0pt 영구 유지)", "kept permanently from Lv.1 at 0pt)", "后从 Lv.1 起 0pt 永久保留）", "後 Lv.1から0ptで永久維持）"],
  ["프레스티지로 유지 중인 7티어 스킬을 체크하면 숙련 플래너 91pt 예산에서 0pt로 처리되고 티어 잠금이 자동 해제됩니다.", "Checking Tier-7 skills kept via Prestige counts them as 0pt in the 91pt Mastery Planner budget and unlocks their tier gate.", "勾选通过转生保留的 7 阶技能后，在专精规划器 91pt 预算中按 0pt 计算并自动解除阶数锁定。", "プレステージで維持中のTier7スキルにチェックを入れると、熟練プランナーの91pt予算で0pt扱いとなりティア制限が自動解除されます。"],
  ["능력 선행 & 추천 조합", "Ability Milestones & Synergy", "角色能力解锁与推荐搭配", "能力解放＆推奨シナジー"],
  ["숙련(해골·세부)", "Mastery (Skull / Sub-tree)", "专精（骷髅/子系）", "熟練（骸骨・詳細）"],
  ["숙련(", "Mastery (", "专精（", "熟練（"],
  ["화면에서", "screen, press", "界面按", "画面で"],
  ["키로 스캔한 뒤, 잘못 읽혔거나 바뀐 스킬은 아래", "to scan, then fine-tune any misread or changed skill below with", "键扫描后，如有误读或变动可在下方使用", "キーでスキャン後、誤読や変更スキルは下の"],
  ["− / + (또는 좌클릭 +1 · 우클릭 −1)", "− / + (or Left-click +1 · Right-click −1)", "− / +（或左键 +1 · 右键 −1）", "− / +（または左クリック+1・右クリック−1）"],
  ["으로 하나씩 편하게 조절하세요.", "one point at a time.", "逐点轻松调整。", "で1つずつ調整できます。"],
  ["스킬을 한 번에 다 지우지 않고 개별 스킬마다", "Adjust each skill individually by", "无需一次性清空全部技能，可按单个技能每次", "スキルを一括消去せず個別スキルごとに"],
  ["씩 올리거나 내릴 수 있습니다.", "up or down without wiping everything.", "逐步增减。", "ずつ増減できます。"],
  ["키로 스캔하거나 우측", "key to scan, or click", "键扫描，或点击右侧", "キーでスキャンするか右側の"],
  ["[🎮 타일에서 보유 스킬 +/− 찍기]", "[🎮 Edit Owned Skills +/− on Tiles]", "[🎮 在方格上增减已有技能 +/−]", "[🎮 タイルで所持スキル+/−調整]"],
  ["로 원하는 스킬만 하나씩 올릴 수 있습니다.", "to adjust owned skills one by one.", "逐个调整所需技能。", "で任意のスキルを1つずつ上げられます。"],
  ["계획을 저장하거나 선택하면", "Once you save or select a plan,", "保存或选择路线后，", "計画を保存または選択すると"],
  ["오버레이에 내 목표 순서가 표시됩니다.", "overlay displays your target upgrade order.", "覆盖层将显示您的目标加点顺序。", "オーバーレイに目標順序が表示されます。"],
  ["— 사람마다 원하는 육성이 다르므로", "— Since every player prefers a different build,", "— 每位玩家的养成偏好不同，不会自动强加", "— プレイヤーごとに育成方針が異なるため"],
  ["추천 스킬을 강제로 채우지 않습니다.", "preset skills are never forced automatically.", "推荐技能。", "推奨スキルを強制適用しません。"],
  ["좌측", "Use left", "可在左侧", "左側の"],
  ["에서 나만의 트리를 직접 만들어 저장하거나, 아래에서", "to build & save your own tree, or pick a", "中自行创建并保存路线，或在下方选择", "で自作ツリーを保存するか、下から"],
  ["프리셋을 선택해 적용할 수 있습니다.", "preset below when desired.", "预设路线进行应用。", "プリセットを選択して適用できます。"],
  ["참고용 커뮤니티 추천 프리셋 펼쳐 보기", "Browse Optional Community Reference Presets", "展开社区参考推荐预设", "参考用コミュニティ推奨プリセットを表示"],
  ["선택 시에만", "applied only when selected", "仅在选择时", "選択時のみ"],
  ["핵심", "Core", "核心", "コア"],
  ["추천:", "Recommended:", "推荐角色:", "推奨:"],
  ["숙련 화면과 같은 네모칸에서", "Mastery grid tiles: use", "同款专精方格中，通过", "熟練画面と同じ四角タイルで"],
  ["좌클릭(+1) · 우클릭(−1)", "Left-click (+1) · Right-click (−1)", "左键(+1) · 右键(−1)", "左クリック(+1)・右クリック(−1)"],
  ["좌클릭+1/우클릭−1", "L-Click +1 / R-Click −1", "左键+1/右键−1", "左クリック+1/右クリック−1"],
  ["으로 직접 스킬 순서를 찍어보고,", "to plan your skill order virtually, and", "虚拟演练加点顺序，", "で直接スキル順序を試し、"],
  ["오버레이에 적용합니다.", "overlay immediately upon saving.", "覆盖层保存即生效。", "オーバーレイへ即時反映します。"],
  ["내 현재", "Edit My", "调整当前", "現在の"],
  ["보유 스킬 조절", "Owned Skills", "已有技能", "所持スキル調整"],
  ["순서대로 타일을 클릭해 Lv.10→100 육성 순서를 계획합니다.", "Click tiles in order to plan your Lv.10→100 progression.", "按顺序点击方格以规划 Lv.10→100 养成路线。", "順番にタイルをクリックして Lv.10→100 育成順を計画します。"],
  ["잔여", "Remaining", "剩余", "残り"],
  ["스킬 네모칸에 마우스를 올리면 상세 효과·선행 조건을 표시합니다.", "Hover any skill tile to view its detailed effect & prerequisites.", "将鼠标悬停在技能方格上即可查看详细效果与前置条件。", "スキルタイルにマウスを乗せると詳細効果・前提条件を表示します。"],
  ["좌클릭 = +1 투자 · 우클릭 = −1 회수", "Left-click = +1 Invest · Right-click = −1 Refund", "左键 = +1 投入 · 右键 = −1 撤回", "左クリック = +1 投資 · 右クリック = −1 回収"],
  ["우클릭 = −1 회수", "Right-click = −1 Refund", "右键 = −1 撤回", "右クリック = −1 回収"],
  ["회수", "Refund", "撤回", "回収"],
  ["투자 순서", "Investment Order", "加点顺序", "投資順序"],
  ["좌측 네모 스킬 타일을", "Left-click skill tiles on the left", "请左键点击左侧技能方格", "左側の四角いスキルタイルを"],
  ["좌클릭", "Left-click", "左键点击", "左クリック"],
  ["해 1레벨(Lv.10)부터 찍을 순서를 가상으로 구성해 보세요!", "to virtually build your upgrade order starting from Lv.10!", "从第1点(Lv.10)开始虚拟规划加点顺序！", "して Lv.10 からの取得順序を仮想構成してみましょう！"],
  ["저장하면 SQLite에 영구 보관되며", "Saved permanently in local SQLite and applied to", "保存后将永久存入本地 SQLite 并立即同步至", "保存するとSQLiteに永久保存され、"],
  ["숙련 순위·화살표에 즉시 반영됩니다.", "Mastery rank badges & arrows immediately.", "专精顺位与箭头指引。", "熟練順位・矢印へ即時反映されます。"],
  ["평판 기준 예상가", "Rep. Est. Payout", "声望预估价", "評判基準予想価"],
  ["평판 예상가", "Rep. Est.", "声望预估", "評判予想価"],
  ["기록 매입가", "Recorded Quote", "实录收购价", "記録買取価"],
  ["(기본 기준가)", "(Catalog Base)", "（基础原价）", "（基本基準価）"],
  ["기본 기준가", "Catalog Base", "基础原价", "基本基準価"],
  ["평판 예상 최고", "Best Rep. Est.", "声望预估最高", "評判予想最高"],
  ["상인 기록 매입가 (직접 확인한 실제 거래가 기록)", "Recorded Trader Quotes (actual observed vendor payouts)", "实录商人收购价（手动记录的实际成交价）", "商人記録買取価（直接確認した実取引価格）"],
  ["기록된 상인 매입가가 없습니다.", "No recorded trader quotes yet.", "尚无已记录的商人收购价。", "記録された商人買取価はありません。"],
  ["상인/거래처명", "Trader / Vendor", "商人/交易处名称", "商人・取引先名"],
  ["기록", "Record", "记录", "記録"],
  ["동화 단위 입력 (100동 = 1실 · 100실 = 1금)", "Enter in copper units (100c = 1s · 100s = 1g)", "按铜币单位输入（100铜 = 1银 · 100银 = 1金）", "銅貨単位で入力（100銅 = 1銀・100銀 = 1金）"],
  ["환산 표시:", "Converted:", "换算显示:", "換算表示:"],
  ["위 금액은 평판 단계(I~V, 단계당 +5%) 기준 예상가이며 확정 매입가가 아닙니다. 상점 갱신 주기마다 80%~120% 변동 배율이 적용되며, 직접 입력한 실제 거래가는 아래 '상인 기록 매입가'에 별도로 구분됩니다.", "Amounts above are reputation-based estimates (Ranks I–V, +5%/rank), not fixed payouts. Vendor cycles roll an 80%–120% multiplier; manually entered payouts are tracked separately under 'Recorded Trader Quotes' below.", "以上金额为按声望等级（I~V，每级+5%）估算的参考价而非固定收购价。商店刷新周期会浮动 80%~120%，手动录入的真实成交价在下方“实录商人收购价”中单独区分。", "上記金額は評判段階（I〜V、段階あたり+5%）基準の予想価であり確定値ではありません。商店更新周期ごとに80%〜120%の変動倍率が適用され、直接入力した実取引価格は下の「商人記録買取価」に区別されます。"],
  // Layout resizer & onboarding tooltips
  ["테두리를 드래그해 왼쪽 메뉴 너비 조절 · 더블클릭: 기본 크기", "Drag border to resize sidebar width · Double-click: reset default size", "拖动边框调整左侧菜单宽度 · 双击：恢复默认宽度", "境界をドラッグして左メニュー幅を調整・ダブルクリック：基本サイズ"],
  ["엑셀 칸처럼 좌우로 드래그해 크기 조절 · 더블클릭: 기본 비율 복원", "Drag left/right like Excel columns to resize · Double-click: restore default ratio", "像 Excel 列一样左右拖动调整比例 · 双击：恢复默认比例", "Excel列のように左右ドラッグで幅調整・ダブルクリック：基本比率に復元"],
  ["엑셀 셀처럼 우측 테두리를 드래그해 창고 크기 확대/축소 · 더블클릭: 기본 크기", "Drag right border to scale Stash grid · Double-click: restore default size", "拖动右边框缩放仓库面板大小 · 双击：恢复默认大小", "右端をドラッグして倉庫サイズを拡大/縮小・ダブルクリック：基本サイズ"],
  ["엑셀처럼 드래그해 조절한 모든 창·창고 크기를 기본값으로 복원", "Reset all dragged panel & stash sizes back to defaults", "将所有拖拽调整过的面板与仓库尺寸恢复为默认值", "ドラッグ調整した全パネル・倉庫サイズを初期値に復元"],
  ["ZIP 내부에 한글 전용판과 한영 병기판이 함께 있을 때 선택할 버전", "Preferred variant when a patch ZIP contains both Korean-only and KO/EN Bilingual files", "当补丁 ZIP 同时包含纯韩文与韩英双语版时优先选用的版本", "パッチZIP内に韓国語単体と韓英併記が両方ある場合の優先版"],
  ["한글패치 ZIP에 두 버전이 함께 들어있을 때 적용할 번역본 선택", "Select which variant to apply when a patch ZIP bundles two editions", "当补丁 ZIP 内含两个版本时选择要应用的译本", "パッチZIPに2種類同梱されている場合の適用版を選択"],
  ["PC에서 감지된 한글패치 후보 중 원하는 파일을 직접 골라 적용합니다", "Pick and apply a detected localization patch file on this PC", "从本机检测到的补丁候选中直接选择并应用", "PC上で検出された翻訳パッチ候補から直接選んで適用します"],
  // Quests & Map tooltips and controls
  ["지나간 미완료·완료 일일 퀘스트를 한 번에 초기화합니다 (1클릭 되돌리기 가능)", "Reset expired incomplete/completed daily quests at once (1-click Undo supported)", "一键重置过期未完成/已完成的日常任务（支持一键撤销）", "期限切れの未完了・完了デイリーを一括リセット（1クリック元に戻す対応）"],
  ["직전 퀘스트 리셋·동기화·상태 변경 되돌리기", "Undo the last quest reset, F5 sync, or status change", "撤销上一次任务重置、F5 同步或状态变更", "直前のクエストリセット・同期・状態変更を元に戻す"],
  ["이 퀘스트 진행 해제·초기화 (다음 F5 스캔 시 자동 재인식 가능)", "Clear & reset this quest (can be auto-detected again on next F5 scan)", "清除并重置此任务进度（下次 F5 扫描可自动重新识别）", "このクエストの進行を解除・初期化（次回F5スキャンで自動再認識可能）"],
  ["HUNGER Companion 기준 지상·지하 보스 스폰 지점을 웹 지도와 인게임 M 지도에 동시 표시 (인게임 Alt+G 지원)", "Display surface & dungeon Boss Spawn points on both Web Map and In-Game M-Map (Alt+G supported)", "在网页地图与游戏内 M 地图同步显示地面/地牢 Boss 刷新点（支持游戏内 Alt+G）", "地上・地下ボス出現地点をWeb地図とゲーム内M地図に同時表示（Alt+G対応）"],
  ["내가 발견한 채집 장소·자원 위치를 연속 클릭으로 여러 곳 찍어 인게임 M 지도에 표시", "Continuously click to mark custom gathering spots on the Web & In-Game M-Map", "连续点击标记多处自定义采集点并同步显示在游戏内 M 地图", "発見した採集場所を連続クリックで複数記録しゲーム内M地図に表示"],
  ["현재 층의 보스 출현 지점을 다중 선택 바구니에 담아 최단 보스런 동선을 계산합니다", "Add all boss spawns on this floor to the Route Basket to compute the shortest Boss Run", "将本层所有 Boss 刷新点加入多选路线篮以计算最短速刷路线", "現在階層のボス出現地点をルートバスケットに追加し最短周回ルートを計算"],
  ["게임 안 M 지도 오버레이에 선택한 채집·파밍 노드를 함께 띄웁니다 (인게임 Alt+G로도 즉시 전환)", "Show selected gathering & loot nodes on the In-Game M-Map overlay (toggleable via Alt+G)", "在游戏内 M 地图覆盖层同步显示所选采集与搜刮节点（也可按 Alt+G 切换）", "ゲーム内M地図オーバーレイに選択した採集・ファーミングノードを表示（Alt+G切替対応）"],
  ["파티원이 공유한 PA-ROUTE:v1:... 코드를 붙여넣어 선택 바구니에 합치기", "Paste a squadmate's PA-ROUTE:v1:... code to merge into the Route Basket", "粘贴队友分享的 PA-ROUTE:v1:... 路线代码并合并至路线篮", "仲間が共有した PA-ROUTE:v1:... コードを貼り付けてルートバスケットに結合"],
  ["헝거 컴패니언 Ctrl+S HTML 추가", "Import saved HUNGER Companion (Ctrl+S) HTML", "导入保存的 HUNGER Companion (Ctrl+S) HTML", "HUNGER Companion (Ctrl+S) HTMLを取り込み"],
  ["클릭해 웹 + 인게임 M 지도에 동시 추가", "Click to add to both Web Map & In-Game M-Map", "点击同时添加至网页地图与游戏内 M 地图", "クリックでWeb地図＋ゲーム内M地図に同時追加"],
  ["(클릭: 동선 바구니 담기)", "(Click: add to Route Basket)", "（点击：加入路线篮）", "（クリック：ルートバスケットに追加）"],
  ["표시/숨김 토글", "Toggle Show / Hide", "切换显示 / 隐藏", "表示 / 非表示を切替"],
  ["확률 상세", "Drop Rate Details", "掉落概率详情", "確率詳細"],
  ["레이어 제거", "Remove Layer", "移除图层", "レイヤーを削除"],
  // Growth & Mastery Planner labels, tooltips & placeholders
  ["저장 즉시 인게임", "and apply immediately to In-Game", "保存后立即在游戏内", "保存後すぐゲーム内"],
  ["커스텀 빌드 이름 (예: 내 생존+파밍 트리)", "Custom build name (e.g. My Survival + Loot Tree)", "自定义路线名称（例：我的生存+搜刮路线）", "カスタムビルド名（例：生存＋ファーミング構成）"],
  ["오버레이 강조 색상", "Overlay accent color", "覆盖层高亮颜色", "オーバーレイ強調色"],
  ["현재 내 캐릭터가 인게임에서 찍어둔 스킬 상태에서 이어서 계획", "Continue planning from your character's currently scanned in-game skills", "从当前角色游戏内已加点的技能状态继续规划", "現在のゲーム内習得スキル状態から続けて計画"],
  ["참고용 추천 프리셋이 필요할 때만 선택해 불러옵니다", "Load an optional reference preset only when desired", "仅在需要参考时选择并加载预设路线", "参考用プリセットが必要な時のみ選択して読み込みます"],
  ["스킬을 한 번에 다 지우지 않고 개별 스킬마다 1포인트씩 올리거나 내릴 수 있습니다.", "Adjust each skill individually by 1 pt up or down without wiping everything.", "无需一次性清空全部技能，可按单个技能每次 1 点逐步增减。", "スキルを一括消去せず個別スキルごとに 1ptずつ増減できます。"],
  ["전체 로드맵 단계 펼쳐 보기", "Show All Roadmap Stages", "展开全部路线步骤", "全ロードマップ段階を表示"],
  ["활성 빌드 세부 단계 수동 조절", "Active Build Step Manual Control", "当前路线分步手动调节", "有効ビルド段階の手動調整"],
  ["PA-BUILD:v1 공유 코드 복사", "Copy PA-BUILD:v1 build share code", "复制 PA-BUILD:v1 路线分享代码", "PA-BUILD:v1 共有コードをコピー"],
  ["지인의 PA-BUILD:v1 코드 불러오기", "Import a PA-BUILD:v1 build share code", "导入他人的 PA-BUILD:v1 路线分享代码", "PA-BUILD:v1 共有コードを読み込み"],
  ["Lv.100 프레스티지 시 7티어 스킬 1개를 영구 계승(0pt · Lv.1부터 활성)", "Keep 1 Tier-7 skill permanently upon Lv.100 Prestige (0pt · active from Lv.1)", "Lv.100 转生时永久继承 1 个 7 阶技能（0pt · Lv.1 起生效）", "Lv.100プレステージ時にTier7スキル1つを永久継承（0pt・Lv.1から有効）"],
  ["할당 pt", "Alloc pt", "分配 pt", "割当 pt"],
  ["스킬 없음", "No skills", "暂无技能", "スキルなし"],
  ["숙련(해골) 카테고리 순위 & 하위 스킬 투자 순서", "Mastery (Skull) Category Priority & Sub-Skill Investment Order", "专精（骷髅）系别优先级与子技能加点顺序", "熟練（骸骨）カテゴリ順位＆サブスキル投資順序"],
  ["키로 해골·세부 화면 위에 바로 표시", "key renders directly over the Skull & Sub-tree screens", "键可直接在骷髅与子系界面上显示", "キーで骸骨・詳細画面の上に直接表示"],
  ["※ 정적 스킬 트리 육성 로드맵입니다(실시간 교전 보조·피해량 계산 미포함). 이미 다른 스킬을 찍었더라도 남은 스킬과 티어 누적 포인트를 기준으로 최적 순서를 자동 재계산합니다.", "* Static skill-tree progression roadmap (zero combat assistance or damage calculator). Even if you invested in other skills, the optimal remaining order is recalculated automatically.", "※ 静态技能树养成路线图（不含任何实时战斗辅助或伤害计算）。即使已加其他技能，也会按剩余技能与阶数累计点数自动重算最优顺序。", "※ 静的スキルツリー育成ロードマップです（戦闘補助・ダメージ計算は一切含みません）。既に別スキルを習得済みでも残りスキルとティア累計ptから最適順を自動再計算します。"],
  ["Lv.10 → Lv.100 (91pt) 단계별 로드맵 & 잔여 포인트 서브 추천", "Lv.10 → Lv.100 (91pt) Step-by-Step Roadmap & Surplus Sub-Picks", "Lv.10 → Lv.100 (91pt) 分步路线图与剩余点数副选推荐", "Lv.10 → Lv.100 (91pt) 段階別ロードマップ＆余剰ptサブ推奨"],
  ["로드맵 단계가 없습니다.", "No roadmap stages.", "暂无路线步骤。", "ロードマップ段階がありません。"],
  ["등록된 빌드 단계가 없습니다.", "No build steps registered.", "尚未登记路线步骤。", "登録されたビルド段階がありません。"],
  ["MetaForge 커뮤니티 고신뢰 합의 분석 (로컬 캐시)", "MetaForge Community High-Confidence Consensus (Local Cache)", "MetaForge 社区高置信度共识分析（本地缓存）", "MetaForge コミュニティ高信頼コンセンサス分析（ローカルキャッシュ）"],
  ["MetaForge 공개 HUNGER 빌드·로드아웃·DB를 3.5초+ 저부하 간격(24시간 캐시)으로 수집해 비전투 공통 코어(Wilson 95% 신뢰 하한)를 분석합니다.", "Fetches public MetaForge HUNGER builds, loadouts & DB at low-load 3.5s+ intervals (24h cache) to analyze non-combat universal core picks (Wilson 95% lower bound).", "以 3.5 秒+低负载间隔（24 小时缓存）采集 MetaForge 公开 HUNGER 配装与数据库，分析非战斗通用核心技能（Wilson 95% 置信下限）。", "MetaForge公開HUNGERビルド・DBを3.5秒以上の低負荷間隔（24時間キャッシュ）で取得し、非戦闘共通コア（Wilson 95%信頼下限）を分析します。"],
  ["독립 실행:", "Standalone:", "独立运行:", "単独実行:"],
  ["인게임 직업 탭", "On the In-Game Profession tab, pressing", "在游戏内职业页按", "ゲーム内職業タブで"],
  ["키 한 번이면 자동 저장·반영됩니다 (아래 버튼은 수동 수정용)", "once auto-saves & syncs (controls below are for manual edits)", "一次即可自动保存并同步（下方按钮供手动修改）", "キー1回で自動保存・反映されます（下は手動修正用）"],
  ["등록된 직업이 없습니다. 인게임 직업 탭에서", "No professions registered. On the In-Game Profession tab, press", "尚未登记职业。请在游戏内职业页按", "登録された職業がありません。ゲーム内職業タブで"],
  ["키로 2직업을 자동 스캔하거나 아래에서 직접 선택해 저장하세요.", "to auto-scan both professions, or select & save manually below.", "自动扫描双职业，或在下方手动选择并保存。", "キーで2職業を自動スキャンするか、下から直接選択して保存してください。"],
  ["(미선택)", "(None)", "（未选择）", "（未選択）"],
  ["채집 1개(수집가/박물학자/보존가) + 제작 1개 조합 권장", "Recommended: 1 Gathering (Scavenger / Naturalist / Conservator) + 1 Crafting", "推荐搭配：1 采集（拾荒者/博物学家/修缮师）+ 1 制作", "推奨構成：採集1つ（スカベンジャー/博物学者/保存修復師）＋製作1つ"],
  ["채집 1(수집가/박물학자/보존가) + 제작 1 조합 권장", "Recommended: 1 Gathering (Scavenger / Naturalist / Conservator) + 1 Crafting", "推荐搭配：1 采集（拾荒者/博物学家/修缮师）+ 1 制作", "推奨構成：採集1つ（スカベンジャー/博物学者/保存修復師）＋製作1つ"],
  ["내 직업 활용 재료 & 다음 등급(Lv.75+) 예정 로드맵", "My Profession Materials & Next-Tier (Lv.75+) Roadmap", "当前职业所需材料与下一阶（Lv.75+）路线图", "現在職業の活用素材＆次ティア（Lv.75+）予定ロードマップ"],
  ["샤토 제작/정제 화면에서", "On the Château Crafting / Refining screen, press", "在庄园制作/精炼界面按", "シャトー製作/精錬画面で"],
  ["샤토 제작/정제 창에서", "On the Château Crafting / Refining screen, press", "在庄园制作/精炼界面按", "シャトー製作/精錬画面で"],
  ["키를 누르면 기술 레벨과 새 레시피 재료가 자동 저장되고 호버·창고 오버레이에 표시됩니다.", "to auto-save skill level & recipe materials for Hover & Stash overlays.", "即可自动保存技能等级与配方材料，并在悬停和仓库覆盖层中提示。", "キーを押すとスキルLvとレシピ素材が自動保存され、ホバー・倉庫オーバーレイに表示されます。"],
  ["직업을 1개 이상 선택하거나 샤토 제작/정제 창에서", "Select at least 1 profession or press", "请至少选择 1 个职业，或在庄园制作/精炼界面按", "職業を1つ以上選択するか、シャトー製作/精錬画面で"],
  ["키를 누르면 현재·다음 등급 재료가 자동으로 표시됩니다.", "on the Château Crafting screen to display current & next-tier materials.", "即可自动显示当前与下一阶所需材料。", "キーを押すと現在・次ティアの素材が自動表示されます。"],
  ["인게임 외형 화면에서 도안 발견 스킨을 선택하고", "On the In-Game Cosmetics screen, select a Schematic Found skin and press", "在游戏内外观界面选中已获图纸皮肤并按", "ゲーム内外見画面で図面発見スキンを選択して"],
  ["키를 누르면 필요한 재료가 자동 등록되며, 창고/루팅 시", "to auto-register required materials, highlighted in", "即可自动登记所需材料，并在仓库/搜刮时以", "キーを押すと必要素材が自動登録され、倉庫/探索時に"],
  ["보라색(스)", "Purple [S]", "紫色 [皮]", "紫色 [外]"],
  ["으로 표시됩니다.", "on Stash & Loot overlays.", "高亮提示。", "で強調表示されます。"],
  ["진행·예정", "Active & Upcoming", "进行中 · 即将解锁", "進行・予定"],
  ["펼쳐 보기", "Expand", "展开查看", "展開して表示"],
  // Settings Drawer labels, tooltips & options
  ["(초록 Q!)", "(Green Q!)", "（绿色 Q!）", "（緑 Q!）"],
  ["(파랑)", "(Blue)", "（蓝色）", "（青）"],
  ["우선 목표 1개만 이름·거리 표시", "Show name & distance for 1 Primary Target only", "仅显示 1 个主目标的名称与距离", "優先目標1つのみ名前・距離を表示"],
  ["(나머지 경유지는 작은 기호로 중첩 방지 · 권장)", "(other waypoints shown as compact ticks to prevent overlap · Recommended)", "（其余途经点以精简刻度显示以防重叠 · 推荐）", "（他の経由地は重なり防止のため小記号表示・推奨）"],
  ["영구 북마크(★)도 상단 나침반에 표시", "Also show Permanent Bookmarks (★) on Top Compass", "在顶部罗盘中同时显示永久书签 (★)", "永久ブックマーク(★)も上部コンパスに表示"],
  ["(기본 숨김)", "(Hidden by default)", "（默认隐藏）", "（初期非表示）"],
  ["항상 표시 (부드러운 60fps 권장)", "Always Visible (Smooth 60fps · Recommended)", "常驻显示（流畅 60fps · 推荐）", "常時表示（滑らかな60fps・推奨）"],
  ["필요할 때만 잠깐 보기 (Alt+V · 평소 자동 숨김)", "Peek on Demand (Alt+V · auto-hidden otherwise)", "按需短暂查看（Alt+V · 平时自动隐藏）", "必要な時だけ一時表示（Alt+V・普段は自動非表示）"],
  ["메뉴·지도에서만 사용 (전투 중 나침반 끔)", "Menus & Map Only (disable compass during 3D play)", "仅在菜单与地图中使用（3D 战斗时关闭罗盘）", "メニュー・地図のみ使用（戦闘中はコンパスOFF）"],
  ["잠깐 보기(", "Peek (", "短暂查看（", "一時表示（"],
  [") 유지 시간", ") Duration", "）持续时间", "）維持時間"],
  ["인게임 지도 영구 북마크 단축키 (지도 열린 동안 작동 · SQLite 영구 저장)", "In-Game Map Permanent Bookmark Hotkey (active while map is open · saved to SQLite)", "游戏内地图永久书签快捷键（打开地图时生效 · 永久保存至 SQLite）", "ゲーム内地図 永久ブックマークキー（地図表示中に有効・SQLite永久保存）"],
  ["인게임 지도 이번 판 임시 경유지 단축키 (①→②→③ 순서 자동 부여 ·", "In-Game Map Session Waypoint Hotkey (auto-numbered ①→②→③ ·", "游戏内地图本局临时途经点快捷键（自动编号 ①→②→③ ·", "ゲーム内地図 今セッション一時ピンキー（①→②→③自動採番・"],
  ["우선 목표 전환)", "cycles Primary Target)", "切换主目标）", "優先目標切替）"],
  ["인게임 지도 북마크 간편 삭제 단축키 (영구·임시 북마크 핀에 커서를 올린 뒤 누름)", "In-Game Map Quick Delete Hotkey (hover a permanent or temp pin on map and press)", "游戏内地图快速删除书签快捷键（鼠标悬停在永久/临时标点上按键）", "ゲーム内地図 ピン簡易削除キー（永久・一時ピンにカーソルを合わせて押す）"],
  ["단축키 도움말 홀드 키 (평소에는 숨기고, 누르는 동안에만 단축키 요약 표시)", "Hotkey Cheat-Sheet Hold Key (hidden normally; shows summary while held)", "快捷键帮助按住键（平时隐藏，仅在按住时显示快捷键摘要）", "ショートカット一覧ホールドキー（普段は非表示、押している間のみ表示）"],
  ["단축키 HUD 표시 위치", "Hotkey Bar Screen Corner", "快捷键栏显示位置", "ショートカットHUD表示位置"],
  ["단축키 안내 HUD 불투명도", "Hotkey Bar Opacity", "快捷键提示栏不透明度", "ショートカットHUD不透明度"],
  ["단축키 HUD 1줄 자동 접기", "Auto-Collapse Hotkey Bar to 1 Line", "快捷键栏自动折叠为单行", "ショートカットHUD 1行自動折りたたみ"],
  ["보유 캐릭터 프로필 관리", "Manage Character Profiles", "角色档案管理", "キャラクタープロフィール管理"],
  ["보유 프로필 관리", "Manage Profiles", "档案管理", "プロフィール管理"],
  ["새 캐릭터 프로필 추가", "Add New Character Profile", "新建角色档案", "新規キャラクタープロフィール追加"],
  ["새 프로필 추가", "Add New Profile", "新建档案", "新規プロフィール追加"],
  ["프로필 생성", "Create Profile", "创建档案", "プロフィール作成"],
  ["프로필 별명 (예: 부캐 에바)", "Profile nickname (e.g. Alt Eva)", "档案别名（例：副号 伊娃）", "プロフィール名（例：サブ エヴァ）"],
  ["프로필 별명 (예: 시즌 2 · 솔로)", "Profile nickname (e.g. Season 2 · Solo)", "档案别名（例：第2赛季 · 单排）", "プロフィール名（例：シーズン2・ソロ）"],
  ["최소 1개의 프로필은 남겨야 합니다", "At least 1 profile must be kept", "至少需保留 1 个档案", "最低1つのプロフィールを残す必要があります"],
  ["가브리엘", "Gabriel", "加百列", "ガブリエル"],
  ["에바", "Eva", "伊娃", "エヴァ"],
  ["휴고", "Hugo", "雨果", "ユーゴ"],
  ["마리", "Marie", "玛丽", "マリー"],
  ["오토", "Otto", "奥托", "オットー"],
  ["세린", "Serine", "瑟琳", "セリーヌ"],
  ["획득 대상", "Loot Target", "拾取目标", "獲得対象"],
  ["가방 포화 시 교체 후보 1칸만 강조", "Highlights only the single best swap slot when bag is full", "背包满载时仅高亮 1 个最佳替换槽位", "バッグ満杯時に交換候補1枠のみ強調"],
  ["실행 시 안전 동의가 완료된 기본 게임으로 바로 시작", "Launch straight into the default safety-approved game on startup", "启动时直接进入已完成安全确认的默认游戏", "起動時に安全同意済みの基本ゲームで直接開始"],
  ["(허브 팝업 생략)", "(Skip Game Hub modal)", "（跳过中心弹窗）", "（ハブ画面を省略）"],
  ["실행 시 시스템 트레이로 조용히 시작", "Start minimized to system tray on launch", "启动时静默最小化至系统托盘", "起動時にシステムトレイへ最小化して開始"],
  ["마스터 DB·키 제외 안전 포맷", "Safe Format (No Master DB / API Keys)", "安全格式（不含主数据库与密钥）", "マスターDB・キー除外の安全形式"],
  ["설계 PC ↔ 게이밍 PC 간 캐릭터 프로필·창고/가방 재고·퀘스트·숙련 트리·외형 소모 현황·지도 영구 북마크·출격 기록·학습된 아이콘만 휴대용 JSON으로 내보내고 복원합니다 (복원 직전 자동", "Export & restore character profiles, stash/bag stock, quests, mastery trees, cosmetics, permanent map bookmarks, raid logs & learned icons as portable JSON across PCs (auto-creates", "在多台电脑间以便携 JSON 导出与恢复角色档案、仓库/背包库存、任务、专精路线、外观进度、永久地图书签、出击记录与已学习图标（恢复前自动生成", "複数PC間でプロフィール・倉庫/バッグ在庫・クエスト・熟練ツリー・外見進捗・永久地図ブックマーク・出撃記録・学習済アイコンのみをJSONで入出力します（復元直前に自動"],
  ["스냅샷 생성).", "snapshot before restore).", "快照）。", "スナップショット作成）。"],
  ["데이터 & 한글패치 가져오기 (웹 1클릭)", "Data & Localization Patch Import (1-Click)", "数据与本地化补丁导入（一键连接）", "データ＆翻訳パッチ取り込み（1クリック）"],
  ["모든 드라이브(C~Z)의 스팀 설치본", "Read-only auto-detection & linking of Steam", "以只读方式自动检测并连接所有盘符 (C~Z) 的 Steam", "全ドライブ(C〜Z)のSteamインストール先"],
  [", 또는 다운로드/바탕화면의 한글패치", "across drives C–Z, or patch", "，以及下载/桌面文件夹中的汉化/韩文补丁", "、またはダウンロード/デスクトップの翻訳パッチ"],
  ["(한글·한영 병기 2폴더 동봉본 포함)과", "(including 2-folder KO / KO+EN bundles) and", "（含纯韩文/韩英双语双文件夹包）与", "（韓国語単体・韓英併記の2フォルダ同梱版含む）と"],
  ["를 읽기 전용으로 자동 분석·연결합니다.", "in Downloads / Desktop.", "。", "を読み取り専用で自動解析・連携します。"],
  ["스팀 locres", "Steam locres", "Steam locres", "Steam locres"],
  ["한글패치 파일", "Patch Files", "补丁文件", "パッチファイル"],
  ["자동 (스팀 설치본·한영 병기 우선)", "Auto (Prefer Steam Install · KO/EN Bilingual)", "自动（优先 Steam 安装目录 · 韩英双语）", "自動（Steam導入済・韓英併記を優先）"],
  ["한글패치 번역 이력 & 1클릭 롤백", "Localization Patch History & 1-Click Rollback", "本地化补丁历史与一键回滚", "翻訳パッチ履歴＆1クリックロールバック"],
  ["원본 기본명 초기화", "Reset to Built-in Names", "恢复内置默认名称", "内蔵基本名にリセット"],
  ["번역 패치 반영됨 (개인 재고·퀘스트 진행도는 롤백 시 100% 보존)", "patched (personal inventory & quest progress are 100% preserved on rollback)", "已应用补丁（回滚时个人库存与任务进度 100% 保留）", "翻訳パッチ反映済（個人在庫・クエスト進行度はロールバック時も100%保持）"],
  ["기록된 한글패치 변경 이력이 없습니다 (원본 카탈로그 명칭 사용 중).", "No localization patch history recorded (using built-in catalog names).", "尚无本地化补丁变更记录（当前使用内置目录名称）。", "記録された翻訳パッチ変更履歴はありません（内蔵カタログ名称を使用中）。"],
  ["빌드 ID:", "Build ID:", "构建 ID:", "ビルドID:"],
  ["📋 빌드 ID 복사", "📋 Copy Build ID", "📋 复制构建 ID", "📋 ビルドIDをコピー"],
  ["🔍 EXE 해시 진단", "🔍 Verify EXE SHA-256", "🔍 校验 EXE 哈希", "🔍 EXEハッシュ診断"],
  ["⚠ 다른 화면에서 활성 캐릭터가 변경되었습니다. 오기록 방지를 위해 다시 불러온 뒤 저장하세요.", "⚠ Active character changed in another view. Reload before saving to prevent cross-profile overwrite.", "⚠ 其他界面已切换当前角色。为防误写，请重新加载后再保存。", "⚠ 別画面で有効キャラクターが変更されました。誤保存防止のため再読み込み後に保存してください。"],
  ["⚠ 다른 화면에서 활성 프로필가 변경되었습니다. 오기록 방지를 위해 다시 불러온 뒤 저장하세요.", "⚠ Active profile changed in another view. Reload before saving to prevent cross-profile overwrite.", "⚠ 其他界面已切换当前档案。为防误写，请重新加载后再保存。", "⚠ 別画面で有効プロフィールが変更されました。誤保存防止のため再読み込み後に保存してください。"],
  ["원정 위험 분리 상태", "Raid Risk & Extraction Breakdown", "出击风险与撤离分离状态", "遠征リスク分離状態"],
  ["탈출 성공 시 총", "If extracted: total", "成功撤离总计", "脱出成功時は計"],
  ["개 확보 · 사망 시 가방", "secured · If KIA: bag loses", "个确保 · 阵亡时背包损失", "個確保・死亡時はバッグ"],
  ["개 손실", "lost", "个损失", "個損失"],
  ["아직 이 아이템의 세부 드롭 위치 데이터가 없습니다.", "No detailed drop-location records for this item yet.", "尚无此物品的详细掉落位置记录。", "このアイテムの詳細ドロップ位置データはまだありません。"],
  ["폴더의", "Run", "可运行文件夹中的", "フォルダ内の"],
  ["를 실행하거나, 헝거 컴패니언 페이지를", "in the app folder, or save a HUNGER Companion page via", "，或将 HUNGER Companion 页面按", "を実行するか、HUNGER Companionページを"],
  ["로 저장해 아래 버튼으로 바로 추가할 수 있습니다.", "and import it with the button below.", "保存后通过下方按钮直接导入。", "で保存して下のボタンから直接追加できます。"],
  ["샤토 상인 평판 기준 예상가 (주기 변동 참고폭 80%~120%)", "Château Trader Reputation Est. Payout (80%–120% cycle range)", "庄园商人声望基准预估价（刷新周期浮动 80%~120%）", "シャトー商人評判基準予想価（更新周期変動幅 80%〜120%）"],
  ["(주기 변동폭", "(Cycle range", "（周期浮动", "（周期変動幅"],
  ["칸당", "Per slot", "每格", "1枠"],
  ["예상", "Est.", "预估", "予想"],
  ["자동 처분 제외: 탄약 · 회복템 · 수리/방어 도구 · 퀘스트(일퀘 포함) · 제작 재료", "Auto-excluded from disposal: Ammo · Healing · Repair/Armor Tools · Quests (incl. Dailies) · Crafting Mats", "自动排除丢弃/清理：弹药 · 恢复品 · 修理/护甲工具 · 任务品（含日常） · 制作材料", "自動処分除外：弾薬・回復品・修理/防護道具・依頼品（日課含む）・製作素材"],
  ["전문", "Specialty", "专精收购", "専門"],
  ["아이템", "Item", "物品", "アイテム"],
];

function escapeRegExpLit(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function isHangulSyllable(ch) {
  if (!ch) return false;
  const code = ch.charCodeAt(0);
  return code >= 0xac00 && code <= 0xd7a3;
}

// Sort longest Korean phrase first (by Unicode code-point count) and compile Hangul word-boundary RegExps
// so short tokens like "저장" or "🔒 잠금" NEVER corrupt longer Hangul words like "저장고" or "🔒 잠금문"!
const COMPILED_PHRASES = [...PHRASE_MAP]
  .sort((a, b) => Array.from(b[0]).length - Array.from(a[0]).length)
  .map((row) => {
    const src = row[0];
    const chars = Array.from(src);
    const pre = isHangulSyllable(chars[0]) ? "(?<![\\uAC00-\\uD7A3])" : "";
    const post = isHangulSyllable(chars[chars.length - 1]) ? "(?![\\uAC00-\\uD7A3])" : "";
    return {
      src,
      re: new RegExp(`${pre}${escapeRegExpLit(src)}${post}`, "g"),
      row,
    };
  });

// Structured multi-token UI pattern rules applied before single-word fallbacks
const PATTERN_RULES = [
  [/\(부족\s*(\d+)개?\)/g, ["(부족 $1개)", "(short $1)", "（缺 $1个）", "（不足 $1個）"]],
  [/현재\s*(\d+)개/g, ["현재 $1개", "Current: $1", "当前 $1 个", "現在 $1個"]],
  [/스킬을 한 번에 다 지우지 않고 개별 스킬마다\s*(\d+)포인트씩 올리거나 내릴 수 있습니다\./g, ["스킬을 한 번에 다 지우지 않고 개별 스킬마다 $1포인트씩 올리거나 내릴 수 있습니다.", "Adjust each skill individually by $1 pt up or down without wiping everything.", "无需一次性清空全部技能，可按单个技能每次 $1 点逐步增减。", "スキルを一括消去せず個別スキルごとに $1ptずつ増減できます。"]],
  [/전체 로드맵 단계 펼쳐 보기\s*\((\d+)단계([^)]*)\)/g, ["전체 로드맵 단계 펼쳐 보기 ($1단계$2)", "Show All Roadmap Stages ($1 stages$2)", "展开全部路线步骤（$1步$2）", "全ロードマップ段階を表示（$1段階$2）"]],
  [/활성 빌드 세부 단계 수동 조절\s*\((\d+)단계\)/g, ["활성 빌드 세부 단계 수동 조절 ($1단계)", "Active Build Step Manual Control ($1 steps)", "当前路线分步手动调节（$1步）", "有効ビルド段階の手動調整（$1段階）"]],
  [/완료\/선행\s*(\d+)개\s*숨김/g, ["완료/선행 $1개 숨김", "$1 completed/passed hidden", "已隐藏 $1 个已完成/前置", "完了・前提 $1件 非表示"]],
  [/후속 스토리 체인\s*(\d+)단계\s*펼쳐 보기/g, ["후속 스토리 체인 $1단계 펼쳐 보기", "Show $1 upcoming story steps", "展开后续 $1 步主线任务", "後続ストーリー $1段階を表示"]],
  [/미수락 반복 · 탐험 의뢰\s*(\d+)건\s*펼쳐 보기/g, ["미수락 반복 · 탐험 의뢰 $1건 펼쳐 보기", "Show $1 inactive repeatable quests", "展开 $1 项未接日常/探索委托", "未受注の反復・探索クエスト $1件を表示"]],
  [/총\s*(\d+)단계/g, ["총 $1단계", "$1 steps total", "共 $1 步", "全 $1 段階"]],
  [/(\d+)단계/g, ["$1단계", "$1 steps", "$1步", "$1段階"]],
  [/\+\s*상위\s*(\d+)종\s*한번에 추가/g, ["+ 상위 $1종 한번에 추가", "+ Add Top $1 Items at Once", "+ 一键添加前 $1 种", "+ 上位 $1種を一括追加"]],
  [/M 지도\s*(\d+)곳\s*활성/g, ["M 지도 $1곳 활성", "$1 active on M-Map", "M地图已启用 $1 处", "M地図 $1箇所 有効"]],
  [/활성\s*(\d+)/g, ["활성 $1", "Active $1", "已启用 $1", "有効 $1"]],
  [/던전\s*(\d+)종/g, ["던전 $1종", "$1 Dungeons", "地牢 $1 处", "ダンジョン $1箇所"]],
  [/오프라인 캐시 완료\s*\((\d+)\/(\d+)\)/g, ["오프라인 캐시 완료 ($1/$2)", "Offline Cached ($1/$2)", "离线缓存完成 ($1/$2)", "オフラインキャッシュ完了 ($1/$2)"]],
  [/고해상도 타일 자동 캐싱 중\s*\((\d+)\/(\d+)\)/g, ["고해상도 타일 자동 캐싱 중 ($1/$2)", "Caching HD Tiles ($1/$2)", "正在缓存高清瓦片 ($1/$2)", "高解像度タイル自動キャッシュ中 ($1/$2)"]],
  [/주요 입구 · 열쇠 · 금고\s*\((\d+)곳\)/g, ["주요 입구 · 열쇠 · 금고 ($1곳)", "Key Entrances · Keys · Vaults ($1)", "主要入口 · 钥匙 · 宝库 ($1处)", "主要入口・鍵・金庫 ($1箇所)"]],
  [/저장된 영구 북마크\s*\((\d+)개 · 클릭해 확인\)/g, ["저장된 영구 북마크 ($1개 · 클릭해 확인)", "Saved Permanent Bookmarks ($1 · click to inspect)", "已保存永久书签（$1个 · 点击查看）", "保存済み永久ブックマーク（$1個 · クリックで確認）"]],
  [/이번 세션 임시 북마크\s*\((\d+)개 · 인게임 방향 HUD 표시 중\)/g, ["이번 세션 임시 북마크 ($1개 · 인게임 방향 HUD 표시 중)", "Session Temp Pings ($1 · active on Top Compass HUD)", "本局临时标记（$1个 · 顶部罗盘显示中）", "今セッション一時ピン（$1個 · 上部コンパス表示中）"]],
  [/누적 표시 중인 파밍 아이템\s*\((\d+)종\)/g, ["누적 표시 중인 파밍 아이템 ($1종)", "Active Pinned Loot Layers ($1)", "当前叠加显示的搜刮物品（$1种）", "累積表示中のファーミング品（$1種）"]],
  [/전체 핫스팟 일괄 핑\s*\((\d+)곳\)/g, ["전체 핫스팟 일괄 핑 ($1곳)", "Pin All Hotspots ($1)", "一键标记全部高密点（$1处）", "全ホットスポット一括ピン（$1箇所）"]],
  [/다중 선택 노드\s*\((\d+)곳 선택됨 · 지도 점을 계속 클릭해 연속 추가\)/g, ["다중 선택 노드 ($1곳 선택됨 · 지도 점을 계속 클릭해 연속 추가)", "Route Basket ($1 picked · click map dots to add more)", "多选路线篮（已选 $1 处 · 继续点击地图点位可连续添加）", "ルート選択バスケット（$1箇所選択中 · 地図上の点をクリックして連続追加）"]],
  [/현재 층 보스\s*(\d+)곳\s*동선 담기/g, ["현재 층 보스 $1곳 동선 담기", "Add $1 Floor Bosses to Route", "将本层 $1 处头目加入路线", "この階層のボス $1箇所をルートに追加"]],
  [/달성\s*(\d+)\s*\/\s*(\d+)종/g, ["달성 $1 / $2종", "Completed $1 / $2", "已达成 $1 / $2", "達成 $1 / $2"]],
  [/채택\s*([\d.]+)%\s*\(W95\s*([\d.]+)%\)/g, ["채택 $1% (W95 $2%)", "Pick $1% (W95 $2%)", "采用率 $1% (W95 $2%)", "採用 $1% (W95 $2%)"]],
  [/보유\s*(\d+)pt/g, ["보유 $1pt", "Owned $1pt", "已有 $1pt", "所持 $1pt"]],
  [/투자\s*(\d+)pt/g, ["투자 $1pt", "Invested $1pt", "已投 $1pt", "投資 $1pt"]],
  [/할당\s*(\d+)/g, ["할당 $1", "Alloc $1", "分配 $1", "割当 $1"]],
  [/잔여\s*(\d+)pt/g, ["잔여 $1pt", "Rem $1pt", "剩余 $1pt", "残り $1pt"]],
  [/목표\s*(\d+)pt/g, ["목표 $1pt", "Target $1pt", "目标 $1pt", "目標 $1pt"]],
  [/최대\s*(\d+)pt/g, ["최대 $1pt", "Max $1pt", "最高 $1pt", "最大 $1pt"]],
  [/현\s*(\d+)/g, ["현 $1", "Now $1", "现 $1", "現 $1"]],
  [/다음 해금:\s*Lv\.(\d+)\s*\(\+(\d+)Lv\)/g, ["다음 해금: Lv.$1 (+$2Lv)", "Next Unlock: Lv.$1 (+$2Lv)", "下次解锁: Lv.$1 (+$2Lv)", "次の解放: Lv.$1 (+$2Lv)"]],
  [/손상 타일\s*(\d+)장\s*감지\s*\(검증\s*(\d+)\/(\d+)\s*·\s*파일\s*(\d+)개\)/g, ["손상 타일 $1장 감지 (검증 $2/$3 · 파일 $4개)", "$1 Corrupt Tile(s) (Verified $2/$3 · Files $4)", "检测到 $1 张损坏瓦片（已验证 $2/$3 · 文件 $4个）", "破損タイル $1枚検出（検証 $2/$3・ファイル $4個）"]],
  [/오프라인 캐시 검증\s*\((\d+)\/(\d+)\s*·\s*파일\s*(\d+)개\)/g, ["오프라인 캐시 검증 ($1/$2 · 파일 $3개)", "Offline Verified ($1/$2 · Files $3)", "离线缓存已验证（$1/$2 · 文件 $3个）", "オフライン検証済（$1/$2・ファイル $3個）"]],
  [/오프라인 캐시 완료\s*\((\d+)\/(\d+)\s*·\s*검증\s*(\d+)장\)/g, ["오프라인 캐시 완료 ($1/$2 · 검증 $3장)", "Offline Cached ($1/$2 · Verified $3)", "离线缓存完成（$1/$2 · 已验证 $3张）", "オフラインキャッシュ完了（$1/$2・検証 $3枚）"]],
  [/고해상도 타일 자동 캐싱 중\s*\((\d+)\/(\d+)\s*·\s*검증\s*(\d+)장\)/g, ["고해상도 타일 자동 캐싱 중 ($1/$2 · 검증 $3장)", "Caching HD Tiles ($1/$2 · Verified $3)", "正在缓存高清瓦片（$1/$2 · 已验证 $3张）", "高解像度タイル自動キャッシュ中（$1/$2・検証 $3枚）"]],
  [/지하 층 고해상도 지도 타일\s*(\d+)\/(\d+)장을 불러오지 못했습니다[^.]*\./g, ["지하 층 고해상도 지도 타일 $1/$2장을 불러오지 못했습니다.", "Failed to load $1/$2 underground HD map tiles (pins remain accurate).", "未能加载 $1/$2 张地下层高清地图瓦片（标点坐标仍正常显示）。", "地下階層の高解像度タイル $1/$2枚を読み込めませんでした（ピン座標は正常表示中）。"]],
  [/(\d+)초 후 1줄/g, ["$1초 후 1줄", "1-line after $1s", "$1秒后折叠为1行", "$1秒後に1行折りたたみ"]],
  [/\(부족\s*(\d+)개?\)/g, ["(부족 $1개)", "(short $1)", "（缺 $1个）", "（不足 $1個）"]],
  [/현재\s*(\d+)개/g, ["현재 $1개", "Current: $1", "当前 $1 个", "現在 $1個"]],
  [/투자\s*(\d+)\s*\/\s*(\d+)pt\s*·\s*서브 여유\s*(\d+)pt/g, ["투자 $1 / $2pt · 서브 여유 $3pt", "Invested $1 / $2pt · Surplus $3pt", "已投 $1 / $2pt · 副选余量 $3pt", "投資 $1 / $2pt・サブ余剰 $3pt"]],
  [/전체 로드맵 단계 펼쳐 보기\s*\((\d+)단계([^)]*)\)/g, ["전체 로드맵 단계 펼쳐 보기 ($1단계$2)", "Show All Roadmap Stages ($1 stages$2)", "展开全部路线步骤（$1步$2）", "全ロードマップ段階を表示（$1段階$2）"]],
  [/활성 빌드 세부 단계 수동 조절\s*\((\d+)단계\)/g, ["활성 빌드 세부 단계 수동 조절 ($1단계)", "Active Build Step Manual Control ($1 steps)", "当前路线分步手动调节（$1步）", "有効ビルド段階の手動調整（$1段階）"]],
  [/잔여 포인트\s*(\d+)/g, ["잔여 포인트 $1", "Remaining $1 pt", "剩余点数 $1", "残りポイント $1"]],
  [/성장 외형\s*Lv\.(\d+)\s*\(-(\d+)Lv\)/g, ["성장 외형 Lv.$1 (-$2Lv)", "Level Cosmetic Lv.$1 (-$2Lv)", "成长外观 Lv.$1 (-$2Lv)", "成長外見 Lv.$1 (-$2Lv)"]],
  [/성장 외형\s*Lv\.(\d+)/g, ["성장 외형 Lv.$1", "Level Cosmetic Lv.$1", "成长外观 Lv.$1", "成長外見 Lv.$1"]],
  [/최소\s*(\d+)개\s*유지/g, ["최소 $1개 유지", "Keep at least $1", "至少保留 $1 个", "最低$1個維持"]],
  [/클릭 시 웹 지도와 인게임 M 지도에 \[([^\]]+)\] 노드를 즉시 띄웁니다/g, ["클릭 시 웹 지도와 인게임 M 지도에 [$1] 노드를 즉시 띄웁니다", "Click to toggle [$1] nodes on both Web Map & In-Game M-Map", "点击在网页地图与游戏内 M 地图上即时显示 [$1] 节点", "クリックでWeb地図とゲーム内M地図に [$1] ノードを即時表示"]],
  [/감지됨\(스팀 라이브러리\s*(\d+)곳 탐색\):/g, ["감지됨(스팀 라이브러리 $1곳 탐색):", "Detected ($1 Steam library scanned):", "已检测（扫描 $1 处 Steam 库）:", "検出済（Steamライブラリ $1箇所探索）:"]],
  [/활성 아이템\s*(\d+)종\s*중/g, ["활성 아이템 $1종 중", "Out of $1 active items,", "在 $1 种启用物品中，", "有効アイテム $1種中"]],
  [/활성 아이템\s*(\d+)종/g, ["활성 아이템 $1종", "$1 Active Items", "已启用物品 $1 种", "有効アイテム $1種"]],
  [/(\d+)포인트씩/g, ["$1포인트씩", "$1 pt at a time", "$1点", "$1ptずつ"]],
];

// Dynamic numeric counter suffixes (`12종`, `5건`, `18칸`, `7곳`, `4줄`, `3회`, `10개`, `8초`, `15포인트`)
// Negative Hangul lookahead `(?![\uAC00-\uD7A3])` prevents `1회수` from mutating into `1x수`!
const NUMERIC_SUFFIX_RULES = [
  [/(\d+)\s*포인트(?![\uAC00-\uD7A3])/g, ["$1포인트", "$1 pt", "$1点", "$1pt"]],
  [/(\d+)\s*레벨(?![\uAC00-\uD7A3])/g, ["$1레벨", "Lv.$1", "$1级", "Lv.$1"]],
  [/(\d+)\s*종(?![\uAC00-\uD7A3])/g, ["$1종", "$1 types", "$1种", "$1種"]],
  [/(\d+)\s*건(?![\uAC00-\uD7A3])/g, ["$1건", "$1", "$1项", "$1件"]],
  [/(\d+)\s*칸(?![\uAC00-\uD7A3])/g, ["$1칸", "$1 slots", "$1格", "$1枠"]],
  [/(\d+)\s*곳(?![\uAC00-\uD7A3])/g, ["$1곳", "$1 spots", "$1处", "$1箇所"]],
  [/(\d+)\s*줄(?![\uAC00-\uD7A3])/g, ["$1줄", "$1-line", "$1行", "$1行"]],
  [/(\d+)\s*회(?![\uAC00-\uD7A3])/g, ["$1회", "$1x", "$1次", "$1回"]],
  [/(\d+)\s*초(?![\uAC00-\uD7A3])/g, ["$1초", "$1s", "$1秒", "$1秒"]],
  [/(\d+)\s*개(?![\uAC00-\uD7A3])/g, ["$1개", "$1", "$1个", "$1個"]],
  [/(\d+)\s*장(?![\uAC00-\uD7A3])/g, ["$1장", "$1 tiles", "$1张", "$1枚"]],
];

const LANG_COL = { ko: 0, en: 1, zh: 2, ja: 3 };

export function translateString(text, lang = currentLang) {
  const col = LANG_COL[normalizeLang(lang)] ?? 0;
  return translateTextChunk(String(text ?? ""), col);
}

export function translateTextChunk(text, col) {
  if (!text || col === 0) return text;
  // Skip pure ASCII strings fast
  if (!/[\uAC00-\uD7A3]/.test(text)) return text;
  let out = text;
  for (let i = 0; i < PATTERN_RULES.length; i++) {
    const [re, repls] = PATTERN_RULES[i];
    out = out.replace(re, repls[col]);
  }
  if (/[\uAC00-\uD7A3]/.test(out)) {
    for (let i = 0; i < COMPILED_PHRASES.length; i++) {
      const entry = COMPILED_PHRASES[i];
      if (out.includes(entry.src)) {
        out = out.replace(entry.re, entry.row[col]);
      }
    }
  }
  if (/[\uAC00-\uD7A3]/.test(out)) {
    for (let i = 0; i < NUMERIC_SUFFIX_RULES.length; i++) {
      const [re, repls] = NUMERIC_SUFFIX_RULES[i];
      out = out.replace(re, repls[col]);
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

let activeCurrencySpec = null;

export function setActiveCurrencySpec(spec) {
  activeCurrencySpec = spec && typeof spec === "object" ? spec : null;
}

function escHtmlSafe(v) {
  return String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function activeTierSymbol(tier, lang, fallback = "") {
  const syms = tier?.symbols || {};
  const l = normalizeLang(lang);
  return syms[l] || syms.ko || syms.en || fallback;
}

function isCurrencyPreBlocked(ch) {
  if (!ch) return false;
  return /[A-Za-z0-9._×]/.test(ch);
}

function isCurrencyPostBlocked(ch) {
  if (!ch) return false;
  return /[A-Za-z0-9\uAC00-\uD7A3\u3131-\u318E\u4E00-\u9FFF\u3040-\u30FF]/.test(ch);
}

export function formatCurrencyAmount(amount, lang = currentLang) {
  if (amount == null || Number.isNaN(Number(amount))) return "—";
  const val = Math.round(Number(amount));
  const spec = activeCurrencySpec;
  const l = normalizeLang(lang);
  if (spec?.tiered_display && Array.isArray(spec.tiers) && spec.tiers.length > 0) {
    const valid = spec.tiers
      .filter((t) => Number(t?.divisor) > 0)
      .slice()
      .sort((a, b) => Number(b.divisor) - Number(a.divisor));
    if (valid.length > 0) {
      const sign = val < 0 ? "-" : "";
      let rem = Math.abs(val);
      if (rem === 0) {
        const lowest = valid[valid.length - 1];
        return `0${activeTierSymbol(lowest, l, spec.base_unit_symbol || "")}`;
      }
      const parts = [];
      for (const tier of valid) {
        const div = Number(tier.divisor);
        if (rem >= div) {
          const q = Math.floor(rem / div);
          rem = rem % div;
          parts.push(`${q.toLocaleString("en-US")}${activeTierSymbol(tier, l, spec.base_unit_symbol || "")}`);
        }
      }
      if (rem > 0) {
        const lowest = valid[valid.length - 1];
        parts.push(`${rem.toLocaleString("en-US")}${activeTierSymbol(lowest, l, spec.base_unit_symbol || "")}`);
      }
      return `${sign}${parts.join(" ")}`;
    }
  }
  const baseSym = spec?.base_unit_symbol ?? "동";
  const sym =
    baseSym === "동" || String(spec?.base_unit_name || "").toLowerCase() === "copper"
      ? l === "en"
        ? "c"
        : l === "zh"
          ? "铜"
          : l === "ja"
            ? "銅"
            : baseSym
      : baseSym;
  return `${val < 0 ? "-" : ""}${Math.abs(val).toLocaleString("en-US")}${sym}`;
}

export function formatCurrencyLang(formattedText, lang = currentLang) {
  const s = String(formattedText ?? "");
  if (!s) return s;
  const l = normalizeLang(lang);
  const spec = activeCurrencySpec;
  if (spec?.tiered_display && Array.isArray(spec.tiers) && spec.tiers.length > 0) {
    if (l === "ko") return s;
    const koToTarget = [];
    for (const tier of spec.tiers) {
      const koSym = activeTierSymbol(tier, "ko", "");
      const dstSym = activeTierSymbol(tier, l, koSym);
      if (koSym && dstSym && koSym !== dstSym) {
        koToTarget.push([koSym, dstSym]);
      }
    }
    koToTarget.sort((a, b) => b[0].length - a[0].length);
    if (!koToTarget.length) return s;
    let out = "";
    let i = 0;
    while (i < s.length) {
      const code = s.charCodeAt(i);
      if (code >= 48 && code <= 57) {
        let numEnd = i + 1;
        while (numEnd < s.length) {
          const c2 = s.charCodeAt(numEnd);
          if (c2 >= 48 && c2 <= 57) {
            numEnd++;
          } else if (s[numEnd] === "," && numEnd + 1 < s.length && s.charCodeAt(numEnd + 1) >= 48 && s.charCodeAt(numEnd + 1) <= 57) {
            numEnd++;
          } else {
            break;
          }
        }
        const prevCh = i > 0 ? s[i - 1] : "";
        let replaced = false;
        if (!isCurrencyPreBlocked(prevCh)) {
          for (const [koSym, dstSym] of koToTarget) {
            if (s.startsWith(koSym, numEnd)) {
              const nextCh = s[numEnd + koSym.length] || "";
              if (!isCurrencyPostBlocked(nextCh)) {
                out += s.slice(i, numEnd) + dstSym;
                i = numEnd + koSym.length;
                replaced = true;
                break;
              }
            }
          }
        }
        if (!replaced) {
          out += s.slice(i, numEnd);
          i = numEnd;
        }
        continue;
      }
      out += s[i];
      i++;
    }
    return out;
  }
  if (l === "ko" || !s.includes("동")) return s;
  const sym = l === "en" ? "c" : l === "zh" ? "铜" : "銅";
  return s.replace(/(\d)동\b/g, `$1${sym}`).replace(/(\d)동(?![가-힣])/g, `$1${sym}`);
}

export function colorizeCurrencyHtml(rawText, lang = currentLang) {
  const translated = formatCurrencyLang(rawText, lang);
  if (!translated) return "";
  const spec = activeCurrencySpec;
  if (!spec?.tiered_display || !Array.isArray(spec.tiers) || spec.tiers.length === 0) {
    return escHtmlSafe(translated);
  }
  const l = normalizeLang(lang);
  const symColors = [];
  for (const tier of spec.tiers) {
    const sym = activeTierSymbol(tier, l, spec.base_unit_symbol || "");
    const hex = String(tier?.color_hex || "").trim();
    if (sym && /^#[0-9A-Fa-f]{6}$/.test(hex)) {
      const safeId = String(tier?.id || "unit").replace(/[^a-zA-Z0-9_-]/g, "");
      symColors.push({ sym, hex, safeId });
    }
  }
  if (!symColors.length) {
    return escHtmlSafe(translated);
  }
  symColors.sort((a, b) => b.sym.length - a.sym.length);

  let html = "";
  let plainStart = 0;
  let i = 0;
  while (i < translated.length) {
    const code = translated.charCodeAt(i);
    if (code >= 48 && code <= 57) {
      let numEnd = i + 1;
      while (numEnd < translated.length) {
        const c2 = translated.charCodeAt(numEnd);
        if (c2 >= 48 && c2 <= 57) {
          numEnd++;
        } else if (
          translated[numEnd] === "," &&
          numEnd + 1 < translated.length &&
          translated.charCodeAt(numEnd + 1) >= 48 &&
          translated.charCodeAt(numEnd + 1) <= 57
        ) {
          numEnd++;
        } else {
          break;
        }
      }
      const prevCh = i > 0 ? translated[i - 1] : "";
      if (!isCurrencyPreBlocked(prevCh)) {
        let hit = null;
        for (const sc of symColors) {
          if (translated.startsWith(sc.sym, numEnd)) {
            const nextCh = translated[numEnd + sc.sym.length] || "";
            if (!isCurrencyPostBlocked(nextCh)) {
              hit = sc;
              break;
            }
          }
        }
        if (hit) {
          if (plainStart < i) {
            html += escHtmlSafe(translated.slice(plainStart, i));
          }
          const tok = translated.slice(i, numEnd + hit.sym.length);
          html += `<span class="curr-tier curr-tier-${hit.safeId}" data-no-i18n="1" style="color:${hit.hex}">${escHtmlSafe(tok)}</span>`;
          i = numEnd + hit.sym.length;
          plainStart = i;
          continue;
        }
      }
      i = numEnd;
      continue;
    }
    i++;
  }
  if (plainStart < translated.length) {
    html += escHtmlSafe(translated.slice(plainStart));
  }
  return html;
}

export function formatCurrencyAmountHtml(amount, lang = currentLang) {
  return colorizeCurrencyHtml(formatCurrencyAmount(amount, lang), lang);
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
    rootEl.querySelectorAll("[placeholder], [title], [aria-label]").forEach((el) => {
      if (el.dataset?.noI18n === "1") return;
      const ph = el.getAttribute("placeholder");
      if (ph && /[\uAC00-\uD7A3]/.test(ph)) el.setAttribute("placeholder", translateTextChunk(ph, col));
      const tt = el.getAttribute("title");
      if (tt && /[\uAC00-\uD7A3]/.test(tt)) el.setAttribute("title", translateTextChunk(tt, col));
      const ar = el.getAttribute("aria-label");
      if (ar && /[\uAC00-\uD7A3]/.test(ar)) el.setAttribute("aria-label", translateTextChunk(ar, col));
    });
  } catch (_) {}
}
