mod common;
use common::*;

/// Un seno continuo a 220 Hz: ogni salto non sfumato si sente e si misura.
fn bench(extra: &str) -> Bench {
    let mut b = Bench::new(vec![("a", sine(220.0, 0.5, 30.0)), ("b", sine(330.0, 0.5, 30.0))]);
    b.load(&song(extra));
    b
}
fn song(extra: &str) -> String {
    project(&[track("t", &clip("c", "a", 0.0, 0.0, 30.0, ""), extra)])
}
/// Soglia: un taglio netto dello stesso seno misura circa -12 dBFS.
const CLICK: f64 = -62.0;

fn check(name: &str, o: &[[f32; 2]]) {
    let c = click(o);
    println!("{name:28} clic {c:.1} dBFS");
    assert!(c < CLICK, "{name}: clic a {c:.1} dBFS");
}

#[test]
fn il_misuratore_vede_un_taglio_netto() {
    let mut s = sine(220.0, 0.5, 1.0);
    s[20055..].fill([0.0; 2]);
    assert!(click(&s) > -30.0);
}

#[test]
fn trasporto_senza_clic() {
    let mut b = bench("");
    b.e.play(Some(100_055));
    let mut o = b.run(9600);
    assert!(rms(&o[2000..], 0) > 0.3);
    for to in [50_000, 700_123, 3_333] {
        b.e.seek(to);
        o.extend(b.run(4800));
    }
    // salti a raffica, più in fretta delle dissolvenze
    for k in 0..12 {
        b.e.seek(400_000 + k * 7_777);
        o.extend(b.run(128));
    }
    o.extend(b.run(4800));
    b.e.pause();
    o.extend(b.run(24_000));
    assert!(b.e.idle && peak(&o[o.len() - 4800..]) == 0.0);
    b.e.play(None);
    o.extend(b.run(9600));
    check("play, seek, pausa", &o);
}

#[test]
fn pausa_ferma_dove_si_sente() {
    let mut b = bench("");
    b.e.play(Some(0));
    b.run(12_800);
    b.e.pause();
    assert_eq!(b.e.pos, 12_800);
    b.run(24_000);
    b.e.play(None);
    b.run(1280);
    assert_eq!(b.e.pos, 14_080);
}

#[test]
fn loop_esatto_e_senza_buchi() {
    // impulso ogni 6000 frame: la distanza dopo il giro resta giusta
    let mut a = vec![[0.0f32; 2]; 480_000];
    (0..80).for_each(|k| a[k * 6000 + 300] = [0.9; 2]);
    let mut b = Bench::new(vec![("a", a)]);
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 10.0, ""), "")]));
    b.e.set_loop(Some((48_000, 72_000)));
    b.e.play(Some(48_000));
    let lat = b.e.latency();
    let o = b.run(240_000);
    let hits: Vec<usize> = (0..o.len()).filter(|&i| o[i][0] > 0.5).collect();
    assert!(hits.len() >= 39, "{}", hits.len());
    assert!(hits.iter().enumerate().all(|(k, h)| *h == 300 + lat + k * 6000), "{hits:?}");
    // seno non allineato al giro
    let mut b = bench("");
    b.e.set_loop(Some((10_000, 25_111)));
    b.e.play(Some(9_000));
    let o = b.run(96_000);
    assert!(b.e.pos < 25_111);
    check("loop", &o);
    let low = o[2000..].chunks(480).map(|c| rms(c, 0)).fold(1.0, f64::min);
    assert!(low > 0.2, "buco nel loop: {low}");
}

