use pa_db::discover_game_packs;
use pa_vision::NativeIconLibrary;
use std::{fs,path::PathBuf,time::Instant};
#[test]
fn compare(){
 let root=PathBuf::from(std::env::var("PROBE_ROOT").unwrap());
 let dir=PathBuf::from(std::env::var("PROBE_SHAPES").unwrap());
 let spec=discover_game_packs(&root,false).into_iter().find(|(s,_)|s.game_id=="hunger").unwrap().0.vision;
 let empty=NativeIconLibrary::from_spec_and_blobs(&spec,"[]","[]");
 let chunk=80*80*3;
 let data=fs::read(dir.join("base.bgr")).unwrap();
 let rows=data.chunks_exact(chunk).enumerate().map(|(i,a)|serde_json::json!({"id":i.to_string(),"t":empty.encode_patch_template(a,80,80).unwrap().0})).collect::<Vec<_>>();
 let lib=NativeIconLibrary::from_spec_and_blobs(&spec,&serde_json::to_string(&rows).unwrap(),"[]");
 println!("template counts {:?}",lib.template_counts());
 for key in ["base","corner","shift1","shift2","shift3","shift4","dark","light","novel","tint"]{
 let query=fs::read(dir.join(format!("{key}.bgr"))).unwrap();
 let (mut hit,mut err,mut uncertain,mut absent)=(0,0,0,0);
 let t=Instant::now();
 for (i,a) in query.chunks_exact(chunk).enumerate(){
 match lib.match_patch(a,80,80){
 Some(r) if r.uncertain=>uncertain+=1,
 Some(r) if r.item_id==i.to_string() && key!="novel" && key!="tint"=>hit+=1,
 Some(_)=>err+=1,
 None=>absent+=1}
 }
 println!("{key} hit {hit} wrong {err} uncertain {uncertain} none {absent} ms {:.3}",t.elapsed().as_secs_f64()*1000.);
 }
}
