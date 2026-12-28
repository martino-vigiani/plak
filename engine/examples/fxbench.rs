//! Costo di un effetto: `cargo run --release --example fxbench`. % di un core a 48 kHz.
use plak_engine::fx::{Ctx, Fx};
use plak_engine::params::{Params, CTL, KINDS};

fn main() {
    let blocks = 48_000 * 10 / CTL;
    for (name, kind) in KINDS {
        let (mut f, mut p) = (Fx::new(kind, 3, 48_000.0), Params::new(kind, 48_000.0));
        let (key, mut s, mut acc) = ([0.3; CTL], 1u32, 0.0f32);
        let mut spent = std::time::Duration::ZERO;
        for _ in 0..blocks {
            let mut x = [[0.0f32; CTL]; 2];
            for v in x.iter_mut().flatten() {
                s = s.wrapping_mul(1664525).wrapping_add(1013904223);
                *v = (s >> 8) as f32 / (1 << 24) as f32 - 0.5;
            }
            let [l, r] = &mut x;
            let t = std::time::Instant::now();
            p.step();
            f.process(l, r, &p, &Ctx { sr: 48_000.0, key: &key });
            spent += t.elapsed();
            acc += l[3];
        }
        println!("{name:11} {:.3}%  ({acc:.0})", spent.as_secs_f64() * 10.0);
    }
}
