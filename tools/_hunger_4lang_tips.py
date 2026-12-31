"""4-Language (`KO` / `EN` / `ZH-CN` / `JA`) Tactical Quest Tips & Growth Metadata for HUNGER.

Contains hand-crafted, tactically accurate English, Simplified Chinese, and Japanese
translations for all 65 `quest_tips.json` entries, the 13 EA 1.0 Hotfix 2 skill summaries
not present in older MetaForge snapshots, preset builds, weapon preferences, and archetypes.
"""

from __future__ import annotations

# Keyed by `quest_id` in `quest_tips.json` -> {"en": ..., "zh": ..., "ja": ...}
QUEST_TIPS_I18N: dict[str, dict[str, str]] = {
    "[탐험] 엘루아즈 · 따뜻한 환영": {
        "en": "Prerequisite step that unlocks Château hub traders (Louis, Piro, Mr. Sweet). Accept all three traders' opening chain quests right after completing this to combine your first raid route.",
        "zh": "解锁庄园据点商人（路易·皮罗·斯威特先生）的前置步骤。完成后立即一并接取三位商人的初期任务链，将首趟出击路线合并。",
        "ja": "シャトー拠点商人（ルイ・ピロ・ミスター・スウィート）解放の前提依頼です。完了直後に3人の序盤チェーン依頼をまとめて受注し、初出撃の動線を束ねましょう。",
    },
    "[메인] 엘루아즈 · 반죽 만들기": {
        "en": "Completing this unlocks Professions and Reynauld's quest chain. Sweep Flour Sacks at 'Sleeping Eye Mill' (Jacques Bridge) or 'Garnier's Windmill' (Sarlat Farm) to gather all 10 in 1–2 raids.",
        "zh": "完成后将解锁制造职业系统与雷诺（军需官）任务链。前往雅克桥“眠眼磨坊”或萨尔拉农场“加尼耶风车”搜刮面粉袋，1～2局即可凑齐10袋。",
        "ja": "完了すると製作職業システムとレイノー（軍需商人）の依頼連鎖が解放されます。ジャック橋『眠れる目の製粉所』かサルラ『ガルニエ風車』の小麦粉袋を回れば1〜2出撃で10個揃います。",
    },
    "[탐험] 엘루아즈 · 가브로슈 가족": {
        "en": "Inspect the camp on Northern Bluff just north of Gentle Hand Inn, then extract alive. Shares the exact same route as Mr. Sweet's 'An Unusual Necklace' and 'Sweet Lubrication'.",
        "zh": "调查温柔之手旅馆正北方山坡（北崖）营地后必须存活撤离才算完成。与斯威特先生的“奇异项链”及“甜味润滑”路线完全重合。",
        "ja": "ジェントル・ハンド宿屋のすぐ北の丘（ノーザン・ブラフ）野営地を調査した後、生還脱出が必要です。スウィート氏の『奇妙な首飾り』『甘い潤滑油』と動線が完全に重なります。",
    },
    "[메인] 엘루아즈 · 마지막 불씨": {
        "en": "For 15 Charcoal, check stoves & ash piles in burnt 'Cutter's Hamlet' (Sombre Forest) while running Reynauld's 'Along The Watchtowers'. Extract 5–8 per run rather than risking it all at once.",
        "zh": "收集15个木炭最快的方法是在幽暗森林“烧毁的伐木工村落”搜查火炉与灰堆，并顺路完成雷诺的“巡行瞭望塔”。建议分批每次带出5～8个。",
        "ja": "木炭15個はソンブルの森『焼け落ちた木こりの集落』の竈・灰の山を、レイノーの『監視塔に沿って』と並行して回るのが最速です。無理せず5〜8個ずつ分割して持ち帰りましょう。",
    },
    "[탐험] 엘루아즈 · 전선 지도 그리기": {
        "en": "Interact with the tactical map table inside 'Gunline Fort' just south of Garnier's Windmill, then extract alive. Hit it right after farming grain at the windmill and exit north/west.",
        "zh": "在加尼耶风车正南方“炮线堡垒”内部桌上的战术地图互动并存活撤离。建议搜完风车谷物后顺路前往，再从北侧或西侧撤离。",
        "ja": "ガルニエ風車のすぐ南にある『ガンライン砦』内部テーブルの戦術地図を調べ、生還脱出すると達成です。風車で穀物を集めた直後に立ち寄り、北/西の脱出口へ抜けましょう。",
    },
    "[메인] 엘루아즈 · 최소한의 생필품": {
        "en": "Requires 20 Saltpetre, 10 Tallow Balm, and 5 Damp Rags — stockpile them early! Medical Chests, Physician's Cabinets, and Old Buckets in southeast 'Camp Lazaret' (Jacques Bridge) offer the highest density.",
        "zh": "需要大量材料（硝石20·牛脂药膏10·潮湿破布5），平时切勿卖掉。雅克桥东南“拉扎雷医疗营地”的医疗箱、医师药柜与旧木桶密集区效率最高。",
        "ja": "硝石20・獣脂の軟膏10・湿った布切れ5が大量に必要になるため普段から売らずに保管してください。ジャック橋南東『キャンプ・ラザレ』の医療箱・医師の薬棚・古いバケツ密集地帯が最高効率です。",
    },
    "[탐험] 엘루아즈 · 잿더미 속의 잉크": {
        "en": "Recover both records from Bellefontaine Village (Census/Register) and Sleeping Eye Mill (Grain Record) and extract. Put each book into your Safe Pocket immediately to prevent loss on death.",
        "zh": "需回收贝尔方丹村（户籍名册）与眠眼磨坊（谷物账簿）两份文献并撤离。拿到后立即放入保险袋以防阵亡遗失。",
        "ja": "ベルフォンテーヌ村（家族名簿）と眠れる目の製粉所（穀物記録簿）の2冊を回収して脱出する必要があります。入手直後に安全ポケットへ入れて死亡ロストを防ぎましょう。",
    },
    "[메인] 엘루아즈 · 그림자를 밀어내며": {
        "en": "Loot the glowing 'Votive Candle' near the upper inner altar of the Chapel (hold F if bag is full) and extract. NEVER discard the 'Undercroft Key' reward — Piro's late-game quest requires it!",
        "zh": "在礼拜堂内侧上方祭坛处拾取发光的“祈愿红烛”（背包满时可长按F）并撤离。任务奖励“地下墓穴钥匙”是皮罗后期任务必备品，切勿丢弃或出售！",
        "ja": "礼拝堂奥の上段祭壇近くで光る『奉納蝋燭』を回収（バッグ満杯時はF長押し）して脱出してください。報酬の『地下納骨堂の鍵』はピロ後半依頼の必須品なので絶対に処分しないこと！",
    },
    "[메인] 엘루아즈 · 시나이산에서 내려와": {
        "en": "If locked, finish Mr. Sweet's 'A Touch Of Bribery' first. All 7 books across 3 maps must be extracted — stash 1–2 books in your Safe Pocket per raid (Windmill top = Silver Key; Garnier's Farm room = Gold/Bronze Key or side window bypass).",
        "zh": "若未解锁，请先确认斯威特先生的“略施贿赂”已完成。需从3张地图带出全部7本书籍，建议每局入手1～2本后立即放入保险袋提前撤离（风车顶层需白银钥匙，加尼耶农场锁房可用黄金/青铜钥匙或走侧窗绕入）。",
        "ja": "解放されない場合はスウィート氏の『ささやかな賄賂』完了を確認してください。3マップ計7冊すべての持ち帰りが必要なため、1〜2冊入手したら安全ポケットに入れて早期脱出する分割進行が安全です（風車最上階＝銀の鍵、ガルニエ農場施錠室＝金/青銅の鍵または横窓迂回）。",
    },
    "[탐험] 엘루아즈 · 문턱을 넘어": {
        "en": "Final gateway quest to unlock late-game territory (The Cauldron) by speaking with Prelate Castiel at Jacques Bridge's central gatehouse tower. Deploy light, talk to him, and extract immediately.",
        "zh": "在雅克桥中央城门塔楼与高级教士卡斯蒂尔对话以开启后期区域（大釜）的最终关口任务。建议轻装进入，对话后直接撤离。",
        "ja": "ジャック橋中央城門塔一帯で高位聖職者カスティエルと対話し、後半地域（The Cauldron）進入を開く最終関門依頼です。荷物を空にして軽く出撃し、会話後すぐ脱出しましょう。",
    },
    "[탐험] 엘루아즈 · 우물에서 마시기": {
        "en": "Scout 'Well of Stars' tavern across the southwest river in Sarlat Farm. Pair with Reynauld's 'Sweet Secrets' diary pickup or tavern drink/ingredient dailies.",
        "zh": "前往萨尔拉农场西南河对岸调查“星之井”酒馆。适合与雷诺的日记回收或酒馆饮品·食材每日任务顺路完成。",
        "ja": "サルラ農場南西の川向こうにある『星の井戸』酒場の調査任務です。レイノーの日記回収や酒場飲料・食材デイリー依頼と一筆書きで回ると効率的です。",
    },
    "[탐험] 엘루아즈 · 생존의 흔적": {
        "en": "Investigate clues inside village houses in central Sarlat. Combine with Louis' 'Returning Home' and village wardrobe looting (Twine Ball, Canvas Patch, Toy Doll).",
        "zh": "调查萨尔拉中央村庄民宅内的线索。建议与路易的“重返故居”及民宅衣柜搜刮（细绳球·帆布补丁·玩具人偶）同步推进。",
        "ja": "サルラ中央村の民家内部で手がかりを調べる任務です。ルイの『故郷への帰還』や民家タンス（麻紐の玉・帆布の当て布・人形）漁りと一緒に進めましょう。",
    },
    "[탐험] 엘루아즈 · 벽에 적힌 이름들": {
        "en": "Check survivor inscriptions on interior/exterior walls of key buildings. Easy to clear alongside 'Gardon's Gambit' (Chicken Coop eggs) or 'Ink In The Ashes'.",
        "zh": "查看主要建筑内外墙壁上的幸存者刻名。非常适合与“加尔东的妙计”（鸡舍鸡蛋）或“灰烬中的墨迹”同时完成。",
        "ja": "主要建物の外壁・内壁に残された生存者名簿を確認する探索依頼です。『ガルドンの策』（鶏小屋の卵）や『灰の中のインク』と同時に片付けるのが効率的です。",
    },
    "[탐험] 루이 · 아직 살아 있다": {
        "en": "Opening quest of Louis' story chain verifying early survival & extraction. Pick it up together with Eloise and Piro's starter quests.",
        "zh": "路易主线任务链的起始委托，确认初期存活归来与据点整备。请与埃洛伊丝、皮罗的初期任务一同接取推进。",
        "ja": "ルイのメイン連鎖の開始依頼で、序盤の生還と拠点整備を確認します。エロイーズ・ピロの初期依頼と同時に受注して進めましょう。",
    },
    "[메인] 루이 · 가르동의 승부수": {
        "en": "5 Fresh Eggs drop reliably from 'Chicken Coops' in Bellefontaine yards and around Garnier's Farm. Check nearby food baskets along the way.",
        "zh": "5枚新鲜鸡蛋在贝尔方丹村院落及加尼耶农场外围的“鸡舍（Chicken Coop）”有很高掉率，顺路也可检查食材篮。",
        "ja": "新鮮な卵5個はベルフォンテーヌ村の庭先やガルニエ農場外周の『鶏小屋（Chicken Coop）』から高確率で出ます。食材かごも併せて確認しましょう。",
    },
    "[탐험] 루이 · 곤경에 처한 친구": {
        "en": "Follow the northeast road from Garnier's Windmill into the Northern Walled Orchard to inspect 'Little Pierre's' trail. Loot Beehives (Pure Honey) and Windfall under the fruit trees while there.",
        "zh": "从加尼耶风车沿东北道路进入北部围墙果园，调查“小皮埃尔”的踪迹。可顺手采集园内蜂箱（纯正蜂蜜）与树下落果。",
        "ja": "ガルニエ風車から北東の道を辿り、囲い果樹園の奥で『リトル・ピエール』の痕跡を調査してください。果樹園の蜂の巣箱（純粋な蜂蜜）と落ち果も同時に回収できます。",
    },
    "[메인] 루이 · 베푸는 이를 위한 선물": {
        "en": "Search drawers and wardrobes inside Garnier's Farm main house and east annex to find the Red Ribbon. Put it into your Safe Pocket immediately.",
        "zh": "仔细翻找加尼耶农场主屋与东侧别馆的抽屉和衣柜即可找到红丝带等目标物，入手后立即放入保险袋保护。",
        "ja": "ガルニエ農場の母屋・東別棟の引き出しや衣装ダンスを丁寧に開けると赤いリボン等の目標品が見つかります。入手直後に安全ポケットへ入れましょう。",
    },
    "[메인] 루이 · 아이 장난": {
        "en": "Pick up 2 Thick Branches from Kindling Piles in Cutter's Hamlet / camps, or check Reynauld's trader stock if you want to turn it in immediately.",
        "zh": "2根粗树枝可在伐木工村落或营地的引火柴堆中拾取；若想快速交付，也可查看雷诺商店的出售库存。",
        "ja": "太い枝2本は木こりの集落・野営地の焚き付けの山で拾うか、急ぐ場合はレイノー商店の販売在庫を確認して即調達することも可能です。",
    },
    "[메인] 루이 · 집으로 돌아가기": {
        "en": "Entering Louis' childhood home at the south end of Sarlat Village updates Stage 1. Watch for tripwire traps on the cellar stairs before inspecting the crumpled letter on the inner desk.",
        "zh": "进入萨尔拉村南端的路易故居即可更新第一阶段目标。下地下室楼梯时务必小心绕开绊线陷阱，再调查里侧书桌上的皱巴巴信件。",
        "ja": "サルラ村南端のルイの生家に入ると第1目標が更新されます。地下室へ降りる階段・入口のワイヤー罠に注意して迂回し、奥の机の『くしゃくしゃの手紙』を調べてください。",
    },
    "[메인] 루이 · 잠든 눈 제분소": {
        "en": "All 4 flags/clues cluster inside and around Sleeping Eye Mill below the east bridge. Complete every interaction, grab Flour Sacks, and extract via the eastern perimeter.",
        "zh": "东桥下方眠眼磨坊院内外集中了4处旗帜与线索。完成全部互动后顺手带上面粉袋，沿东侧外围路线撤离。",
        "ja": "東の橋の下にある製粉所敷地内外に旗と手がかり4か所が集まっています。すべての調査を終えたら小麦粉袋も回収し、東側外周ルートから脱出しましょう。",
    },
    "[메인] 루이 · 음울한 진실": {
        "en": "At the Abandoned Boat on Aumont Lake's west shore, grab BOTH ① 'Louis' Mother's Locket' near the oars and ② 'Marion's Final Note' at the bow. Verify you have both and stash them in your Safe Pocket.",
        "zh": "在奥蒙湖西岸水边的废弃小船上，必须同时拿齐①船桨旁的“路易母亲的挂坠盒”与②船头的“绝笔信”两件物品。确认两件都拿到后放入保险袋。",
        "ja": "オーモン湖西岸の水辺にある打ち捨てられた舟で、①オール近くの『ルイの母のロケット』と②船首側の『最期の手紙』の2種両方を回収してください。片方だけ拾って帰らないよう確認し安全ポケットへ保管しましょう。",
    },
    "[탐험] 루이 · 검은 검객": {
        "en": "Château transition step leading into the Jacques' Folly finale ('The Last Prisoner'). Check your stash ahead of time to make sure you have a 'Jacques' Folly Key' ready.",
        "zh": "通往雅克愚行地牢终章（“最后的囚徒”）的庄园衔接步骤。请提前在仓库中检查是否备有“雅克愚行地牢钥匙”。",
        "ja": "ジャックの愚行最終章（『最後の囚人』）へ繋がるシャトー連携段階です。事前に『ジャックの愚行の鍵』を倉庫に確保しているか点検しておきましょう。",
    },
    "[메인] 루이 · 마지막 포로": {
        "en": "Bring 'Jacques' Folly Key' before deploying. Use the west riverside cliff log path or underground waterway entrance to bypass the surface choke point, and place Cell #3's keepsakes (Ring, Handkerchief, Note) into your Safe Pocket immediately (pair with Piro's 'Notes of Experiments' & 'A Lucid Dream').",
        "zh": "出发前务必携带“雅克愚行地牢钥匙”。建议走西侧河岸悬崖原木通道或地下水路入口避开地面瓶颈，拿到3号牢房遗物（传家戒指·手帕·信件）后立即放入保险袋（推荐与皮罗的“实验笔记”·“清醒梦”同步进行）。",
        "ja": "出撃前に『ジャックの愚行の鍵』が必須です。地上入口のボトルネックを避けるには西側川岸の崖丸太道か地下水路入口を利用し、3番独房の遺品（指輪・ハンカチ・手紙）は即座に安全ポケットへ入れましょう（ピロの『実験記録』『明晰夢』との同時進行推奨）。",
    },
    "[탐험] 피로 · 남아 있는 나날": {
        "en": "Follow the southern ridge road down from Fort Sang Rouge to inspect the wagon wreckage at 'Piro's Convoy' and nearby woodcutter cabin, then extract alive.",
        "zh": "沿红血堡垒南侧高地道路下行，调查“皮罗的车队”马车残骸与伐木小屋后存活撤离。",
        "ja": "サン・ルージュ砦南の高台道を下り、『ピロの輸送隊』の馬車残骸と木こり小屋を調査してから生還脱出してください。",
    },
    "[메인] 피로 · 선명한 시야": {
        "en": "Check the floor of the 'Rat Nest' caves below the southern bluff watchtower carefully to recover 'Piro's Lens'. It is tiny and easy to miss — put it in your Safe Pocket immediately.",
        "zh": "仔细搜查南部悬崖哨塔下方洞穴一带的“鼠窝”地面以找回“皮罗的镜片”。物品体积很小容易漏看，入手后建议立即放入保险袋。",
        "ja": "南部断崖の見張り塔下の洞窟一帯にある『ネズミの巣』の床を細かく調べ、『ピロのレンズ』を回収してください。小さくて見落としやすいため入手直後の安全ポケット保管を推奨します。",
    },
    "[메인] 피로 · 피부 아래": {
        "en": "Sweep Camp Lazaret Physician's Cabinets (Sealed Bloodbag, Glass Vial) → Bellefontaine house sewing boxes & cupboards (5 Seamstress Needles, Silver Dish) to finish everything on one map.",
        "zh": "按“拉扎雷营地医师药柜（密封血袋·玻璃药瓶）→ 贝尔方丹民宅针线盒与碗柜（裁缝针5·银盘）”顺序搜刮，单张地图即可凑齐全套物品。",
        "ja": "ラザレ野営地の医師の薬棚（密封血液バッグ・ガラスの小瓶）→ ベルフォンテーヌ民家の裁縫箱・食器棚（裁縫針5・銀皿）の順に回れば1マップで全品目を揃えられます。",
    },
    "[메인] 피로 · 표본 채취": {
        "en": "Collect spring water samples across Sombre Forest, Sarlat Farm, and Jacques Bridge and extract alive. Since bottles take bag slots and channel time, split into 3 raids paired with other map quests.",
        "zh": "需分别在幽暗森林、萨尔拉农场、雅克桥三张地图采集泉水样本并存活撤离。样本占背包格且取水有读条时间，建议分3次出击与各图其他任务顺路完成。",
        "ja": "ソンブルの森・サルラ農場・ジャック橋の3マップそれぞれの湧水を採取して生還脱出が必要です。標本がバッグ枠を占め採水時間もかかるため、各マップの別依頼と束ねて3出撃に分けると安全です。",
    },
    "[메인] 피로 · 역병과 위석": {
        "en": "3 Bezoars & 2 Hartshorns spawn in Physician's Cabinets at Camp Lazaret and Outskirts Quarantine Camp; 1 Arsenic spawns on old Bellefontaine kitchen shelves & hunter cabins. Safe-pocket Arsenic and Bezoars first!",
        "zh": "牛黄胃石3个与鹿角2个主要刷新在拉扎雷营地及外围隔离营地的“医师药柜”，砒霜1个多见于贝尔方丹旧厨房搁架与猎人小屋。砒霜与牛黄极为稀有，请优先放入保险袋。",
        "ja": "胃石3個・鹿角2個はラザレ野営地および外郭隔離野営地の『医師の薬棚』、ヒ素1個はベルフォンテーヌの古い台所棚・猟師小屋で主にスポーンします。ヒ素・胃石は希少なので安全ポケット最優先です。",
    },
    "[메인] 피로 · 실험 기록": {
        "en": "Recover 'De Molay's Diary' from the lab wing inside northern dungeon 'Jacques' Folly'. Keep the 'Jacques' Folly Key' obtained along this chain — you also need it for Louis' 'The Last Prisoner' and Piro's 'A Lucid Dream'!",
        "zh": "需在北部地下城“雅克愚行地牢”实验区回收《德·莫莱元帅日记》。此任务线中获得的“雅克愚行地牢钥匙”后续在路易“最后的囚徒”与皮罗“清醒梦”中仍需使用，务必妥善保存。",
        "ja": "北部地下ダンジョン『ジャックの愚行』内部の実験区画で『ド・モレーの日記』を回収します。この過程で得る『ジャックの愚行の鍵』はルイの『最後の囚人』とピロの『明晰夢』でも使うため倉庫/金庫に必ず温存してください。",
    },
    "[메인] 피로 · 조직과 혈액": {
        "en": "High specimen counts required — free up stash space and accumulate across several raids. Looping outer 'The Pit', Cutter's Hamlet, and Outskirts Quarantine Camp in Sombre Forest covers every specimen type.",
        "zh": "所需组织与样本数量较多，请预留充足仓库格分多局积累。在幽暗森林巡回“深坑”外围、伐木工村落与隔离营地即可收齐全部种类。",
        "ja": "要求標本数が多いため倉庫の空き枠を確保し、複数出撃に分けて積み立てましょう。ソンブルの森『奈落の穴』外周と『木こりの集落・隔離野営地』を巡回すれば全種類の標本を集められます。",
    },
    "[메인] 피로 · 옛 시대의 보존물": {
        "en": "MUST bring the 'Undercroft Key' rewarded from Eloise's 'Pushing Back The Shadows'! Unlock the ravine cave door east of Dupont Farrier, descend, put the 'Preserved Hand' in your Safe Pocket, and extract.",
        "zh": "出发前必须携带埃洛伊丝“驱散阴影”任务奖励的“地下墓穴钥匙（Undercroft Key）”！打开杜邦蹄铁匠铺东侧峡谷洞门下楼，拿到“防腐断手”后放入保险袋立即撤离。",
        "ja": "エロイーズの『闇を押し返す』報酬で受け取った『地下納骨堂の鍵（Undercroft Key）』を必ず持参してください！デュポン装蹄所東の渓谷洞窟扉を開けて降り、『保存処置された手』を安全ポケットに入れて即脱出しましょう。",
    },
    "[메인] 피로 · 자각몽": {
        "en": "Piro's finale: bring 'Jacques' Folly Key' to collect all 6 Blood Samples inside the dungeon. Leave at least 6 free bag slots and combine with Louis' 'The Last Prisoner' in a single descent to save key durability.",
        "zh": "皮罗终章委托：携带“雅克愚行地牢钥匙”进入地牢采集全部6种血液样本。请预留至少6格空背包，并与路易的“最后的囚徒”合并下本，节省钥匙耐久与跑图时间。",
        "ja": "『ジャックの愚行の鍵』を持参して地下ダンジョン内部の血液標本6種を採取するピロ最終章依頼です。バッグ空き枠を6マス以上空け、ルイの『最後の囚人』と一度にまとめて潜れば鍵と動線の無駄を省けます。",
    },
    "[탐험] 피로 · 자크 다리의 무덤들": {
        "en": "Cross the river north from Sleeping Eye Mill to inspect the forest-edge gravesites behind the north field, then extract. Pairs naturally with mill flour/grain runs.",
        "zh": "从眠眼磨坊过河向北，调查北侧田野后方林缘墓地后撤离。适合与磨坊谷物·面粉搜刮一并完成。",
        "ja": "眠れる目の製粉所から川を渡り、北の野原奥の森際にある墓地を確認して脱出します。製粉所の穀物・小麦粉集めと束ねるのに最適です。",
    },
    "[탐험] 피로 · 수송대로 돌아가기": {
        "en": "Re-investigate 'Piro's Convoy' east of the southern ridge road below Fort Sang Rouge. Link it with the southern cliff spring or Fort Sang Rouge objectives.",
        "zh": "再次调查红血堡垒南侧高地路东面的“皮罗的车队”。可与南崖泉水采样或红血堡垒任务串联推进。",
        "ja": "サン・ルージュ砦南の高台道東側にある『ピロの輸送隊』再調査任務です。南部崖下の湧水採取やサン・ルージュ砦の目標と連携して移動しましょう。",
    },
    "[탐험] 피로 · 정화의 불": {
        "en": "Interact with 3 corpse piles in Sombre Forest: ① grove SE of Galerius Tower → ② NE of Westway Stables across the creek south of Diocletian → ③ riverside south of southern Billet.",
        "zh": "幽暗森林3处尸堆互动任务：①伽列里乌斯塔东南树林 → ②西路马厩东北·戴克里先塔南侧溪对岸 → ③南部宿营地南侧河岸。建议与瞭望塔或洞穴任务顺路完成。",
        "ja": "ソンブルの森の死体の山3か所を調べる任務です（①ガレリウス監視塔南東の木立 → ②西街道厩舎の北東・ディオクレティアヌス南の小川向こう → ③南部宿営地南の川岸）。監視塔・洞窟目標と一筆書きで回りましょう。",
    },
    "[탐험] 피로 · 버섯 사냥": {
        "en": "Inspect the 'Dead Man's Lace' fungus on the shaded bridge piers right underneath the main spans. Stop by the Underbridge Forge (Charcoal, Iron Nails, Coal Tar) at the same time.",
        "zh": "调查大桥正下方阴暗桥墩壁上的菌类样本。可顺路搜刮桥下铁匠铺（木炭·铁钉·煤焦油）。",
        "ja": "大橋の真下にある日陰の橋脚壁面の菌類を調査します。橋下の鍛冶場（木炭・鉄釘・コールタール）漁りと同時に立ち寄りましょう。",
    },
    "[탐험] 레이노 · 감시탑을 따라": {
        "en": "Loop clockwise or counter-clockwise along the outer road of Sombre Forest to tag all 4 Roman Emperor watchtowers (Diocletian, Galerius, Constantius, Maximian) in a single raid.",
        "zh": "沿幽暗森林外围道路顺时针或逆时针绕行一圈，单局即可一口气打卡全部4座罗马皇帝瞭望塔（戴克里先·伽列里乌斯·君士坦提乌斯·马克西米安）。",
        "ja": "ソンブルの森の外周道路に沿って時計回り/反時計回りに一周すれば、4つのローマ皇帝監視塔（ディオクレティアヌス・ガレリウス・コンスタンティウス・マクシミアヌス）を1出撃で全て踏破できます。",
    },
    "[메인] 레이노 · 무장": {
        "en": "Hand in 10 Heavy Ammunition. Keep turn-in rounds separated in your stash so you don't accidentally fire them during a raid, or craft/buy them via Gunsmith / trader stock.",
        "zh": "交付10发重型大口径弹药。请将交付用弹药单独留在仓库以免出击时误射消耗，也可通过枪匠制作或商人库存直接补齐。",
        "ja": "大口径弾薬10発の納品依頼です。出撃中に装備銃で誤って撃ち尽くさないよう納品分は倉庫に別置きするか、銃鍛冶製作・商人在庫で揃えましょう。",
    },
    "[탐험] 레이노 · 쓰러진 자들을 향한 부름": {
        "en": "Sound the signal horn atop Fort Sang Rouge's ramparts and extract alive to permanently unlock Reynauld's Daily/Weekly/Monthly quests. Expect nearby players to hear the horn — rotate out quickly via the south ridge.",
        "zh": "在红血堡垒城墙顶吹响信号号角并存活撤离，即可永久解锁雷诺的每日·每周·每月循环委托。吹号声传得很远，触发后请警惕周围动静并迅速向南侧高地撤离。",
        "ja": "サン・ルージュ砦の城壁上で信号角笛を吹いて生還脱出すると、レイノーのデイリー・ウィークリー・マンスリー反復依頼が永久解放されます。音が響くため直後は周囲の気配に警戒し、南の高台道へ素早く離脱してください。",
    },
    "[메인] 레이노 · 전령을 먹어라": {
        "en": "Recover the dispatch report from the horse & rider remains by the north riverbank rocks just west of Jacques Bridge. Use the lower riverbank detour to avoid open bridge sniper sightlines and Safe-Pocket the report.",
        "zh": "在雅克桥正西侧北岸岩石旁的战马与信使遗骸处回收报告。建议走河岸下方迂回路线避开桥面开阔地视野，拿到报告后立即放入保险袋。",
        "ja": "ジャック橋すぐ西の北側川岸の岩陰にある馬と伝令の亡骸から報告書を回収します。橋上の開けた射線を避けるため川岸下段ルートを使い、報告書は即安全ポケットへ入れましょう。",
    },
    "[메인] 레이노 · 전우": {
        "en": "Inspect both western Voltigeurs Garrison (hanging body + 2 decree tables) and northern Fusiliers Garrison (Ambrose's Diary). You can split across two raids around nearby extracts if contested.",
        "zh": "需调查西侧散兵驻地（悬吊尸体+2处法令桌）与北侧步枪兵驻地（安布罗斯日记）两处据点。不必强求单局完成，可按就近撤离点分两趟推进。",
        "ja": "西部のヴォルティジュール駐屯地（吊るされた遺体＋布告テーブル2か所）と北部の歩兵駐屯地（アンブローズの日記）の両拠点を確認する必要があります。無理に1出撃で済ませず近い脱出口基準で分けても構いません。",
    },
    "[메인] 레이노 · 은신처": {
        "en": "Captain Etienne's camp on the L-bend plateau woods above the central ravine shifts slightly between candidate spots each raid. Watch for tent/campfire traces, Safe-Pocket 'Etienne's Logbook', and extract.",
        "zh": "中央峡谷L形弯道高地树林中的艾蒂安营地每局会在候选点间小幅随机偏移。留意林中帐篷与篝火痕迹，拿到《艾蒂安的日志》后立即放入保险袋撤离。",
        "ja": "中央渓谷L字カーブ高台の森にあるエティエンヌの野営地は出撃ごとに候補地間で位置がわずかに変動します。森の中の天幕・焚き火跡を目印に探し、『エティエンヌの航海日誌』を入手次第すぐ安全ポケットへ入れて脱出しましょう。",
    },
    "[메인] 레이노 · 일기 챙기기": {
        "en": "Find 'Filthy François' Secret Diary' on the floor/shelves inside the three ruined houses across the bridge east of Well of Stars tavern. Overlaps 100% with Eloise's 'Drinking from the Well'.",
        "zh": "在星之井酒馆东侧过桥后的三栋废墟屋内地板或搁架上寻找《肮脏弗朗索瓦的秘密日记》。与埃洛伊丝的“井边痛饮”路线完全一致。",
        "ja": "星の井戸酒場の東の橋を渡った廃墟3軒の内部床・棚から『薄汚いフランソワの秘密日記』を探します。エロイーズの『井戸からの一杯』と動線が完全に一致します。",
    },
    "[탐험] 레이노 · 숨겨진 저장고": {
        "en": "Sombre Forest cave network 5 sealed caches route: ① North cave (east of Galerius Tower, left fork = Powder + Rifle caches; jump over floor tripwire/pressure-plate traps!), ② SW cave (SE riverbank by Pale Quarry = Munition + Supply caches), ③ East foothill cave (Fuse cache).",
        "zh": "幽暗森林洞穴网5处密封藏匿箱路线：①北洞（伽列里乌斯塔东入口左岔=火药+步枪箱，注意跳过地面绊线/踏板陷阱！），②西南洞（苍白采石场东南河岸=弹药+补给箱），③东麓山洞（引信箱）。",
        "ja": "ソンブルの森洞窟網の密封箱5種ルート：①北洞窟（ガレリウス塔東入口・分岐左＝火薬＋小銃箱、床のワイヤー/感圧板罠をジャンプ迂回！）、②南西洞窟（蒼白の採石場南東川岸＝弾薬＋補給箱）、③東部山麓洞窟（信管箱）。",
    },
    "[메인] 레이노 · 샤코 모자": {
        "en": "High-risk finale deep inside 'The Pit' east of Cutter's Hamlet to recover Etienne's Last Words and the 'Spanish Shako'. Gear up with medical supplies and extract via the nearest dirigible immediately after looting.",
        "zh": "深入伐木工村落东侧“深坑（The Pit）”底层回收艾蒂安遗言与“西班牙军礼筒帽”的高风险终章任务。备足医疗品，拿到筒帽后立即走最近飞艇撤离。",
        "ja": "木こりの集落東『奈落の穴（The Pit）』深部でエティエンヌの遺言と『スペイン式シャコー帽』を回収する高難度最終依頼です。回復薬と装備を整え、シャコー入手直後に最短脱出口へ離脱してください。",
    },
    "[탐험] 레이노 · 분지 순찰": {
        "en": "3-point patrol route: Basin Bridge Redoubt → Black Wood Mill → Constantius Watchtower. Pair with sawmill lumber/tool looting or Mr. Sweet's 'Sweet Sylvette'.",
        "zh": "三点巡逻路线：盆地桥堡垒 → 黑木锯木厂 → 君士坦提乌斯瞭望塔。可顺路搜刮锯木厂木材工具或推进斯威特先生的“甜美的西尔薇特”。",
        "ja": "盆地橋堡塁 → ブラックウッド製材所 → コンスタンティウス監視塔の3拠点哨戒ルートです。製材所の木材・工具漁りやスウィート氏の『愛しきシルヴェット』と並行しましょう。",
    },
    "[탐험] 레이노 · 목초지 깨우기": {
        "en": "Sound the signal horn at the top of the River Watchtower at the western river confluence in Sarlat Farm, then extract. Climb down immediately after blowing the horn and take riverside cover.",
        "zh": "在萨尔拉西侧两河交汇处“河岸瞭望塔”顶吹响信号号角后撤离。号声传得很远，吹响后请立即下梯转入河岸掩体。",
        "ja": "サルラ西側の二河川合流点『川見張り塔』最上階の信号角笛を鳴らして脱出します。角笛の音が遠くまで響くため、使用直後にすぐ梯子を降りて川岸の遮蔽物へ移動してください。",
    },
    "[탐험] 레이노 · 산의 메아리": {
        "en": "Sound the horn atop the roadside wooden watchtower east of Westway Stables, then extract. Rotate quickly into the western outer forest trail right after activating it.",
        "zh": "在西路马厩东侧路边木制瞭望塔顶吹响号角后撤离。触发后请迅速转入西侧外围林间小道。",
        "ja": "西街道厩舎の東側道路脇にある木製監視塔の角笛を鳴らして脱出する任務です。作動直後に西側外周の森道へ素早く移動しましょう。",
    },
    "[메인] 스위트 씨 · 달콤한 윤활유": {
        "en": "Check Gentle Hand Inn's ground-floor bar counter, cellar wine racks, and Bellefontaine dining tables to gather 3 Tavern Wine and 3 Thin Mead quickly.",
        "zh": "搜查温柔之手旅馆一楼吧台、地下酒窖与贝尔方丹民宅餐桌，即可快速凑齐酒馆葡萄酒3瓶与淡蜂蜜酒3瓶。",
        "ja": "ジェントル・ハンド宿屋1階バーカウンター・地下酒蔵とベルフォンテーヌ民家の食卓を回れば、酒場のワイン3・薄い蜂蜜酒3を素早く集められます。",
    },
    "[메인] 스위트 씨 · 길쭉한 녀석": {
        "en": "Loot 1 Longboy pistol from Ranged Weapon Chests at 'Fusiliers Garrison' in Sombre Forest (~21% drop), or craft via Gunsmith / buy from trader stock for instant turn-in.",
        "zh": "1把长管手枪（Longboy）可在幽暗森林“步枪兵驻地”远程武器箱刷取（约21%掉率），也可通过枪匠制作或商人购买直接交付。",
        "ja": "ロングボーイ拳銃1丁はソンブルの森『歩兵駐屯地』の遠距離武器箱（約21%ドロップ）を狙うか、銃鍛冶製作・商人販売品でもそのまま納品可能です。",
    },
    "[탐험] 스위트 씨 · 숲속 산책": {
        "en": "Head into the woods east of the South Wood Road bend past Dupont Farrier to discover 'Mr. Sweet's Woodland Retreat' and extract — unlocks Mr. Sweet's repeatable quests.",
        "zh": "从杜邦蹄铁匠铺向东进入南林道弯道东侧树林，发现“斯威特林间别墅”并撤离，即可解锁斯威特先生的循环委托。",
        "ja": "デュポン装蹄所から東のサウス・ウッド・ロード曲がり角東側の森へ入り、『スウィート氏の森の別荘』を発見して脱出するとスウィート氏の反復依頼が解放されます。",
    },
    "[메인] 스위트 씨 · 기묘한 목걸이": {
        "en": "Recover the 'Agarwood Necklace' from the hanging corpse in an upstairs room of Gentle Hand Inn. The inn is a high-traffic hotspot — Safe-Pocket the necklace immediately and slip out via the north bluff.",
        "zh": "在温柔之手旅馆楼上客房的悬吊尸体上回收“沉香项链”。旅馆交火频繁，拿到项链后立即放入保险袋并从北侧山坡撤离。",
        "ja": "ジェントル・ハンド宿屋上階客室の吊るされた遺体から『沈香の首飾り』を回収します。宿屋は激戦区なので拾った瞬間に安全ポケットへ入れ、北の丘道へ離脱しましょう。",
    },
    "[탐험] 스위트 씨 · 귀족적인 악덕": {
        "en": "Enter Chapel of Weeping Virgins through the south doorway and inspect Bishop Marais' diary on the right-hand wooden pew. Can be completed simultaneously with Eloise's 'Pushing Back The Shadows'.",
        "zh": "从泣泪圣女礼拜堂南门进入，调查右侧木长椅上的马雷主教日记。可与埃洛伊丝的“驱散阴影”同时完成。",
        "ja": "涙する聖女の礼拝堂の南口から入り、右手の木製ベンチ上の『マレ司教の日記』を調査してください。エロイーズの『闇を押し返す』と同時に完了できます。",
    },
    "[탐험] 스위트 씨 · 달콤한 실베트": {
        "en": "Climb the interior stairs of Black Wood Mill to the top office floor to recover Lacourt's Ledger. Tight indoor quarters attract players — Safe-Pocket the ledger and exit via the southeast perimeter.",
        "zh": "沿黑木锯木厂内部楼梯上到顶层管理室回收拉库尔账簿。室内狭窄易遇敌，账簿放入保险袋后立即从东南外围撤出。",
        "ja": "ブラックウッド製材所の内部階段で最上階管理室へ上がり、『ラクールの帳簿』を回収してください。建物内は狭く接敵しやすいため、帳簿を安全ポケットに入れたらすぐ南東外周へ抜けましょう。",
    },
    "[메인] 스위트 씨 · 시체 수색": {
        "en": "Inside the ravine-end cave south of the Chapel, bypass floor traps and climb the rock ledge to loot 'Golden Leaf Tobacco' from the ceiling-hung corpse. Safe-Pocket it immediately.",
        "zh": "在礼拜堂南侧峡谷尽头洞穴内绕开地面陷阱、攀上岩台，从悬于洞顶的尸体处取得“金叶烟草”，立即放入保险袋带出。",
        "ja": "礼拝堂南の渓谷奥の洞窟内で床罠を迂回して岩棚を登ると、天井から吊るされた遺体から『黄金葉のタバコ』を入手できます。即座に安全ポケットへ入れて持ち帰りましょう。",
    },
    "[탐험] 스위트 씨 · 주둔지": {
        "en": "Investigate Sylvette's trail inside northern 'Fusiliers Garrison' in Sombre Forest. Combine your route with Reynauld's 'Brother In Arms' or weapon/ammo crate runs.",
        "zh": "在幽暗森林北部“步枪兵驻地”内调查西尔薇特的踪迹。建议与雷诺的“同袍战友”或武器弹药箱搜刮合并路线。",
        "ja": "ソンブルの森北部『歩兵駐屯地』内部でシルヴェットの痕跡を調べる任務です。レイノーの『戦友』や武器・弾薬箱ファーミングと動線を合わせましょう。",
    },
    "[탐험] 스위트 씨 · 추모의 징표": {
        "en": "Verify you brought Sylvette's keepsake token before deploying, place it on the unmarked cliff-edge grave southwest of Bellefontaine, and extract.",
        "zh": "出发前确认已携带西尔薇特纪念信物，前往贝尔方丹西南悬崖边的无名墓碑处安放后撤离。",
        "ja": "出撃前にシルヴェットの形見を所持しているか確認し、ベルフォンテーヌ南西の崖端にある無名の墓標に供えてから脱出してください。",
    },
    "[메인] 스위트 씨 · 약간의 뇌물": {
        "en": "Mandatory prerequisite unlocking Eloise's late-game 'Down From Mount Sinai' & The Cauldron! Prioritize looting Fort Sang Rouge's dungeon cells (Opium, Opium Pipe) and Bellefontaine cupboards (China Bowl).",
        "zh": "解锁埃洛伊丝后期核心任务“自西奈山而下”及大釜区域的必做前置！请优先搜刮红血堡垒地牢（鸦片·鸦片烟枪）与贝尔方丹民宅碗柜（瓷碗）。",
        "ja": "エロイーズの後半重要依頼『シナイ山から下りて』およびThe Cauldron進入を解放する必須前提依頼です！サン・ルージュ砦地下牢（阿片・阿片パイプ）とベルフォンテーヌ民家食器棚（磁器の椀）を最優先で探索しましょう。",
    },
    "[탐험] 스위트 씨 · 달콤한 속삭임": {
        "en": "Verify you brought the delivery letter before deploying, deposit it into the hidden Lockbox atop the wooded ridge directly north of 'Well of Stars' tavern, and extract.",
        "zh": "出发前确认携带需投递的密信，放入“星之井”酒馆正北方林脊顶部的隐藏暗箱后撤离。",
        "ja": "出撃前に届ける手紙の所持を確認し、『星の井戸』酒場すぐ北の森尾根頂上にある隠しロックボックスへ納めて脱出してください。",
    },
    "[일간] 엘루아즈 · 아직 호밀이 자라는 곳": {
        "en": "Bulk turn-in of 40 Rye — clear plenty of bag slots and sweep grain sacks & gathering nodes around 'Garnier's Windmill' and 'Garnier's Farm'.",
        "zh": "需大量交付40份黑麦，请腾出充足背包格，集中搜刮“加尼耶风车”与“加尼耶农场”的谷物袋及采集点。",
        "ja": "ライ麦40個の大量納品なのでバッグ枠を広く空け、『ガルニエ風車』と『ガルニエ農場』の穀物袋および採集ルートを集中的に回りましょう。",
    },
    "[일간] 엘루아즈 · 땔감 구하기": {
        "en": "40 Woodchips can be farmed in a single raid from timber piles and log nodes around 'Black Wood Mill' and 'Cutter's Hamlet' in Sombre Forest.",
        "zh": "40份木屑可在幽暗森林“黑木锯木厂”与“伐木工村落”的木材堆和原木采集点单局刷齐。",
        "ja": "木くず40個はソンブルの森『ブラックウッド製材所』と『木こりの集落』の木材山・丸太採集で1出撃のうちに大量確保できます。",
    },
    "[주간] 엘루아즈 · 어둠에 맞서는 빛": {
        "en": "Fastest route for 5 Whale Oil: sweep lamps & oil jars along Garnier's Windmill → Garnier's Farm → Sarlat Tithe Barn → Well of Stars tavern.",
        "zh": "收集5瓶鲸油最快路线：依次搜刮加尼耶风车 → 加尼耶农场 → 萨尔拉什一税谷仓 → 星之井酒馆的油灯与油罐。",
        "ja": "鯨油5個はガルニエ風車 → ガルニエ農場 → サルラ十分の一税納屋 → 星の井戸酒場の順にランプ・油壺を辿るのが最速です。",
    },
    "[주간] 엘루아즈 · 작은 달콤함": {
        "en": "Clear both objectives in one spot at the Northern Walled Orchard NE of Garnier's Windmill: Beehives for Pure Honey and beneath fruit trees for Windfall.",
        "zh": "在加尼耶风车东北方向的北部围墙果园一处即可同时集齐蜂箱（纯正蜂蜜）与果树下（落果）。",
        "ja": "ガルニエ風車北東の囲い果樹園1か所で、蜂の巣箱（純粋な蜂蜜）と果樹の下（落ち果）を同時に解決できます。",
    },
    "[주간] 피로 · 블로트 유인하기": {
        "en": "Remember to pack 'Grey Ham' from your stash BEFORE deploying so you can bait the 3 hollow stumps in Sombre Forest (don't deploy empty-handed!).",
        "zh": "出发前务必从仓库带好“灰火腿”进入幽暗森林，在3处空心树桩放置诱饵（切勿空手进图）。",
        "ja": "出撃前に倉庫から『灰色のハム』を必ずバッグへ携行し、ソンブルの森の切り株3か所に設置してください（持ち込み忘れに注意）。",
    },
    "[월간] 엘루아즈 · 탈출 요원의 은닉처": {
        "en": "Pack '1 Robust Ampoule + 1 Fresh Baguette + 1 Boiled Water' before deploying and stash them inside the red-cross cache in the small shed due west of Dupont Farrier (keep in Safe Pocket en route).",
        "zh": "出发前带齐“强效安瓿1 + 新鲜法棍1 + 煮沸饮水1”，放入杜邦蹄铁匠铺正西侧小棚屋的红十字藏匿箱内（途中建议放保险袋防损）。",
        "ja": "出撃前に『強力アンプル1・焼きたてバゲット1・沸かした水1』の3種を持参し、デュポン装蹄所真西の小納屋にある赤十字キャッシュへ納めてください（高価消耗品のため移動中は安全ポケット推奨）。",
    },
}