#[test]
fn modifiche_mentre_suona_senza_clic() {
    let mut b = bench("");
    b.e.play(Some(0));
    b.run(48_000);
    let fxs = |l: &str| format!(r#","effects":[{l}]"#);
    let eq = fx("e", "eq", r#""lowGain":6,"midGain":-6"#);
    let comp = fx("k", "compressor", "");
    let sat = fx("s", "saturation", r#""drive":0.1"#);
    let two = [clip("c", "a", 0.0, 0.0, 3.0, ""), clip("c2", "a", 3.0, 3.0, 27.0, r#","gainDb":-6"#)].join(",");
    let steps: Vec<(&str, String)> = vec![
        ("muto", song(r#","mute":true"#)),
        ("muto tolto", song("")),
        ("volume -20", song(r#","gainDb":-20"#)),
        ("volume +3 e pan", song(r#","gainDb":3,"pan":-0.8"#)),
        ("aggiunge EQ", song(&fxs(&eq))),
        ("aggiunge compressore", song(&fxs(&[eq.clone(), comp.clone()].join(",")))),
        ("riordina", song(&fxs(&[comp.clone(), eq.clone()].join(",")))),
        ("toglie EQ", song(&fxs(&comp))),
        ("saturazione", song(&fxs(&[comp.clone(), sat.clone()].join(",")))),
        ("saturazione spenta", song(&fxs(&[comp.clone(), sat.replace("true", "false")].join(",")))),
        ("toglie tutto", song("")),
        ("riverbero sala", song(&fxs(&fx("r", "reverb", r#""space":"hall","mix":0.4"#)))),
        ("riverbero cattedrale", song(&fxs(&fx("r", "reverb", r#""space":"cathedral","mix":0.4"#)))),
        ("filtro", song(&fxs(&fx("f", "filter", r#""mode":"lp","freq":300"#)))),
        ("filtro hp", song(&fxs(&fx("f", "filter", r#""mode":"hp","freq":1200"#)))),
        ("eco", song(&fxs(&fx("d", "delay", r#""timeMs":100"#)))),
        ("eco, tempo nuovo", song(&fxs(&fx("d", "delay", r#""timeMs":333"#)))),
        ("altro asset", project(&[track("t", &clip("c", "b", 0.0, 0.0, 30.0, ""), "")])),
        ("divisa con volume", project(&[track("t", &two, "")])),
        ("clip muta", project(&[track("t", &clip("c", "a", 0.0, 0.0, 30.0, r#","muted":true"#), "")])),
        ("clip di nuovo", song("")),
        ("traccia tolta", project(&[])),
        ("traccia rimessa", song("")),
    ];
    let mut worst = f64::MIN;
    for (name, json) in &steps {
        let mut o = b.run(4800);
        b.load(json);
        o.extend(b.run(9600));
        let c = click(&o);
        println!("{name:24} {c:.1} dBFS");
        worst = worst.max(c);
    }
    assert!(worst < CLICK, "{worst}");
}

#[test]
fn parametri_trascinati_senza_zipper() {
    let mut b = bench(&format!(r#","effects":[{},{}]"#, fx("e", "eq", ""), fx("f", "filter", r#""mode":"lp","freq":8000"#)));
    b.e.play(Some(0));
    b.run(9600);
    let id = |s: &str| plak_engine::math::id53(s.as_bytes());
    let mut o = Vec::new();
    for k in 0..120 {
        let x = (k as f32 * 0.21).sin();
        assert!(b.e.set_param(id("t"), 0, "gainDb", -12.0 + 12.0 * x));
        assert!(b.e.set_param(id("t"), id("e"), "lowGain", 12.0 * x));
        assert!(b.e.set_param(id("t"), id("f"), "freq", 3000.0 + 2500.0 * x));
        o.extend(b.run(768)); // 60 al secondo
    }
    assert!(!b.e.set_param(id("t"), id("e"), "inesistente", 1.0));
    check("trascinamento", &o);
}

#[test]
fn volume_sentito_entro_cinquanta_ms() {
    let mut b = bench("");
    b.e.play(Some(0));
    b.run(9600);
    b.e.set_param(plak_engine::math::id53(b"t"), 0, "gainDb", -20.0);
    let o = b.run(4800);
    let lat = b.e.latency();
    let done = (0..40).find(|k| db(peak(&o[k * 120..k * 120 + 218]) / 0.5) < -19.0).unwrap() * 120 - lat;
    println!("volume a regime (entro 1 dB) in {:.1} ms", done as f64 / 48.0);
    assert!(done < 2400);
}

#[test]
fn aggiornare_non_tocca_il_resto() {
    // stesso progetto riapplicato, e una modifica a un'altra traccia: la coda del riverbero non cambia di un bit
    let r = format!(r#","effects":[{}]"#, fx("r", "reverb", r#""space":"cathedral","mix":0.6"#));
    let make = |gain: f64| project(&[track("t", &clip("c", "n", 0.0, 0.0, 6.0, ""), &r), track("u", &clip("d", "z", 0.0, 0.0, 6.0, ""), &format!(r#","gainDb":{gain}"#))]);
    let run = |touch: bool| {
        let mut b = Bench::new(vec![("n", noise(3, 0.3, 6.0)), ("z", vec![[0.0; 2]; 288_000])]);
        b.load(&make(0.0));
        b.e.play(Some(0));
        let mut o = b.run(48_000);
        for k in 0..10 {
            if touch {
                b.load(&make(k as f64 - 5.0));
            }
            o.extend(b.run(4800));
        }
        o
    };
    assert!(run(true) == run(false));
}

#[test]
fn buco_di_dati_silenzio_e_ripresa() {
    let mut b = bench("");
    b.e.play(Some(0));
    let mut o = b.run(24_000);
    b.online = false;
    o.extend(b.run(96_000));
    assert!(b.e.waiting && b.e.playing);
    let stopped = b.e.pos;
    assert_eq!(peak(&o[o.len() - 9600..]), 0.0);
    b.online = true;
    // le richieste perse si rifanno da sole
    o.extend(b.run(48_000));
    assert!(!b.e.waiting && b.e.pos > stopped && rms(&o[o.len() - 9600..], 0) > 0.3);
    check("buco di rete", &o);
}

#[test]
fn asset_nuovo_in_ritardo_continua_il_vecchio() {
    let mut b = bench("");
    b.e.play(Some(0));
    b.run(24_000);
    b.online = false;
    b.load(&project(&[track("t", &clip("c", "b", 0.0, 0.0, 30.0, ""), "")]));
    let mut o = b.run(19_200);
    assert!(!b.e.waiting && tone(&o[4800..], 0, 220.0) > 0.45, "il vecchio asset continua");
    b.online = true;
    b.e.pool.forget_pending();
    o.extend(b.run(24_000));
    let end = &o[o.len() - 9600..];
    assert!(tone(end, 0, 330.0) > 0.45 && tone(end, 0, 220.0) < 0.01, "{} {}", tone(end, 0, 330.0), tone(end, 0, 220.0));
    check("scambio di asset", &o);
}

#[test]
fn fine_brano_e_coda() {
    let mut b = Bench::new(vec![("a", sine(220.0, 0.5, 1.0))]);
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 1.0, ""), &format!(r#","effects":[{}]"#, fx("r", "reverb", r#""decay":1.5"#)))]).replace("30", "0"));
    b.e.play(Some(0));
    b.run(60_000);
    assert!(!b.e.playing && b.e.ended == 1 && b.e.pos == 48_000 && !b.e.idle);
    b.run(240_000);
    assert!(b.e.idle, "a coda finita il motore riposa");
}

#[test]
fn json_malformato() {
    use plak_engine::spec::compile;
    for bad in ["", "{", "[1,2", r#"{"a":}"#, r#"{"tracks":[}"#, "nullo"] {
        assert!(compile(bad.as_bytes(), SR).is_err(), "{bad}");
    }
    let mut b = Bench::new(vec![]);
    assert!(!b.e.apply(&[1.0, 2.0]));
    b.load(r#"{"tracks":[{"id":"x","clips":[{"id":"k","start":0,"duration":2,"assetId":null}],"effects":[{"id":"z","type":"boh"}]}]}"#);
    b.e.play(Some(0));
    assert_eq!(peak(&b.run(4800)), 0.0);
}

fn midi(id: &str, asset: &str, start: f64, dur: f64, extra: &str) -> String {
    format!(r#"{{"id":"{id}","assetId":null,"renderAssetId":"{asset}","notes":[],"start":{start},"offset":0,"duration":{dur}{extra}}}"#)
}

#[test]
fn code_degli_strumenti() {
    // la clip dura 1 s, il suono 3 s
    let assets = || vec![("a", sine(220.0, 0.5, 3.0)), ("b", sine(1000.0, 0.25, 3.0))];
    let play = |clips: &str, frames: usize| {
        let mut b = Bench::new(assets());
        b.load(&project(&[track("t", clips, "")]).replace("\"duration\":30", "\"duration\":0"));
        b.e.play(Some(0));
        let live = b.run(frames);
        let lat = b.e.latency();
        assert!(!b.e.playing && b.e.ended == 1);
        (live[lat..].to_vec(), b)
    };
    let two = [midi("m1", "a", 0.0, 1.0, ""), midi("m2", "b", 1.0, 1.0, "")].join(",");
    let (o, b) = play(&two, 192_000);
    assert_eq!(b.e.pos, 96_000, "il cursore si ferma alla fine delle note");
    // la prima continua sotto la seconda e tutte e due oltre la fine del brano, intere
    assert!((tone(&o[60_000..90_000], 0, 220.0) - 0.5).abs() < 0.01 && (tone(&o[60_000..90_000], 0, 1000.0) - 0.25).abs() < 0.01);
    assert!((tone(&o[100_000..140_000], 0, 220.0) - 0.5).abs() < 0.01, "{}", tone(&o[100_000..140_000], 0, 220.0));
    assert!((tone(&o[150_000..186_000], 0, 1000.0) - 0.25).abs() < 0.01);
    assert!(o[93_000..99_000].windows(2).all(|w| (w[1][0] - w[0][0]).abs() < 0.05), "nessun salto al confine del brano");
    // fadeOut esplicito: taglia sulla durata; clip audio: finiscono a duration
    let (o, _) = play(&midi("m1", "a", 0.0, 1.0, r#","fadeOut":0.2"#), 96_000);
    assert!(rms(&o[48_010..90_000], 0) < 1e-6 && rms(&o[..30_000], 0) > 0.3);
    let (o, _) = play(&clip("c", "a", 0.0, 0.0, 1.0, ""), 96_000);
    assert!(rms(&o[48_010..90_000], 0) < 1e-6);
    // divisa mentre la resa è in corso: stesso asset che prosegue, niente doppioni
    let split = [midi("m1", "a", 0.0, 1.0, ""), midi("m2", "a", 1.0, 1.0, "").replace("\"offset\":0", "\"offset\":1")].join(",");
    let (o, _) = play(&split, 192_000);
    assert!((peak(&o[..140_000]) - 0.5).abs() < 0.001, "{}", peak(&o));
    // e nel mixdown
    let mut b = Bench::new(assets());
    b.load(&project(&[track("t", &two, "")]));
    let lat = b.e.latency();
    b.e.start_exact(0, 96_000);
    let x = b.run(192_000);
    assert!((tone(&x[lat + 150_000..lat + 186_000], 0, 1000.0) - 0.25).abs() < 0.01);
}

#[test]
fn brano_accorciato_mentre_suona() {
    let mut b = bench("");
    b.e.play(Some(0));
    let mut o = b.run(96_000);
    b.load(&project(&[track("t", &clip("c", "a", 0.0, 0.0, 1.0, ""), "")]).replace("\"duration\":30", "\"duration\":1"));
    o.extend(b.run(48_000));
    assert!(!b.e.playing);
    check("brano accorciato", &o);
}

/// Un effetto cambiato da fermi suona col valore nuovo appena si riparte.
#[test]
fn parametri_cambiati_da_fermi() {
    for (kind, before, after) in [("reverb", r#""decay":0.3"#, r#""decay":8"#), ("compressor", r#""releaseMs":5"#, r#""releaseMs":2000"#), ("duck", r#""releaseMs":5"#, r#""releaseMs":2000"#)] {
        let doc = |p: &str| {
            let fx = fx("f", kind, &format!(r#"{p},"source":"k""#));
            project(&[track("t", &clip("c", "a", 0.0, 0.0, 4.0, ""), &format!(r#","effects":[{fx}]"#)), track("k", &clip("d", "b", 0.0, 0.0, 0.2, ""), "")])
        };
        let play = |docs: &[&str]| {
            let mut b = Bench::new(vec![("a", noise(1, 0.5, 4.0)), ("b", noise(2, 0.5, 0.2))]);
            for d in docs {
                b.load(&doc(d));
                b.e.play(Some(0));
                b.run(48_000);
                b.e.pause();
                b.run(480_000);
            }
            b.e.play(Some(0));
            b.run(48_000)
        };
        assert!(play(&[before, after]) == play(&[after, after]), "{kind}: resta il valore di prima");
    }
}

/// Un effetto cambiato da spento suona col valore nuovo quando lo si riaccende, anche a brano in corsa.
#[test]
fn parametri_cambiati_da_spenti() {
    for (kind, before, after) in [("reverb", r#""decay":0.3"#, r#""decay":8"#), ("compressor", r#""releaseMs":5"#, r#""releaseMs":2000"#), ("duck", r#""releaseMs":5"#, r#""releaseMs":2000"#)] {
        let doc = |p: &str, on: bool| {
            let fx = fx("f", kind, &format!(r#"{p},"source":"k""#)).replace(r#""enabled":true"#, &format!(r#""enabled":{on}"#));
            assert!(on || fx.contains("false"), "{fx}");
            project(&[track("t", &clip("c", "a", 0.0, 0.0, 9.0, ""), &format!(r#","effects":[{fx}]"#)), track("k", &clip("d", "b", 0.0, 0.0, 9.0, ""), "")])
        };
        let play = |first: &str| {
            let mut b = Bench::new(vec![("a", noise(1, 0.5, 9.0)), ("b", noise(2, 0.5, 9.0))]);
            b.load(&doc(first, true));
            b.e.play(Some(0));
            b.run(48_000);
            for (p, on) in [(first, false), (after, false), (after, true)] {
                b.load(&doc(p, on));
                b.run(48_000);
            }
            b.run(48_000)
        };
        assert!(play(before) == play(after), "{kind}: resta il valore di prima");
    }
}
