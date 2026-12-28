//! Effetti. Tutti lavorano su blocchi di CTL campioni stereo, sul posto.
pub mod compressor;
pub mod delay;
pub mod modulation;
pub mod reverb;
pub mod saturation;
pub mod simple;
pub mod svf;

use crate::params::{Kind, Params, CTL};

pub type Block = [f32; CTL];

pub enum Fx {
    Eq(svf::Eq),
    Filter(svf::Filter),
    Compressor(compressor::Compressor),
    Saturation(saturation::Saturation),
    Reverb(reverb::Reverb),
    Delay(delay::Delay),
    Chorus(modulation::Chorus),
    Tremolo(modulation::Tremolo),
    Crush(simple::Crush),
    Width,
    Duck(compressor::Duck),
}

/// Dati di contorno per un passo di controllo.
pub struct Ctx<'a> {
    pub sr: f32,
    /// Segnale di comando (per duck), silenzio se non c'è.
    pub key: &'a Block,
}

impl Fx {
    /// `mode`: scelta testuale (tipo di filtro o di spazio), già tradotta in indice.
    pub fn new(kind: Kind, mode: u32, sr: f32) -> Fx {
        match kind {
            Kind::Eq => Fx::Eq(svf::Eq::new()),
            Kind::Filter => Fx::Filter(svf::Filter::new(mode)),
            Kind::Compressor => Fx::Compressor(compressor::Compressor::new()),
            Kind::Saturation => Fx::Saturation(saturation::Saturation::new()),
            Kind::Reverb => Fx::Reverb(reverb::Reverb::new(mode, sr)),
            Kind::Delay => Fx::Delay(delay::Delay::new(sr)),
            Kind::Chorus => Fx::Chorus(modulation::Chorus::new(sr)),
            Kind::Tremolo => Fx::Tremolo(modulation::Tremolo::new()),
            Kind::Crush => Fx::Crush(simple::Crush::new()),
            Kind::Width => Fx::Width,
            Kind::Duck => Fx::Duck(compressor::Duck::new()),
        }
    }

    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        match self {
            Fx::Eq(f) => f.process(l, r, p, cx),
            Fx::Filter(f) => f.process(l, r, p, cx),
            Fx::Compressor(f) => f.process(l, r, p, cx),
            Fx::Saturation(f) => f.process(l, r, p),
            Fx::Reverb(f) => f.process(l, r, p),
            Fx::Delay(f) => f.process(l, r, p, cx),
            Fx::Chorus(f) => f.process(l, r, p, cx),
            Fx::Tremolo(f) => f.process(l, r, p, cx),
            Fx::Crush(f) => f.process(l, r, p, cx),
            Fx::Width => simple::width(l, r, p),
            Fx::Duck(f) => f.process(l, r, p, cx),
        }
    }

    pub fn reset(&mut self) {
        match self {
            Fx::Eq(f) => f.reset(),
            Fx::Filter(f) => f.reset(),
            Fx::Compressor(f) => f.reset(),
            Fx::Saturation(f) => f.reset(),
            Fx::Reverb(f) => f.reset(),
            Fx::Delay(f) => f.reset(),
            Fx::Chorus(f) => f.reset(),
            Fx::Tremolo(f) => f.reset(),
            Fx::Crush(f) => f.reset(),
            Fx::Width => {}
            Fx::Duck(f) => f.reset(),
        }
    }

    /// La riproduzione riparte da qui: gli LFO legati al tempo si riallineano.
    pub fn locate(&mut self, seconds: f64, p: &Params) {
        if let Fx::Tremolo(f) = self {
            f.locate(seconds, p);
        }
    }

    /// Campioni di silenzio in ingresso dopo i quali un'uscita muta significa davvero «finito».
    pub fn hold(&self, p: &Params, sr: f32) -> u32 {
        match self {
            Fx::Reverb(_) => ((p.cur[2] * 0.001 + 0.35) * sr) as u32,
            Fx::Delay(_) => ((p.target(0) * 0.0021 + 0.05) * sr) as u32,
            Fx::Chorus(_) => 4800,
            _ => 512,
        }
    }
}

pub fn latency(kind: Kind) -> usize {
    if kind == Kind::Saturation { saturation::LATENCY } else { 0 }
}

/// Indice della scelta testuale di un effetto.
pub fn mode_of(kind: Kind, s: &str) -> u32 {
    match (kind, s) {
        (Kind::Filter, "hp") => 1,
        (Kind::Filter, "bp") => 2,
        (Kind::Reverb, "room") => 0,
        (Kind::Reverb, "hall") => 1,
        (Kind::Reverb, "plate") => 2,
        (Kind::Reverb, "cathedral") => 3,
        (Kind::Reverb, _) => 1,
        _ => 0,
    }
}
