use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use pa_db::{ApiMutationError, NativeStore};
use rusqlite::params;
use serde_json::{json, Value};

static TEMP_SEQ: AtomicU64 = AtomicU64::new(1);

struct TempWorkspace {
    dir: PathBuf,
}

impl TempWorkspace {
    fn new(tag: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let seq = TEMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "pa_v430_audit_{tag}_{}_{}_{}",
            std::process::id(),
            nanos,
            seq
        ));
        fs::create_dir_all(&dir).expect("create isolated temp test dir");
        Self { dir }
    }

    fn db_path(&self, filename: &str) -> PathBuf {
        self.dir.join(filename)
    }
}

impl Drop for TempWorkspace {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(Path::parent)
        .and_then(Path::parent)
        .expect("workspace root")
        .to_path_buf()
}

#[test]
fn starter_catalog_prices_auto_heal_nullable_tier_and_game_rules() {
    let root = repo_root();
    let tmp = TempWorkspace::new("starter");

    // 1. Unknown game pack must return Err and never create a fallback DB file!
    let bad_db = tmp.db_path("should_not_exist.sqlite3");
    let bad_res = NativeStore::open_for_game(&root, "absent_game_pack_xyz", Some(&bad_db));
    assert!(bad_res.is_err(), "unknown game pack must fail explicitly");
    assert!(
        !bad_db.exists(),
        "unknown game pack must not create an empty/hunger DB file"
    );

    // 2. All 3 registered game packs load full starter catalogs + positive prices + declarative rules
    let cases = [
        ("hunger", 908usize, 860usize, 300usize, true, true),
        ("tarkov", 3usize, 3usize, 0usize, false, true),
        ("tactical_fps", 2usize, 2usize, 0usize, false, false),
    ];
    for (gid, exp_count, min_pos_prices, min_multi_stack, exp_has_chars, exp_has_safe_pocket) in cases {
        let dbp = tmp.db_path(&format!("{gid}.sqlite3"));
        let store = NativeStore::open_for_game(&root, gid, Some(&dbp))
            .unwrap_or_else(|e| panic!("open {gid} failed: {e}"));
        assert_eq!(store.cached_items.len(), exp_count, "{gid} starter count");
        let pos_prices = store.cached_items.iter().filter(|it| it.price > 0).count();
        assert!(
            pos_prices >= min_pos_prices,
            "{gid} expected >= {min_pos_prices} positive starter prices, got {pos_prices}"
        );
        let non_empty_tiers = store
            .cached_items
            .iter()
            .filter(|it| !it.tier.trim().is_empty())
            .count();
        assert_eq!(
            non_empty_tiers, exp_count,
            "{gid} every starter item must have non-empty tier"
        );
        let multi_stack = store.cached_items.iter().filter(|it| it.stack > 1).count();
        assert!(
            multi_stack >= min_multi_stack,
            "{gid} expected >= {min_multi_stack} multi-stack starter items, got {multi_stack}"
        );

        let prof = store.active_profile();
        assert_eq!(store.spec.rules.has_characters, exp_has_chars);
        assert_eq!(store.spec.rules.has_safe_pocket, exp_has_safe_pocket);
        if exp_has_chars {
            assert!(!prof.character_key.is_empty());
            assert_eq!(prof.character_key, store.spec.rules.default_character_key);
        } else {
            assert!(
                prof.character_key.is_empty(),
                "{gid} non-character game must not leak character_key: {:?}",
                prof.character_key
            );
        }
    }

    // 2b. Upgrading an earlier compact 2-item DB seamlessly expands to all 908 items + aliases
    //     while preserving existing stock and manual custom prices!
    let upg_db = tmp.db_path("upgrade_v470_compact_to_full.sqlite3");
    let keep_a: String;
    let keep_b: String;
    let sample_alias: String;
    let sample_later_ko: String;
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&upg_db)).unwrap();
        keep_a = st.cached_items[0].id.clone();
        keep_b = st.cached_items[1].id.clone();
        sample_later_ko = st.cached_items[50].ko.clone();
        sample_alias = st
            .conn
            .query_row(
                "SELECT name FROM aliases WHERE id = ?1 LIMIT 1",
                params![keep_a],
                |r| r.get(0),
            )
            .unwrap_or_else(|_| st.cached_items[0].ko.clone());
        st.conn
            .execute(
                "DELETE FROM items WHERE id NOT IN (?1, ?2)",
                params![keep_a, keep_b],
            )
            .unwrap();
        st.conn.execute("DELETE FROM aliases", []).unwrap();
        st.conn
            .execute("DELETE FROM settings WHERE k='starter_catalog.full_seed_v471.v1'", [])
            .unwrap();
        st.conn
            .execute(
                "UPDATE items SET price = 777 WHERE id = ?1",
                params![keep_a],
            )
            .unwrap();
    }
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&upg_db)).unwrap();
        assert_eq!(
            st.cached_items.len(),
            908,
            "compact v4.7.0 DB must auto-upgrade to full 908-item catalog"
        );
        assert_eq!(
            st.get_item_by_id(&keep_a).unwrap().price,
            777,
            "existing user item price must be preserved during catalog expansion"
        );
        assert!(
            st.match_ocr_title_to_item(&sample_alias).is_some(),
            "seeded alias must resolve after automatic catalog expansion"
        );
        assert!(
            st.match_ocr_title_to_item(&sample_later_ko).is_some(),
            "previously missing catalog items must now match immediately on hover"
        );
    }

    // 3. Legacy v4.0-4.2.1 zeroed starter rows (lacking starter_catalog.repaired_v43.v1) auto-heal
    //    on reopen while preserving custom user prices AND intentional manual price=0 edits (#02)!
    let heal_db = tmp.db_path("heal_legacy.sqlite3");
    let custom_item_id: String;
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&heal_db)).unwrap();
        custom_item_id = st
            .cached_items
            .iter()
            .find(|it| it.price > 0)
            .unwrap()
            .id
            .clone();
        st.conn
            .execute("DELETE FROM settings WHERE k='starter_catalog.repaired_v43.v1'", [])
            .unwrap();
        st.conn
            .execute("UPDATE items SET price = 0, stack = 1, tier = ''", [])
            .unwrap();
        st.conn
            .execute(
                "UPDATE items SET price = 9876 WHERE id = ?1",
                params![custom_item_id],
            )
            .unwrap();
    }
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&heal_db)).unwrap();
        assert_eq!(st.cached_items.len(), 908);
        assert!(
            st.cached_items.iter().filter(|it| it.price > 0).count() >= 860,
            "zeroed starter prices must be healed on reopen"
        );
        let preserved = st.get_item_by_id(&custom_item_id).unwrap();
        assert_eq!(
            preserved.price, 9876,
            "user custom price must not be overwritten during starter auto-heal"
        );
    }

    // 3b. 4.3.1 audit counterexample (#02): intentional manual price=0 edit must NEVER be reverted on reopen!
    let zero_edit_db = tmp.db_path("intentional_zero.sqlite3");
    let zero_item_a: String;
    let zero_item_b: String;
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&zero_edit_db)).unwrap();
        zero_item_a = st.cached_items[0].id.clone();
        zero_item_b = st.cached_items[1].id.clone();
        st.conn
            .execute(
                "UPDATE items SET price = 0, stack = 5, tier = 'custom' WHERE id = ?1",
                params![zero_item_a],
            )
            .unwrap();
        st.conn
            .execute(
                "UPDATE items SET price = 0 WHERE id = ?1",
                params![zero_item_b],
            )
            .unwrap();
    }
    {
        let st = NativeStore::open_for_game(&root, "hunger", Some(&zero_edit_db)).unwrap();
        assert_eq!(
            st.get_item_by_id(&zero_item_a).unwrap().price,
            0,
            "intentional price=0 (stack=5, tier='custom') must survive reopen"
        );
        assert_eq!(
            st.get_item_by_id(&zero_item_b).unwrap().price,
            0,
            "intentional price=0 on initialized DB must survive reopen"
        );
    }

    // 4. Legacy DB where `items.tier` column was nullable (`tier TEXT` with NULL values) must load 100% of items
    let legacy_null_db = tmp.db_path("legacy_nullable_tier.sqlite3");
    {
        let conn = rusqlite::Connection::open(&legacy_null_db).unwrap();
        conn.execute_batch(
            "CREATE TABLE items (
                 id TEXT PRIMARY KEY,
                 en TEXT,
                 ko TEXT,
                 base_ko TEXT,
                 category TEXT,
                 rarity TEXT,
                 price INTEGER,
                 stack INTEGER,
                 tier TEXT,
                 quests TEXT,
                 active INTEGER DEFAULT 1
             );
             INSERT INTO items(id, en, ko, category, rarity, price, stack, tier, quests, active)
             VALUES('ID_Legacy_NullTier_1', 'Legacy Rope', '낡은 밧줄', '재료', '일반', 120, 10, NULL, '[]', 1);
             INSERT INTO items(id, en, ko, category, rarity, price, stack, tier, quests, active)
             VALUES('ID_Legacy_NullTier_2', 'Legacy Nail', '녹슨 못', '재료', '일반', 85, 20, NULL, '[]', 1);",
        )
        .unwrap();
    }
    {
        let st_null = NativeStore::open_for_game(&root, "hunger", Some(&legacy_null_db)).unwrap();
        assert!(
            st_null.get_item_by_id("ID_Legacy_NullTier_1").is_some(),
            "NULL items.tier row 1 must coalesce cleanly without dropping"
        );
        assert!(
            st_null.get_item_by_id("ID_Legacy_NullTier_2").is_some(),
            "NULL items.tier row 2 must coalesce cleanly without dropping"
        );
    }
}