# Fallback summaries for the 24 `seed_skills` not directly in MetaForge's 106-node snapshot
EXTRA_SKILL_SUMMARIES_I18N: dict[str, dict[str, str]] = {
    "mastery_phys_wading": {
        "en": "Physiology Tier 3 (10pt prereq, max 5 ranks): Reduces movement speed penalty in shallow rivers and water.",
        "zh": "体魄 Tier 3（需体魄10点，最高5级）：减轻涉水与浅滩移动速度惩罚。",
        "ja": "身体 Tier 3（身体10pt前提、最大5ランク）：水中・浅瀬での移動速度ペナルティを軽減します。",
    },
    "mastery_phys_sure_footing": {
        "en": "Physiology Tier 3 (10pt prereq, max 5 ranks): Improves terrain stability and reduces fall damage.",
        "zh": "体魄 Tier 3（需体魄10点，最高5级）：降低坠落伤害并提升复杂地形移动稳定性。",
        "ja": "身体 Tier 3（身体10pt前提、最大5ランク）：落下ダメージを軽減し地形移動の安定性を高めます。",
    },
    "mastery_cunning_lockpick": {
        "en": "Cunning Tier 4 (15pt prereq, max 1 rank): Unlocks the ability to open locked chests and doors using lockpicks.",
        "zh": "机巧 Tier 4（需机巧15点，最高1级）：可使用撬锁器打开上锁的箱子与房门。",
        "ja": "技巧 Tier 4（技巧15pt前提、最大1ランク）：ロックピックを使って施錠された箱や扉を開けられるようになります。",
    },
    "mastery_cunning_skilled_gatherer": {
        "en": "Cunning Tier 4 (15pt prereq, max 5 ranks): Increases chance to harvest an extra resource from gathering nodes.",
        "zh": "机巧 Tier 4（需机巧15点，最高5级）：提高从采集点额外获得一份资源的概率。",
        "ja": "技巧 Tier 4（技巧15pt前提、最大5ランク）：採集ノードから資源を追加で1つ獲得する確率が上昇します。",
    },
    "mastery_cunning_quick_pick": {
        "en": "Cunning Tier 5 (Lockpick + 20pt prereq, max 5 ranks): Reduces the time required to pick locks.",
        "zh": "机巧 Tier 5（需开锁技术+机巧20点，最高5级）：缩短撬锁所需时间。",
        "ja": "技巧 Tier 5（ピッキング＋技巧20pt前提、最大5ランク）：開錠にかかる時間を短縮します。",
    },
    "mastery_cunning_keysmith": {
        "en": "Cunning Tier 5 (20pt prereq, max 5 ranks): Keys lose durability more slowly, extending high-value dungeon key uses.",
        "zh": "机巧 Tier 5（需机巧20点，最高5级）：减缓钥匙耐久消耗，提高高价值钥匙利用率。",
        "ja": "技巧 Tier 5（技巧20pt前提、最大5ランク）：鍵の耐久度消費を抑え、高価な鍵の使用回数を延ばします。",
    },
    "mastery_cunning_adorned": {
        "en": "Cunning Tier 6 (25pt prereq, max 1 rank): Unlocks +1 additional Trinket equipment slot.",
        "zh": "机巧 Tier 6（需机巧25点，最高1级）：额外解锁1个饰品装备槽位。",
        "ja": "技巧 Tier 6（技巧25pt前提、最大1ランク）：装飾品（トリンケット）装備スロットを1枠追加解放します。",
    },
    "mastery_cunning_master_gatherer": {
        "en": "Cunning Tier 7 (30pt prereq, max 1 rank): Always yields the maximum resource quantity when gathering.",
        "zh": "机巧 Tier 7（需机巧30点，最高1级）：采集资源时始终获得最大产量。",
        "ja": "技巧 Tier 7（技巧30pt前提、最大1ランク）：資源採集時に常に最大数を獲得します。",
    },
    "mastery_phys_steady_landing": {
        "en": "Physiology Tier 6 (25pt prereq, max 1 rank): Prevents crippling leg injuries when landing from heights.",
        "zh": "体魄 Tier 6（需体魄25点，最高1级）：从高处落下着地时不会陷入残废状态。",
        "ja": "身体 Tier 6（身体25pt前提、最大1ランク）：高所から着地しても脚部骨折状態になりません。",
    },
    "mastery_phys_slick_skin": {
        "en": "Physiology Tier 7 (30pt prereq, max 5 ranks): Reduces fire damage taken and burning build-up rate.",
        "zh": "体魄 Tier 7（需体魄30点，最高5级）：降低火焰伤害与燃烧累积速度。",
        "ja": "身体 Tier 7（身体30pt前提、最大5ランク）：火炎ダメージおよび燃焼蓄積速度を軽減します。",
    },
    "mastery_phys_clever_packing": {
        "en": "Physiology Tier 7 (30pt prereq, max 1 rank): Displays your current carried weight directly on the HUD.",
        "zh": "体魄 Tier 7（需体魄30点，最高1级）：在HUD上直观显示当前负重。",
        "ja": "身体 Tier 7（身体30pt前提、最大1ランク）：HUDに現在の所持重量を直感的に表示します。",
    },
    "mastery_surv_swift_bracing": {
        "en": "Survival Tier 5 (20pt prereq, max 5 ranks): Applies splints faster to restore mobility immediately.",
        "zh": "生存 Tier 5（需生存20点，最高5级）：加快夹板固定速度，迅速恢复机动力。",
        "ja": "生存 Tier 5（生存20pt前提、最大5ランク）：添木の処置速度を上げ、機動力を素早く回復します。",
    },
    "mastery_surv_distant_aid": {
        "en": "Survival Tier 7 (30pt prereq, max 5 ranks): Revive downed squadmates safely from a greater distance.",
        "zh": "生存 Tier 7（需生存30点，最高5级）：可从更远距离安全救援倒地队友。",
        "ja": "生存 Tier 7（生存30pt前提、最大5ランク）：倒れた味方をより離れた安全な距離から蘇生できます。",
    },
    "rule_ability_auto_unlock": {
        "en": "Abilities (Passive Lv.3 / Tactical Q Lv.6 / Ultimate E Lv.9) unlock automatically by level — no mastery points spent. Cross-equip unlocked after Lv.100 Prestige.",
        "zh": "角色技能（被动Lv.3 / 战术Q Lv.6 / 终极E Lv.9）随等级自动解锁，无需消耗专精点；100级转生后可跨角色装备。",
        "ja": "能力（パッシブLv.3 / 戦術Q Lv.6 / 究極E Lv.9）はレベル到達で自動解放されポイント消費はありません。Lv.100プレステージ後に他キャラ交差装着が可能。",
    },
    "rule_xp_mastery_milestones": {
        "en": "Lv.3/6/9 Ability unlocks → Lv.10 first Mastery point (+1/level up to 91pt at Lv.100) → Lv.45 earliest Tier 8 Capstone (36pt) → Lv.100 Prestige (keeps Stash, Professions & Rep).",
        "zh": "Lv.3/6/9解锁角色技能 → Lv.10获得首点专精（每级+1，Lv.100共91点） → Lv.45最早可达Tier 8终极天赋（36点） → Lv.100转生（保留仓库·职业·声望）。",
        "ja": "Lv.3/6/9能力解放 → Lv.10初マスタリーpt（以降毎Lv+1、Lv.100で最大91pt） → Lv.45最短Tier8キャップストーン到達（36pt） → Lv.100プレステージ（倉庫・職業・評判維持）。",
    },
    "prof_scavenger": {
        "en": "Unlocks at Château (50s) after 'Making Dough'. Pairs with Outfitter & Metallurgist. Tiers: Lv.1 Lead/Burlap → Lv.75 Copper/Linen → Lv.150 Iron/Cotton → Lv.225 Silver/Wool → Lv.300 Gold/Silk.",
        "zh": "完成“揉面制团”后在庄园以50银币解锁。联动军需裁缝与冶金师。阶段：Lv.1铅·粗麻 / Lv.75铜·亚麻 / Lv.150铁·棉 / Lv.225银·羊毛 / Lv.300金·丝绸。",
        "ja": "『生地作り』完了後シャトーで50銀解放。装具職人・冶金術師と連携。段階：Lv.1鉛・麻 / Lv.75銅・リネン / Lv.150鉄・綿 / Lv.225銀・羊毛 / Lv.300金・絹。",
    },
    "prof_naturalist": {
        "en": "Gathers meadow/forest herbs & organic reagents for Physician (medicine) and Cook (food). Skill brackets: 1 / 75 / 150 / 225 / 300.",
        "zh": "采集草地与森林草药及有机原料，供给医师（药品）与厨师（料理）。熟练度分段：1 / 75 / 150 / 225 / 300。",
        "ja": "草原・森林の薬草や有機素材を採集し、医師（医薬品）・料理人（料理）へ供給。熟練段階：1 / 75 / 150 / 225 / 300。",
    },
    "prof_conservator": {
        "en": "Salvages & refines old-world mechanical parts and curios for Artificer (tools/plates) & Gunsmith (guns/ammo). Skill brackets: 1 / 75 / 150 / 225 / 300.",
        "zh": "回收并精炼旧世界机械零件与技术材料，联动巧匠（工具·插板）与枪匠（火器·弹药）。熟练度分段：1 / 75 / 150 / 225 / 300。",
        "ja": "旧世界の機械部品・技術素材を回収・精製し、工匠（工具・装甲板）・銃鍛冶（銃器・弾薬）と連携。熟練段階：1 / 75 / 150 / 225 / 300。",
    },
    "prof_outfitter": {
        "en": "Crafts backpacks, hip bags, lockboxes, and armor (best paired with Scavenger). Top non-combat recommendation for inventory & storage expansion.",
        "zh": "制作背包、腰包、保险箱与护甲（最佳搭档：拾荒者）。扩充背包与储物效率的首选非战斗制造职业。",
        "ja": "バックパック・腰袋・金庫・防具を製作（収集家と最適組み合わせ）。インベントリ拡張と保管効率重視の非戦闘最優先製作職。",
    },
    "prof_physician": {
        "en": "Crafts ampoules, tonics, and medical consumables (paired with Naturalist) to cut raid supply costs.",
        "zh": "制作安瓿、强壮剂等医疗消耗品（联动博物学家），大幅降低出击补给成本。",
        "ja": "アンプル・強壮剤など生存消耗品を製作（博物学者連携）。出撃補給コストを大幅に削減。",
    },
    "prof_cook": {
        "en": "Crafts search, stamina, and recovery buff foods & drinks (paired with Naturalist).",
        "zh": "制作搜索、耐力与恢复增益食物与饮品（联动博物学家）。",
        "ja": "探索・移動・回復バフ料理と飲料を製作（博物学者連携）。",
    },
    "prof_artificer": {
        "en": "Crafts repair tongs, armor plates, and utility tools (paired with Conservator).",
        "zh": "制作修理钳、护甲插板等实用工具（联动文物修复师）。",
        "ja": "修理トング・装甲板などのユーティリティを製作（保存家連携）。",
    },
    "prof_metallurgist": {
        "en": "Forges metalwork and melee equipment (paired with Scavenger).",
        "zh": "锻造金属制品与近战装备（联动拾荒者）。",
        "ja": "金属加工品・近接装備を鍛造（収集家連携）。",
    },
    "prof_gunsmith": {
        "en": "Crafts ammunition and firearms (paired with Conservator).",
        "zh": "制造弹药与火器（联动文物修复师）。",
        "ja": "弾薬・銃器を製作（保存家連携）。",
    },
}

