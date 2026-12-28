//! Dinamica: compressore feed-forward con ginocchio, e duck comandato da un'altra traccia.
use super::{Block, Ctx};
use crate::math::{db_to_lin, flush, lin_to_db, onepole, smoothstep};
use crate::params::{Params, CTL};

pub struct Compressor {
    /// riduzione (dB, >= 0) dopo il rilascio e dopo l'attacco
    rel: f32,
    env: f32,
    ka: f32,
    kr: f32,
    primed: bool,
}

impl Compressor {
    pub fn new() -> Self {
        Compressor { rel: 0.0, env: 0.0, ka: 1.0, kr: 1.0, primed: false }
    }
    pub fn reset(&mut self) {
        self.rel = 0.0;
        self.env = 0.0;
        self.primed = false; // da spento i valori possono essere cambiati
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let [thr, ratio, att, rls, knee, makeup, ..] = p.cur;
        if p.moved || !self.primed {
            self.ka = onepole(att, 1.0, cx.sr);
            self.kr = onepole(rls, 1.0, cx.sr);
            self.primed = true;
        }
        let slope = 1.0 - 1.0 / ratio;
        let half = knee * 0.5;
        // livello stereo in dB sopra la soglia, poi curva statica: vettorizzabile
        let mut want = [0.0f32; CTL];
        for i in 0..CTL {
            let over = lin_to_db(l[i].abs().max(r[i].abs())) - thr;
            let soft = (over + half).max(0.0);
            let curved = if knee > 0.01 { soft * soft / (2.0 * knee) } else { 0.0 };
            want[i] = slope * if over >= half { over } else { curved };
        }
        let (mut rel, mut env) = (self.rel, self.env);
        for w in &mut want {
            rel = w.max(rel + self.kr * (*w - rel));
            env += self.ka * (rel - env);
            *w = env;
        }
        self.rel = flush(rel);
        self.env = flush(env);
        let (m0, dm) = (p.prev[5], (makeup - p.prev[5]) / CTL as f32);
        for i in 0..CTL {
            let g = db_to_lin(m0 + dm * (i + 1) as f32 - want[i]);
            l[i] *= g;
            r[i] *= g;
        }
    }
}

pub struct Duck {
    det: f32,
    red: f32,
    ka: f32,
    kr: f32,
    kd: f32,
    primed: bool,
}

impl Duck {
    pub fn new() -> Self {
        Duck { det: 0.0, red: 0.0, ka: 1.0, kr: 1.0, kd: 1.0, primed: false }
    }
    pub fn reset(&mut self) {
        *self = Self::new();
    }
    /// Il segnale di comando va da «niente» (-36 dBFS) a «tutto» (-12 dBFS).
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let [amount, att, rls, ..] = p.cur;
        if p.moved || !self.primed {
            (self.ka, self.kr, self.kd) = (onepole(att, 1.0, cx.sr), onepole(rls, 1.0, cx.sr), onepole(8.0, 1.0, cx.sr));
            self.primed = true;
        }
        let (ka, kr, kd) = (self.ka, self.kr, self.kd);
        let (mut det, mut red) = (self.det, self.red);
        for i in 0..CTL {
            let k = cx.key[i];
            det = k.max(det - kd * det);
            let want = if det > 0.0158 { amount * smoothstep((lin_to_db(det) + 36.0) / 24.0) } else { 0.0 };
            red += if want > red { ka } else { kr } * (want - red);
            if red > 1e-5 {
                let g = db_to_lin(-red);
                l[i] *= g;
                r[i] *= g;
            }
        }
        self.det = flush(det);
        self.red = flush(red);
    }
}