#[test]
fn cross_game_db_ownership_and_ddl_constraint_parity() {
    let root = repo_root();
    let tmp = TempWorkspace::new("ownership_ddl");
    let hunger_db = tmp.db_path("shared_wrong_mount.sqlite3");

    let first_item_id: String;
    {
        let mut st = NativeStore::open_for_game(&root, "hunger", Some(&hunger_db)).unwrap();
        first_item_id = st.cached_items[0].id.clone();

        // Duplicate profile name must be rejected
        st.create_profile("중복검증캐릭", "", 10).unwrap();
        let dup = st.create_profile("중복검증캐릭", "", 12);
        assert!(dup.is_err(), "duplicate profile_name must be rejected");

        // HA_ItemDropSource AUTOINCREMENT + UNIQUE(item_id, source_kind, source_slug, map_id)
        st.conn
            .execute(
                "INSERT INTO HA_ItemDropSource(item_id, source_kind, source_slug, map_id, source_name_ko)
                 VALUES(?1, 'container', 'wooden_crate', 'map_a', '나무 상자')",
                params![first_item_id],
            )
            .expect("HA_ItemDropSource must support omitted source_id AUTOINCREMENT");
        let dup_src = st.conn.execute(
            "INSERT INTO HA_ItemDropSource(item_id, source_kind, source_slug, map_id, source_name_ko)
             VALUES(?1, 'container', 'wooden_crate', 'map_a', '중복 상자')",
            params![first_item_id],
        );
        assert!(
            dup_src.is_err(),
            "HA_ItemDropSource composite UNIQUE constraint must block duplicate drop row"
        );

        // Required schema parity objects (all 6 personal tables + HA_SchemaMigration + HA_V_* views)
        for (obj_type, obj_name) in [
            ("table", "HA_SchemaMigration"),
            ("table", "HA_AppSetting"),
            ("table", "HA_EquipmentChecklist"),
            ("view", "HA_V_ProfileStockSummary"),
            ("view", "HA_V_QuestChainProgress"),
            ("view", "HA_V_ItemBestDropSource"),
        ] {
            let cnt: i64 = st
                .conn
                .query_row(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type=?1 AND name=?2",
                    params![obj_type, obj_name],
                    |r| r.get(0),
                )
                .unwrap();
            assert_eq!(cnt, 1, "missing {obj_type} {obj_name}");
        }
    }

    // Mounting a hunger DB as tarkov must fail immediately (owner_game_id check)
    let cross1 = NativeStore::open_for_game(&root, "tarkov", Some(&hunger_db));
    assert!(
        cross1.is_err(),
        "opening hunger DB under tarkov must be blocked"
    );

    // Simulate legacy v3.5.3 DB lacking `db.owner_game_id` setting -> starter catalog ownership check must STILL block!
    {
        let conn = rusqlite::Connection::open(&hunger_db).unwrap();
        conn.execute(
            "DELETE FROM HA_AppSetting WHERE setting_key='db.owner_game_id'",
            [],
        )
        .unwrap();
        conn.execute("DELETE FROM settings WHERE k='db.owner_game_id'", [])
            .unwrap();
    }
    let cross_legacy = NativeStore::open_for_game(&root, "tarkov", Some(&hunger_db));
    assert!(
        cross_legacy.is_err(),
        "legacy hunger DB without db.owner_game_id must still block tarkov cross-mount"
    );

    // 4.3.1 audit counterexample (#08): mixed-game unowned DB (both hunger & tarkov starter items,
    // no db.owner_game_id) MUST be rejected under BOTH tarkov and hunger!
    {
        let conn = rusqlite::Connection::open(&hunger_db).unwrap();
        conn.execute(
            "INSERT OR IGNORE INTO items(id, en, ko, category, rarity, price, stack, tier, quests, active)
             VALUES('eft_bolts', 'Bolts', '볼트', 'Barter', 'Common', 28000, 1, 'B', '[]', 1)",
            [],
        )
        .unwrap();
    }
    assert!(
        NativeStore::open_for_game(&root, "tarkov", Some(&hunger_db)).is_err(),
        "unowned mixed-game DB must be rejected under tarkov"
    );
    assert!(
        NativeStore::open_for_game(&root, "hunger", Some(&hunger_db)).is_err(),
        "unowned mixed-game DB must be rejected under hunger"
    );
}

#[test]
fn atomic_transactions_negative_and_unknown_rejection_and_stash_conflict_guard() {
    let root = repo_root();
    let tmp = TempWorkspace::new("tx_atomicity");
    let dbp = tmp.db_path("tx.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&dbp)).unwrap();
    let pid = st.active_profile().profile_id;
    let item_a = st.cached_items[0].id.clone();
    let item_b = st.cached_items[1].id.clone();

    // Baseline stash = 4
    st.update_item_stock(&item_a, Some(Some(4)), Some(Some(1)), Some(0))
        .unwrap();

    // 1. Negative bag qty must reject BEFORE mutating stash (stash must stay 4, never 9!)
    let neg_res = st.update_item_stock(&item_a, Some(Some(9)), Some(Some(-1)), None);
    assert!(neg_res.is_err(), "negative bag qty must fail");
    let stash_after_neg: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_a],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        stash_after_neg, 4,
        "failed bag=-1 write must not partially commit stash=9"
    );

    // 2. Unknown item_id must return NotFound (404) and insert 0 orphan rows
    let unk_res = st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        "ID_Totally_Unknown_99999",
        Some(Some(5)),
        None,
        None,
        Some(true),
        Some(Some(3)),
        None,
    );
    assert!(matches!(unk_res, Err(ApiMutationError::NotFound(_))));
    let orphan_cnt: i64 = st
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_StashInventory WHERE item_id='ID_Totally_Unknown_99999'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(orphan_cnt, 0);

    // 3. Failure injection inside combined stock + pref transaction rolls back 100%
    st.conn
        .execute_batch(
            "CREATE TEMP TRIGGER fail_pref_write BEFORE INSERT ON HA_ProfilePreference
             BEGIN
                 SELECT RAISE(ABORT, 'injected preference failure');
             END;",
        )
        .unwrap();
    let inj_stock = st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        &item_a,
        Some(Some(77)),
        Some(Some(8)),
        Some(Some(2)),
        Some(true),
        Some(Some(10)),
        Some(true),
    );
    assert!(inj_stock.is_err(), "injected trigger must fail transaction");
    st.conn
        .execute_batch("DROP TRIGGER fail_pref_write;")
        .unwrap();

    let stash_after_inj: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_a],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        stash_after_inj, 4,
        "trigger abort on preference write must roll back stash=77"
    );

    // 4. Stash F4 scan conflict protection: manual edit `11` after scan must survive commit,
    //    and multi-page scan `2 + 3 = 5` on `item_b` must commit cleanly!
    st.record_scanned_inventory(
        "stash",
        true,
        vec![
            (item_a.clone(), 9, 1, 0.94),
            (item_b.clone(), 2, 1, 0.95),
        ],
        json!({"ok": true}),
    );
    st.record_scanned_inventory(
        "stash",
        false,
        vec![(item_b.clone(), 3, 1, 0.93)],
        json!({"ok": true}),
    );
    // Newer manual edit on item_a -> 11 after F4 scan was recorded (baseline was 4)
    st.update_item_stock(&item_a, Some(Some(11)), None, None)
        .unwrap();

    // Inject trigger failure on HA_InventoryChange first to verify commit_stash_sync atomicity
    st.conn
        .execute_batch(
            "CREATE TEMP TRIGGER fail_inv_hist BEFORE INSERT ON HA_InventoryChange
             BEGIN
                 SELECT RAISE(ABORT, 'injected history failure');
             END;",
        )
        .unwrap();
    assert!(
        st.commit_stash_sync().is_err(),
        "commit_stash_sync must propagate HA_InventoryChange trigger failure"
    );
    st.conn
        .execute_batch("DROP TRIGGER fail_inv_hist;")
        .unwrap();
    let b_during_abort: Option<i64> = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_b],
            |r| r.get(0),
        )
        .ok();
    assert_eq!(
        b_during_abort, None,
        "aborted commit_stash_sync must roll back HA_StashInventory writes"
    );

    // Now perform clean commit: item_a must preserve manual edit `11` (`held_conflicts == 1`), item_b -> `5`
    let commit_res = st.commit_stash_sync().expect("clean commit_stash_sync");
    assert_eq!(commit_res["held_count"].as_u64(), Some(1));
    assert_eq!(commit_res["held_conflicts"].as_array().map(Vec::len), Some(1));
    let qty_a_after_commit: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_a],
            |r| r.get(0),
        )
        .unwrap();
    let qty_b_after_commit: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(qty_a_after_commit, 11, "manual edit 11 must not be overwritten by stale scan 9");
    assert_eq!(qty_b_after_commit, 5, "multi-page 2+3=5 scan must commit");

    // 5. Manual edit `18` on `item_b` AFTER commit must be preserved when `undo_stash_sync` runs!
    st.update_item_stock(&item_b, Some(Some(18)), None, None)
        .unwrap();
    let undo_res = st.undo_stash_sync().expect("undo_stash_sync");
    assert_eq!(undo_res["held_count"].as_u64(), Some(1));
    assert_eq!(undo_res["held_conflicts"].as_array().map(Vec::len), Some(1));
    let qty_b_after_undo: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid, item_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        qty_b_after_undo, 18,
        "manual edit 18 after commit must survive undo_stash_sync"
    );
}

