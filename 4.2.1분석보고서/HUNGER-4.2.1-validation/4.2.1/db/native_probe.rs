//! Isolated pa-db integration probe. PROBE_DATA must be a synthetic test directory with 'upgrade.sqlite3' created by python_profile.py.
use pa_db::NativeStore;
use serde_json::{json,Value};
use std::{env,fs,path::PathBuf};

const EGG: &str="ID_Food_FreshEgg";
fn open(game:&str,name:&str)->NativeStore{
    let root=PathBuf::from(env::var_os("PROBE_ROOT").unwrap());
    let dir=PathBuf::from(env::var_os("PROBE_DATA").unwrap());
    assert!(dir.join("old.json").is_file());
    let file=dir.join(name);
    assert!(!file.exists(), "Use a clean fixture directory");
    if name.starts_with("old_") {
        fs::copy(dir.join("upgrade.sqlite3"),&file).unwrap();
    }
    NativeStore::open_for_game(&root,game,Some(&file)).unwrap()
}
fn scalar(s:&NativeStore,sql:&str)->i64{s.conn.query_row(sql,[],|r|r.get(0)).unwrap()}
fn qty(s:&NativeStore)->i64{
    scalar(s,"SELECT COALESCE((SELECT owned_qty FROM HA_StashInventory WHERE profile_id=1 AND item_id='ID_Food_FreshEgg' AND location='stash'),-1)")
}
fn count_items(s:&NativeStore)->Value{
    json!({"selected":s.spec.game_id,"catalog":s.total_active_items(),"positive_price":scalar(s,"SELECT count(*) FROM items WHERE active=1 AND price>0"),
           "stack_gt1":scalar(s,"SELECT count(*) FROM items WHERE active=1 AND stack>1"),"tier":scalar(s,"SELECT count(*) FROM items WHERE active=1 AND COALESCE(tier,'')!=''"),
           "db_tables":scalar(s,"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"),
           "active_character":s.active_profile().character_key,
           "maps":s.declared_maps().len(),"high_price":s.high_price_threshold(),
           "egg":s.evaluate_all_items().get(EGG),"bolts":s.evaluate_all_items().get("eft_bolts")})
}
fn stock(s:&mut NativeStore,n:i64){s.update_item_stock(EGG,Some(Some(n)),None,None).unwrap();}
fn scan(s:&mut NativeStore,n:i64,reset:bool)->Value{s.record_scanned_inventory("stash",reset,vec![(EGG.to_string(),n,1,0.99)],Value::Null)}
fn inject(mode:&str)->Value{
    let mut s=open("hunger",&format!("inject_{mode}.sqlite3"));
    stock(&mut s,4);
    scan(&mut s,5,true);
    let table=if mode=="history" {"HA_InventoryChange"} else {"HA_StashInventory"};
    let sql=format!("CREATE TEMP TRIGGER fail_insert BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'injected failure'); END;");
    if mode!="undo"{s.conn.execute_batch(&sql).unwrap();}
    let commit=s.commit_stash_sync().unwrap();
    let saved=qty(&s);
    let logged=scalar(&s,"SELECT count(*) FROM HA_InventoryChange");
    if mode=="undo"{s.conn.execute_batch(&sql).unwrap();}
    let undone=s.undo_stash_sync().ok();
    json!({"commit_ok":commit["ok"],"applied":commit["applied_count"],"stored":saved,"logged":logged,"undo":undone.as_ref().map(|j|j["reverted_count"].clone()),"after_undo":qty(&s),"history_marked_undone":scalar(&s,"SELECT count(*) FROM HA_InventoryChange WHERE undone=1")})
}
#[test]
fn synthetic_probe(){
    let mut out=json!({});
    for gid in ["hunger","tarkov","tactical_fps","invalid_pack"] {
        let s=open(gid,&format!("pack_{gid}.sqlite3"));
        out[gid]=count_items(&s);
    }
    {
        let mut s=open("hunger","old_353.sqlite3");
        out["old353"]=count_items(&s);
        let x=scan(&mut s,5,true); let commit=s.commit_stash_sync().unwrap();
        let after=qty(&s);
        let undo=s.undo_stash_sync().ok();
        out["old353_scan"]=json!({"can_commit":x["can_commit"],"applied":commit["applied_count"],"after":after,"undo_ok":undo.is_some(),"after_undo":qty(&s)});
        s.conn.execute("UPDATE items SET tier=NULL WHERE id='ID_Food_FreshEgg'",[]).unwrap();
        s.refresh_catalog_cache();
        out["nullable_old_tier"]=json!({"active_count":scalar(&s,"SELECT count(*) FROM items WHERE active=1"),"catalog":s.total_active_items(),"egg_loaded":s.get_item_by_id(EGG).is_some()});
    }
    {
        let s=open("tarkov","old_wrong_game.sqlite3");
        out["tarkov_given_old_hunger_file"]=count_items(&s);
    }
    {
        let mut s=open("hunger","manual.sqlite3");
        stock(&mut s,4);
        let failure=s.update_item_stock(EGG,Some(Some(9)),Some(Some(-1)),None);
        out["negative_second_field"]=json!({"rejected":failure.is_err(),"stash_after":qty(&s)});
        let ok=s.update_item_stock("nonexistent",Some(Some(2)),None,None).is_ok();
        out["unknown_item"]=json!({"accepted":ok,"records":scalar(&s,"SELECT count(*) FROM HA_StashInventory WHERE item_id='nonexistent'")});
        for _ in 0..2 {let _=s.create_profile("duplicate","probe",1);}
        out["duplicate_profiles"]=json!(scalar(&s,"SELECT count(*) FROM HA_UserProfile WHERE profile_name='duplicate'"));
    }
    {
        let mut s=open("hunger","stale.sqlite3");
        stock(&mut s,4);
        let before=scan(&mut s,5,true);
        stock(&mut s,11);
        let result=s.commit_stash_sync().unwrap();
        let after=qty(&s);
        stock(&mut s,18);
        let undo=s.undo_stash_sync().ok();
        out["stale_scan"]=json!({"preview_before":before["candidates"][0]["before_qty"],"edited_before_commit":11,"applied":result["applied_count"],"after_commit":after,"edited_before_undo":18,"undo_ok":undo.is_some(),"after_undo":qty(&s)});
    }
    {
        let mut s=open("hunger","two_pages.sqlite3");
        scan(&mut s,2,true);
        let second=scan(&mut s,3,false);
        out["two_pages"]=second;
        let _=s.create_profile("new","probe",1);
        out["cross_profile_blocked"]=json!(s.commit_stash_sync().is_err());
    }
    for mode in ["history","balance","undo"]{out[format!("injected_{mode}")]=inject(mode);}
    let dir=PathBuf::from(env::var_os("PROBE_DATA").unwrap());
    fs::write(dir.join("probe_results.json"),serde_json::to_string_pretty(&out).unwrap()).unwrap();
}
