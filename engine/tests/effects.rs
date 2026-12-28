mod common;
use common::*;
use std::f64::consts::TAU;

fn through(asset: Pcm, effects: &str, frames: usize) -> Pcm {
    let secs = asset.len() as f64 / SR;
    let mut b = Bench::new(vec![("a", asset)]);
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, secs, ""), &format!(r#","effects":[{effects}]"#))]));
    b.exact(0, frames)
}

/// Biquad RBJ calcolati a parte, in doppia precisione.
fn rbj(kind: &str, f0: f64, q: f64, gain: f64, f: f64) -> f64 {
    let a = 10f64.powf(gain / 40.0);
    let w = TAU * f0 / SR;
    let (s, c) = w.sin_cos();
    let al = s / (2.0 * q);
    let r = 2.0 * a.sqrt() * al;
    let (b, d) = match kind {
        "bell" => ([1.0 + al * a, -2.0 * c, 1.0 - al * a], [1.0 + al / a, -2.0 * c, 1.0 - al / a]),
        "low" => (
            [a * ((a + 1.0) - (a - 1.0) * c + r), 2.0 * a * ((a - 1.0) - (a + 1.0) * c), a * ((a + 1.0) - (a - 1.0) * c - r)],
            [(a + 1.0) + (a - 1.0) * c + r, -2.0 * ((a - 1.0) + (a + 1.0) * c), (a + 1.0) + (a - 1.0) * c - r],
        ),
        "high" => (
            [a * ((a + 1.0) + (a - 1.0) * c + r), -2.0 * a * ((a - 1.0) + (a + 1.0) * c), a * ((a + 1.0) + (a - 1.0) * c - r)],
            [(a + 1.0) - (a - 1.0) * c + r, 2.0 * ((a - 1.0) - (a + 1.0) * c), (a + 1.0) - (a - 1.0) * c - r],
        ),
        "lp" => ([(1.0 - c) / 2.0, 1.0 - c, (1.0 - c) / 2.0], [1.0 + al, -2.0 * c, 1.0 - al]),
        "hp" => ([(1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0], [1.0 + al, -2.0 * c, 1.0 - al]),
        _ => ([al, 0.0, -al], [1.0 + al, -2.0 * c, 1.0 - al]),
    };
    let z = |p: [f64; 3]| {
        let t = TAU * f / SR;
        let re = p[0] + p[1] * t.cos() + p[2] * (2.0 * t).cos();
        let im = -p[1] * t.sin() - p[2] * (2.0 * t).sin();
        (re * re + im * im).sqrt()
    };
    db(z(b) / z(d))
}

const FREQS: [f64; 12] = [30.0, 60.0, 100.0, 200.0, 450.0, 1000.0, 2000.0, 3500.0, 6000.0, 8000.0, 12000.0, 17000.0];

#[test]
fn eq_e_filtri_entro_due_decimi() {
    let q = std::f64::consts::FRAC_1_SQRT_2;
    let mut worst = 0.0f64;
    for (lo, mid, hi) in [(6.0, -9.0, 4.0), (-12.0, 12.0, -6.0), (0.0, 0.0, 9.0)] {
        let ir = through(impulse(1.5), &fx("e", "eq", &format!(r#""lowGain":{lo},"lowFreq":120,"midGain":{mid},"midFreq":900,"midQ":1.4,"highGain":{hi},"highFreq":7000"#)), 60000);
        for f in FREQS {
            let want = rbj("low", 120.0, q, lo, f) + rbj("bell", 900.0, 1.4, mid, f) + rbj("high", 7000.0, q, hi, f);
            worst = worst.max((db(response(&ir, f)) - want).abs());
        }
    }
    for mode in ["lp", "hp", "bp"] {
        let ir = through(impulse(1.5), &fx("e", "filter", &format!(r#""mode":"{mode}","freq":1500,"q":2.5"#)), 60000);
        for f in FREQS {
            worst = worst.max((db(response(&ir, f)) - rbj(mode, 1500.0, 2.5, 0.0, f)).abs());
        }
    }
    println!("scarto massimo EQ/filtri: {worst:.4} dB");
    assert!(worst < 0.2);
}

#[test]
fn compressore_a_regime() {
    for (inp, want) in [(-40.0, -40.0), (-18.0, -18.0 - 0.5), (-6.0, -14.0)] {
        // soglia -18, 3:1, ginocchio 6 dB: a -18 dB riduce 0,5 dB; a -6 dB esce a -14
        let amp = 10f64.powf(inp / 20.0) as f32;
        let o = through(vec![[amp; 2]; 96000], &fx("c", "compressor", ""), 90000);
        let got = db(o[80000][0] as f64);
        assert!((got - want).abs() < 0.05, "{inp} -> {got} invece di {want}");
    }
    // tempo d'attacco: 10 ms = 63%
    let mut a = vec![[0.001f32; 2]; 24000];
    a.extend(vec![[0.5012; 2]; 48000]);
    let o = through(a, &fx("c", "compressor", r#""kneeDb":0"#), 70000);
    let gr = |i: usize| -6.0 - db(o[i][0] as f64);
    let frac = gr(24000 + 480) / gr(60000);
    assert!((frac - 0.632).abs() < 0.03, "attacco {frac}");
}

#[test]
fn saturazione_senza_alias_e_allineata() {
    // 7 kHz spinto: la terza armonica (21k) è lecita, la quinta (35k -> alias 13k) no
    let o = through(sine(7000.0, 0.5, 2.0), &fx("s", "saturation", r#""drive":0.9"#), 90000);
    let x = &o[9600..86400];
    let (f1, alias) = (tone(x, 0, 7000.0), tone(x, 0, 13000.0).max(tone(x, 0, 1000.0)));
    println!("alias saturazione: {:.1} dB", db(alias / f1));
    assert!(db(alias / f1) < -70.0);
    // con mix 0 resta identica: il ritardo interno è compensato
    let a = noise(4, 0.4, 1.0);
    let o = through(a.clone(), &fx("s", "saturation", r#""mix":0"#), 40000);
    assert!(o[64..].iter().zip(&a[64..]).all(|(x, y)| x == y));
    // a drive basso è quasi lineare e in fase con l'originale
    let o = through(a.clone(), &fx("s", "saturation", r#""drive":0"#), 40000);
    let d: Pcm = o.iter().zip(&a).map(|(x, y)| [x[0] - y[0], 0.0]).collect();
    println!("saturazione a zero, residuo: {:.1} dB", db(rms(&d[2000..], 0) / rms(&a, 0)));
}

fn band(x: &[[f32; 2]], f: f64) -> Vec<f64> {
    // passa-banda largo un'ottava
    let (s, c) = (TAU * f / SR).sin_cos();
    let al = s / (2.0 * 1.414);
    let mut st = [0.0f64; 4];
    x.iter()
        .map(|v| {
            let x = v[0] as f64;
            let y = (al * x - al * st[1] + 2.0 * c * st[2] - (1.0 - al) * st[3]) / (1.0 + al);
            st = [x, st[0], y, st[2]];
            y
        })
        .collect()
}
/// RT60 da integrazione inversa (T30).
fn rt60(y: &[f64]) -> f64 {
    let mut e: Vec<f64> = y.iter().rev().scan(0.0, |s, v| { *s += v * v; Some(*s) }).collect();
    e.reverse();
    let t = |d: f64| e.iter().position(|v| 10.0 * (v / e[0]).log10() < d).unwrap() as f64 / SR;
    2.0 * (t(-35.0) - t(-5.0))
}

#[test]
fn riverbero() {
    let mut bad = false;
    for (space, decay) in [("room", 0.5), ("hall", 2.2), ("plate", 1.8), ("cathedral", 6.5), ("cathedral", 9.0)] {
        let secs = decay * 1.6 + 1.0;
        let ir = through(impulse(secs), &fx("r", "reverb", &format!(r#""space":"{space}","decay":{decay},"mix":1,"damping":0.4"#)), (secs * SR) as usize - 200);
        assert!(ir.iter().flatten().all(|v| v.is_finite()));
        let mid = rt60(&band(&ir, 500.0));
        let (lo, hi) = (rt60(&band(&ir, 125.0)), rt60(&band(&ir, 4000.0)));
        println!("{space:9} chiesto {decay} s: 500 Hz {mid:.2} s, 125 Hz {lo:.2}, 4 kHz {hi:.2}; energia {:.2} dB", db(ir.iter().map(|f| (f[0] as f64).powi(2)).sum::<f64>().sqrt()));
        assert!((mid / decay - 1.0).abs() < 0.12, "{space}: {mid}");
        assert!(hi < mid);
        // coda: densa (distribuzione gaussiana) e senza periodicità metallica
        let a = ((decay * 0.25 + 0.15) * SR) as usize;
        let w: Vec<f64> = whiten(&ir[a..a + 24000]);
        let m2 = w.iter().map(|v| v * v).sum::<f64>() / w.len() as f64;
        let k = w.iter().map(|v| v.powi(4)).sum::<f64>() / w.len() as f64 / (m2 * m2);
        let ac = (48..6000).map(|l| (w.iter().zip(&w[l..]).map(|(a, b)| a * b).sum::<f64>() / (w.len() - l) as f64 / m2).abs()).fold(0.0, f64::max);
        println!("          curtosi {k:.2} (3 = rumore), autocorrelazione massima {ac:.3}");
        bad |= k > 4.0 || ac > if space == "room" { 0.4 } else { 0.25 };
        // mono: L+R non si cancella
        let (l, r) = (rms(&ir, 0), rms(&ir, 1));
        let mono: Pcm = ir.iter().map(|f| [0.5 * (f[0] + f[1]); 2]).collect();
        let loss = db(rms(&mono, 0) / ((l * l + r * r) / 2.0).sqrt());
        println!("          mono {loss:.2} dB, sbilanciamento {:.2} dB", db(l / r));
        assert!(loss > -4.5 && db(l / r).abs() < 1.5);
    }
    assert!(!bad, "coda metallica");
}
/// Toglie inviluppo e colore: divide per l'RMS locale dopo una differenza prima.
fn whiten(x: &[[f32; 2]]) -> Vec<f64> {
    let d: Vec<f64> = x.windows(2).map(|w| (w[1][0] - 0.9 * w[0][0]) as f64).collect();
    let n = 1200;
    (0..d.len()).map(|i| { let a = i.saturating_sub(n / 2).min(d.len() - n); d[i] / (d[a..a + n].iter().map(|v| v * v).sum::<f64>() / n as f64).sqrt() }).collect()
}

#[test]
fn riverbero_accordo_d_organo() {
    // nota tenuta: livello stabile (niente battimenti forti) e rilascio lungo
    let mut a = vec![[0.0f32; 2]; 14 * 48000];
    for (k, f) in [65.4, 130.8, 196.0, 261.6, 329.6, 523.3].iter().enumerate() {
        for (i, v) in a[..6 * 48000].iter_mut().enumerate() {
            let s = 0.12 * (TAU * f * i as f64 / SR + k as f64).sin() as f32;
            v[0] += s;
            v[1] += s;
        }
    }
    let o = through(a.clone(), &fx("r", "reverb", r#""space":"cathedral","decay":6.5,"mix":1"#), 13 * 48000);
    let lv: Vec<f64> = (0..8).map(|i| db(rms(&o[(4 * 4 + i) * 12000..(4 * 4 + i + 1) * 12000], 0))).collect();
    let spread = lv.iter().cloned().fold(f64::MIN, f64::max) - lv.iter().cloned().fold(f64::MAX, f64::min);
    let dry = db(rms(&a[4 * 48000..6 * 48000], 0));
    let after = db(rms(&o[8 * 48000..8 * 48000 + 12000], 0));
    println!("organo: diretto {dry:.1} dB, coda a regime {:.1} dB, oscillazione {spread:.1} dB, 2 s dopo il rilascio {after:.1} dB", lv[0]);
    assert!(spread < 4.0 && (lv[0] - dry).abs() < 6.0 && after > lv[0] - 28.0 && after < lv[0] - 10.0);
}

#[test]
fn eco_e_pingpong() {
    let o = through(impulse(2.0), &fx("d", "delay", r#""timeMs":250,"feedback":0.5,"mix":0.5,"pingpong":1"#), 90000);
    let e = |ch: usize, k: usize| (o[k * 12000 - 5..k * 12000 + 200].iter().map(|f| (f[ch] as f64).powi(2)).sum::<f64>()).sqrt();
    assert!(e(0, 1) > 0.3 && e(1, 1) < 1e-6 && e(1, 2) > 0.1 && e(0, 2) < 1e-6 && e(0, 3) > 0.03, "{} {} {} {}", e(0, 1), e(1, 1), e(1, 2), e(0, 3));
}

#[test]
fn duck_e_cicli() {
    let assets = || vec![("k", { let mut v = vec![[0.0f32; 2]; 96000]; for i in 24000..48000 { v[i] = [0.5; 2]; } v }), ("a", sine(1000.0, 0.5, 2.0))];
    // la sorgente sta DOPO nell'elenco: l'ordine di calcolo deve sistemarla
    let t = [
        track("bass", &clip("c", "a", 0.0, 0.0, 2.0, ""), &format!(r#","effects":[{}]"#, fx("d", "duck", r#""source":"kick","amountDb":12"#))),
        track("kick", &clip("e", "k", 0.0, 0.0, 2.0, ""), &format!(r#","gainDb":-120,"effects":[{}]"#, fx("d2", "duck", r#""source":"bass","amountDb":0"#))),
    ];
    let mut b = Bench::new(assets());
    b.load(&project(&t));
    let o = b.exact(0, 90000);
    let at = |s: usize| db(tone(&o[s..s + 4800], 0, 1000.0) / 0.5);
    println!("duck: prima {:.2}, durante {:.2}, dopo {:.2}", at(12000), at(40000), at(80000));
    assert!(at(12000).abs() < 0.05 && (at(40000) + 12.0).abs() < 0.1 && at(80000).abs() < 0.4);
}

#[test]
fn tutti_gli_effetti_reggono_il_peggio() {
    // valori estremi, segnale forte, poi silenzio: mai NaN, mai esplosioni
    let mut a = noise(9, 1.0, 1.0);
    a.extend(vec![[0.0; 2]; 48000]);
    a[100] = [f32::NAN, f32::INFINITY];
    let lists = [
        fx("a", "eq", r#""lowGain":24,"midGain":24,"midQ":20,"highGain":24,"highFreq":20000"#),
        fx("a", "filter", r#""mode":"bp","freq":21000,"q":20"#),
        fx("a", "compressor", r#""attackMs":0,"ratio":1000,"threshold":-80,"kneeDb":0"#),
        fx("a", "saturation", r#""drive":1"#),
        fx("a", "reverb", r#""space":"room","decay":30,"damping":0,"predelayMs":300"#),
        fx("a", "delay", r#""timeMs":0,"feedback":2"#),
        fx("a", "chorus", r#""rate":10,"depth":1,"mix":1"#),
        fx("a", "tremolo", r#""rate":40,"depth":1"#),
        fx("a", "crush", r#""bits":1,"rateHz":1"#),
        fx("a", "width", r#""width":9"#),
        fx("a", "duck", r#""source":"nessuno""#),
    ];
    for l in lists {
        let o = through(a.clone(), &l, 90000);
        assert!(o.iter().flatten().all(|v| v.is_finite() && v.abs() < 60.0), "{l}: {}", peak(&o));
    }
}