#[test]
fn triage_protection_stale_profile_409_and_raid_settlement_idempotency() {
    let root = repo_root();
    let tmp = TempWorkspace::new("triage_raid");
    let dbp = tmp.db_path("triage_raid.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&dbp)).unwrap();
    let pid_a = st.active_profile().profile_id;
    let item_x = st.cached_items[0].id.clone();

    // Audit reproduction #03: stash=0, bag=3, personal_target=3 -> ALL 3 units are needed to reach target!
    // Must NEVER classify the 3 bag items as `safe_sell`!
    st.update_item_stock_and_pref_checked(
        Some(pid_a),
        Some("hunger"),
        &item_x,
        Some(Some(0)),
        Some(Some(3)),
        Some(Some(0)),
        Some(false),
        Some(Some(3)),
        None,
    )
    .unwrap();

    let tr = st.build_triage_json();
    assert_eq!(
        tr["safe_sell"].as_array().map(Vec::len),
        Some(0),
        "protected target items (stash=0, bag=3, target=3) must have 0 safe_sell"
    );
    assert_eq!(tr["est_sell_total"].as_i64(), Some(0));
    assert_eq!(tr["counts"]["safe_sell"].as_u64(), Some(0));
    assert_eq!(tr["counts"]["keep_store"].as_u64(), Some(1));
    assert_eq!(tr["buckets"]["keep_store"][0]["qty"].as_i64(), Some(3));
    assert_eq!(tr["keep_stash"][0]["qty"].as_i64(), Some(3));

    // Switch to new Profile B with 7 items in bag
    let prof_b = st.create_profile("새캐릭터B", "", 15).unwrap();
    let pid_b = prof_b.profile_id;
    assert_ne!(pid_a, pid_b);
    st.update_item_stock(&item_x, Some(Some(2)), Some(Some(7)), Some(1))
        .unwrap();

    // Audit reproduction #01: delayed death settlement or stock save from Profile A must return 409 Conflict
    // and leave Profile B's 7 bag items completely untouched!
    let stale_death = st.settle_raid_outcome_checked(&json!({
        "expected_profile_id": pid_a,
        "outcome": "died",
        "map_id": "test_map",
        "settlement_id": "stale-death-from-a"
    }));
    assert!(matches!(stale_death, Err(ApiMutationError::Conflict(_))));

    let stale_stock = st.update_item_stock_and_pref_checked(
        Some(pid_a),
        Some("hunger"),
        &item_x,
        Some(Some(0)),
        Some(Some(0)),
        None,
        None,
        None,
        None,
    );
    assert!(matches!(stale_stock, Err(ApiMutationError::Conflict(_))));

    let b_bag_qty: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='bag'",
            params![pid_b, item_x],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        b_bag_qty, 7,
        "stale Profile A death/stock request must not touch Profile B's bag=7"
    );

    // Audit reproduction #05a: invalid outcome `"미확인"` must return 400 BadRequest with 0 raids & 0 bag loss
    let bad_outcome = st.settle_raid_outcome_checked(&json!({
        "expected_profile_id": pid_b,
        "outcome": "미확인",
        "settlement_id": "invalid-outcome-1"
    }));
    assert!(matches!(bad_outcome, Err(ApiMutationError::BadRequest(_))));
    let raid_cnt_0: i64 = st
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_raids WHERE profile_id=?1",
            params![pid_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(raid_cnt_0, 0);

    // Audit reproduction #05b: duplicate `settlement_id` must replay idempotently (1 raid, no double stock transfer)
    let r1 = st
        .settle_raid_outcome_checked(&json!({
            "expected_profile_id": pid_b,
            "outcome": "extracted",
            "deposit_bag_to_stash": true,
            "settlement_id": "extract-idem-001"
        }))
        .expect("first extraction");
    assert_eq!(r1["idempotent_replay"].as_bool(), Some(false));
    assert!(r1["raid_id"].as_i64().is_some(), "initial settle response must include raid_id");

    // 4.3.1 audit counterexample (#01): cross-profile undo from Profile A while Profile B is active
    // MUST return 409 Conflict and leave Profile B's stash=9, bag=0 completely intact!
    let cross_sync_undo = st.undo_stash_sync_checked(&json!({
        "expected_profile_id": pid_a,
        "expected_game_id": "hunger"
    }));
    assert!(matches!(cross_sync_undo, Err(ApiMutationError::Conflict(_))));
    let cross_raid_undo = st.undo_last_raid_settlement_checked(&json!({
        "expected_profile_id": pid_a,
        "expected_game_id": "hunger"
    }));
    assert!(matches!(cross_raid_undo, Err(ApiMutationError::Conflict(_))));
    // Also stale expected_revision must return 409 Conflict
    let bad_rev_undo = st.undo_last_raid_settlement_checked(&json!({
        "expected_profile_id": pid_b,
        "expected_revision": "stale-bad-rev"
    }));
    assert!(matches!(bad_rev_undo, Err(ApiMutationError::Conflict(_))));
    // Stash-sync undo MUST NOT partially revert a raid settlement!
    let wrong_undo_kind = st.undo_stash_sync_checked(&json!({
        "expected_profile_id": pid_b
    }));
    assert!(matches!(wrong_undo_kind, Err(ApiMutationError::BadRequest(_))));

    // Put 5 new items in bag, then replay the EXACT SAME `settlement_id` -> must NOT deposit again or add a 2nd raid!
    st.update_item_stock(&item_x, None, Some(Some(5)), None)
        .unwrap();
    let r1_dup = st
        .settle_raid_outcome_checked(&json!({
            "expected_profile_id": pid_b,
            "outcome": "extracted",
            "deposit_bag_to_stash": true,
            "settlement_id": "extract-idem-001"
        }))
        .expect("duplicate extraction replay");
    assert_eq!(r1_dup["idempotent_replay"].as_bool(), Some(true));
    assert_eq!(r1["raid_id"], r1_dup["raid_id"]);
    assert_eq!(r1["raid"]["raid_id"], r1_dup["raid"]["raid_id"]);

    let raid_cnt_1: i64 = st
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_raids WHERE profile_id=?1",
            params![pid_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(raid_cnt_1, 1, "duplicate settlement_id must not create 2nd raid");

    // Distinct `settlement_id` creates 2nd raid normally, then full atomic raid undo reverts stash + bag + HA_raids!
    let r2 = st
        .settle_raid_outcome_checked(&json!({
            "expected_profile_id": pid_b,
            "outcome": "extracted",
            "deposit_bag_to_stash": true,
            "settlement_id": "extract-idem-002"
        }))
        .expect("second distinct extraction");
    assert_eq!(r2["idempotent_replay"].as_bool(), Some(false));
    let r2_id = r2["raid_id"].as_i64().expect("r2 raid_id");
    let raid_cnt_2: i64 = st
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_raids WHERE profile_id=?1",
            params![pid_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(raid_cnt_2, 2);

    let rev_now = st.current_db_revision();
    let undone_r2 = st
        .undo_last_raid_settlement_checked(&json!({
            "expected_profile_id": pid_b,
            "expected_game_id": "hunger",
            "expected_revision": rev_now,
            "expected_raid_id": r2_id
        }))
        .expect("atomic undo of 2nd raid settlement");
    assert_eq!(undone_r2["deleted_raids"].as_u64(), Some(1));
    let b_after_undo_bag: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='bag'",
            params![pid_b, item_x],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(b_after_undo_bag, 5, "atomic raid undo must restore bag=5");
    let raid_cnt_after_undo: i64 = st
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_raids WHERE profile_id=?1",
            params![pid_b],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(raid_cnt_after_undo, 1, "atomic raid undo must delete exact HA_raids row");

    // 4.3.1 audit counterexample (#05): deposit_keep_only with target=1, bag=3 must deposit 1 and KEEP 2 in bag!
    st.update_item_stock(&item_x, None, Some(Some(0)), None)
        .unwrap();
    let base_evals = st.evaluate_all_items();
    let item_keep = st
        .cached_items
        .iter()
        .find(|it| {
            it.id != item_x
                && it.price > 0
                && it.price < 500
                && !it.category.eq_ignore_ascii_case("Keys")
                && !it.category.eq_ignore_ascii_case("Maps")
                && !it.category.eq_ignore_ascii_case("Recipes")
                && base_evals.get(&it.id).is_some_and(|e| {
                    e.protected_qty == 0
                        && !e.disposal_excluded
                        && e.tier == "neutral"
                        && e.active_quest_missing == 0
                        && !e.active_quest_unknown
                        && e.future_quest_missing == 0
                        && !e.is_profession_needed
                        && !e.is_cosmetic_needed
                        && !e.locked
                        && e.personal_target.is_none()
                })
        })
        .expect("need a neutral item for deposit_keep_only surplus test")
        .id
        .clone();
    st.update_item_stock_and_pref_checked(
        Some(pid_b),
        Some("hunger"),
        &item_keep,
        Some(Some(0)),
        Some(Some(3)),
        Some(Some(0)),
        Some(false),
        Some(Some(1)),
        None,
    )
    .unwrap();
    let keep_res = st
        .settle_raid_outcome_checked(&json!({
            "expected_profile_id": pid_b,
            "outcome": "extracted",
            "deposit_keep_only": true,
            "settlement_id": "keep-only-surplus-01"
        }))
        .unwrap();
    assert_eq!(keep_res["remaining_in_bag_units"].as_i64(), Some(2));
    let k_stash: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='stash'",
            params![pid_b, item_keep],
            |r| r.get(0),
        )
        .unwrap();
    let k_bag: i64 = st
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=?1 AND item_id=?2 AND location='bag'",
            params![pid_b, item_keep],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!((k_stash, k_bag), (1, 2), "deposit_keep_only must not silently vanish 2 surplus units");

    // Declarative Tarkov full isolated lifecycle (#17 & #18): acquire -> die (keep_in_pocket) -> undo -> extract -> backup/restore!
    let tk_db = tmp.db_path("tarkov_death.sqlite3");
    let mut tk = NativeStore::open_for_game(&root, "tarkov", Some(&tk_db)).unwrap();
    let tk_item = tk.cached_items[0].id.clone();
    tk.update_item_stock(&tk_item, Some(Some(1)), Some(Some(4)), Some(2))
        .unwrap();
    let tk_died = tk
        .settle_raid_outcome_checked(&json!({
            "outcome": "died",
            "settlement_id": "tk-death-01"
        }))
        .unwrap();
    assert_eq!(
        tk_died["triage"]["bag_total_units"].as_i64(),
        Some(0),
        "tarkov death settlement must clear bag items"
    );
    assert_eq!(
        tk_died["triage"]["safe_pocket_total_units"].as_i64(),
        Some(2),
        "tarkov keep_in_pocket rule must preserve secure container on death"
    );
    // Undo tarkov death -> bag=4 restored & raid deleted
    let tk_undo = tk
        .undo_last_raid_settlement_checked(&json!({
            "expected_game_id": "tarkov",
            "expected_settlement_id": "tk-death-01"
        }))
        .unwrap();
    assert_eq!(tk_undo["deleted_raids"].as_u64(), Some(1));
    assert_eq!(tk_undo["triage"]["bag_total_units"].as_i64(), Some(4));
    // Extract -> stash=5, bag=0, safe_pocket=2 -> backup export & replace restore round-trip
    let tk_ext = tk
        .settle_raid_outcome_checked(&json!({
            "outcome": "extracted",
            "settlement_id": "tk-extract-01"
        }))
        .unwrap();
    assert_eq!(tk_ext["saved_to_stash_units"].as_i64(), Some(4));
    let tk_bak = tk.export_personal_backup_json();
    tk.update_item_stock(&tk_item, Some(Some(99)), Some(Some(0)), Some(0))
        .unwrap();
    tk.import_personal_backup_json(&json!({"mode": "replace", "backup": tk_bak}))
        .unwrap();
    let tk_restored_stash: i64 = tk
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=1 AND item_id=?1 AND location='stash'",
            params![tk_item],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(tk_restored_stash, 5);
    assert_eq!(tk.build_triage_json()["safe_pocket_total_units"].as_i64(), Some(2));
}

#[test]
fn personal_backup_safe_pocket_legacy_schema_foreign_block_and_online_prebackup() {
    let root = repo_root();
    let tmp = TempWorkspace::new("backup");
    let src_db = tmp.db_path("src_hunger.sqlite3");
    let dst_db = tmp.db_path("dst_hunger.sqlite3");

    let item_id: String;
    let exported: Value;
    {
        let mut src = NativeStore::open_for_game(&root, "hunger", Some(&src_db)).unwrap();
        item_id = src.cached_items[0].id.clone();
        src.update_item_stock_and_pref_checked(
            None,
            None,
            &item_id,
            Some(Some(12)),
            Some(Some(3)),
            Some(Some(2)),
            Some(true),
            Some(Some(15)),
            Some(true),
        )
        .unwrap();
        // 4.3.1 audit counterexample (#07): HA_UserObjectiveProgress + HA_EquipmentChecklist must survive replace restore!
        src.conn
            .execute(
                "INSERT INTO HA_UserObjectiveProgress(profile_id, objective_id, quest_id, submitted_qty)
                 VALUES(1, 'obj_audit_01', 'q_audit_01', 3)",
                [],
            )
            .unwrap();
        src.conn
            .execute(
                "INSERT INTO HA_EquipmentChecklist(profile_id, item_id, owned_count, is_wishlist)
                 VALUES(1, ?1, 2, 1)",
                params![item_id],
            )
            .unwrap();
        exported = src.export_personal_backup_json();
        assert_eq!(exported["game_id"].as_str(), Some("hunger"));
        assert_eq!(exported["objective_progress"].as_array().map(Vec::len), Some(1));
    }

    let mut dst = NativeStore::open_for_game(&root, "hunger", Some(&dst_db)).unwrap();
    // 4.3.1 audit counterexample (#07): incomplete metadata-only backup with mode=replace MUST be rejected
    // BEFORE wiping existing stock!
    dst.update_item_stock(&item_id, Some(Some(18)), None, None)
        .unwrap();
    let empty_rep = dst.import_personal_backup_json(&json!({
        "mode": "replace",
        "backup": {"format": "play_assistant.personal_backup.v1", "game_id": "hunger"}
    }));
    assert!(
        empty_rep.is_err(),
        "empty metadata-only backup must be rejected in replace mode"
    );
    let intact_18: i64 = dst
        .conn
        .query_row(
            "SELECT owned_qty FROM HA_StashInventory WHERE profile_id=1 AND item_id=?1 AND location='stash'",
            params![item_id],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(
        intact_18, 18,
        "rejected empty replace backup must leave existing stock=18 untouched"
    );

    // 1. Foreign-game backup MUST be rejected in BOTH `merge` and `replace` modes!
    let mut foreign = exported.clone();
    foreign["game_id"] = json!("tarkov");
    for mode in ["merge", "replace"] {
        let res = dst.import_personal_backup_json(&json!({
            "mode": mode,
            "backup": foreign
        }));
        assert!(
            res.is_err(),
            "foreign tarkov backup must be rejected in mode={mode}"
        );
    }

    // 2. Clean import restores stash, bag, AND safe_pocket, plus creates a valid online SQLite pre-backup!
    let imp = dst
        .import_personal_backup_json(&json!({
            "mode": "replace",
            "backup": exported
        }))
        .expect("valid hunger backup import");
    assert_eq!(imp["ok"].as_bool(), Some(true));
    let pre_bak = PathBuf::from(imp["backup_saved_at"].as_str().expect("backup_saved_at"));
    assert!(pre_bak.is_file(), "pre_backup_path file must exist");
    let bak_conn = rusqlite::Connection::open(&pre_bak).unwrap();
    let bak_tables: i64 = bak_conn
        .query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert!(
        bak_tables >= 8,
        "online pre-import backup must contain valid SQLite schema tables, got {bak_tables}"
    );

    let tr = dst.build_triage_json();
    assert_eq!(
        tr["safe_pocket_total_units"].as_i64(),
        Some(2),
        "safe_pocket units must survive backup export -> replace import round-trip"
    );
    let obj_sub: i64 = dst
        .conn
        .query_row(
            "SELECT submitted_qty FROM HA_UserObjectiveProgress WHERE profile_id=1 AND objective_id='obj_audit_01'",
            [],
            |r| r.get(0),
        )
        .expect("HA_UserObjectiveProgress row must survive backup export -> replace import");
    assert_eq!(obj_sub, 3);
    let eq_cnt: i64 = dst
        .conn
        .query_row(
            "SELECT COUNT(*) FROM HA_EquipmentChecklist WHERE profile_id=1",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(eq_cnt, 1);

    // 3. Legacy Python v3.5.3 `schema: "play_assistant.personal_backup.v1"` + `tables` payload compatibility
    let legacy_payload = json!({
        "mode": "merge",
        "backup": {
            "schema": "play_assistant.personal_backup.v1",
            "game_id": "hunger",
            "tables": {
                "HA_MapBookmark": [
                    {
                        "map_id": "legacy_map",
                        "nx": 0.33,
                        "ny": 0.44,
                        "label": "레거시북마크",
                        "category": "loot"
                    }
                ]
            }
        }
    });
    let leg_res = dst
        .import_personal_backup_json(&legacy_payload)
        .expect("legacy personal_backup.v1 schema must be accepted");
    assert_eq!(leg_res["ok"].as_bool(), Some(true));
}

#[test]
fn paged_items_offset_correctness_and_5001_item_latency_benchmark() {
    let root = repo_root();
    let tmp = TempWorkspace::new("perf_page");
    let db_page = tmp.db_path("page_multi.sqlite3");
    {
        let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db_page)).unwrap();
        let existing = st.cached_items.len();
        let target_total = existing.max(950);
        let tx = st.conn.unchecked_transaction().unwrap();
        for idx in existing..target_total {
            tx.execute(
                "INSERT INTO items(id, en, ko, category, tier, price, stack, active)
                 VALUES(?1, ?2, ?3, '재료', '일반', ?4, 20, 1)",
                params![
                    format!("ID_Synth_Page_{idx:04}"),
                    format!("Synth Item {idx:04}"),
                    format!("합성 품목 {idx:04}"),
                    ((idx % 50) as i64 + 1) * 40
                ],
            )
            .unwrap();
        }
        tx.commit().unwrap();
        st.refresh_catalog_cache();
        assert_eq!(st.cached_items.len(), target_total);

        let mut seen = HashSet::new();
        let mut offset = 0usize;
        while offset < target_total {
            let page = st.build_items_paged_json("", "", "", 180, offset);
            assert_eq!(page["total"].as_u64(), Some(target_total as u64));
            let arr = page["items"].as_array().unwrap();
            let expected_len = (target_total - offset).min(180);
            assert_eq!(arr.len(), expected_len);
            for row in arr {
                let iid = row["item_id"].as_str().unwrap().to_string();
                assert!(seen.insert(iid), "duplicate item across offset pages");
            }
            offset += 180;
        }
        assert_eq!(seen.len(), target_total);
    }

    // Benchmark ~908 items and 5,001 items (`limit=180, offset=0`)
    for target_n in [908usize, 5001usize] {
        let dbn = tmp.db_path(&format!("bench_{target_n}.sqlite3"));
        let mut st = NativeStore::open_for_game(&root, "hunger", Some(&dbn)).unwrap();
        let existing = st.cached_items.len();
        let tx = st.conn.unchecked_transaction().unwrap();
        for idx in existing..target_n {
            tx.execute(
                "INSERT INTO items(id, en, ko, category, tier, price, stack, active)
                 VALUES(?1, ?2, ?3, '재료', '고급', ?4, 15, 1)",
                params![
                    format!("ID_Bench_{idx:05}"),
                    format!("Bench Item {idx:05}"),
                    format!("벤치 품목 {idx:05}"),
                    ((idx % 90) as i64 + 1) * 35
                ],
            )
            .unwrap();
        }
        tx.commit().unwrap();
        st.refresh_catalog_cache();
        assert_eq!(st.cached_items.len(), target_n);

        // Warm-up
        let _ = st.build_items_paged_json("", "", "", 180, 0);

        let mut samples_ms = Vec::with_capacity(25);
        for _ in 0..25 {
            let t0 = Instant::now();
            let out = st.build_items_paged_json("", "", "", 180, 0);
            let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
            assert_eq!(out["items"].as_array().map(Vec::len), Some(180));
            assert_eq!(out["total"].as_u64(), Some(target_n as u64));
            samples_ms.push(elapsed_ms);
        }
        samples_ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let p50 = samples_ms[samples_ms.len() / 2];
        let p95 = samples_ms[(samples_ms.len() * 95) / 100];
        println!(
            "[BENCH v4.3.0] build_items_paged_json(N={target_n}, limit=180, offset=0): p50={p50:.3}ms p95={p95:.3}ms"
        );
        if !cfg!(debug_assertions) && target_n == 5001 {
            assert!(
                p50 < 15.0,
                "5,001-item paged query p50 must be < 15ms in release mode (got {p50:.3}ms)"
            );
        }
    }
}

#[test]
fn multi_floor_dungeon_maps_key_spawns_and_container_joined_spawns() {
    let root = repo_root();
    let tmp = TempWorkspace::new("dungeons_v440");
    let db_p = tmp.db_path("dungeons_v440.sqlite3");
    let st = NativeStore::open_for_game(&root, "hunger", Some(&db_p)).unwrap();

    // Every declared expedition map exposes declarative `floors`, `dungeons`, and `dungeon_tactical_pins`
    let declared = st.declared_maps();
    assert!(declared.len() >= 3);
    let mut total_floors = 0usize;
    let mut total_key_spawns = 0usize;
    let mut total_entrances = 0usize;
    let mut total_boss_spawns = 0usize;
    let mut total_extractions = 0usize;
    let mut total_player_spawns = 0usize;
    let mut total_locked_doors = 0usize;
    let mut total_locked_chests = 0usize;
    let mut total_loose_loot = 0usize;
    let mut total_traps = 0usize;
    let mut total_breakables = 0usize;
    let mut total_stations = 0usize;
    let mut multi_floor_map_id = String::new();
    let mut sample_key_item_id = String::new();
    let mut sample_loose_item_id = String::new();
    let mut sample_loose_map_id = String::new();

    for (mid, _, _) in &declared {
        let mp = st.build_map_pins_json(mid);
        let floors = mp["floors"].as_array().expect("floors array");
        let tpins = mp["dungeon_tactical_pins"]
            .as_array()
            .expect("dungeon_tactical_pins array");
        total_floors += floors.len();
        if floors.len() >= 4 {
            multi_floor_map_id = mid.clone();
        }
        for tp in tpins {
            match tp["kind"].as_str() {
                Some("key_spawn") => {
                    total_key_spawns += 1;
                    if sample_key_item_id.is_empty() {
                        if let Some(iid) = tp["item_id"].as_str().filter(|s| !s.is_empty()) {
                            sample_key_item_id = iid.to_string();
                        }
                    }
                }
                Some("entrance") => total_entrances += 1,
                Some("boss_spawn") => total_boss_spawns += 1,
                Some("extraction") => total_extractions += 1,
                Some("player_spawn") => total_player_spawns += 1,
                Some("locked_door") => total_locked_doors += 1,
                Some("locked_chest") => total_locked_chests += 1,
                Some("loose_loot") => {
                    total_loose_loot += 1;
                    if sample_loose_item_id.is_empty() {
                        if let Some(iid) = tp["item_id"].as_str().filter(|s| !s.is_empty()) {
                            sample_loose_item_id = iid.to_string();
                            sample_loose_map_id = mid.clone();
                        }
                    }
                }
                Some("trap") => total_traps += 1,
                Some("breakable") => total_breakables += 1,
                Some("station") => total_stations += 1,
                _ => {}
            }
            // Trash mob spawners (`ai-spawn`) and clutter `sound-trap` remain strictly excluded!
            assert_ne!(tp["kind"].as_str(), Some("ai-spawn"));
            assert_ne!(tp["kind"].as_str(), Some("sound-trap"));
        }
    }
    assert!(
        !multi_floor_map_id.is_empty(),
        "expected a 4-floor dungeon map (surface + 3 underground floors)"
    );
    assert!(
        total_floors >= 9,
        "expected >= 9 total floors across 3 maps, got {total_floors}"
    );
    assert!(
        total_key_spawns >= 20,
        "expected >= 20 internal dungeon key spawns, got {total_key_spawns}"
    );
    assert!(
        total_entrances >= 6,
        "expected >= 6 dungeon entrance markers, got {total_entrances}"
    );
    assert_eq!(
        total_boss_spawns, 61,
        "expected 61 verified boss spawn points across 3 maps, got {total_boss_spawns}"
    );
    assert_eq!(total_extractions, 38, "expected 38 dirigible extractions");
    assert_eq!(total_player_spawns, 50, "expected 50 player raid spawns");
    assert!(total_locked_doors >= 72, "expected >= 72 locked doors, got {total_locked_doors}");
    assert!(total_locked_chests >= 158, "expected >= 158 locked chests, got {total_locked_chests}");
    assert!(total_loose_loot >= 340, "expected >= 340 loose loot pins, got {total_loose_loot}");
    assert!(total_traps >= 175, "expected >= 175 hazard traps, got {total_traps}");
    assert!(total_breakables >= 130, "expected >= 130 breakable shortcuts, got {total_breakables}");
    assert!(total_stations >= 6, "expected >= 6 campfire stations, got {total_stations}");
    assert!(!sample_key_item_id.is_empty());
    assert!(!sample_loose_item_id.is_empty());
    let loose_spawns = st.get_map_item_spawns_json(&sample_loose_map_id, &sample_loose_item_id);
    assert!(
        loose_spawns["total_points"].as_u64().unwrap_or(0) >= 1,
        "expected world loose spawn points for {sample_loose_item_id}"
    );

    // Ensure key spawn item resolves in `get_map_item_spawns_json` with non-surface floor tags & hotspots!
    let key_spawns = st.get_map_item_spawns_json(&multi_floor_map_id, &sample_key_item_id);
    assert!(
        key_spawns["total_points"].as_u64().unwrap_or(0) >= 1,
        "expected dungeon key spawn points for {sample_key_item_id} on {multi_floor_map_id}"
    );
    assert!(
        key_spawns["hotspots"]
            .as_array()
            .is_some_and(|a| !a.is_empty()),
        "expected computed hotspots for dungeon key spawns"
    );

    // Search location items must return unified `name_ko` + `total_spots` fields and find container-joined items
    let sr = st.search_location_items_json("", &multi_floor_map_id, 15);
    let sitems = sr["items"].as_array().expect("search items array");
    assert!(!sitems.is_empty());
    let first = &sitems[0];
    assert!(first["name_ko"].as_str().is_some_and(|s| !s.is_empty()));
    assert!(first["total_spots"].as_i64().unwrap_or(0) > 0);
    let first_id = first["item_id"].as_str().unwrap();
    let sp_join = st.get_map_item_spawns_json(&multi_floor_map_id, first_id);
    assert!(
        sp_join["total_points"].as_u64().unwrap_or(0) > 0,
        "container-joined item {first_id} must return map spawn points"
    );
    assert!(
        sp_join["hotspots"]
            .as_array()
            .is_some_and(|a| !a.is_empty()),
        "container-joined item {first_id} must return spatial hotspots"
    );
}

#[test]
fn floor_aware_tsp_route_optimizer_and_extract_death_risk_simulator() {
    let root = repo_root();
    let tmp = TempWorkspace::new("v450_tsp_risk");
    let dbp = tmp.db_path("v450_tsp_risk.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&dbp)).unwrap();

    // Pick a declared map that has >= 4 floors declaratively
    let declared = st.declared_maps();
    let (mid, floors) = declared
        .iter()
        .find_map(|(m, _, _)| {
            let mp = st.build_map_pins_json(m);
            let fls = mp["floors"].as_array()?.clone();
            (fls.len() >= 4).then(|| (m.clone(), fls))
        })
        .expect("expected a multi-floor map in bundle");
    let fl_upper = floors[1]["floor_id"].as_str().unwrap().to_string();
    let fl_lower = floors[3]["floor_id"].as_str().unwrap().to_string();

    // Intentionally zigzag across surface <-> underground <-> surface <-> underground
    let opt = st
        .optimize_map_route_json(
            &mid,
            &json!({
                "start": {"nx": 0.15, "ny": 0.15, "floor_id": "surface"},
                "nodes": [
                    {"label": "지상 북서", "nx": 0.20, "ny": 0.20, "floor_id": "surface"},
                    {"label": "지하 하층", "nx": 0.85, "ny": 0.85, "floor_id": fl_lower},
                    {"label": "지상 중부", "nx": 0.35, "ny": 0.30, "floor_id": "surface"},
                    {"label": "지하 상층", "nx": 0.80, "ny": 0.80, "floor_id": fl_upper},
                ],
                "include_extract": true,
                "apply_to_hud": true,
            }),
        )
        .expect("route optimization should succeed");
    assert_eq!(opt["ok"].as_bool(), Some(true));
    assert_eq!(opt["ordered_nodes"].as_array().map(Vec::len), Some(4));
    assert!(
        opt["saved_meters"].as_i64().unwrap_or(0) > 100,
        "zigzag surface/dungeon route must save significant meters, got {:?}",
        opt
    );
    assert!(
        opt["floor_transitions"].as_u64().unwrap_or(99) <= 2,
        "floor-aware TSP must group surface & underground floors cleanly"
    );
    assert!(
        opt["applied_count"].as_u64().unwrap_or(0) >= 4,
        "apply_to_hud must populate temp waypoints"
    );

    // Extract vs Death risk simulator (`scenario_forecast`)
    let pid = st.active_profile().profile_id;
    let item_a = st.cached_items[0].id.clone();
    let item_b = st.cached_items[1].id.clone();
    st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        &item_a,
        Some(Some(0)),
        Some(Some(2)),
        Some(Some(0)),
        Some(true),
        Some(Some(2)),
        None,
    )
    .unwrap();
    st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        &item_b,
        Some(Some(0)),
        Some(Some(0)),
        Some(Some(1)),
        None,
        None,
        None,
    )
    .unwrap();

    let tr = st.build_triage_json();
    let sf = &tr["scenario_forecast"];
    assert_eq!(sf["has_safe_pocket"].as_bool(), Some(true));
    assert!(sf["on_extract"]["total_bag_value"].as_i64().unwrap_or(0) > 0);
    assert!(sf["on_death"]["bag_loss_units"].as_i64().unwrap_or(0) >= 2);
    assert!(sf["on_death"]["safe_pocket_preserved_units"].as_i64().unwrap_or(0) >= 1);
    assert!(
        sf["on_death"]["at_risk_quest_items"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x["item_id"].as_str() == Some(item_a.as_str()))),
        "locked bag item must appear in at_risk_quest_items"
    );
    assert!(
        sf["move_to_safe_pocket_recommendations"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x["item_id"].as_str() == Some(item_a.as_str()))),
        "locked bag item must be recommended to move into safe pocket"
    );
}

