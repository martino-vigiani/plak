mod common;
use common::*;

fn uguali(a: &[[f32; 2]], b: &[[f32; 2]]) {
    assert_eq!(a.len(), b.len());
    if let Some(i) = (0..a.len()).find(|&i| a[i] != b[i]) {
        panic!("diverso dal frame {i}: {:?} invece di {:?}", a[i], b[i]);
    }
}

fn level(track_extra: &str) -> (f64, f64) {
    let mut a = sine(1000.0, 0.5, 2.0);
    a.iter_mut().for_each(|f| f[1] = 0.0); // solo a sinistra
    let mut b = Bench::new(vec![("a", a)]);
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 2.0, ""), track_extra)]));
    let o = b.exact(0, 48000);
    (tone(&o[4800..43200], 0, 1000.0) / 0.5, tone(&o[4800..43200], 1, 1000.0) / 0.5)
}

#[test]
fn guadagni() {
    for g in [-60.0, -12.0, -6.0, 0.0, 3.5] {
        let (l, r) = level(&format!(r#","gainDb":{g}"#));
        assert!((db(l) - g).abs() < 0.01, "{g} dB -> {}", db(l));
        assert!(r < 1e-6);
    }
}

#[test]
fn pan_come_stereo_panner() {
    // riferimento: StereoPannerNode con ingresso stereo, solo canale sinistro acceso
    for p in [-1.0f64, -0.5, 0.0, 0.25, 0.7, 1.0] {
        let (l, r) = level(&format!(r#","pan":{p}"#));
        let (wl, wr) = if p <= 0.0 { (1.0, 0.0) } else { ((p * std::f64::consts::FRAC_PI_2).cos(), (p * std::f64::consts::FRAC_PI_2).sin()) };
        assert!((l - wl).abs() < 1e-3 && (r - wr).abs() < 1e-3, "pan {p}: {l} {r} invece di {wl} {wr}");
    }
}

#[test]
fn senza_effetti_e_bit_exact() {
    let a = noise(1, 0.9, 1.5);
    let mut b = Bench::new(vec![("a", a.clone())]);
    b.load(&project(&[track("t", &clip("c", "a", 0.25, 0.0, 1.5, ""), "")]));
    let o = b.exact(0, 72000);
    uguali(&o[12000..], &a[..60000]);
    assert!(o[..12000].iter().all(|f| *f == [0.0; 2]));
}

#[test]
fn clip_divise_restano_continue() {
    let a = noise(2, 0.5, 2.0);
    let mut b = Bench::new(vec![("a", a.clone())]);
    let c = [clip("c1", "a", 0.0, 0.0, 0.7, ""), clip("c2", "a", 0.7, 0.7, 0.6333, ""), clip("c3", "a", 1.3333, 1.3333, 0.6667, "")].join(",");
    b.load(&project(&[track("t", &c, "")]));
    let o = b.exact(0, 90000);
    uguali(&o, &a[..90000]);
}

#[test]
fn somma_degli_stem() {
    let names = ["a", "b", "c", "d"];
    let assets = || names.iter().enumerate().map(|(i, n)| (*n, noise(i as u32 + 7, 0.2, 3.0))).collect::<Vec<_>>();
    let fxs = [
        fx("f1", "eq", r#""lowGain":4,"midGain":-3,"highGain":5"#),
        [fx("f2", "compressor", ""), fx("f2b", "saturation", r#""drive":0.6"#)].join(","),
        fx("f3", "reverb", r#""space":"cathedral","mix":0.5"#),
        fx("f4", "duck", r#""source":"ta""#),
    ];
    let tr: Vec<String> = names
        .iter()
        .zip(&fxs)
        .enumerate()
        .map(|(i, (n, f))| track(&format!("t{n}"), &clip(&format!("c{n}"), n, 0.0, 0.0, 3.0, ""), &format!(r#","gainDb":{},"pan":{},"effects":[{f}]"#, i as f64 - 2.0, 0.3 * i as f64 - 0.5)))
        .collect();
    let full = project_m(&tr, r#""limiter":true,"gainDb":2"#).replacen('{', r#"{"applyMaster":false,"#, 1);
    let render = |json: &str| {
        let mut b = Bench::new(assets());
        b.load(json);
        b.exact(0, 96000)
    };
    let mix = render(&full);
    let mut sum = vec![[0.0f64; 2]; mix.len()];
    for n in names {
        let s = render(&full.replacen('{', &format!(r#"{{"only":["t{n}"],"#), 1));
        assert!(rms(&s, 0) > 0.01);
        for (a, b) in sum.iter_mut().zip(&s) {
            a[0] += b[0] as f64;
            a[1] += b[1] as f64;
        }
    }
    let err = mix.iter().zip(&sum).flat_map(|(a, b)| [(a[0] as f64 - b[0]).abs(), (a[1] as f64 - b[1]).abs()]).fold(0.0, f64::max);
    println!("differenza massima stem/mix: {:.1} dBFS", db(err));
    assert!(db(err) < -135.0);
}

#[test]
fn automazione_e_solo() {
    let mk = || Bench::new(vec![("a", sine(1000.0, 0.5, 4.0)), ("b", sine(3000.0, 0.5, 4.0))]);
    let mut b = mk();
    let auto = r#","automation":{"gainDb":[{"time":0,"value":0},{"time":2,"value":-40}]}"#;
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 4.0, ""), auto)]));
    let o = b.exact(0, 144000);
    let at = |s: usize| db(tone(&o[s - 2400..s + 2400], 0, 1000.0) / 0.5);
    assert!((at(48000) + 20.0).abs() < 0.4, "{}", at(48000));
    assert!((at(120000) + 40.0).abs() < 0.1, "{}", at(120000));
    let mut b = mk();
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 4.0, ""), r#","solo":true"#), track("u", &clip("d", "b", 0.0, 0.0, 4.0, ""), "")]));
    let o = b.exact(0, 48000);
    assert!(tone(&o, 0, 3000.0) < 1e-6 && tone(&o, 0, 1000.0) > 0.45);
}

#[test]
fn limiter_sotto_il_ceiling_in_true_peak() {
    // materiale cattivo: rumore clippato, seni acuti con fase sfavorevole, impulsi, quadra
    let mut square = sine(997.0, 1.0, 2.0);
    square.iter_mut().flatten().for_each(|v| *v = v.signum() * 1.4);
    let mut clipped = noise(5, 3.0, 2.0);
    clipped.iter_mut().flatten().for_each(|v| *v = v.clamp(-1.0, 1.0));
    let mut bursts = vec![[0.0f32; 2]; 96000];
    for i in (500..95000).step_by(4001) {
        for k in 0..60 {
            bursts[i + k] = [if k / 2 % 2 == 0 { 1.8 } else { -1.8 }; 2];
        }
    }
    let phase = |f: f64, p: f64| (0..96000).map(|i| [(1.6 * (std::f64::consts::TAU * f * i as f64 / SR + p).sin()) as f32; 2]).collect::<Pcm>();
    let cases = vec![
        ("quadra", square), ("rumore", clipped), ("raffiche", bursts),
        ("12k", phase(12000.0, std::f64::consts::FRAC_PI_4)), ("15.9k", phase(15900.0, 0.3)), ("19k", phase(19000.0, 0.1)),
    ];
    let mut bad = false;
    for (name, a) in cases {
        for ceil in [-1.0, -0.1, -6.0] {
            let mut b = Bench::new(vec![("a", a.clone())]);
            b.load(&project_m(&[track("t", &clip("c", "a", 0.0, 0.0, 2.0, ""), r#","gainDb":4"#)], &format!(r#""limiter":true,"ceilingDb":{ceil}"#)));
            let o = b.exact(0, 90000);
            let tp = db(true_peak(&o));
            println!("{name:10} ceiling {ceil:5}: true peak {tp:.3} dBTP, rms {:.2}", db(rms(&o, 0)));
            bad |= tp > ceil + 0.001;
            assert!(tp > ceil - 1.2 || name == "19k", "{name}: troppo basso {tp}");
        }
    }
    assert!(!bad, "true peak sopra il ceiling");
}

/// Misuratore indipendente: sinc a 64 coefficienti, 16x.
fn true_peak(x: &[[f32; 2]]) -> f64 {
    let mut m = 0.0f64;
    let h: Vec<Vec<f64>> = (0..16)
        .map(|j| {
            let f = j as f64 / 16.0;
            (0..64)
                .map(|t| {
                    let d = t as f64 - 31.0 - f;
                    let s = if d.abs() < 1e-9 { 1.0 } else { (std::f64::consts::PI * d).sin() / (std::f64::consts::PI * d) };
                    s * (0.5 + 0.5 * (std::f64::consts::PI * d / 33.0).cos())
                })
                .collect()
        })
        .collect();
    for w in x.windows(64) {
        for h in &h {
            let y: f64 = w.iter().zip(h).map(|(a, b)| a[0] as f64 * b).sum();
            m = m.max(y.abs());
        }
    }
    m
}

#[test]
fn limiter_trasparente_sotto_soglia() {
    let a = noise(3, 0.35, 1.0);
    let mut b = Bench::new(vec![("a", a.clone())]);
    b.load(&project_m(&[track("t", &clip("c", "a", 0.0, 0.0, 1.0, ""), "")], r#""limiter":true"#));
    uguali(&b.exact(0, 40000), &a[..40000]);
}