WEAPON_PREFS_I18N: dict[str, dict[str, str]] = {
    "auto": {
        "label_en": "Archetype Default (Auto)",
        "short_en": "Auto Default",
        "summary_en": "Follows the default weapon tree of your selected build archetype.",
        "label_zh": "流派默认武器（自动）",
        "short_zh": "默认自动",
        "summary_zh": "直接沿用所选流派预设的默认武器分支。",
        "label_ja": "アーキタイプ既定（自動）",
        "short_ja": "既定自動",
        "summary_ja": "選択した育成アーキタイプの標準武器ツリーに従います。",
    },
    "2h_melee": {
        "label_en": "2H Melee (Spear · Longsword · Halberd)",
        "short_en": "2H Melee",
        "summary_en": "Skips 1H filler nodes and optimizes Overlander, Deft/Expert Strikes, Advanced Footwork, Unstrap & Lightning Reflexes.",
        "label_zh": "双手近战武器（长矛 · 长剑 · 戟）",
        "short_zh": "双手近战",
        "summary_zh": "剔除单手过渡节点，专精陆行旅者·灵巧/老练挥击·高级步法·双手快拔·闪电反射。",
        "label_ja": "両手近接武器（スピア・ロングソード・ハルバード）",
        "short_ja": "両手近接",
        "summary_ja": "片手用フィラーを省き、オーバーランダー・巧み/熟練の打撃・高度なフットワーク・両手早抜き・稲妻の反射神経に最適化。",
    },
    "1h_melee": {
        "label_en": "1H Melee (Sabre · Short Sword · Rapier · Dagger)",
        "short_en": "1H Melee",
        "summary_en": "Skips 2H filler nodes and optimizes Agile (+7% move speed), Deft/Expert Thrusts, Momentum, Sharpen Blade, Limber, Open Scabbard & Bloodlust.",
        "label_zh": "单手近战武器（军刀 · 短剑 · 刺剑 · 匕首）",
        "short_zh": "单手近战",
        "summary_zh": "剔除双手节点，专精敏捷(+7%移速)·灵巧/老练刺击·攻势·磨利刀刃·柔韧·单手快拔·嗜血。",
        "label_ja": "片手近接武器（サーベル・ショートソード・レイピア・ダガー）",
        "short_ja": "片手近接",
        "summary_ja": "両手用ノードを省き、敏捷(+7%移動速度)・巧み/熟練の突き・気勢・刃研ぎ・柔軟・片手早抜き・血の渇望に最適化。",
    },
    "2h_ranged": {
        "label_en": "2H Firearms · Rifles (Brown Betty · Jager · Drak)",
        "short_en": "2H Rifle",
        "summary_en": "Optimizes Drill Master, Ramrod Tempo, Weapon Handling, Nerves of Stone (-90% sway), Rifle Quickdraw, Practised Hand & Iron Dome.",
        "label_zh": "双手火器 · 长枪/步枪（褐贝蒂 · 猎兵 · 德拉克）",
        "short_zh": "双手步枪",
        "summary_zh": "专精操演教官·通条装填·枪械操控·铁石神经(-90%晃动)·步枪快拔·娴熟手法·铁穹护顶。",
        "label_ja": "両手火器・長銃/小銃（ブラウン・ベティ・イェーガー・ドラック）",
        "short_ja": "両手長銃",
        "summary_ja": "教練官・槊杖リロード・銃器取り回し・鋼の神経(-90%揺れ)・小銃早抜き・手慣れた装填・アイアンドームに最適化。",
    },
    "1h_ranged": {
        "label_en": "1H Firearms · Pistols (Marengo · Auster · Deux)",
        "short_en": "1H Pistol",
        "summary_en": "Optimizes Pistolier (+7% drawn speed), Pistol Quickdraw (+40%), Weapon/Improved Brace, Fast Hands, Veteran's Rhythm & Iron Dome.",
        "label_zh": "单手火器 · 手枪机动（马伦戈 · 奥斯特 · 双管）",
        "short_zh": "单手手枪",
        "summary_zh": "专精手枪骑兵(+7%持枪移速)·手枪快拔(+40%)·强化据枪·快手换弹·老兵节奏·铁穹护顶。",
        "label_ja": "片手火器・拳銃機動（マレンゴ・アウステル・ドゥー）",
        "short_ja": "片手拳銃",
        "summary_ja": "ピストリエ(+7%抜銃移動)・拳銃早抜き(+40%)・強化構え安定・早業・熟練兵のリズム・アイアンドームに最適化。",
    },
    "noncombat": {
        "label_en": "Minimal Arms · Pure Survival/Carry (2pt Core Only)",
        "short_en": "Minimal Arms",
        "summary_en": "Takes only the 2pt self-defense core (Drill Master 1 + Fencing 1) and focuses points into Survival (36pt), Backpack (+10 slots) & Cunning.",
        "label_zh": "最低武装 · 纯生存/负重（仅点2点自卫核心）",
        "short_zh": "最低武装",
        "summary_zh": "武器树仅点操演教官1点+剑术1点必备自卫核心，其余全力投入生存(36点)·背包(+10格)与精简搜刮。",
        "label_ja": "最小武装・純生存/運搬（武器2ptコアのみ）",
        "short_ja": "最小武装",
        "summary_ja": "武器ツリーは教練官1pt＋剣術1ptの護身コアのみに抑え、生存(36pt)・バッグ(+10枠)・限定ファーミングに集中します。",
    },
}