#[test]
fn v451_dungeon_tile_proxy_allowlist_and_z4_highres() {
    let root = repo_root();
    let tmp = TempWorkspace::new("v451_tiles");
    let db = tmp.db_path("tiles.sqlite3");
    let st = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();

    let mut checked_floors = 0usize;
    for (mid, _, _) in st.declared_maps() {
        let mp = st.build_map_pins_json(&mid);
        let floors = mp["floors"].as_array().cloned().unwrap_or_default();
        for fl in floors {
            if !fl["is_dungeon"].as_bool().unwrap_or(false) {
                continue;
            }
            let fid = fl["floor_id"].as_str().unwrap();
            let ov = &fl["tile_overlay"];
            assert_eq!(ov["zoom"].as_i64(), Some(4), "dungeon floor {mid}/{fid} must use high-res z=4");
            assert_eq!(ov["grid"].as_i64(), Some(16), "z=4 grid must be 16x16");
            let proxy_tpl = ov["proxy_url_template"].as_str().unwrap_or("");
            assert!(
                proxy_tpl.starts_with("/api/maps/") && proxy_tpl.contains("/tile/"),
                "dungeon floor must expose same-origin CSP-safe proxy_url_template, got {proxy_tpl}"
            );
            let tiles = ov["tiles"].as_array().expect("tile list");
            assert!(tiles.len() >= 12, "z=4 dungeon floor {mid}/{fid} should have >=12 crisp tiles");
            let tx = tiles[0][0].as_i64().unwrap();
            let ty = tiles[0][1].as_i64().unwrap();
            let spec = st
                .resolve_dungeon_tile_spec(&mid, fid, 4, tx, ty)
                .expect("allowlisted tile must resolve");
            assert!(spec.1.starts_with("https://"), "upstream URL must be HTTPS");
            assert!(
                spec.0.to_string_lossy().contains("dungeon_tiles"),
                "cache path must live under dungeon_tiles cache dir"
            );
            // SSRF / out-of-range / wrong-zoom / traversal MUST be rejected!
            assert!(st.resolve_dungeon_tile_spec(&mid, fid, 3, tx, ty).is_none());
            assert!(st.resolve_dungeon_tile_spec(&mid, fid, 4, 99, 99).is_none());
            assert!(st.resolve_dungeon_tile_spec(&mid, "../etc", 4, tx, ty).is_none());
            checked_floors += 1;
        }
    }
    assert!(checked_floors >= 6, "expected >=6 dungeon floors verified, got {checked_floors}");
}

