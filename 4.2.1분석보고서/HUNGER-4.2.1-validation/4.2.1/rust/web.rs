#![allow(dead_code)]
#[path="../src/http_api.rs"]mod http_api;
#[path="../src/overlay_runtime.rs"]mod overlay_runtime;
use std::{sync::{Arc,Mutex},path::PathBuf,env,fs,time::Duration,thread};
use pa_db::NativeStore;
#[test]
fn isolated_web(){
 let root=PathBuf::from(env::var("PROBE_ROOT").unwrap());
 let dir=PathBuf::from(env::var("PROBE_WEB").unwrap());
 let file=dir.join("web.synthetic.db");
 assert!(!file.exists());
 let mut s=NativeStore::open_for_game(&root,"hunger",Some(&file)).unwrap();
 s.conn.execute("INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests) VALUES ('Test','Test','검증품','검증품','Generic',100,10,'[]')",[]).unwrap();
 s.refresh_catalog_cache();
 let overlay=Arc::new(overlay_runtime::SharedOverlayState::default());
 let (port,_handle)=http_api::spawn_http_server(0,Arc::new(Mutex::new(s)),overlay,Arc::new(||{})).unwrap();
 fs::write(dir.join("port.txt"),port.to_string()).unwrap();
 for _ in 0..1800 {if dir.join("end").is_file(){return;}thread::sleep(Duration::from_millis(100));}
}
