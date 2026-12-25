use pa_db::NativeStore;
use std::{path::PathBuf,time::Instant,hint::black_box};
use rusqlite::params;
#[test]
fn perf() {
 let root=PathBuf::from(std::env::var("PROBE_ROOT").unwrap());
 for n in [900,5001]{
 let mut st=NativeStore::open_for_game(&root,"hunger",Some(std::path::Path::new(":memory:"))).unwrap();
 st.conn.execute_batch("DELETE FROM items;BEGIN").unwrap();
 for i in 1..=n {
 let (kind,price)=if i==n {("Weapons",3000)} else {("Generic",10)};
 st.conn.execute("INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests) VALUES (?1,?1,?2,?2,?3,?4,1,'[]')",params![format!("item{i:05}"),format!("품목{i:05}"),kind,price]).unwrap();
 }
 st.conn.execute_batch("COMMIT").unwrap();
 st.refresh_catalog_cache();
 let a=st.build_items_json("","","",180);
 let cat=st.build_items_json("","Weapons","",180);
 let direct=st.build_items_json(&format!("item{n:05}"),"","",180);
 println!("items {n} page {} total {} cat {} last {}",a["items"].as_array().unwrap().len(),a["total"],cat["total"],direct["total"]);
 for op in ["list","eval"]{
 let mut samples=vec![];
 for _ in 0..7{
 let t=Instant::now();
 if op=="list" {black_box(st.build_items_json("","","",180));} else {black_box(st.evaluate_all_items());}
 samples.push((t.elapsed().as_secs_f64()*1000000.).round()/1000.);
 }
 samples.sort_by(|a,b|a.total_cmp(b));
 println!("{op} median {}ms {:?}",samples[3],samples);
 }
 }
}
