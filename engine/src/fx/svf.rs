//! Filtri a variabili di stato (TPT, forma di Simper): stabili anche mentre si muovono.
use super::{Block, Ctx};
use crate::math::flush;
use crate::params::{Params, Smooth, CTL};

#[derive(Clone, Copy, Default, PartialEq)]
pub struct Coef {
    a1: f32,
    a2: f32,
    a3: f32,
    pub m0: f32,
    pub m1: f32,
    pub m2: f32,
}

fn tan_w(f: f32, sr: f32) -> f64 {
    (std::f64::consts::PI * (f as f64).min(sr as f64 * 0.49) / sr as f64).tan()
}

impl Coef {
    fn make(g: f64, k: f64, m: [f64; 3]) -> Coef {
        let a1 = 1.0 / (1.0 + g * (g + k));
        Coef {
            a1: a1 as f32,
            a2: (g * a1) as f32,
            a3: (g * g * a1) as f32,
            m0: m[0] as f32,
            m1: m[1] as f32,
            m2: m[2] as f32,
        }
    }
    pub fn bell(f: f32, q: f32, db: f32, sr: f32) -> Coef {
        let a = 10f64.powf(db as f64 / 40.0);
        let k = 1.0 / (q as f64 * a);
        Self::make(tan_w(f, sr), k, [1.0, k * (a * a - 1.0), 0.0])
    }
    pub fn low_shelf(f: f32, db: f32, sr: f32) -> Coef {
        let a = 10f64.powf(db as f64 / 40.0);
        let k = std::f64::consts::SQRT_2;
        Self::make(tan_w(f, sr) / a.sqrt(), k, [1.0, k * (a - 1.0), a * a - 1.0])
    }
    pub fn high_shelf(f: f32, db: f32, sr: f32) -> Coef {
        let a = 10f64.powf(db as f64 / 40.0);
        let k = std::f64::consts::SQRT_2;
        Self::make(tan_w(f, sr) * a.sqrt(), k, [a * a, k * (1.0 - a) * a, 1.0 - a * a])
    }
    /// Passa-basso, passa-alto e passa-banda pesati (la somma dei pesi è 1).
    pub fn multi(f: f32, q: f32, lp: f32, hp: f32, bp: f32, sr: f32) -> Coef {
        let k = 1.0 / q as f64;
        let (lp, hp, bp) = (lp as f64, hp as f64, bp as f64);
        Self::make(tan_w(f, sr), k, [hp, k * (bp - hp), lp - hp])
    }
    fn neutral(&self) -> bool {
        self.m0 == 1.0 && self.m1 == 0.0 && self.m2 == 0.0
    }
}

#[inline(always)]
fn tick(c: &Coef, v0: f32, i1: &mut f32, i2: &mut f32) -> f32 {
    let v3 = v0 - *i2;
    let v1 = c.a1 * *i1 + c.a2 * v3;
    let v2 = *i2 + c.a2 * *i1 + c.a3 * v3;
    *i1 = 2.0 * v1 - *i1;
    *i2 = 2.0 * v2 - *i2;
    c.m0 * v0 + c.m1 * v1 + c.m2 * v2
}

#[derive(Default)]
pub struct Svf {
    c: Coef,
    primed: bool,
    s: [[f32; 2]; 2],
}

impl Svf {
    pub fn reset(&mut self) {
        self.s = [[0.0; 2]; 2];
        self.primed = false;
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, t: Coef) {
        if !self.primed {
            self.c = t;
            self.primed = true;
        }
        if self.c == t {
            if t.neutral() && self.s == [[0.0; 2]; 2] {
                return;
            }
            // i due canali insieme: la ricorsione è un collo di bottiglia, il parallelismo no
            let [[mut a1, mut a2], [mut b1, mut b2]] = self.s;
            for (x, y) in l.iter_mut().zip(r.iter_mut()) {
                *x = tick(&t, *x, &mut a1, &mut a2);
                *y = tick(&t, *y, &mut b1, &mut b2);
            }
            self.s = [[flush(a1), flush(a2)], [flush(b1), flush(b2)]];
            return;
        }
        let (a, d) = (self.c, 1.0 / CTL as f32);
        for (ch, x) in [l, r].into_iter().enumerate() {
            let (mut i1, mut i2) = (self.s[ch][0], self.s[ch][1]);
            for (n, v) in x.iter_mut().enumerate() {
                let w = (n + 1) as f32 * d;
                let m = |p: f32, q: f32| p + (q - p) * w;
                let (a1, a2, a3) = (m(a.a1, t.a1), m(a.a2, t.a2), m(a.a3, t.a3));
                let v0 = *v;
                let v3 = v0 - i2;
                let v1 = a1 * i1 + a2 * v3;
                let v2 = i2 + a2 * i1 + a3 * v3;
                i1 = 2.0 * v1 - i1;
                i2 = 2.0 * v2 - i2;
                *v = m(a.m0, t.m0) * v0 + m(a.m1, t.m1) * v1 + m(a.m2, t.m2) * v2;
            }
            self.s[ch] = [flush(i1), flush(i2)];
        }
        self.c = t;
    }
}

pub struct Eq {
    f: [Svf; 3],
    c: [Coef; 3],
}
impl Eq {
    pub fn new() -> Eq {
        Eq { f: Default::default(), c: [Coef::default(); 3] }
    }
    pub fn reset(&mut self) {
        self.f.iter_mut().for_each(Svf::reset);
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        if p.moved || !self.f[0].primed {
            let v = &p.cur;
            self.c = [
                Coef::low_shelf(v[1], v[0], cx.sr),
                Coef::bell(v[3], v[4], v[2], cx.sr),
                Coef::high_shelf(v[6], v[5], cx.sr),
            ];
        }
        for i in 0..3 {
            self.f[i].process(l, r, self.c[i]);
        }
    }
}

pub struct Filter {
    f: Svf,
    c: Coef,
    w: [Smooth; 3],
}
impl Filter {
    pub fn new(mode: u32) -> Filter {
        Filter { f: Svf::default(), c: Coef::default(), w: std::array::from_fn(|i| Smooth::new((i as u32 == mode) as u8 as f32)) }
    }
    pub fn set_mode(&mut self, mode: u32) {
        for (i, w) in self.w.iter_mut().enumerate() {
            w.t = (i as u32 == mode) as u8 as f32;
        }
    }
    pub fn reset(&mut self) {
        self.f.reset();
        self.w.iter_mut().for_each(Smooth::snap);
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let mut moved = p.moved || !self.f.primed;
        for w in &mut self.w {
            moved |= w.step(0.12, 1e-6);
        }
        if moved {
            self.c = Coef::multi(p.cur[0], p.cur[1], self.w[0].v, self.w[1].v, self.w[2].v, cx.sr);
        }
        self.f.process(l, r, self.c);
    }
}
