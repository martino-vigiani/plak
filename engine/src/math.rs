//! Matematica condivisa. Approssimazioni proprie nel percorso audio: stessi bit su wasm e nativo, e vettorizzabili.
use std::f64::consts::PI;

#[inline(always)]
pub fn exp2(x: f32) -> f32 {
    let x = x.clamp(-120.0, 120.0);
    let i = (x + 0.5).floor();
    let f = x - i; // [-0.5, 0.5]
    let p = 1.0
        + f * (0.693_147_2
            + f * (0.240_226_5 + f * (0.055_504_1 + f * (0.009_618_13 + f * (0.001_333_36 + f * 0.000_154_69)))));
    f32::from_bits(((i as i32 + 127) << 23) as u32) * p
}

/// log2 per x > 0.
#[inline(always)]
pub fn log2(x: f32) -> f32 {
    let bits = x.max(1e-30).to_bits() as i32;
    // mantissa portata in [~0.707, ~1.414)
    let e = (bits - 0x3f35_04f3) >> 23;
    let m = f32::from_bits((bits - (e << 23)) as u32);
    let t = (m - 1.0) / (m + 1.0);
    let t2 = t * t;
    e as f32 + t * (2.885_390_1 + t2 * (0.961_796_7 + t2 * (0.577_078 + t2 * 0.412_198_6)))
}

#[inline(always)]
pub fn db_to_lin(db: f32) -> f32 {
    exp2(db * 0.166_096_4)
}

#[inline(always)]
pub fn lin_to_db(x: f32) -> f32 {
    log2(x) * 6.020_599_9
}

/// Gain di un fader: sotto -100 dB è silenzio.
#[inline]
pub fn fader(db: f32) -> f32 {
    if db <= -100.0 { 0.0 } else { db_to_lin(db) }
}

/// sin(2π x) per x in [0, 1).
#[inline(always)]
pub fn sin_turn(x: f32) -> f32 {
    // piega in [-0.25, 0.25]
    let mut t = x - 0.5;
    if t > 0.25 {
        t = 0.5 - t;
    } else if t < -0.25 {
        t = -0.5 - t;
    }
    let a = t * std::f32::consts::TAU;
    let a2 = a * a;
    -a * (1.0 + a2 * (-0.166_666_67 + a2 * (0.008_333_33 + a2 * (-0.000_198_41 + a2 * 2.755_7e-6))))
}

/// sin(π/2 x) per x in [0, 1]: dissolvenza a potenza costante.
#[inline(always)]
pub fn sin_quarter(x: f32) -> f32 {
    let a = x * std::f32::consts::FRAC_PI_2;
    let a2 = a * a;
    a * (1.0 + a2 * (-0.166_666_67 + a2 * (0.008_333_33 + a2 * (-0.000_198_41 + a2 * 2.755_7e-6))))
}

#[inline(always)]
pub fn smoothstep(x: f32) -> f32 {
    let x = x.clamp(0.0, 1.0);
    x * x * (3.0 - 2.0 * x)
}

/// Tangente iperbolica razionale: liscia, limitata a ±1, vettorizzabile.
#[inline(always)]
pub fn soft(x: f32) -> f32 {
    let x = x.clamp(-3.0, 3.0);
    let x2 = x * x;
    x * (27.0 + x2) / (27.0 + 9.0 * x2)
}

#[inline(always)]
pub fn flush(x: f32) -> f32 {
    if x.abs() < 1e-20 { 0.0 } else { x }
}

/// Coefficiente di un filtro a un polo con costante di tempo `ms`, aggiornato ogni `step` campioni.
pub fn onepole(ms: f32, step: f32, sr: f32) -> f32 {
    if ms <= 0.0 { 1.0 } else { (1.0 - (-(step as f64) / (ms as f64 * 0.001 * sr as f64)).exp()) as f32 }
}

fn bessel_i0(x: f64) -> f64 {
    let (mut s, mut t, mut k) = (1.0, 1.0, 1.0);
    while t > 1e-14 * s {
        t *= (x / (2.0 * k)) * (x / (2.0 * k));
        s += t;
        k += 1.0;
    }
    s
}

pub fn kaiser(pos: f64, beta: f64) -> f64 {
    // pos in [-1, 1]
    if pos.abs() > 1.0 { 0.0 } else { bessel_i0(beta * (1.0 - pos * pos).sqrt()) / bessel_i0(beta) }
}

pub fn sinc(x: f64) -> f64 {
    if x.abs() < 1e-12 { 1.0 } else { (PI * x).sin() / (PI * x) }
}

/// Identificativo a 53 bit (cyrb53) di una stringa: esatto anche come numero JS.
pub fn id53(s: &[u8]) -> u64 {
    let (mut a, mut b) = (0xdead_beefu32, 0x41c6_ce57u32);
    for &c in s {
        a = (a ^ c as u32).wrapping_mul(2_654_435_761);
        b = (b ^ c as u32).wrapping_mul(1_597_334_677);
    }
    a = (a ^ (a >> 16)).wrapping_mul(2_246_822_507);
    a ^= (b ^ (b >> 13)).wrapping_mul(3_266_489_909);
    b = (b ^ (b >> 16)).wrapping_mul(2_246_822_507);
    b ^= (a ^ (a >> 13)).wrapping_mul(3_266_489_909);
    ((b as u64 & 0x1f_ffff) << 32) | a as u64
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn approssimazioni() {
        for i in 0..4000 {
            let x = -20.0 + i as f32 * 0.01;
            assert!((exp2(x) as f64 / (x as f64).exp2() - 1.0).abs() < 5e-7, "exp2 {x}: {}", exp2(x) as f64 / (x as f64).exp2() - 1.0);
            let y = (x as f64).exp2() as f32;
            assert!((log2(y) - x).abs() < 3e-6 * (1.0 + x.abs()), "log2 {y}");
            let t = i as f32 / 4000.0;
            assert!((sin_turn(t) as f64 - (t as f64 * 2.0 * PI).sin()).abs() < 1e-5, "sin {t}");
            assert!((sin_quarter(t) as f64 - (t as f64 * PI / 2.0).sin()).abs() < 1e-5);
        }
        assert_eq!(db_to_lin(0.0), 1.0);
    }
}