#[test]
fn v460_scroll_stitch_mirror_custom_mastery_planner_and_ai_copilot() {
    use pa_db::{StitchedMirrorCell, StitchedMirrorGrid};
    use std::collections::HashSet;

    let root = repo_root();
    let tmp = TempWorkspace::new("v460_abc");
    let db = tmp.db_path("v460.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();

    // --- Package A: Multi-page scroll-stitching deduplicates overlapping rows & 1-click unknown teach ---
    let id0 = st.cached_items[0].id.clone();
    let id1 = st.cached_items[1].id.clone();
    let id2 = st.cached_items[2].id.clone();
    let mk_item = |id: &str, q: i64| StitchedMirrorCell {
        state: "item".into(),
        is_wide: false,
        item_id: Some(id.to_string()),
        qty: q,
        score: 0.96,
        visual_sig64: 0x1111,
        patch_key: None,
        thumb_url: None,
        detail_override: None,
    };
    let mk_unk = |pk: &str, sig: u64, q: i64| StitchedMirrorCell {
        state: "unknown".into(),
        is_wide: false,
        item_id: None,
        qty: q,
        score: 0.0,
        visual_sig64: sig,
        patch_key: Some(pk.to_string()),
        thumb_url: Some("data:image/bmp;base64,Qk0=".into()),
        detail_override: None,
    };

    // Page 1: 3 rows x 2 cols ([id0, id1], [id1, unk_a], [id0, id2])
    let g_p1 = StitchedMirrorGrid {
        region: "stash".into(),
        region_ko: "일반 보관함".into(),
        cols: 2,
        is_wide: false,
        rows: vec![
            vec![mk_item(&id0, 3), mk_item(&id1, 2)],
            vec![mk_item(&id1, 4), mk_unk("unk_a", 0xAAAA, 5)],
            vec![mk_item(&id0, 1), mk_item(&id2, 7)],
        ],
        stitched_pages: 1,
        last_overlap_rows: 0,
    };
    let (_, ov1, add1) = st.record_stitched_inventory_scan(
        "stash",
        true,
        "stash_split",
        "창고",
        "test",
        5,
        vec![g_p1],
        vec![],
    );
    assert_eq!((ov1, add1), (0, 3));

    // Page 2 (scrolled down by 1 row): rows [id1, unk_a], [id0, id2], [id2, unk_a] -> 2 rows overlap!
    let g_p2 = StitchedMirrorGrid {
        region: "stash".into(),
        region_ko: "일반 보관함".into(),
        cols: 2,
        is_wide: false,
        rows: vec![
            vec![mk_item(&id1, 4), mk_unk("unk_a", 0xAAAA, 5)],
            vec![mk_item(&id0, 1), mk_item(&id2, 7)],
            vec![mk_item(&id2, 3), mk_unk("unk_a", 0xAAAA, 2)],
        ],
        stitched_pages: 1,
        last_overlap_rows: 0,
    };
    let (_, ov2, add2) = st.record_stitched_inventory_scan(
        "stash",
        false,
        "stash_split",
        "창고",
        "test",
        5,
        vec![g_p2],
        vec![],
    );
    assert_eq!(ov2, 2, "must detect exact 2-row scroll overlap");
    assert_eq!(add2, 1, "must append strictly 1 new bottom row");
    assert_eq!(st.stitched_mirror_grids[0].rows.len(), 4, "total stitched rows must be 4 (not 6!)");
    // Deduplicated totals: id0 = 3 + 1 = 4 (NOT double-counted!), id1 = 2 + 4 = 6, id2 = 7 + 3 = 10
    assert_eq!(st.stash_sync_observed.get(&id0).map(|x| x.0), Some(4));
    assert_eq!(st.stash_sync_observed.get(&id1).map(|x| x.0), Some(6));
    assert_eq!(st.stash_sync_observed.get(&id2).map(|x| x.0), Some(10));

    // 1-click teach unk_a -> id0 updates BOTH unk_a cells (qty 5 + 2 = 7 -> id0 becomes 4 + 7 = 11!)
    let taught = st.apply_taught_unknown_patch("unk_a", &id0, &HashSet::new());
    assert_eq!(taught, 2, "teaching unk_a must resolve both matching `?` cells immediately");
    assert_eq!(st.stash_sync_observed.get(&id0).map(|x| x.0), Some(11));
    assert_eq!(st.mirror_board["summary_counts"]["unknown"].as_u64(), Some(0));

    // --- Package B: Interactive Custom Mastery Build persistence & planner_catalog ---
    let g0 = st.build_full_growth_json();
    let skills_arr = g0["skills"].as_array().expect("skills array");
    assert!(skills_arr.len() >= 100, "planner must expose full mastery tree catalog");
    assert!(g0["planner_catalog"]["tier_row_slots"].is_object());
    let sk_t1 = skills_arr
        .iter()
        .find(|s| s["tier"].as_i64() == Some(1))
        .and_then(|s| s["skill_id"].as_str())
        .unwrap()
        .to_string();
    let saved = st
        .save_custom_mastery_build(&json!({
            "name": "테스트 커스텀 트리",
            "role_kind": "hybrid",
            "color_hex": "#38BDF8",
            "activate": true,
            "steps": [{"skill_id": sk_t1, "target_rank": 1, "reason": "1단계 테스트"}]
        }))
        .expect("custom build save must succeed");
    let custom_bid = saved["build_id"].as_str().unwrap().to_string();
    assert!(custom_bid.starts_with("custom_"));
    assert_eq!(saved["growth"]["mastery_plan"]["build_id"].as_str(), Some(custom_bid.as_str()));
    assert!(
        saved["growth"]["builds"]
            .as_array()
            .is_some_and(|a| a.iter().any(|b| b["build_id"].as_str() == Some(custom_bid.as_str()) && b["is_custom"].as_bool() == Some(true))),
        "custom build must appear in builds list"
    );
    // Reject deleting built-in preset, allow deleting custom build
    assert!(st.delete_custom_mastery_build("mf_archetype_survival_medic").is_err());
    let del_res = st.delete_custom_mastery_build(&custom_bid).expect("delete custom build");
    assert_eq!(del_res["ok"].as_bool(), Some(true));

    // --- Package C: AI Copilot Custom Mastery Synthesis, Auto-Route HUD & Zero-Cost Context Pack ---
    let plan_tree = st.plan_ai_command("생존 메타 + 파밍 균형 Lv.30 기준 커스텀 숙련 트리 조립해줘", "local");
    assert_eq!(plan_tree["ok"].as_bool(), Some(true));
    assert!(
        plan_tree["actions"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x["type"].as_str() == Some("save_custom_mastery_build"))),
        "AI must synthesize save_custom_mastery_build action"
    );
    let app_tree = st.apply_ai_actions(&json!({
        "actions": plan_tree["actions"],
        "prompt": "test tree",
        "tier": "local",
        "summary": "AI custom tree"
    })).expect("apply AI custom tree");
    assert_eq!(app_tree["ok"].as_bool(), Some(true));
    assert!(st.active_profile().active_build_id.starts_with("custom_"));
    let undo_tree = st.undo_ai_action(app_tree["log_id"].as_i64()).expect("undo AI custom tree");
    assert_eq!(undo_tree["ok"].as_bool(), Some(true));
    assert!(!st.active_profile().active_build_id.starts_with("custom_"));

    let plan_route = st.plan_ai_command("이번 판 던전 열쇠 위주로 최단 동선 짜서 HUD에 세팅해줘", "local");
    assert_eq!(plan_route["ok"].as_bool(), Some(true));
    assert!(
        plan_route["actions"]
            .as_array()
            .is_some_and(|a| a.iter().any(|x| x["type"].as_str() == Some("optimize_and_apply_raid_route"))),
        "AI must synthesize optimize_and_apply_raid_route action"
    );
    let app_route = st.apply_ai_actions(&json!({
        "actions": plan_route["actions"],
        "prompt": "test route",
        "tier": "local",
        "summary": "AI raid route"
    })).expect("apply AI route");
    assert_eq!(app_route["ok"].as_bool(), Some(true));
    let _ = st.undo_ai_action(app_route["log_id"].as_i64()).expect("undo AI route");

    let ctx_pack = st.build_zero_cost_context_pack("오늘 파밍 계획");
    assert_eq!(ctx_pack["ok"].as_bool(), Some(true));
    assert!(ctx_pack["context_pack"].as_str().unwrap_or("").contains("save_custom_mastery_build"));
}

