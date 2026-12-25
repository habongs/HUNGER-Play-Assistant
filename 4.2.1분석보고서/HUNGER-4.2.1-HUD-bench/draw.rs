#![allow(dead_code)]
mod canvas;
use canvas::{NativeCanvas,Rgba};
use std::{time::Instant,hint::black_box,collections::HashMap};
type Mark=(String,f32,i32,String);
struct Mask{w:i32,h:i32,px:Vec<(i32,i32,u8)>}
#[derive(Default)]
struct Cache{glyphs:HashMap<(String,i32,bool),Mask>}
impl Cache{
    fn get(&mut self,t:&str,font:i32,bold:bool)->&Mask{
        self.glyphs.entry((t.to_string(),font,bold)).or_insert_with(||{
            let (w,h)=NativeCanvas::measure_text(t,font,bold);
            let mut img=NativeCanvas::new(w+4,h+4);
            img.draw_text_synced(1,1,t,font,bold,Rgba::new(255,255,255,255));
            let mut px=Vec::new();
            for y in 0..img.height {for x in 0..img.width {
                let a=img.bgra[((y*img.width+x)*4+3) as usize];
                if a>0 {px.push((x-1,y-1,a));}
            }}
            assert!(!px.is_empty());
            Mask{w,h,px}
        })
    }
    fn measure(&mut self,t:&str,font:i32,bold:bool)->(i32,i32){
        let a=self.get(t,font,bold);(a.w,a.h)
    }
    fn draw(&mut self,cv:&mut NativeCanvas,x:i32,y:i32,t:&str,font:i32,bold:bool,col:Rgba){
        for &(dx,dy,a) in &self.get(t,font,bold).px {cv.blend_pixel(x+dx,y+dy,col,a);}
    }
}
fn main(){
    let (w,h)=(883,44);
    println!("case,method,n,median_us,p95_us,p99_us,warm_glyphs,changed_pixels_frames_per_360,nonempty_per_360,baseline_diff_synced_per_360,cached_diff_synced_per_360");
    for (name,count,angle,amp) in [("static_5",5,0.,0.),("turn_0",0,0.,90.),("turn_1",1,0.,15.),("turn_5",5,0.,15.),("away_5",5,180.,15.)] {
        let markers:Vec<Mark>=(0..count).map(|i| {
            (["출구","광장","상인","의뢰","거점"][i].to_string(),(i as f32 - (count/2) as f32)*26.,120+22*i as i32,"#38BDF8".to_string())
        }).collect();
        let heads:Vec<f32>=(0..360).map(|i|(angle+amp*((i as f32)*std::f32::consts::TAU/180.).sin()).rem_euclid(360.0)).collect();
        let mut cache=Cache::default();
        let mut tmp=NativeCanvas::new(w,h);
        let mut prev=Vec::new();
        let (mut changes,mut nonempty,mut bad,mut misses)=(0,0,0,0);
        for &d in &heads {
            let a=baseline(&markers,d,1.,w,h);
            let b=synced(&markers,d,1.,w,h);
            cached(&markers,d,1.,w,&mut tmp,&mut cache);
            if prev!=b.bgra {changes+=1;}
            if b.bgra.iter().any(|&x|x>0){nonempty+=1;}
            if tmp.bgra!=b.bgra {bad+=1;}
            if a.bgra!=b.bgra {misses+=1;}
            prev=b.bgra;
        }
        let mut times:[Vec<u128>;3]=Default::default();
        for turn in 0..6 {
            let order=[[0,1,2],[2,1,0],[1,0,2],[2,0,1],[0,2,1],[1,2,0]][turn];
            for k in order {
                for &d in &heads {
                    let d=black_box(d);
                    let start=Instant::now();
                    match k{
                        0=>{drop(black_box(baseline(&markers,d,1.,w,h)));},
                        1=>{drop(black_box(synced(&markers,d,1.,w,h)));},
                        _=>{cached(&markers,d,1.,w,&mut tmp,&mut cache);black_box(&tmp.bgra);}
                    };
                    let ns=start.elapsed().as_nanos();
                    times[k].push(ns);
                }
            }
        }
        for (i,t) in times.iter_mut().enumerate(){
            t.sort_unstable();let n=t.len();let q=|j:usize|t[(n*j-1)/100] as f64/1000.;
            println!("{},{},{},{:.3},{:.3},{:.3},{},{},{},{},{}",name,["baseline","gdi_flush","warm_mask_reuse"][i],n,q(50),q(95),q(99),cache.glyphs.len(),changes,nonempty,misses,bad);
        }
    }
}