META_BANNER_I18N: dict[str, dict[str, str]] = {
    "en": {
        "headline": "🔥 Current Community Meta: 'Survival Meta (36pt) + Lean Looting (Cunning 6–12pt) + Single Weapon Spec'",
        "summary": "Recent Reddit (r/GOODFUNHUNGER) & MetaForge consensus avoids over-investing in Cunning beyond the 6pt core (Sling 1 + Discerning 5), prioritizing Survival 36pt (Leg Armour, Quick Draw, Fastening +50% plate repair, Operation +24% heal, Mortal Wits aim alert & Second Chance cheat-death) paired with either 2H or 1H weapon specialization.",
    },
    "zh": {
        "headline": "🔥 当前社区主流共识：『生存流（Survival 36点）+ 精简搜刮（机巧限6～12点）+ 单一主武器专精』",
        "summary": "近期 Reddit（r/GOODFUNHUNGER）与 MetaForge 实战共识避免在机巧树过度投入，仅点必备6点（枪背带1 + 洞察力5），优先点满生存36点（腿甲·快速拔取·加固插板+50%修甲·外科手术+24%治疗·凡人机警瞄准预警·第二次机会免死）并搭配单一主武器（双手或单手分离）。",
    },
    "ja": {
        "headline": "🔥 現行コミュニティ合意：『生存メタ（Survival 36pt）＋ 限定ファーミング（技巧6〜12pt制限）＋ 主力武器単一特化』",
        "summary": "最新のReddit（r/GOODFUNHUNGER）・MetaForge実戦メタでは技巧への過剰投資を避けて必須6pt（スリング1＋洞察力5）に絞り、生存36pt（脚部防具・早抜き・装甲固定+50%修理・手術+24%回復・必死の機転エイム警告・セカンドチャンス致死回避）と主力武器（両手/片手分離）を完成させます。",
    },
}

