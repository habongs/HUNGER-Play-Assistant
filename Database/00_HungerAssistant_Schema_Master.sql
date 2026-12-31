-- =============================================================================
-- HUNGER Play Assistant — SQLite Master Schema (v1.0)
-- Target Engine : SQLite 3.x (WAL Mode, Foreign Keys ON)
-- Naming Rule   : 모든 자체 테이블은 HA_ 접두사, 뷰는 HA_V_ 접두사 사용
-- Sync Policy   :
--   - [External Master] 외부 DB(MetaForge / HUNGER Companion / TH.GL) 동기화 영역
--   - [Local Personal]  사용자 개인 창고·퀘스트·장비 체크·북마크 영구 보존 영역
-- =============================================================================

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- -----------------------------------------------------------------------------
-- 1. 외부 마스터 데이터 영역 (External Sync — Upsert 갱신 대상)
-- -----------------------------------------------------------------------------

-- 1-1. 아이템 마스터 (전체 아이템/무기/방어구/제작법/열쇠/퀘스트품 통합)
CREATE TABLE IF NOT EXISTS HA_Item (
    item_id             TEXT PRIMARY KEY,               -- 영문 정규 키 / 게임 내부 ID (예: ID_Weap_Rifle_Legendary02 또는 slug)
    slug                TEXT UNIQUE,                    -- 외부 DB URL 슬러그 (MetaForge / Companion 매핑용)
    name_en             TEXT NOT NULL,                  -- 영문 원문명
    category            TEXT NOT NULL,                  -- 영문 대분류 (Weapons, Armor, Recipes, Food, Medicine, Keys, Quest, Trophies 등 22종)
    category_ko         TEXT,                           -- 한글 대분류
    sub_category        TEXT,                           -- 세부 분류 (Rifle, Pistol, Melee, Chest, Leg, Helmet 등)
    rarity              TEXT,                           -- Common, Uncommon, Rare, Epic, Legendary
    rarity_ko           TEXT,                           -- 일반, 고급, 희귀, 영웅, 전설
    base_price_copper   INTEGER NOT NULL DEFAULT 0,     -- 상인 기준 매입 단가 (동화 기준: 100C=1S, 100S=1G)
    max_stack           INTEGER NOT NULL DEFAULT 1,     -- 1슬롯 최대 중첩 수량
    grid_width          INTEGER NOT NULL DEFAULT 1,     -- 인벤토리 가로 칸 수
    grid_height         INTEGER NOT NULL DEFAULT 1,     -- 인벤토리 세로 칸 수
    slot_size           INTEGER GENERATED ALWAYS AS (grid_width * grid_height) STORED,
    value_per_slot      REAL GENERATED ALWAYS AS (
                            CASE
                                WHEN (grid_width * grid_height) > 0
                                THEN CAST(base_price_copper * max_stack AS REAL) / (grid_width * grid_height)
                                ELSE 0
                            END
                        ) STORED,                       -- 풀스택 기준 1칸당 최대 가치(동화)
    value_tier          TEXT,                           -- S / A / B / C / D (칸성비 티어)
    tags_json           TEXT NOT NULL DEFAULT '[]',     -- 게임 태그 JSON (예: ["Inventory.Type.Ammo.Heavy"])
    description_en      TEXT,                           -- 영문 설명
    description_ko      TEXT,                           -- 한글 설명
    source_name         TEXT NOT NULL DEFAULT 'manual', -- 데이터 출처 (metaforge / companion / thgl / local_import)
    game_build          TEXT,                           -- 기준 게임 빌드 (예: EA 1.0 Hotfix 2 / Build 27261870)
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS IDX_HA_Item_Category ON HA_Item(category, rarity);
CREATE INDEX IF NOT EXISTS IDX_HA_Item_NameEn ON HA_Item(name_en);

-- 1-2. 다국어·비공식 한글패치 3중 별칭 매핑 (영문 ↔ MetaForge 한글 ↔ 비공식 한패 ↔ 초성/줄임말)
CREATE TABLE IF NOT EXISTS HA_ItemLocalization (
    loc_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id             TEXT NOT NULL REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    source_type         TEXT NOT NULL,                  -- 'kr_patch' | 'kr_patch_mod' | 'metaforge_ko' | 'alias'
    localized_name      TEXT NOT NULL,                  -- 번역명 또는 별칭
    normalized_name     TEXT NOT NULL,                  -- 공백/특수문자 제거 소문자 검색용 키
    chosung_key         TEXT,                           -- 한글 초성 검색 키 (예: ㅅㅅㅎㄷㄱ)
    patch_version       TEXT,                           -- 한패 버전 (예: EA_1.0_51749 / 12-10-mod)
    is_primary_display  INTEGER NOT NULL DEFAULT 0,     -- UI 기본 표시명 여부 (1=우선 표시)
    updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(item_id, source_type, localized_name)
);

CREATE INDEX IF NOT EXISTS IDX_HA_ItemLoc_Norm ON HA_ItemLocalization(normalized_name);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemLoc_Chosung ON HA_ItemLocalization(chosung_key);

-- 1-3. 무기 상세 스펙 DB (DB 조회·비교·보유 체크용, 실시간 전투 보조 아님)
CREATE TABLE IF NOT EXISTS HA_WeaponSpec (
    item_id             TEXT PRIMARY KEY REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    weapon_type         TEXT NOT NULL,                  -- Rifle, Pistol, Shotgun, Melee, Spear, Sword 등
    ammo_type           TEXT,                           -- 사용 탄종 (Light, Medium, Heavy, Exotic 등)
    damage_base         REAL,                           -- 기본 피해량
    headshot_mult       REAL,                           -- 헤드샷 배율
    magazine_size       INTEGER,                        -- 장탄수
    reload_sec          REAL,                           -- 재장전 시간(초)
    effective_range_m   REAL,                           -- 유효 사거리(m)
    fire_rate_rpm       REAL,                           -- 연사 속도 / 공격 속도
    stamina_energy_cost REAL,                           -- 근접 공격 자원 소모
    craft_recipe_id     TEXT,                           -- 연관 제작법 item_id
    notes               TEXT,                           -- 패치 변동 메모 (예: Hotfix 2 무기 전환 하향 등)
    verified_build      TEXT,                           -- 검증된 게임 빌드
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 1-4. 방어구·가방 상세 스펙 DB (방어구 등급·부위·내구·슬롯 조회 및 보유 체크용)
CREATE TABLE IF NOT EXISTS HA_ArmorSpec (
    item_id             TEXT PRIMARY KEY REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    armor_slot          TEXT NOT NULL,                  -- Helmet, Chest, Leg, Gloves, Bag, Lockbox 등
    armor_rating        REAL,                           -- 방어력 / 피해 감소 수치
    durability_max      REAL,                           -- 최대 내구도
    move_speed_penalty  REAL DEFAULT 0,                 -- 이동속도 페널티(%)
    bag_capacity_slots  INTEGER,                        -- 가방/파우치일 경우 제공 슬롯 수
    repair_item_id      TEXT,                           -- 수리/복구에 필요한 아이템
    craft_recipe_id     TEXT,                           -- 연관 제작법 item_id
    notes               TEXT,
    verified_build      TEXT,
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 1-5. 퀘스트 마스터 (메인 / 일간 / 주간 / 월간 / 반복)
CREATE TABLE IF NOT EXISTS HA_Quest (
    quest_id            TEXT PRIMARY KEY,               -- 정규 퀘스트 ID (예: gardons_gambit)
    quest_type          TEXT NOT NULL,                  -- 'main' | 'daily' | 'weekly' | 'monthly' | 'side'
    npc_name_en         TEXT,
    npc_name_ko         TEXT,
    title_en            TEXT NOT NULL,
    title_ko_metaforge  TEXT,
    title_ko_krpatch    TEXT,                           -- 비공식 한글패치 퀘스트명 (예: 가르동의 책략)
    prereq_quest_id     TEXT,                           -- 선행 퀘스트 ID
    map_region          TEXT,                           -- 주요 수행 지역
    notes               TEXT,
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 1-6. 퀘스트별 필요 아이템 매핑
CREATE TABLE IF NOT EXISTS HA_QuestRequirement (
    req_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    quest_id            TEXT NOT NULL REFERENCES HA_Quest(quest_id) ON DELETE CASCADE,
    item_id             TEXT NOT NULL REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    required_qty        INTEGER NOT NULL DEFAULT 1,
    is_optional         INTEGER NOT NULL DEFAULT 0,
    is_verified         INTEGER NOT NULL DEFAULT 1,     -- 출처 불일치 항목 표시 (예: Hartshorn 2 vs 3)
    note                TEXT,
    UNIQUE(quest_id, item_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_QuestReq_Item ON HA_QuestRequirement(item_id);

-- 1-7. 직업 제작/가공 레시피 (스캐빈저 등 직업 숙련 구간별 필요 재료)
CREATE TABLE IF NOT EXISTS HA_ProfessionRecipe (
    recipe_id           TEXT PRIMARY KEY,
    profession_key      TEXT NOT NULL,                  -- 'scavenger', 'outfitter', 'gunsmith', 'artificer' 등
    required_skill_lvl  INTEGER NOT NULL DEFAULT 1,     -- 해금 숙련도 (1, 75, 150, 225, 300 등)
    output_item_id      TEXT REFERENCES HA_Item(item_id) ON DELETE SET NULL,
    output_name_en      TEXT NOT NULL,
    output_name_ko      TEXT,
    ingredients_json    TEXT NOT NULL DEFAULT '[]',     -- [{"item_id": "...", "qty": 2}]
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 1-8. 컨테이너별 아이템 드롭 정보 (아이템 역검색용)
CREATE TABLE IF NOT EXISTS HA_ContainerDrop (
    drop_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id             TEXT NOT NULL REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    container_name_en   TEXT NOT NULL,                  -- 예: Flour Sack, Chicken Coop
    container_name_ko   TEXT,
    map_region          TEXT,                           -- 예: Jacques Bridge, Sombre Forest, Sarlat Farm
    drop_hint           TEXT,                           -- 확률/목격 참고 메모 (확정 드롭 단정 금지)
    source_name         TEXT,
    UNIQUE(item_id, container_name_en, map_region)
);

-- 1-9. 인터랙티브 맵 핀 마스터 (열쇠 사용처, 탈출구, 던전 입구, 스캐빈저 노드, 퀘스트 위치)
CREATE TABLE IF NOT EXISTS HA_MapPin (
    pin_id              TEXT PRIMARY KEY,
    map_key             TEXT NOT NULL,                  -- 맵 코드 (jacques_bridge, sombre_forest, sarlat_farm 등)
    floor_level         INTEGER NOT NULL DEFAULT 0,     -- 0=지상, -1=지하1층 등
    pin_type            TEXT NOT NULL,                  -- 'extract' | 'key_door' | 'quest' | 'scavenger_node' | 'container' | 'dungeon' | 'danger'
    title_en            TEXT NOT NULL,
    title_ko            TEXT,
    pos_x               REAL NOT NULL,                  -- 정규화 맵 좌표 X (0.0 ~ 1.0 또는 픽셀)
    pos_y               REAL NOT NULL,                  -- 정규화 맵 좌표 Y
    related_item_id     TEXT REFERENCES HA_Item(item_id) ON DELETE SET NULL,
    related_quest_id    TEXT REFERENCES HA_Quest(quest_id) ON DELETE SET NULL,
    description_ko      TEXT,
    source_name         TEXT,
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS IDX_HA_MapPin_Map ON HA_MapPin(map_key, pin_type);

-- 1-10. 외부 DB 및 한패 동기화 이력 로그
CREATE TABLE IF NOT EXISTS HA_SyncLog (
    sync_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name         TEXT NOT NULL,                  -- 'metaforge' | 'hunger_companion' | 'thgl' | 'kr_patch_locres' | 'local_json'
    sync_status         TEXT NOT NULL,                  -- 'SUCCESS' | 'PARTIAL' | 'FAILED'
    records_upserted    INTEGER NOT NULL DEFAULT 0,
    game_build          TEXT,
    message             TEXT,
    started_at          TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at         TEXT
);


-- -----------------------------------------------------------------------------
-- 2. 사용자 개인화·멀티 프로필·퀘스트 목표·성장 가이드 영역 (Local Personal & Reviewed Seeds)
--    외부 동기화 시 개인화 테이블은 절대 덮어쓰거나 초기화하지 않음
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS HA_SchemaMigration(
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    backup_path TEXT,
    checksum TEXT
);
CREATE TABLE IF NOT EXISTS HA_UserProfile(
    profile_id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_name TEXT NOT NULL UNIQUE,
    character_key TEXT NOT NULL DEFAULT 'gabriel',
    character_level INTEGER NOT NULL DEFAULT 1 CHECK(character_level BETWEEN 1 AND 100),
    mastery_points INTEGER NOT NULL DEFAULT 0 CHECK(mastery_points >= 0),
    active_build_id TEXT,
    primary_profession TEXT NOT NULL DEFAULT '',
    primary_prof_level INTEGER NOT NULL DEFAULT 0 CHECK(primary_prof_level >= 0),
    secondary_profession TEXT NOT NULL DEFAULT '',
    secondary_prof_level INTEGER NOT NULL DEFAULT 0 CHECK(secondary_prof_level >= 0),
    preferred_lang TEXT NOT NULL DEFAULT 'kr_patch',
    is_legacy INTEGER NOT NULL DEFAULT 0 CHECK(is_legacy IN (0,1)),
    is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_StashInventory(
    profile_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    location TEXT NOT NULL CHECK(location IN ('stash','bag','shared_stash')),
    owned_qty INTEGER NOT NULL CHECK(owned_qty >= 0),
    shared_usable INTEGER NOT NULL DEFAULT 0 CHECK(shared_usable IN (0,1)),
    source TEXT NOT NULL DEFAULT 'manual',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, item_id, location)
);
CREATE TABLE IF NOT EXISTS HA_ProfilePreference(
    profile_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    custom_target_qty INTEGER CHECK(custom_target_qty IS NULL OR custom_target_qty >= 0),
    locked INTEGER NOT NULL DEFAULT 0 CHECK(locked IN (0,1)),
    recipe_known INTEGER NOT NULL DEFAULT 0 CHECK(recipe_known IN (0,1)),
    manual_rule TEXT NOT NULL DEFAULT 'AUTO',
    memo TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, item_id)
);
CREATE TABLE IF NOT EXISTS HA_QuestObjective(
    objective_id TEXT PRIMARY KEY,
    quest_id TEXT NOT NULL,
    giver TEXT NOT NULL DEFAULT '',
    item_id TEXT,
    condition_type TEXT NOT NULL DEFAULT 'collect' CHECK(condition_type IN ('collect','submit','hold','interact')),
    required_qty INTEGER CHECK(required_qty IS NULL OR required_qty >= 0),
    consumable INTEGER NOT NULL DEFAULT 1 CHECK(consumable IN (0,1)),
    description_ko TEXT NOT NULL DEFAULT '',
    description_en TEXT NOT NULL DEFAULT '',
    repeat_cycle TEXT NOT NULL DEFAULT 'main' CHECK(repeat_cycle IN ('main','daily','weekly','monthly','side','unknown')),
    step_order INTEGER NOT NULL DEFAULT 1,
    is_unmapped INTEGER NOT NULL DEFAULT 0 CHECK(is_unmapped IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_UserQuestProgress(
    profile_id INTEGER NOT NULL,
    quest_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'reference_candidate' CHECK(status IN ('in_progress','pinned','satisfied','ready_to_turn_in','completed','excluded','unknown','reference_candidate')),
    manual_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(manual_confirmed IN (0,1)),
    repeat_count INTEGER NOT NULL DEFAULT 0 CHECK(repeat_count >= 0),
    last_source TEXT NOT NULL DEFAULT 'catalog',
    conflict_note TEXT NOT NULL DEFAULT '',
    completed_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, quest_id)
);
CREATE TABLE IF NOT EXISTS HA_UserObjectiveProgress(
    profile_id INTEGER NOT NULL,
    objective_id TEXT NOT NULL,
    quest_id TEXT NOT NULL,
    required_qty INTEGER CHECK(required_qty IS NULL OR required_qty >= 0),
    submitted_qty INTEGER CHECK(submitted_qty IS NULL OR submitted_qty >= 0),
    game_progress_qty INTEGER CHECK(game_progress_qty IS NULL OR game_progress_qty >= 0),
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK(status IN ('in_progress','pinned','satisfied','ready_to_turn_in','completed','excluded','unknown')),
    manual_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(manual_confirmed IN (0,1)),
    conflict_flag INTEGER NOT NULL DEFAULT 0 CHECK(conflict_flag IN (0,1)),
    conflict_detail TEXT NOT NULL DEFAULT '',
    last_source TEXT NOT NULL DEFAULT 'catalog',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, objective_id)
);
CREATE TABLE IF NOT EXISTS HA_QuestChangeLog(
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    profile_id INTEGER NOT NULL,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('quest','objective')),
    entity_id TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    evidence TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    reverted INTEGER NOT NULL DEFAULT 0 CHECK(reverted IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_Skill(
    skill_id TEXT PRIMARY KEY,
    branch TEXT NOT NULL,
    menu_kind TEXT NOT NULL DEFAULT 'mastery' CHECK(menu_kind IN ('mastery','ability','xp_unlock','profession')),
    tier INTEGER NOT NULL DEFAULT 1 CHECK(tier >= 0),
    max_rank INTEGER NOT NULL DEFAULT 1 CHECK(max_rank >= 1),
    allocatable INTEGER NOT NULL DEFAULT 1 CHECK(allocatable IN (0,1)),
    character_restriction TEXT NOT NULL DEFAULT '',
    name_en TEXT NOT NULL,
    name_ko TEXT NOT NULL,
    effect_summary TEXT NOT NULL,
    min_branch_points INTEGER NOT NULL DEFAULT 0 CHECK(min_branch_points >= 0),
    min_level INTEGER NOT NULL DEFAULT 1 CHECK(min_level >= 1),
    is_capstone INTEGER NOT NULL DEFAULT 0 CHECK(is_capstone IN (0,1)),
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'candidate' CHECK(verification_status IN ('verified','candidate','rule'))
);
CREATE TABLE IF NOT EXISTS HA_SkillPrerequisite(
    skill_id TEXT NOT NULL,
    prereq_skill_id TEXT NOT NULL,
    min_rank INTEGER NOT NULL DEFAULT 1 CHECK(min_rank >= 1),
    PRIMARY KEY(skill_id, prereq_skill_id)
);
CREATE TABLE IF NOT EXISTS HA_Build(
    build_id TEXT PRIMARY KEY,
    profile_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    role_kind TEXT NOT NULL DEFAULT 'farming',
    color_hex TEXT NOT NULL DEFAULT '#14B8A6',
    character_type TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    is_preset INTEGER NOT NULL DEFAULT 0 CHECK(is_preset IN (0,1)),
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'candidate' CHECK(verification_status IN ('verified','candidate','custom')),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_BuildStep(
    build_id TEXT NOT NULL,
    step_order INTEGER NOT NULL CHECK(step_order >= 1),
    skill_id TEXT NOT NULL,
    target_rank INTEGER NOT NULL DEFAULT 1 CHECK(target_rank >= 1),
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(build_id, step_order)
);
CREATE TABLE IF NOT EXISTS HA_UserSkill(
    profile_id INTEGER NOT NULL,
    skill_id TEXT NOT NULL,
    current_rank INTEGER NOT NULL DEFAULT 0 CHECK(current_rank >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, skill_id)
);
CREATE TABLE IF NOT EXISTS HA_UserBuild(
    profile_id INTEGER NOT NULL,
    build_id TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0 CHECK(is_active IN (0,1)),
    compare_visible INTEGER NOT NULL DEFAULT 0 CHECK(compare_visible IN (0,1)),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(profile_id, build_id)
);
CREATE TABLE IF NOT EXISTS HA_MapBookmark(
    bookmark_id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL DEFAULT 0,
    map_key TEXT NOT NULL,
    floor_level INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'bookmark' CHECK(category IN ('quest','item','container','key','extract','bookmark')),
    label TEXT NOT NULL,
    color_hex TEXT NOT NULL DEFAULT '#EF4444',
    pos_x REAL NOT NULL,
    pos_y REAL NOT NULL,
    related_item_id TEXT,
    related_quest_id TEXT,
    route_order INTEGER,
    memo TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_QuestChain(
    quest_id TEXT PRIMARY KEY,
    chain_key TEXT NOT NULL UNIQUE,
    giver TEXT NOT NULL DEFAULT '',
    chain_group TEXT NOT NULL,
    chain_order INTEGER NOT NULL CHECK(chain_order >= 1),
    title_en TEXT NOT NULL,
    title_ko_patch TEXT NOT NULL DEFAULT '',
    title_ko_companion TEXT NOT NULL DEFAULT '',
    map_id TEXT NOT NULL DEFAULT 'multi',
    source_url TEXT NOT NULL DEFAULT '',
    verified_date TEXT NOT NULL DEFAULT '',
    game_build TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'cross_checked',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS HA_QuestPrerequisite(
    quest_id TEXT NOT NULL,
    prereq_quest_id TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'strict_chain' CHECK(relation_type IN ('strict_chain','unlock_branch')),
    verified_date TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(quest_id, prereq_quest_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_Stash_ProfileItemLoc ON HA_StashInventory(profile_id, item_id, location);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_ItemQuest ON HA_QuestObjective(item_id, quest_id);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestObj_QuestItem ON HA_QuestObjective(quest_id, item_id);
CREATE INDEX IF NOT EXISTS IDX_HA_UserQuest_ProfileStatus ON HA_UserQuestProgress(profile_id, status);
CREATE INDEX IF NOT EXISTS IDX_HA_UserObj_ProfileStatus ON HA_UserObjectiveProgress(profile_id, status);
CREATE INDEX IF NOT EXISTS IDX_HA_BuildStep_Order ON HA_BuildStep(build_id, step_order);
CREATE INDEX IF NOT EXISTS IDX_HA_MapBookmark_ProfileMap ON HA_MapBookmark(profile_id, map_key, category);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestChain_GiverOrder ON HA_QuestChain(giver, chain_group, chain_order);
CREATE INDEX IF NOT EXISTS IDX_HA_QuestPrereq_Prereq ON HA_QuestPrerequisite(prereq_quest_id, quest_id);

-- 2-4. 무기·방어구·가방·제작법 보유 & 목표 체크리스트
CREATE TABLE IF NOT EXISTS HA_EquipmentChecklist (
    check_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id          INTEGER NOT NULL REFERENCES HA_UserProfile(profile_id) ON DELETE CASCADE,
    item_id             TEXT NOT NULL REFERENCES HA_Item(item_id) ON DELETE CASCADE,
    owned_count         INTEGER NOT NULL DEFAULT 0,
    is_recipe_unlocked  INTEGER NOT NULL DEFAULT 0,
    is_wishlist         INTEGER NOT NULL DEFAULT 0,
    priority_rank       INTEGER NOT NULL DEFAULT 3,
    personal_note       TEXT,
    updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(profile_id, item_id)
);

-- 2-6. 앱 동작·오버레이·듀얼모니터·단축키 설정
CREATE TABLE IF NOT EXISTS HA_AppSetting (
    setting_key         TEXT PRIMARY KEY,
    setting_value       TEXT NOT NULL,
    description         TEXT,
    updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);


-- -----------------------------------------------------------------------------
-- 3. 핵심 판단 뷰 (Smart Decision Views — HA_V_ 접두사 통일)
-- -----------------------------------------------------------------------------

-- 3-1. 미완료(실제 진행 중) 퀘스트 기준 아이템별 필요 총량 집계 뷰
CREATE VIEW IF NOT EXISTS HA_V_QuestDeficit AS
SELECT
    uqp.profile_id,
    qr.item_id,
    SUM(qr.required_qty) AS total_quest_needed,
    GROUP_CONCAT(
        '[' || UPPER(q.quest_type) || '] ' ||
        COALESCE(q.title_ko_krpatch, q.title_ko_metaforge, q.title_en) ||
        ' x' || qr.required_qty,
        ' / '
    ) AS active_quests_summary
FROM HA_UserQuestProgress uqp
JOIN HA_Quest q ON q.quest_id = uqp.quest_id
JOIN HA_QuestRequirement qr ON qr.quest_id = q.quest_id
WHERE uqp.status IN ('in_progress', 'pinned', 'satisfied', 'ready_to_turn_in')
GROUP BY uqp.profile_id, qr.item_id;

-- 3-2. 개인 맞춤형 루팅 판단 뷰
CREATE VIEW IF NOT EXISTS HA_V_LootDecision AS
SELECT
    p.profile_id,
    i.item_id,
    COALESCE(
        (SELECT l.localized_name FROM HA_ItemLocalization l
          WHERE l.item_id = i.item_id AND l.source_type = p.preferred_lang
          ORDER BY l.is_primary_display DESC LIMIT 1),
        (SELECT l.localized_name FROM HA_ItemLocalization l
          WHERE l.item_id = i.item_id AND l.is_primary_display = 1 LIMIT 1),
        i.name_en
    ) AS display_name,
    i.name_en,
    i.category,
    i.category_ko,
    i.rarity,
    i.base_price_copper,
    i.max_stack,
    i.slot_size,
    i.value_per_slot,
    i.value_tier,
    COALESCE(s.owned_qty, 0) AS owned_qty,
    COALESCE(qd.total_quest_needed, 0) AS quest_needed_qty,
    COALESCE(pref.custom_target_qty, 0) AS custom_target_qty,
    MAX(COALESCE(qd.total_quest_needed, 0), COALESCE(pref.custom_target_qty, 0)) AS total_target_qty,
    MAX(0, MAX(COALESCE(qd.total_quest_needed, 0), COALESCE(pref.custom_target_qty, 0)) - COALESCE(s.owned_qty, 0)) AS deficit_qty,
    COALESCE(pref.manual_rule, 'AUTO') AS manual_rule,
    qd.active_quests_summary,
    CASE
        WHEN COALESCE(qd.total_quest_needed, 0) > COALESCE(s.owned_qty, 0)
            THEN 'MUST_LOOT'
        WHEN COALESCE(pref.locked, 0) = 1 OR COALESCE(pref.manual_rule, 'AUTO') = 'ALWAYS_KEEP'
            THEN 'KEEP_PINNED'
        WHEN COALESCE(qd.total_quest_needed, 0) > 0
             AND COALESCE(s.owned_qty, 0) >= COALESCE(qd.total_quest_needed, 0)
            THEN 'STASH_SUFFICIENT'
        WHEN i.value_tier IN ('S', 'A')
            THEN 'HIGH_VALUE_SELL'
        ELSE 'OPTIONAL_OR_SKIP'
    END AS loot_action
FROM HA_UserProfile p
CROSS JOIN HA_Item i
LEFT JOIN HA_StashInventory s
       ON s.profile_id = p.profile_id
      AND s.item_id = i.item_id
      AND s.location = 'stash'
LEFT JOIN HA_ProfilePreference pref
       ON pref.profile_id = p.profile_id
      AND pref.item_id = i.item_id
LEFT JOIN HA_V_QuestDeficit qd
       ON qd.profile_id = p.profile_id
      AND qd.item_id = i.item_id;

-- 3-3. 무기·방어구·가방 DB 통합 체크리스트 뷰
CREATE VIEW IF NOT EXISTS HA_V_EquipmentChecklistSummary AS
SELECT
    p.profile_id,
    i.item_id,
    COALESCE(
        (SELECT l.localized_name FROM HA_ItemLocalization l
          WHERE l.item_id = i.item_id AND l.source_type = p.preferred_lang
          ORDER BY l.is_primary_display DESC LIMIT 1),
        i.name_en
    ) AS display_name,
    i.name_en,
    i.category,
    i.sub_category,
    i.rarity,
    i.base_price_copper,
    w.weapon_type,
    w.ammo_type,
    w.damage_base,
    w.magazine_size,
    w.reload_sec,
    a.armor_slot,
    a.armor_rating,
    a.durability_max,
    a.bag_capacity_slots,
    COALESCE(ec.owned_count, 0) AS owned_count,
    COALESCE(ec.is_recipe_unlocked, 0) AS is_recipe_unlocked,
    COALESCE(ec.is_wishlist, 0) AS is_wishlist,
    COALESCE(ec.priority_rank, 3) AS priority_rank,
    ec.personal_note
FROM HA_UserProfile p
JOIN HA_Item i ON i.category IN ('Weapons', 'Armor', 'Bags', 'Recipes')
LEFT JOIN HA_WeaponSpec w ON w.item_id = i.item_id
LEFT JOIN HA_ArmorSpec a ON a.item_id = i.item_id
LEFT JOIN HA_EquipmentChecklist ec
       ON ec.profile_id = p.profile_id
      AND ec.item_id = i.item_id;

-- 3-4. v0.7.0 런타임 통합 뷰 (migrations.py와 동일)
CREATE VIEW IF NOT EXISTS HA_V_ProfileStockSummary AS
SELECT
    p.profile_id,
    s.item_id,
    MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'stash' THEN s.owned_qty END) AS stash_qty,
    MAX(CASE WHEN s.profile_id = p.profile_id AND s.location = 'bag' THEN s.owned_qty END) AS bag_qty,
    MAX(CASE WHEN s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1 THEN s.owned_qty END) AS shared_usable_qty
FROM HA_UserProfile p
JOIN HA_StashInventory s
  ON (s.profile_id = p.profile_id AND s.location IN ('stash', 'bag'))
  OR (s.profile_id = 0 AND s.location = 'shared_stash' AND s.shared_usable = 1)
GROUP BY p.profile_id, s.item_id;

CREATE VIEW IF NOT EXISTS HA_V_ActiveObjectiveNeeds AS
SELECT
    uqp.profile_id,
    uqp.quest_id,
    uqp.status AS quest_status,
    uqp.manual_confirmed AS quest_manual_confirmed,
    qo.objective_id,
    qo.giver,
    qo.item_id,
    qo.condition_type,
    COALESCE(uop.required_qty, qo.required_qty) AS required_qty,
    COALESCE(uop.submitted_qty, 0) AS submitted_qty,
    uop.game_progress_qty,
    qo.consumable,
    qo.description_ko,
    qo.repeat_cycle,
    COALESCE(uop.status, uqp.status) AS objective_status,
    COALESCE(uop.conflict_flag, 0) AS conflict_flag,
    COALESCE(uop.conflict_detail, '') AS conflict_detail
FROM HA_UserQuestProgress uqp
JOIN HA_QuestObjective qo ON qo.quest_id = uqp.quest_id
LEFT JOIN HA_UserObjectiveProgress uop
       ON uop.profile_id = uqp.profile_id
      AND uop.objective_id = qo.objective_id
WHERE uqp.status IN ('in_progress', 'pinned', 'satisfied', 'ready_to_turn_in');

CREATE VIEW IF NOT EXISTS HA_V_BuildNextSteps AS
SELECT
    ub.profile_id,
    ub.build_id,
    ub.is_active,
    b.name AS build_name,
    b.color_hex,
    bs.step_order,
    bs.skill_id,
    sk.branch,
    sk.tier,
    sk.name_ko,
    sk.name_en,
    sk.max_rank,
    sk.min_branch_points,
    sk.is_capstone,
    bs.target_rank,
    COALESCE(us.current_rank, 0) AS current_rank,
    bs.reason
FROM HA_UserBuild ub
JOIN HA_Build b ON b.build_id = ub.build_id
JOIN HA_BuildStep bs ON bs.build_id = b.build_id
JOIN HA_Skill sk ON sk.skill_id = bs.skill_id
LEFT JOIN HA_UserSkill us
       ON us.profile_id = ub.profile_id
      AND us.skill_id = bs.skill_id;

CREATE VIEW IF NOT EXISTS HA_V_QuestChainProgress AS
SELECT
    p.profile_id,
    qc.quest_id,
    qc.chain_key,
    qc.giver,
    qc.chain_group,
    qc.chain_order,
    qc.title_en,
    qc.title_ko_patch,
    qc.title_ko_companion,
    qc.map_id,
    COALESCE(uqp.status, 'reference_candidate') AS status,
    COALESCE(uqp.manual_confirmed, 0) AS manual_confirmed,
    COALESCE(uqp.last_source, 'catalog') AS last_source
FROM HA_UserProfile p
CROSS JOIN HA_QuestChain qc
LEFT JOIN HA_UserQuestProgress uqp
       ON uqp.profile_id = p.profile_id
      AND uqp.quest_id = qc.quest_id;

-- -----------------------------------------------------------------------------
-- 4. 기본 프로필 및 초기 설정 시드 (최초 실행 시 안전 삽입)
-- -----------------------------------------------------------------------------
INSERT OR IGNORE INTO HA_UserProfile (
    profile_name, character_key, character_level,
    primary_profession, primary_prof_level, preferred_lang, is_active
) VALUES (
    '가브리엘 (메인)', 'gabriel', 1, 'scavenger', 1, 'kr_patch', 1
);

INSERT OR IGNORE INTO HA_AppSetting (setting_key, setting_value, description) VALUES
('display_mode', 'dual_monitor_plus_toggle', '듀얼 모니터 컴패니언 + 게임 모니터 완전 숨김 토글 병행'),
('hotkey_toggle_overlay', 'F6', '오버레이 완전 표시/숨김 토글 단축키'),
('hotkey_quick_search', 'F7', '아이템 빠른 검색창 토글 단축키'),
('hotkey_map_view', 'F8', '인터랙티브 맵 포커스 단축키'),
('overlay_default_hidden', 'true', '시작 시 오버레이 완전 숨김(Independent Flip 보호)'),
('auto_sync_on_startup', 'true', '앱 실행 시 외부 마스터 DB 자동 동기화'),
('companion_web_port', '4173', '듀얼 모니터/로컬 브라우저 컴패니언 포트');

-- 5. Local Assistant v0.3.0 — standalone personal tables shared with the Python app
-- Legacy v0.2 IDs are retained. The app does not initialize the Phase 0 seeds or views.

CREATE TABLE IF NOT EXISTS HA_InventoryChange(
    batch TEXT NOT NULL,
    profile_id INTEGER NOT NULL DEFAULT 1,
    place TEXT NOT NULL CHECK(place IN ('stash','bag')),
    item_id TEXT NOT NULL,
    before_qty INTEGER,
    before_seen TEXT,
    after_qty INTEGER NOT NULL CHECK(after_qty BETWEEN 0 AND 1000000),
    seen TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('image','screen','text')),
    automatic INTEGER NOT NULL CHECK(automatic IN (0,1)),
    undone INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(batch,item_id)
);
CREATE INDEX IF NOT EXISTS IDX_HA_InvChange_ProfileUndone ON HA_InventoryChange(profile_id, undone);


CREATE TABLE IF NOT EXISTS HA_quotes(
    item_id TEXT NOT NULL, trader TEXT NOT NULL COLLATE NOCASE,
    price INTEGER NOT NULL CHECK(price >= 0), seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(item_id, trader)
);
CREATE TABLE IF NOT EXISTS HA_raids(
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL DEFAULT 1,
    seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    area TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('탈출', '사망', '미확인')),
    revenue INTEGER CHECK(revenue >= 0), cost INTEGER CHECK(cost >= 0)
);
CREATE INDEX IF NOT EXISTS IDX_HA_Raids_Profile ON HA_raids(profile_id, id);
CREATE TABLE IF NOT EXISTS HA_professions(
    profile_id INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL COLLATE NOCASE,
    level INTEGER NOT NULL CHECK(level >= 0),
    PRIMARY KEY(profile_id, name)
);
CREATE TABLE IF NOT EXISTS HA_recipe_jobs(
    profile_id INTEGER NOT NULL DEFAULT 1,
    item_id TEXT NOT NULL,
    profession TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY(profile_id, item_id)
);


CREATE TABLE IF NOT EXISTS HA_map_pins(
    pin_id INTEGER PRIMARY KEY AUTOINCREMENT,
    map_id TEXT NOT NULL,
    x INTEGER NOT NULL, y INTEGER NOT NULL,
    location TEXT NOT NULL,
    item_id TEXT NOT NULL,
    UNIQUE(map_id, x, y, item_id)
);

-- 6. Local Assistant v2.5.0 — Cosmetic Skins & Château Crafting/Refining Recipes (core/profession_cosmetics.py)
CREATE TABLE IF NOT EXISTS HA_CosmeticSchema (
    schema_id     TEXT PRIMARY KEY,
    character_key TEXT NOT NULL DEFAULT 'all',
    slot_type     TEXT NOT NULL DEFAULT 'outfit'
                  CHECK(slot_type IN ('outfit', 'bag', 'weapon', 'emblem')),
    name_ko       TEXT NOT NULL,
    name_en       TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'discovered'
                  CHECK(status IN ('discovered', 'locked_level', 'locked_drop', 'crafted', 'excluded')),
    unlock_level  INTEGER CHECK(unlock_level IS NULL OR unlock_level >= 1),
    source_note   TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_CosmeticRequirement (
    schema_id     TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    required_qty  INTEGER CHECK(required_qty IS NULL OR required_qty >= 1),
    submitted_qty INTEGER NOT NULL DEFAULT 0 CHECK(submitted_qty >= 0),
    PRIMARY KEY (schema_id, item_id)
);

CREATE TABLE IF NOT EXISTS HA_CraftingRecipe (
    recipe_key      TEXT PRIMARY KEY,
    profession      TEXT NOT NULL,
    rank_tier       TEXT NOT NULL DEFAULT 'apprentice'
                    CHECK(rank_tier IN ('apprentice', 'journeyman', 'expert', 'artisan', 'mastercrafter')),
    min_skill_level INTEGER NOT NULL DEFAULT 1 CHECK(min_skill_level >= 1),
    output_item_id  TEXT NOT NULL DEFAULT '',
    name_ko         TEXT NOT NULL,
    name_en         TEXT NOT NULL DEFAULT '',
    learned         INTEGER NOT NULL DEFAULT 0 CHECK(learned IN (0, 1)),
    source          TEXT NOT NULL DEFAULT 'seed',
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_CraftingRequirement (
    recipe_key    TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    required_qty  INTEGER CHECK(required_qty IS NULL OR required_qty >= 1),
    PRIMARY KEY (recipe_key, item_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_CosmeticSchema_CharStatus
    ON HA_CosmeticSchema(character_key, status);
CREATE INDEX IF NOT EXISTS IDX_HA_CosmeticReq_Item
    ON HA_CosmeticRequirement(item_id, schema_id);
CREATE INDEX IF NOT EXISTS IDX_HA_CraftingRecipe_ProfTier
    ON HA_CraftingRecipe(profession, min_skill_level);
CREATE INDEX IF NOT EXISTS IDX_HA_CraftingReq_Item
    ON HA_CraftingRequirement(item_id, recipe_key);

-- 7. Local Assistant v2.9.0 — AI Tactical Copilot Custom Items & Reversible Action Undo Log (core/ai_commander.py)
CREATE TABLE IF NOT EXISTS HA_CustomItem (
    item_id       TEXT PRIMARY KEY,
    en            TEXT NOT NULL,
    ko            TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'Generic',
    rarity        TEXT NOT NULL DEFAULT 'Common',
    price         INTEGER CHECK(price IS NULL OR price >= 0),
    stack         INTEGER NOT NULL DEFAULT 1 CHECK(stack >= 1),
    tier          TEXT NOT NULL DEFAULT '',
    quests_json   TEXT NOT NULL DEFAULT '[]',
    aliases_json  TEXT NOT NULL DEFAULT '[]',
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'ai_prompt',
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS HA_AiActionLog (
    log_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER NOT NULL DEFAULT 1,
    tier          TEXT NOT NULL DEFAULT 'local',
    prompt_text   TEXT NOT NULL DEFAULT '',
    summary       TEXT NOT NULL DEFAULT '',
    actions_json  TEXT NOT NULL,
    undo_json     TEXT NOT NULL,
    undone        INTEGER NOT NULL DEFAULT 0 CHECK(undone IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS IDX_HA_AiActionLog_ProfileUndone
    ON HA_AiActionLog(profile_id, undone, log_id DESC);

-- 8. Local Assistant v3.5.0 — Item Drop Sources, Container Probabilities, & Map Spawn Coordinates (core/item_locations.py)
CREATE TABLE IF NOT EXISTS HA_ItemDropSource (
    source_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id         TEXT NOT NULL,
    source_kind     TEXT NOT NULL
                    CHECK(source_kind IN ('container', 'gathering', 'loose', 'key_spawn', 'creature', 'vendor', 'quest')),
    source_slug     TEXT NOT NULL,
    source_name_ko  TEXT NOT NULL,
    source_name_en  TEXT NOT NULL DEFAULT '',
    map_id          TEXT NOT NULL DEFAULT '',
    drop_chance_pct REAL CHECK(drop_chance_pct IS NULL OR (drop_chance_pct >= 0.0 AND drop_chance_pct <= 100.0)),
    odds_label      TEXT NOT NULL DEFAULT '',
    rolls_label     TEXT NOT NULL DEFAULT '',
    spot_count      INTEGER NOT NULL DEFAULT 0 CHECK(spot_count >= 0),
    req_profession  TEXT NOT NULL DEFAULT '',
    req_level       INTEGER NOT NULL DEFAULT 0 CHECK(req_level >= 0),
    note_ko         TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(item_id, source_kind, source_slug, map_id)
);

CREATE TABLE IF NOT EXISTS HA_ItemSpawnPoint (
    point_id         TEXT PRIMARY KEY,
    source_kind      TEXT NOT NULL
                     CHECK(source_kind IN ('container', 'gathering', 'loose', 'key_spawn')),
    source_slug      TEXT NOT NULL,
    source_name_ko   TEXT NOT NULL,
    item_id          TEXT NOT NULL DEFAULT '',
    map_id           TEXT NOT NULL,
    floor_id         TEXT NOT NULL DEFAULT 'surface',
    nx               REAL NOT NULL CHECK(nx >= 0.0 AND nx <= 1.0),
    ny               REAL NOT NULL CHECK(ny >= 0.0 AND ny <= 1.0),
    spawn_chance_pct REAL CHECK(spawn_chance_pct IS NULL OR (spawn_chance_pct >= 0.0 AND spawn_chance_pct <= 100.0)),
    per_open_pct     REAL CHECK(per_open_pct IS NULL OR (per_open_pct >= 0.0 AND per_open_pct <= 100.0)),
    note_ko          TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_Item
    ON HA_ItemDropSource(item_id, drop_chance_pct DESC);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemDropSource_SlugMap
    ON HA_ItemDropSource(source_kind, source_slug, map_id);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_MapSlug
    ON HA_ItemSpawnPoint(map_id, source_kind, source_slug);
CREATE INDEX IF NOT EXISTS IDX_HA_ItemSpawnPoint_ItemMap
    ON HA_ItemSpawnPoint(item_id, map_id);

CREATE VIEW IF NOT EXISTS HA_V_ItemBestDropSource AS
SELECT
    ds.item_id,
    ds.source_kind,
    ds.source_slug,
    ds.source_name_ko,
    ds.map_id,
    ds.drop_chance_pct,
    ds.odds_label,
    ds.rolls_label,
    ds.spot_count,
    ds.req_profession,
    ds.req_level
FROM HA_ItemDropSource ds
WHERE ds.source_id = (
    SELECT d2.source_id
    FROM HA_ItemDropSource d2
    WHERE d2.item_id = ds.item_id
    ORDER BY
        CASE d2.source_kind
            WHEN 'gathering' THEN 0
            WHEN 'key_spawn' THEN 1
            WHEN 'loose' THEN 1
            WHEN 'container' THEN 2
            WHEN 'creature' THEN 3
            WHEN 'vendor' THEN 4
            ELSE 5
        END ASC,
        COALESCE(d2.drop_chance_pct, 0.0) DESC,
        d2.spot_count DESC,
        d2.source_id ASC
    LIMIT 1
);

-- 9. Local Assistant v4.0.1 / v4.8.29 — Unified 4-Language Canonical Data Dictionary (core/canonical_dictionary.py)
CREATE TABLE IF NOT EXISTS HA_CanonicalDictionary (
    dict_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type       TEXT NOT NULL
                      CHECK(entity_type IN ('item', 'quest', 'skill', 'branch', 'place', 'profession', 'cosmetic', 'container')),
    canonical_id      TEXT NOT NULL,
    name_en           TEXT NOT NULL,
    ue_source_hash    INTEGER NOT NULL,
    locres_ns         TEXT NOT NULL DEFAULT '',
    locres_key        TEXT NOT NULL DEFAULT '',
    name_ko_current   TEXT NOT NULL DEFAULT '',
    name_zh           TEXT NOT NULL DEFAULT '',
    name_ja           TEXT NOT NULL DEFAULT '',
    bilingual_display TEXT NOT NULL DEFAULT '',
    aliases_json      TEXT NOT NULL DEFAULT '[]',
    patch_hash        TEXT NOT NULL DEFAULT '',
    updated_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(entity_type, canonical_id)
);

CREATE INDEX IF NOT EXISTS IDX_HA_CanonDict_TypeHash
    ON HA_CanonicalDictionary(entity_type, ue_source_hash);
CREATE INDEX IF NOT EXISTS IDX_HA_CanonDict_TypeEn
    ON HA_CanonicalDictionary(entity_type, name_en COLLATE NOCASE);