#[test]
fn v470_stash_swap_cosmetic_dedup_and_prof_protection() {
    use pa_db::{evaluate_full_bag_swap, evaluate_item, EvalInput};
    let root = repo_root();
    let tmp = TempWorkspace::new("v470_audit");
    let db = tmp.db_path("v470.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();

    // 1. Sequential deduction: 3 stash units must NOT be double-counted across BOTH future quest (3) & cosmetic (3)!
    let ev_double = evaluate_item(EvalInput {
        item_id: "ID_Test_Leather",
        name_ko: "무두질한 가죽",
        category: "재료",
        base_price: 100,
        best_trader_price: None,
        stash_qty: Some(3),
        bag_qty: Some(0),
        safe_pocket_qty: 0,
        locked: false,
        personal_target: None,
        recipe_known: false,
        active_quests: vec![],
        active_unknown: false,
        future_quests: vec![("[메인] 미래의뢰".into(), 3)],
        cosmetic_need_qty: 3,
        cosmetic_blueprint: false,
        cosmetic_note: "외형 '영리한 여행자' 재료".into(),
        profession_need: false,
        profession_note: String::new(),
        protect_prof_mats: true,
        high_price: 500,
        ..Default::default()
    });
    assert_eq!(ev_double.future_quest_missing, 0);
    assert_eq!(
        ev_double.cosmetic_need_qty, 3,
        "cosmetic must still report 3 missing when 3 stash units are already reserved by future quest!"
    );
    assert!(ev_double.is_cosmetic_needed);
    assert_eq!(ev_double.safe_dispose_qty, 0);

    // 2. Profession material protection honors `protect_prof_mats = true`
    let ev_prof = evaluate_item(EvalInput {
        item_id: "ID_Test_ProfMat",
        name_ko: "철광석",
        category: "재료",
        base_price: 50,
        best_trader_price: None,
        stash_qty: Some(5),
        bag_qty: Some(2),
        safe_pocket_qty: 0,
        locked: false,
        personal_target: None,
        recipe_known: false,
        active_quests: vec![],
        active_unknown: false,
        future_quests: vec![],
        cosmetic_need_qty: 0,
        cosmetic_blueprint: false,
        cosmetic_note: String::new(),
        profession_need: true,
        profession_note: "장인 현재 티어 재료".into(),
        protect_prof_mats: true,
        high_price: 500,
        ..Default::default()
    });
    assert_eq!(ev_prof.safe_dispose_qty, 0, "equipped profession material must be protected when protect_prof_mats=true");

    // 3. Full-bag swap recommendation: cosmetic/quest shortage beats higher-priced ordinary bag item!
    let ev_bag_junk = evaluate_item(EvalInput {
        item_id: "ID_Test_BagJunk",
        name_ko: "비싼 잡동사니",
        category: "잡화",
        base_price: 300,
        best_trader_price: None,
        stash_qty: Some(4),
        bag_qty: Some(2),
        safe_pocket_qty: 0,
        locked: false,
        personal_target: None,
        recipe_known: false,
        active_quests: vec![],
        active_unknown: false,
        future_quests: vec![],
        cosmetic_need_qty: 0,
        cosmetic_blueprint: false,
        cosmetic_note: String::new(),
        profession_need: false,
        profession_note: String::new(),
        protect_prof_mats: true,
        high_price: 500,
        ..Default::default()
    });
    let mut all_map = std::collections::HashMap::new();
    all_map.insert(ev_double.item_id.clone(), ev_double.clone());
    all_map.insert(ev_bag_junk.item_id.clone(), ev_bag_junk.clone());
    let mut names = std::collections::HashMap::new();
    names.insert("ID_Test_Leather".into(), "무두질한 가죽".into());
    names.insert("ID_Test_BagJunk".into(), "비싼 잡동사니".into());

    let sw = evaluate_full_bag_swap(&ev_double, &all_map, &names, |v| format!("{v}동"))
        .expect("should recommend swapping ordinary bag item for needed cosmetic material");
    assert_eq!(sw.action, "swap");
    assert_eq!(sw.replace_item_id.as_deref(), Some("ID_Test_BagJunk"));
    assert!(sw.label_ko.contains("외형 재료 우선"));

    // 4. Safe-pocket qty must be counted in `profile_owned_totals_map` for cosmetics/professions!
    let first_id = st.cached_items[0].id.clone();
    st.update_item_stock_and_pref_checked(
        None,
        None,
        &first_id,
        Some(Some(1)),
        Some(Some(0)),
        Some(Some(4)),
        None,
        None,
        None,
    )
    .expect("update safe_pocket");
    let owned = st.profile_owned_totals_map(st.active_profile().profile_id);
    let (sq, _bq, spq) = owned.get(&first_id).copied().unwrap_or((0, 0, 0));
    assert_eq!(sq, 1);
    assert_eq!(spq, 4, "safe_pocket from settings must be included in cosmetic/profession owned totals!");
}

#[test]
fn v4827_crop_calibration_negative_y_dungeon_and_nondestructive_spawn_refresh() {
    let root = repo_root();
    let tmp = TempWorkspace::new("v4827_map_cal");
    let db = tmp.db_path("v4827_map_cal.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();

    // 1. Declaratively verify `canvas_crop_4096` + negative-Y northern dungeon tiles & pins
    let mut neg_y_floor_found = false;
    let mut neg_y_tactical_pins = 0usize;
    let mut neg_y_map_id = String::new();
    let mut neg_y_floor_id = String::new();

    for (mid, _, _) in st.declared_maps() {
        let mp = st.build_map_pins_json(&mid);
        let floors = mp["floors"].as_array().cloned().unwrap_or_default();
        for fl in &floors {
            if !fl["is_dungeon"].as_bool().unwrap_or(false) {
                continue;
            }
            let ov = &fl["tile_overlay"];
            let crop = ov["canvas_crop_4096"]
                .as_array()
                .expect("every z=4 floor must declare canvas_crop_4096");
            assert_eq!(crop.len(), 4);
            assert!(crop[2].as_f64().unwrap_or(0.0) >= 3900.0);
            assert!(crop[3].as_f64().unwrap_or(0.0) >= 3900.0);

            if fl["box_norm"][1].as_f64().unwrap_or(0.0) < 0.0 {
                neg_y_floor_found = true;
                neg_y_map_id = mid.clone();
                neg_y_floor_id = fl["floor_id"].as_str().unwrap().to_string();
                let tiles = ov["tiles"].as_array().unwrap();
                let has_neg_tile = tiles.iter().any(|t| {
                    let tx = t[0].as_i64().unwrap();
                    let ty = t[1].as_i64().unwrap();
                    if ty < 0 {
                        st.resolve_dungeon_tile_spec(&mid, &neg_y_floor_id, 4, tx, ty)
                            .is_some()
                    } else {
                        false
                    }
                });
                assert!(
                    has_neg_tile,
                    "northern dungeon floor must allowlist and resolve negative-ty z=4 tiles"
                );
                assert!(st
                    .resolve_dungeon_tile_spec(&mid, &neg_y_floor_id, 4, 5, -99)
                    .is_none());
            }
        }
        for tp in mp["dungeon_tactical_pins"].as_array().unwrap() {
            let nx = tp["nx"].as_f64().unwrap();
            let ny = tp["ny"].as_f64().unwrap();
            assert!((-0.10..=1.02).contains(&nx) && (-0.10..=1.02).contains(&ny));
            if ny < 0.0 {
                neg_y_tactical_pins += 1;
            }
        }
    }
    assert!(neg_y_floor_found, "expected a northern dungeon floor with negative by0");
    assert!(
        neg_y_tactical_pins >= 25,
        "expected >=25 northern negative-ny tactical pins preserved without 0.0 squashing, got {neg_y_tactical_pins}"
    );

    // 2. Verify negative-ny pins survive `add_temp_waypoint`, `optimize_map_route_json`, and `ingame_nodes` (`bosses`)
    let wp = st.add_temp_waypoint(&neg_y_map_id, 0.41, -0.055, "북부 지하 목표");
    assert!((wp.ny - (-0.055)).abs() < 1e-6, "negative-ny temp waypoint must not clamp to 0.0");

    let route = st
        .optimize_map_route_json(
            &neg_y_map_id,
            &json!({
                "nodes": [
                    {"label": "북부 지하실", "nx": 0.41, "ny": -0.055, "floor_id": neg_y_floor_id},
                    {"label": "남부 지하실", "nx": 0.40, "ny": 0.085, "floor_id": neg_y_floor_id},
                ],
                "include_extract": false,
                "apply_to_hud": false,
            }),
        )
        .expect("route optimization with negative-ny node must succeed");
    assert_eq!(route["ordered_nodes"].as_array().map(Vec::len), Some(2));

    let res_nodes = st
        .update_ingame_map_nodes_config(
            &json!({
                "enabled": true,
                "presets": ["bosses"],
                "item_ids": [],
            }),
            Some(&neg_y_map_id),
        )
        .expect("update_ingame_map_nodes_config");
    let ig_nodes = res_nodes["map"]["ingame_nodes"].as_array().unwrap();
    assert!(
        ig_nodes.iter().any(|n| n["ny"].as_f64().unwrap_or(1.0) < 0.0),
        "in-game M map boss overlay must preserve northern negative-ny dungeon bosses"
    );

    // 3. Non-destructive existing user DB `HA_ItemSpawnPoint` coordinate refresh (preserving personal tables!)
    let pid = st.active_profile().profile_id;
    let keep_item = st.cached_items[0].id.clone();
    st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        &keep_item,
        Some(Some(77)),
        Some(Some(3)),
        Some(Some(1)),
        Some(true),
        Some(Some(5)),
        None,
    )
    .unwrap();
    let bm_id = st
        .add_user_bookmark(&neg_y_map_id, "gathering", "내 북부 채집", "#2DD4BF", 0.42, -0.04, "보존 확인")
        .unwrap();
    assert!(bm_id > 0);

    // Simulate a pre-v4.8.27 DB by tampering a master spawn coordinate and clearing `map.item_spawn_cal_tag`
    let sample_sp_id: String = st
        .conn
        .query_row("SELECT point_id FROM HA_ItemSpawnPoint LIMIT 1", [], |r| r.get(0))
        .unwrap();
    let true_ny: f64 = st
        .conn
        .query_row(
            "SELECT ny FROM HA_ItemSpawnPoint WHERE point_id=?1",
            rusqlite::params![sample_sp_id],
            |r| r.get(0),
        )
        .unwrap();
    st.conn
        .execute(
            "UPDATE HA_ItemSpawnPoint SET ny = 0.0001 WHERE point_id=?1",
            rusqlite::params![sample_sp_id],
        )
        .unwrap();
    st.set_setting("map.item_spawn_cal_tag", "legacy_uncalibrated");
    drop(st);

    // Reopen DB -> triggers automatic master spawn calibration refresh while keeping personal tables intact!
    let st2 = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();
    let _ = st2.search_location_items_json("", &neg_y_map_id, 5);
    assert_eq!(st2.get_setting("map.item_spawn_cal_tag", ""), "crop_4096_v1");
    let refreshed_ny: f64 = st2
        .conn
        .query_row(
            "SELECT ny FROM HA_ItemSpawnPoint WHERE point_id=?1",
            rusqlite::params![sample_sp_id],
            |r| r.get(0),
        )
        .unwrap();
    assert!(
        (refreshed_ny - true_ny).abs() < 1e-6,
        "master HA_ItemSpawnPoint coordinate must auto-refresh to calibrated crop_4096_v1"
    );
    let owned2 = st2.profile_owned_totals_map(pid);
    assert_eq!(
        owned2.get(&keep_item).copied(),
        Some((77, 3, 1)),
        "personal stash/bag/safe_pocket stock must be 100% preserved across master spawn refresh!"
    );
    let mp2 = st2.build_map_pins_json(&neg_y_map_id);
    let bms2 = mp2["bookmarks"].as_array().unwrap();
    assert!(
        bms2.iter().any(|b| b["label"].as_str() == Some("내 북부 채집") && (b["ny"].as_f64().unwrap_or(0.0) - (-0.04)).abs() < 1e-4),
        "personal bookmarks (including negative-ny) must be 100% preserved!"
    );
}

#[test]
fn v4831_five_essential_groups_excluded_from_low_value_disposal_and_swap() {
    use pa_db::{
        evaluate_full_bag_swap_lang, evaluate_live_bag_swap_lang, LiveBagContext, LiveBagSlotInput,
    };

    let root = repo_root();
    let tmp = TempWorkspace::new("v4831_disposal_excl");
    let db = tmp.db_path("v4831.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db)).unwrap();
    let pid = st.active_profile().profile_id;

    // Deliberately leave 0 active quests and 0 equipped professions so unaccepted daily quests
    // and unequipped-profession crafting materials must rely strictly on the v4.8.31 auto-exclusion rules!
    st.set_equipped_professions_list(&[]);

    let daily_item_id = st
        .cached_items
        .iter()
        .find(|it| it.quests_raw.contains("[일간]"))
        .expect("must have at least one [일간] daily quest item in catalog")
        .id
        .clone();

    let protected_test_ids = [
        "ID_Ammunition_01_Crude",     // 1. 탄약 (3c)
        "ID_Ammunition_02_Medium",    // 1. 탄약 (8c)
        "ID_Med_Common02",            // 2. 회복템 (조잡한 부목 12c)
        "ID_Med_Rare02",              // 2. 회복템 (얇은 붕대 158c)
        "ID_ArmorPatch_Common",       // 3. 수리방어도구 (천 방어판 55c)
        "ID_Tools_Common_Repair01",   // 3. 수리방어도구 (녹슨 집게 75c)
        "ID_Uncommon_QuarantineDiary",// 4. 퀘템 (약전 1c)
        daily_item_id.as_str(),       // 4. 퀘템 (미수락 일일 퀘스트 재료)
        "ID_Common_LeadOre",          // 5. 제작템 (납광석 · 직업 미선택 상태)
        "ID_Herb_01_Lavender",        // 5. 제작템 (라벤더)
        "ID_Spice_01_GarlicBulb",     // 5. 제작템 (마늘 한 통)
        "ID_Mech_02_LeverArm",        // 5. 제작템 (지레 팔)
        "ID_Common_CanvasPatch",      // 5. 제작템 (캔버스 덧댐천)
        "ID_Rec_Ammo_Crude",          // 5. 제작 도안
        "ID_Epic_Painting01",         // 기준가 미확인 (0c Fail-Safe)
    ];
    let junk_bone = "ID_Common_CarrionShank"; // 4c pure non-quest non-craft vendor trash
    let junk_pot = "ID_Common_IronPot";       // 8c pure non-quest non-craft vendor trash
    let high_loot = "ID_Epic_JewelleryBox_Silver"; // 530c pure vendor valuable

    for iid in &protected_test_ids {
        st.update_item_stock_and_pref_checked(
            Some(pid),
            Some("hunger"),
            iid,
            Some(Some(10)),
            Some(Some(2)),
            Some(Some(0)),
            Some(false),
            None,
            None,
        )
        .unwrap();
    }
    for jid in [junk_bone, junk_pot] {
        st.update_item_stock_and_pref_checked(
            Some(pid),
            Some("hunger"),
            jid,
            Some(Some(5)),
            Some(Some(1)),
            Some(Some(0)),
            Some(false),
            None,
            None,
        )
        .unwrap();
    }

    // 1. Exhaustive catalog invariant: 100% of Ammunition, Medicine, ArmorPatches, Tools, Quest,
    //    Recipes, Herbal, Spice, Mechanisms, and ALL items with any quest (daily/weekly/story) have
    //    `disposal_excluded == true` and `safe_dispose_qty == 0`!
    let evals = st.evaluate_all_items();
    for it in &st.cached_items {
        let ev = evals.get(&it.id).expect("evaluated item");
        let must_excl_cat = matches!(
            it.category.as_str(),
            "Ammunition"
                | "Medicine"
                | "ArmorPatches"
                | "Tools"
                | "Quest"
                | "Recipes"
                | "Herbal"
                | "Spice"
                | "Mechanisms"
                | "Keys"
                | "Maps"
                | "Money"
        );
        let has_any_quest = !it.parsed_quests.is_empty();
        if must_excl_cat || has_any_quest {
            assert!(
                ev.disposal_excluded,
                "Item {} ({} / cat={}) must be disposal_excluded",
                it.id, it.ko, it.category
            );
            assert!(
                !ev.disposal_exclude_reason.is_empty(),
                "Item {} ({}) must carry a localized disposal_exclude_reason",
                it.id, it.ko
            );
        }
    }

    // 2. Stash Cleanup (`/api/stash/cleanup`): NONE of the 5 groups or 0-price items may appear
    //    in `recommended` or `all_candidates`, while pure vendor trash (`썩은 정강이`, `철제 냄비`) MUST appear!
    let cl = st.build_stash_cleanup_json(Some(20), None, Some(10), Some(true), Some(true), Some(true), Some(false));
    let cand_ids: std::collections::HashSet<&str> = cl["all_candidates"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|c| c["item_id"].as_str())
        .collect();
    let rec_ids: std::collections::HashSet<&str> = cl["recommended"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(|c| c["item_id"].as_str())
        .collect();
    for iid in &protected_test_ids {
        assert!(
            !cand_ids.contains(iid),
            "Protected item {iid} leaked into stash cleanup all_candidates!"
        );
        assert!(
            !rec_ids.contains(iid),
            "Protected item {iid} leaked into stash cleanup recommended!"
        );
    }
    assert!(cand_ids.contains(junk_bone) && cand_ids.contains(junk_pot));
    assert!(rec_ids.contains(junk_bone) && rec_ids.contains(junk_pot));

    // 3. In-Game Live-Bag Hover & Full-Bag Swap (`evaluate_live_bag_swap_lang`):
    //    - Even though Crude Ammo (3c) is cheaper than Iron Pot (8c), full-bag swap MUST skip
    //      Crude Ammo, Splint (12c), Armor Plate (55c), Daily Quest item, and Lead Ore, and pick Iron Pot (8c)!
    let names: std::collections::HashMap<String, String> = st
        .cached_items
        .iter()
        .map(|it| (it.id.clone(), it.name_for_lang("ko").to_string()))
        .collect();
    let ev_high = evals.get(high_loot).unwrap();
    let bag_mixed = LiveBagContext {
        capacity: 6,
        used: 6,
        hovered_in_bag: false,
        hovered_qty: 1,
        hovered_qty_uncertain: false,
        hovered_max_stack: 1,
        slots: vec![
            LiveBagSlotInput::identified(0, "ID_Ammunition_01_Crude", 1, 30, false), // 3c (protected!)
            LiveBagSlotInput::identified(1, "ID_Med_Common02", 1, 5, false),         // 12c (protected!)
            LiveBagSlotInput::identified(2, "ID_ArmorPatch_Common", 1, 5, false),    // 55c (protected!)
            LiveBagSlotInput::identified(3, &daily_item_id, 1, 10, false),           // daily quest (protected!)
            LiveBagSlotInput::identified(4, "ID_Common_LeadOre", 1, 10, false),      // crafting mat (protected!)
            LiveBagSlotInput::identified(5, junk_pot, 1, 5, false),                  // 8c true vendor junk!
        ],
    };
    let sv_swap = evaluate_live_bag_swap_lang(
        ev_high,
        &bag_mixed,
        &evals,
        &names,
        |v| st.spec.format_currency_lang(v, "ko"),
        "ko",
    )
    .unwrap();
    assert_eq!(sv_swap.action, "swap");
    assert_eq!(
        sv_swap.replace_item_id.as_deref(),
        Some(junk_pot),
        "Must skip 3c ammo / healing / armor plate / daily quest / crafting mat and pick 8c Iron Pot!"
    );
    assert_eq!(sv_swap.replace_slot_index, Some(5));

    // Hovering Crude Ammo INSIDE the bag must emit `keep_bag` (NEVER `drop_candidate`)!
    let mut bag_hover_ammo = bag_mixed.clone();
    bag_hover_ammo.hovered_in_bag = true;
    bag_hover_ammo.slots[0].is_hovered = true;
    let ev_ammo = evals.get("ID_Ammunition_01_Crude").unwrap();
    let sv_in_bag = evaluate_live_bag_swap_lang(
        ev_ammo,
        &bag_hover_ammo,
        &evals,
        &names,
        |v| st.spec.format_currency_lang(v, "ko"),
        "ko",
    )
    .unwrap();
    assert_eq!(sv_in_bag.action, "keep_bag");
    assert!(sv_in_bag.label_ko.contains("탄약"));

    // Hovering external Crude Ammo while partial stack (10/30) exists in full bag STILL allows 0-slot stack merge!
    let mut bag_partial_ammo = bag_mixed.clone();
    bag_partial_ammo.slots.pop();
    bag_partial_ammo.capacity = 5;
    bag_partial_ammo.used = 5;
    bag_partial_ammo.slots[0].qty = 10;
    bag_partial_ammo.hovered_qty = 5;
    bag_partial_ammo.hovered_max_stack = 30;
    let sv_merge = evaluate_live_bag_swap_lang(
        ev_ammo,
        &bag_partial_ammo,
        &evals,
        &names,
        |v| st.spec.format_currency_lang(v, "ko"),
        "ko",
    )
    .unwrap();
    assert_eq!(sv_merge.action, "stack");
    assert_eq!(sv_merge.merge_slot_index, Some(0));

    // Town / Item-Drawer full-bag swap also skips all 5 groups and picks pure vendor junk
    let sv_town = evaluate_full_bag_swap_lang(
        ev_high,
        &evals,
        &names,
        |v| st.spec.format_currency_lang(v, "ko"),
        "ko",
    )
    .unwrap();
    assert_eq!(sv_town.action, "swap");
    assert_eq!(sv_town.replace_item_id.as_deref(), Some(junk_bone));

    // 4. 4-Language (`en`, `zh`, `ja`) Zero-Hangul-Leak check on protected reasons
    for lang in ["en", "zh", "ja"] {
        st.set_setting("ui.language.v1", lang);
        let cl_loc = st.build_stash_cleanup_json(Some(20), None, Some(10), Some(true), Some(true), Some(true), Some(false));
        for p in cl_loc["protected_items"].as_array().unwrap() {
            let rsn = p["reason"].as_str().unwrap_or("");
            let has_hangul = rsn.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c));
            assert!(
                !has_hangul,
                "[{lang}] Hangul leaked in stash cleanup protected reason for {:?}: {rsn:?}",
                p["item_id"]
            );
        }
    }
}

#[test]
fn v4832_triage_five_group_protection_655_zero_exposure_and_6plus1_sample() {
    let root = repo_root();
    let tmp = TempWorkspace::new("v4832_triage_5group");
    let db_path = tmp.db_path("triage_5group.sqlite3");
    let mut st = NativeStore::open_for_game(&root, "hunger", Some(&db_path)).unwrap();
    let pid = st.active_profile().profile_id;

    // 1) Exact 6 protected samples (1 each in bag, 0 in stash): 0 safe_sell, 0 revenue, all 6 deposited + undo
    let six_protected = [
        "ID_Ammunition_01_Crude",
        "ID_Med_Common02",
        "ID_ArmorPatch_Common",
        "ID_Tools_Common_Repair01",
        "ID_Uncommon_QuarantineDiary",
        "ID_Common_LeadOre",
    ];
    for iid in &six_protected {
        st.update_item_stock_and_pref_checked(
            Some(pid),
            Some("hunger"),
            iid,
            Some(Some(0)),
            Some(Some(1)),
            Some(Some(0)),
            Some(false),
            None,
            None,
        )
        .unwrap();
    }
    let tr6 = st.build_triage_json();
    assert_eq!(tr6["counts"]["safe_sell"].as_u64(), Some(0));
    assert_eq!(tr6["safe_sell_total_value"].as_i64(), Some(0));
    assert!(tr6["buckets"]["safe_sell"].as_array().unwrap().is_empty());

    // Settle `deposit_keep_only=true` (and even `clear_surplus_as_sold=true` must NOT sell protected items!)
    let set6 = st
        .settle_raid_outcome_checked(&json!({
            "expected_profile_id": pid,
            "outcome": "extracted",
            "deposit_keep_only": true,
            "clear_surplus_as_sold": true,
            "settlement_id": "qa-v4832-6prot"
        }))
        .unwrap();
    assert_eq!(set6["saved_to_stash_units"].as_i64(), Some(6));
    assert_eq!(set6["sold_surplus_units"].as_i64(), Some(0));
    assert_eq!(set6["remaining_in_bag_units"].as_i64(), Some(0));
    let ev_after = st.evaluate_all_items();
    for iid in &six_protected {
        assert_eq!(ev_after[*iid].stash_qty, Some(1));
        assert_eq!(ev_after[*iid].bag_qty, Some(0));
        assert_eq!(ev_after[*iid].safe_dispose_qty, 0);
        assert!(!ev_after[*iid].action_label.contains("교체 가능"));
    }

    // Atomic undo restores stash=0, bag=1 across all 6
    let undo6 = st
        .undo_last_raid_settlement_checked(&json!({
            "expected_profile_id": pid,
            "expected_settlement_id": "qa-v4832-6prot"
        }))
        .unwrap();
    assert_eq!(undo6["ok"].as_bool(), Some(true));
    let ev_undo = st.evaluate_all_items();
    for iid in &six_protected {
        assert_eq!(ev_undo[*iid].stash_qty, Some(0));
        assert_eq!(ev_undo[*iid].bag_qty, Some(1));
    }

    // 2) Control item `ID_Common_IronPot` (8 copper) added to bag=1: ONLY IronPot is sellable (8 copper)
    st.update_item_stock_and_pref_checked(
        Some(pid),
        Some("hunger"),
        "ID_Common_IronPot",
        Some(Some(0)),
        Some(Some(1)),
        Some(Some(0)),
        Some(false),
        None,
        None,
    )
    .unwrap();
    let tr7 = st.build_triage_json();
    let ss7 = tr7["buckets"]["safe_sell"].as_array().unwrap();
    assert_eq!(ss7.len(), 1);
    assert_eq!(ss7[0]["item_id"].as_str(), Some("ID_Common_IronPot"));
    assert_eq!(tr7["safe_sell_total_value"].as_i64(), Some(8));

    // 3) Full 908-item catalog sweep (stash=10, bag=2, safe_pocket=0, locked=false):
    //    ALL 655 5-group excluded items MUST have 0 exposure in cleanup (default & strict), triage safe_sell, and bag swap!
    let all_ids: Vec<String> = st.cached_items.iter().map(|c| c.id.clone()).collect();
    {
        let tx = st.conn.transaction().unwrap();
        for iid in &all_ids {
            tx.execute(
                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES(?1, ?2, 'stash', 10, 'qa', datetime('now'))",
                params![pid, iid],
            )
            .unwrap();
            tx.execute(
                "INSERT OR REPLACE INTO HA_StashInventory(profile_id, item_id, location, owned_qty, source, updated_at)
                 VALUES(?1, ?2, 'bag', 2, 'qa', datetime('now'))",
                params![pid, iid],
            )
            .unwrap();
        }
        tx.commit().unwrap();
    }
    st.bump_revision();
    let ev_all = st.evaluate_all_items();
    let flagged_ids: std::collections::HashSet<String> = ev_all
        .values()
        .filter(|e| e.disposal_excluded)
        .map(|e| e.item_id.clone())
        .collect();
    assert!(
        flagged_ids.len() >= 655,
        "Expected >= 655 5-group protected items, got {}",
        flagged_ids.len()
    );
    for fid in &flagged_ids {
        assert_eq!(
            ev_all[fid].safe_dispose_qty, 0,
            "Protected item {fid} must have safe_dispose_qty == 0"
        );
    }

    let cl_def = st.build_stash_cleanup_json(Some(200), Some(200), Some(100), None, None, None, None);
    let cl_strict = st.build_stash_cleanup_json(
        Some(200),
        Some(200),
        Some(100),
        Some(false),
        Some(false),
        Some(false),
        Some(false),
    );
    let tr_all = st.build_triage_json();
    for arr in [
        cl_def["all_candidates"].as_array().unwrap(),
        cl_strict["all_candidates"].as_array().unwrap(),
        tr_all["buckets"]["safe_sell"].as_array().unwrap(),
    ] {
        for row in arr {
            let rid = row["item_id"].as_str().unwrap_or("");
            assert!(
                !flagged_ids.contains(rid),
                "Protected item {rid} leaked into disposal/triage candidates!"
            );
        }
    }
}
