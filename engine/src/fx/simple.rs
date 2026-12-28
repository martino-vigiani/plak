//! Effetti brevi: riduzione di bit e ampiezza stereo.
use super::{Block, Ctx};
use crate::math::exp2;
use crate::params::{Params, CTL};

pub struct Crush {
    phase: f32,
    held: [f32; 2],
}
impl Crush {
    pub fn new() -> Self {
        Crush { phase: 1.0, held: [0.0; 2] }
    }
    pub fn reset(&mut self) {
        *self = Self::new();
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let step = (p.cur[1] / cx.sr).min(1.0);
        let q = exp2(p.cur[0] - 1.0);
        let iq = 1.0 / q;
        let (m0, dm) = (p.prev[2], (p.cur[2] - p.prev[2]) / CTL as f32);
        for i in 0..CTL {
            self.phase += step;
            if self.phase >= 1.0 {
                self.phase -= 1.0;
                self.held = [(l[i] * q).round() * iq, (r[i] * q).round() * iq];
            }
            let m = m0 + dm * (i + 1) as f32;
            l[i] += m * (self.held[0] - l[i]);
            r[i] += m * (self.held[1] - r[i]);
        }
    }
}

pub fn width(l: &mut Block, r: &mut Block, p: &Params) {
    if p.cur[0] == 1.0 && p.prev[0] == 1.0 {
        return;
    }
    let d = (p.cur[0] - p.prev[0]) / CTL as f32;
    for i in 0..CTL {
        let w = p.prev[0] + d * (i + 1) as f32;
        let (m, s) = (0.5 * (l[i] + r[i]), 0.5 * (l[i] - r[i]) * w);
        l[i] = m + s;
        r[i] = m - s;
    }
}