ARCHETYPES_I18N: dict[str, dict[str, str]] = {
    "mf_archetype_survival_medic": {
        "name_en": "★ [Tier-1 Survival Meta] Survival 36pt · Aim Alert · Undying All-Rounder",
        "summary_en": "Current #1 Reddit/MetaForge Survival Meta — caps Cunning strictly at 6pt (Sling 1 + Discerning 5) while securing Fastening (+50% plate repair), Operation, Mortal Wits (aim warning), Second Chance (cheat-death) + Backpack +10 slots.",
        "name_zh": "★ [当前T1生存流] 生存36点 · 瞄准预警 · 免死全能型",
        "summary_zh": "Reddit·MetaForge当前T1生存流——机巧严格限制为6点（枪背带1+洞察力5），拿满加固插板(+50%修甲)·外科手术·凡人机警(被瞄准警告)·第二次机会(致命伤免死)及背包+10格。",
        "name_ja": "★ [現行Tier1生存メタ] 生存36pt・エイム警報・不死オールラウンダー",
        "summary_ja": "Reddit・MetaForge現行Tier1生存メタ — 技巧はスリング1＋洞察力5（6pt）に厳選し、装甲固定(+50%修理)・手術・必死の機転(照準警告)・セカンドチャンス(致死回避)＋バッグ+10枠を確保します。",
    },
    "mf_archetype_combat_melee": {
        "name_en": "[Survival + 2H Melee Meta] Spear & Longsword Bruiser (2H Exclusive)",
        "summary_en": "Tier-1 2H Melee (Spear / Longsword) — 6pt Cunning core + 36pt pure 2H Arms (Overlander, Deft/Expert Strikes, Advanced Footwork, Unstrap, Lightning Reflexes) + 36pt Survival double-capstone.",
        "name_zh": "[生存 + 双手近战流] 长矛·长剑重装战士（双手专用）",
        "summary_zh": "当前近战T1（长矛·长剑）——机巧仅点6点，零单手浪费点满双手专精36点（陆行旅者·挥击·高级步法·双手快拔·闪电反射）+ 生存36点双终极天赋。",
        "name_ja": "[生存＋両手近接メタ] スピア・ロングソード重戦士（両手専用）",
        "summary_ja": "現行近接Tier1（槍・ロングソード）— 技巧は6ptに抑え、片手フィラー無しで両手専用36pt（オーバーランダー・打撃・高度フットワーク・両手早抜き・稲妻の反射神経）と生存36ptのダブルキャップストーンを完成。",
    },
    "mf_archetype_survival_1h_duelist": {
        "name_en": "[Survival + 1H Melee Meta] Sabre & Short Sword Mobility Duelist (1H Exclusive)",
        "summary_en": "1H Melee Survival Meta — drops all 2H nodes for Agile (+7% move speed), Deft/Expert Thrusts, Sharpen Blade (50% bleed), Limber (+25% lunge) & Bloodlust (36pt) paired with Survival 36pt.",
        "name_zh": "[生存 + 单手近战流] 军刀·短剑机动决斗者（单手专用）",
        "summary_zh": "单手近战（军刀·短剑·匕首）生存流——完全舍弃双手节点，组合敏捷(+7%移速)·刺击·磨利刀刃(50%流血)·柔韧(+25%突刺)·嗜血36点与生存36点。",
        "name_ja": "[生存＋片手近接メタ] サーベル・ショートソード機動決闘者（片手専用）",
        "summary_ja": "片手近接（サーベル・ショートソード・ダガー）専用生存メタ — 両手ノードを全除外し、敏捷(+7%移動)・突き・刃研ぎ(出血50%)・柔軟(突進+25%)・血の渇望36ptと生存36ptを結合。",
    },
    "mf_archetype_combat_ranged": {
        "name_en": "[Survival + Firearms Meta] Rifle & Pistol Marksman (Survival 36pt + Iron Dome)",
        "summary_en": "Double capstone combining Survival 36pt (Fastening, Operation, Mortal Wits, Second Chance) + Martial 36pt (Drill Master, Ramrod, Nerves of Stone, Firearm Mastery, Iron Dome headshot immunity).",
        "name_zh": "[生存 + 火器流] 步枪·手枪神射手（生存36点 + 铁穹防爆头）",
        "summary_zh": "生存36点（加固插板·手术·凡人机警·第二次机会）+ 枪械36点（操演教官·通条·铁石神经·火器精通·铁穹免爆头）双终极天赋，顶部可切换长枪或手枪。",
        "name_ja": "[生存＋火器メタ] 長銃・拳銃マークスマン（生存36pt＋アイアンドーム）",
        "summary_ja": "生存36pt（装甲固定・手術・必死の機転・セカンドチャンス）＋銃器術36pt（教練官・槊杖・鋼の神経・銃器熟練・アイアンドーム頭防弾）のダブルキャップストーン。",
    },
    "mf_archetype_carry_economy": {
        "name_en": "[Lean Loot + Survival Hauler] +10 Bag Slots · High-Extraction Economy",
        "summary_en": "Economy progression build — caps Cunning at high-ROI 12pt (Sling, Discerning, Softly Softly, Alternate Escape) while combining +10 Bag slots (Iron/Steel Spine 25pt) and Survival 36pt (Second Chance).",
        "name_zh": "[精简搜刮 + 生存搬运流] 背包+10格 · 高生还经济型",
        "summary_zh": "生存流经济构筑——机巧仅投资高性价比12点（枪背带·洞察力·轻声细步·备用撤离），结合背包+10格（铁脊/钢脊25点）与生存36点最大化带出率。",
        "name_ja": "[限定ファーミング＋生存運搬型] バッグ+10枠・高生還エコノミー型",
        "summary_ja": "現行生存メタ基準の経済ビルド — 技巧は高効率12pt（スリング・洞察力・忍び足・代替脱出路）に限定し、バッグ+10枠（鉄/鋼の背骨25pt）と生存36ptで素材生還率を最大化。",
    },
    "mf_archetype_farming_stealth": {
        "name_en": "[Solo Niche] Safe Pocket (+2 Slots) · Silent Stealth Runner",
        "summary_en": "Niche solo stealth build: avoids combat completely to rush keys & valuables into an expanded Safe Pocket (+2 Hidden Sherpa). For standard raids, the Survival Meta above is recommended.",
        "name_zh": "[单人特化] 保险箱(+2格) · 无声潜行跑刀专用",
        "summary_zh": "※ 特殊用途构筑：常规出击更推荐上方【生存流】，本构筑专为全程避战、将钥匙与高价品塞入扩容保险箱(+2格隐秘背夫)的单人潜行跑图设计。",
        "name_ja": "[ソロ特殊目的] 安全ポケット(+2枠)・無音ステルスラン専用",
        "summary_ja": "※特殊目的ビルド：通常出撃は上の［生存メタ］が有利です。交戦を完全回避し、鍵や高価品を拡張金庫（+2枠 隠れたシェルパ）に入れて持ち帰るソロ隠密ラン専用。",
    },
}

