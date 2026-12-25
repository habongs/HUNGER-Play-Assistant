#![allow(dead_code)]
#[path="../canvas.rs"] mod canvas;
use canvas::{NativeCanvas,Rgba};
use std::{time::Instant,hint::black_box};
fn make(w:usize,h:usize,offset:i32,deg:f32,mode:&str,seed:u32)->Vec<u8>{
    let mut strip=vec![29;w*h*3];
    if mode=="flat"{return strip}
    let line=(76-offset) as usize;
    for x in 0..w{strip[3*(line*w+x)..3*(line*w+x+1)].fill(239);}
    let tw=(w as f32/2.).round() as usize;
    let mut can=NativeCanvas::new(tw as i32,24);
    if mode=="labels"{
        for (k,t) in CARDINALS_KO.iter().enumerate(){
            let delta=(45.*k as f32-deg+180.).rem_euclid(360.)-180.;
            let gx=(tw as f32*0.5+delta*FULL_360_CANON/360.).round() as i32;
            let fs=if t.chars().count()==1{13}else{11};
            let (ww,hh)=NativeCanvas::measure_text(t,fs,true);
            can.draw_text_synced(gx-14+((28-ww)/2).max(1),2+((20-hh)/2).max(1),t,fs,true,Rgba::new(255,255,255,255));
        }
    }
    let mut z=seed;
    for y in 0..38{
        for x in 0..w{
            z=z.wrapping_mul(1664525).wrapping_add(1013904223);
            let src=(x*tw/w+(y*24/38)*tw)*4+3;
            let alpha=can.bgra[src] as u32;
            let value=25+(alpha*170)/255+(z>>27);
            let i=((y+line-38)*w+x)*3;
            strip[i..i+3].fill(value as u8);
        }
    }
    strip
}
fn main(){
    let (w,h,off)=(883usize,86usize,13);
    let detector=CompassPanoramaDetector::new();
    println!("case,method,n,median_us,p95_us,p99_us,readings_per_96,different_per_96");
    for mode in ["labels","texture","flat"]{
        let images:Vec<_>=(0..96).map(|i|make(w,h,off,3.75*i as f32,mode,i*17+1)).collect();
        let run=|k:usize,i:usize|{
            let prev=if i%3==0{None}else{Some((3.75*i as f32-7.0).rem_euclid(360.))};
            let pic=black_box(&images[i]);
            let read=match k{
                0=>detector.detect_heading(pic,w,h,1920,1080,off,prev),
                1=>detector.fast(pic,w,h,1920,1080,off,prev),
                _=>detector.packed(pic,w,h,1920,1080,off,prev)
            };
            read.map(|r|(r.heading_deg.to_bits(),r.confidence.to_bits(),r.cardinal_ko,r.baseline_y,r.px_per_deg.to_bits()))
        };
        let mut n=0;let mut diff=[0;3];
        for i in 0..96 {let orig=run(0,i);if orig.is_some(){n+=1;}for k in 1..3{if run(k,i)!=orig{diff[k]+=1;}}}
        let mut times:[Vec<u128>;3]=Default::default();
        for order in [[0,1,2],[2,1,0],[1,0,2],[2,0,1],[0,2,1],[1,2,0]]{
            for k in order{
                for i in 0..96{let start=Instant::now();let _=black_box(run(k,i));let ns=start.elapsed().as_nanos();times[k].push(ns);}
            }
        }
        for (k,t) in times.iter_mut().enumerate(){
            t.sort_unstable();let nt=t.len();let q=|j:usize|t[(nt*j-1)/100] as f64/1000.;
            println!("{},{},{},{:.3},{:.3},{:.3},{},{}",mode,["base","range","range_pack8"][k],nt,q(50),q(95),q(99),n,diff[k]);
        }
    }
}