MUST_PICKS_REASON_I18N: dict[str, dict[str, str]] = {
    "mastery_cunning_sling": {
        "en": "Unlocks +1 extra weapon slot for just 1pt (#1 pick rate across all MetaForge builds & Reddit mandatory 1pt core)",
        "zh": "仅需1点即可额外解锁+1武器槽位（MetaForge全流派选取率第1 · Reddit必点1点核心）",
        "ja": "わずか1ptで武器スロット+1枠を追加解放（MetaForge全ビルド採用率1位・Reddit必須1ptコア）",
    },
    "mastery_martial_drill_master": {
        "en": "Allows reloading while sprinting for just 1pt (mandatory survival mobility 1pt core for every character)",
        "zh": "仅需1点即可在冲刺跑动中换弹（无论搜刮或交战均必点的全角色1点机动核心）",
        "ja": "わずか1ptで疾走・移動中のリロードを許可（ファーミング・交戦問わず全キャラ必須1ptコア）",
    },
    "mastery_arms_fencing": {
        "en": "Unlocks melee parry & self-defense fundamentals for just 1pt (essential 1pt PvE clearing & defense core)",
        "zh": "仅需1点解锁近战招架与自卫基础（清理PvE怪物与近身防卫必点1点核心）",
        "ja": "わずか1ptで近接パリィ・護身基本技を解放（PvE処理および近接防御の必須1ptコア）",
    },
    "mastery_cunning_discerning": {
        "en": "+100% container loot identification speed — cuts vulnerable looting exposure time in half",
        "zh": "箱子战利品辨识速度+100%——将搜刮时的无防备暴露时间缩短一半",
        "ja": "コンテナ内容物の鑑定速度+100% — 探索中の無防備な露出時間を半分に短縮",
    },
    "mastery_phys_endurance": {
        "en": "-30% sprint stamina drain — core mobility foundation for extraction, rotations, and disengagement",
        "zh": "冲刺移动耐力消耗-30%——撤离、转点与脱离追击的基础机动核心",
        "ja": "疾走時のスタミナ消費-30% — 脱出・合流・追撃離脱すべての基本移動コア",
    },
    "mastery_phys_catching_breath": {
        "en": "Shortens stamina regeneration startup delay — highest-ROI stamina node right after 5pt Endurance",
        "zh": "缩短移动耐力恢复启动延迟——点满5点耐力后立即开启的最高性价比回气核心",
        "ja": "スタミナ再生開始までの遅延を短縮 — 持久力5pt直後に開く最高効率スタミナコア",
    },
}

SEED_BUILDS_I18N: dict[str, dict[str, str]] = {
    "preset_farming_efficiency": {
        "name_en": "Looting Efficiency",
        "desc_en": "Cunning-focused non-combat route for fast container identification, quiet movement, alternate extracts & lockbox expansion.",
        "name_zh": "搜刮效率型",
        "desc_zh": "以机巧（Cunning）为核心，兼顾快速搜箱、静音潜行、备用撤离与保险箱扩容的非战斗路线。",
        "name_ja": "ファーミング効率型",
        "desc_ja": "技巧（Cunning）中心の高速探索・隠密脱出・安全ポケット拡張を優先する非戦闘ルート。",
    },
    "preset_carry_storage": {
        "name_en": "Carry & Storage",
        "desc_en": "Physiology backpack slot expansion + sprint stamina management followed by Cunning lockbox upgrades.",
        "name_zh": "负重搬运型",
        "desc_zh": "优先点出体魄（Physiology）背包扩容与冲刺耐力管理，再衔接机巧保险箱扩容的搬运特化路线。",
        "name_ja": "保管・運搬型",
        "desc_ja": "身体（Physiology）のバッグ枠拡張＋移動スタミナ管理から技巧の金庫拡張へ繋ぐ運搬特化ルート。",
    },
    "preset_gather_craft": {
        "name_en": "Gathering & Crafting",
        "desc_en": "Balanced search, carry, and low-noise extraction progression tailored for Scavenger + Outfitter crafting loops.",
        "name_zh": "采集制作型",
        "desc_zh": "契合拾荒者+军需裁缝等采集制造循环，兼顾搜刮、负重与低噪撤离的均衡路线。",
        "name_ja": "採集・製作型",
        "desc_ja": "収集家＋装具職人などの採集・製作ループに合わせた探索・運搬・低騒音脱出バランスルート。",
    },
}
