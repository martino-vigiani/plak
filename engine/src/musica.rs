//! I tre calcoli dell'analisi musicale che vanno un passo alla volta, e che quindi una scheda grafica rallenta:
//! reti ricorrenti, inseguimento dei beat, scelta degli accordi. Solo nella dylib, non nel wasm del browser.
//!
//! `battiti` e `accordi` seguono gli algoritmi di SheetSage2-Refined (bar_tracker) e Tsumugi-Chords (semi_crf),
//! licenza MIT, Copyright (c) 2026 anime-song.
use std::slice::{from_raw_parts as slice, from_raw_parts_mut as slice_mut};

const NEG: f64 = -1e9;

/// e^x a sette cifre, scritta in modo che il compilatore la faccia a quattro alla volta.
#[inline(always)]
fn exp(x: f32) -> f32 {
    let x = x.clamp(-87.0, 88.0);
    let n = (x * std::f32::consts::LOG2_E).round_ties_even();
    let r = n.mul_add(-0.693_359_4, x);
    let r = n.mul_add(2.121_944_4e-4, r);
    let p = 1.987_569_1e-4_f32;
    let p = p.mul_add(r, 1.398_199_9e-3);
    let p = p.mul_add(r, 8.333_452e-3);
    let p = p.mul_add(r, 4.166_579_6e-2);
    let p = p.mul_add(r, 1.666_666_5e-1);
    let p = p.mul_add(r, 0.5);
    let y = (p * r).mul_add(r, r) + 1.0;
    y * f32::from_bits(((n as i32 + 127) << 23) as u32)
}

/// Una GRU in un verso solo. `a` (t, 3h): ingresso già moltiplicato per i suoi pesi, con tutte le costanti salvo `bn`;
/// `w` (h, 3h): pesi ricorrenti trasposti; ordine delle porte come in PyTorch: reset, aggiorna, nuovo.
///
/// # Safety
/// `a` t*3h, `w` h*3h, `bn` h e `out` t*h float leggibili (l'ultimo scrivibile).
#[no_mangle]
pub unsafe extern "C" fn oe_gru(a: *const f32, w: *const f32, bn: *const f32, t: usize, h: usize, rovescio: bool, out: *mut f32) {
    let (a, w, bn, out) = (slice(a, t * 3 * h), slice(w, h * 3 * h), slice(bn, h), slice_mut(out, t * h));
    let mut stato = vec![0f32; h];
    let mut y = vec![0f32; 3 * h];
    for passo in 0..t {
        let i = if rovescio { t - 1 - passo } else { passo };
        y.fill(0.0);
        for (s, m) in stato.chunks(8).zip(w.chunks(8 * 3 * h)) {
            if let Ok(s) = <&[f32; 8]>::try_from(s) {
                let (m, _) = m.split_at(8 * 3 * h);
                let r: [&[f32]; 8] = std::array::from_fn(|k| &m[k * 3 * h..(k + 1) * 3 * h]);
                for (j, y) in y.iter_mut().enumerate() {
                    let mut v = *y;
                    for k in 0..8 {
                        v = r[k][j].mul_add(s[k], v);
                    }
                    *y = v;
                }
            } else {
                for (s, r) in s.iter().zip(m.chunks(3 * h)) {
                    for (y, r) in y.iter_mut().zip(r) {
                        *y = r.mul_add(*s, *y);
                    }
                }
            }
        }
        let a = &a[i * 3 * h..(i + 1) * 3 * h];
        let ((yr, yz), yn) = (y[..2 * h].split_at(h), &y[2 * h..]);
        let (ar, az, an) = (&a[..h], &a[h..2 * h], &a[2 * h..]);
        for j in 0..h {
            let r = 1.0 / (1.0 + exp(-(ar[j] + yr[j])));
            let z = 1.0 / (1.0 + exp(-(az[j] + yz[j])));
            let n = 1.0 - 2.0 / (1.0 + exp(2.0 * (an[j] + r * (yn[j] + bn[j]))));
            stato[j] = (1.0 - z) * n + z * stato[j];
        }
        out[i * h..(i + 1) * h].copy_from_slice(&stato);
    }
}

/// Le misure di `oe_battiti`, nell'ordine in cui arrivano da Python.
#[repr(C)]
pub struct Griglia {
    pub frame: usize,
    pub righe: usize,   // una per ogni beat di ogni metro
    pub tempi: usize,
    pub metri: usize,
    pub largo_beat: usize,
    pub largo_bar: usize,
    pub mezzo: usize,   // il beat si sente questi frame prima e dopo
}

/// Il percorso migliore su (beat della battuta, tempo, posizione nel beat). Scrive i frame dei beat dall'ultimo al primo in `beat`
/// (e 1 in `primo` dove comincia una battuta) e ritorna quanti sono.
///
/// # Safety
/// I puntatori hanno le misure dette da `g`: vedi battute.py.
#[no_mangle]
pub unsafe extern "C" fn oe_battiti(
    g: &Griglia, taus: *const i64, prima: *const i64, ultima: *const i64, beat_src: *const i64, beat_val: *const f64, bar_src: *const i64,
    bar_val: *const f64, metro_tr: *const f64, forte: *const f64, debole: *const f64, prove: *const f64, beat: *mut i64, primo: *mut u8,
) -> usize {
    let (nf, nr, nt, nb, half) = (g.frame, g.righe, g.tempi, g.metri, g.mezzo);
    let taus: Vec<usize> = slice(taus, nt).iter().map(|&v| v as usize).collect();
    let (prima, ultima) = (slice(prima, nb), slice(ultima, nb));
    let (bs, bv) = (slice(beat_src, nt * g.largo_beat), slice(beat_val, nt * g.largo_beat));
    let (rs, rv) = (slice(bar_src, nt * g.largo_bar), slice(bar_val, nt * g.largo_bar));
    let metro_tr = slice(metro_tr, nb * nb);
    let (forte, debole, prove) = (slice(forte, nf), slice(debole, nf), slice(prove, nf * nr));
    let (beat, primo) = (slice_mut(beat, nf), slice_mut(primo, nf));
    let mut inizi = vec![0usize; nt];
    for j in 1..nt {
        inizi[j] = inizi[j - 1] + taus[j - 1];
    }
    let size = inizi[nt - 1] + taus[nt - 1];
    let e_prima: Vec<bool> = (0..nr).map(|r| prima.contains(&(r as i64))).collect();
    let e_ultima: Vec<bool> = (0..nr).map(|r| ultima.contains(&(r as i64))).collect();

    let mut buf = vec![-((nr * size) as f64).ln(); nr * size];
    let mut back = vec![0u16; nf * nr * nt];
    let mut end = vec![0f64; nr * nt];
    let mut start = vec![0f64; nr * nt];
    let (mut tbest, mut targ) = (vec![0f64; nb * nt], vec![0usize; nb * nt]);
    // la migliore provenienza di ogni tempo
    let migliore = |riga: &[f64], src: &[i64], val: &[f64]| {
        let (mut best, mut arg) = (f64::NEG_INFINITY, 0usize);
        for (&s, &v) in src.iter().zip(val) {
            let v = riga[s as usize] + v;
            if v > best {
                (best, arg) = (v, s as usize);
            }
        }
        (best, arg)
    };
    for t in 0..nf {
        for r in 0..nr {
            for j in 0..nt {
                end[r * nt + j] = buf[r * size + inizi[j] + t % taus[j]];
            }
        }
        let qui = &mut back[t * nr * nt..(t + 1) * nr * nt];
        for r in (0..nr).filter(|&r| !e_prima[r]) {
            let riga = &end[(r - 1) * nt..r * nt];
            for j in 0..nt {
                let (best, arg) = migliore(riga, &bs[j * g.largo_beat..(j + 1) * g.largo_beat], &bv[j * g.largo_beat..(j + 1) * g.largo_beat]);
                start[r * nt + j] = best;
                qui[r * nt + j] = ((r - 1) * nt + arg) as u16;
            }
        }
        for m in 0..nb {
            let u = ultima[m] as usize;
            for j in 0..nt {
                (tbest[m * nt + j], targ[m * nt + j]) =
                    migliore(&end[u * nt..(u + 1) * nt], &rs[j * g.largo_bar..(j + 1) * g.largo_bar], &rv[j * g.largo_bar..(j + 1) * g.largo_bar]);
            }
        }
        for m2 in 0..nb {
            let p = prima[m2] as usize;
            for j in 0..nt {
                let (mut best, mut arg) = (f64::NEG_INFINITY, 0);
                for m in 0..nb {
                    let v = tbest[m * nt + j] + metro_tr[m * nb + m2];
                    if v > best {
                        (best, arg) = (v, m);
                    }
                }
                start[p * nt + j] = best;
                qui[p * nt + j] = (ultima[arg] as usize * nt + targ[arg * nt + j]) as u16;
            }
        }
        for r in 0..nr {
            let (dopo, avanti) = (if e_prima[r] { forte[t] } else { debole[t] }, if e_ultima[r] { forte[t] } else { debole[t] });
            for j in 0..nt {
                let (tau, base) = (taus[j], r * size + inizi[j]);
                let anello = &mut buf[base..base + tau];
                let mut k = t % tau;
                anello[k] = start[r * nt + j] + prove[t * nr + r];
                // le posizioni 0..=half, poi (all'indietro nell'anello) le ultime `half`
                let mut avanti_k = k;
                for _ in 0..=half {
                    anello[k] += dopo;
                    k = if k == 0 { tau - 1 } else { k - 1 };
                }
                for _ in 0..half {
                    avanti_k = if avanti_k + 1 == tau { 0 } else { avanti_k + 1 };
                    anello[avanti_k] += avanti;
                }
            }
        }
        if t % 256 == 255 {
            let top = buf.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            buf.iter_mut().for_each(|v| *v -= top);
        }
    }
    let (mut best, mut r, mut j, mut p) = (f64::NEG_INFINITY, 0, 0, 0);
    for rr in 0..nr {
        for jj in 0..nt {
            for slot in 0..taus[jj] {
                let v = buf[rr * size + inizi[jj] + slot];
                if v > best {
                    (best, r, j, p) = (v, rr, jj, (nf - 1 + taus[jj] - slot) % taus[jj]);
                }
            }
        }
    }
    let (mut n, mut t) = (0, nf as i64 - 1);
    loop {
        let t0 = t - p as i64;
        if t0 < 0 {
            return n;
        }
        beat[n] = t0;
        primo[n] = e_prima[r] as u8;
        n += 1;
        let prev = back[t0 as usize * nr * nt + r * nt + j] as usize;
        (r, j) = (prev / nt, prev % nt);
        t = t0 - 1;
        p = taus[j] - 1;
    }
}

/// I pesi di `oe_accordi`, nell'ordine in cui arrivano da Python.
#[repr(C)]
pub struct Regole {
    pub candidati: usize, // M: i punti sono M + 1
    pub accordi: usize,   // K, l'ultimo è «nessun accordo»
    pub durate: usize,
    pub toniche: usize,
    pub massimi: usize,   // quanti candidati può coprire un tratto
    pub cambio: f64,
    pub cambio_basso: f64,
    pub max_beat: f64,
    pub lungo: f64,
}

/// La divisione migliore del brano in accordi (accordo, basso) sui punti candidati. Scrive in `chi` e `basso`, per ogni tratto fra
/// due candidati, l'indice dell'accordo tenuto e il suo basso.
///
/// # Safety
/// I puntatori hanno le misure dette da `g`: vedi accordi.py.
#[no_mangle]
pub unsafe extern "C" fn oe_accordi(
    g: &Regole, cp: *const f64, bp: *const f64, spc: *const f64, g_acc: *const f64, g_resta: *const f64, u: *const f64, pos_c: *const f64,
    pos_b: *const f64, dur_c: *const f64, dur_b: *const f64, soglie: *const f64, trans: *const f64, tonica: *const i64, estraneo: *const f64,
    abito: *const f64, chi: *mut i64, basso: *mut i64,
) {
    let (m, kk) = (g.candidati, g.accordi);
    let nn = kk - 1;
    let q = kk * 12;
    let (cp, bp, spc) = (slice(cp, (m + 1) * kk), slice(bp, (m + 1) * 12), slice(spc, m + 1));
    let (g_acc, g_resta, u) = (slice(g_acc, m + 1), slice(g_resta, m + 1), slice(u, m + 1));
    let (pos_c, pos_b) = (slice(pos_c, m + 1), slice(pos_b, m + 1));
    let (dur_c, dur_b, soglie) = (slice(dur_c, g.durate), slice(dur_b, g.durate), slice(soglie, g.durate - 1));
    let (trans, tonica) = (slice(trans, g.toniche * kk * kk), slice(tonica, m + 1));
    let (estraneo, abito) = (slice(estraneo, q), slice(abito, q));
    let bassi = |k: usize| if k == nn { 1 } else { 12 };

    // Come può cominciare un tratto: con un accordo nuovo, col solo basso nuovo, come seguito di uno lungo.
    let mut nuovo = vec![NEG; (m + 1) * q];
    let mut solo_basso = vec![NEG; (m + 1) * q];
    let mut seguito = vec![NEG; (m + 1) * q];
    let mut end = vec![NEG; q];
    let mut end_lungo = vec![NEG; q];
    let mut da = vec![(0u32, 0u8); (m + 1) * q];
    let mut da_lungo = vec![(0u32, 0u8); (m + 1) * q];
    let mut prima_k = vec![(0u32, 0u8); (m + 1) * kk];
    let mut primi = vec![(0u8, 0u8); (m + 1) * kk];
    let (mut bk, mut bkb) = (vec![0f64; kk], vec![0u8; kk]);
    for k in 0..kk {
        for b in 0..bassi(k) {
            nuovo[k * 12 + b] = g_acc[0] + abito[k * 12 + b];
        }
    }
    for j in 1..=m {
        end.fill(NEG);
        end_lungo.fill(NEG);
        for i in j.saturating_sub(g.massimi)..j {
            let durata = u[j] - u[i];
            if durata > g.max_beat && i != j - 1 {
                continue;
            }
            let d = soglie.partition_point(|&s| s <= durata);
            let (dc, db, lungo) = (dur_c[d], dur_b[d], durata >= g.lungo);
            let eb: [f64; 12] = std::array::from_fn(|b| bp[j * 12 + b] - bp[i * 12 + b]);
            for k in 0..kk {
                let ce = cp[j * kk + k] - cp[i * kk + k];
                for b in 0..bassi(k) {
                    let x = k * 12 + b;
                    let y = i * q + x;
                    let (mut v, mut t) = (nuovo[y] + dc, 0u8);
                    let w = solo_basso[y] + db;
                    if w > v {
                        (v, t) = (w, 1);
                    }
                    let w = seguito[y];
                    if w > v {
                        (v, t) = (w, 2);
                    }
                    v += ce + if k != nn { eb[b] } else { 0.0 };
                    if v > end[x] {
                        end[x] = v;
                        da[j * q + x] = (i as u32, t);
                    }
                    if lungo && v > end_lungo[x] {
                        end_lungo[x] = v;
                        da_lungo[j * q + x] = (i as u32, t);
                    }
                }
            }
        }
        end.iter_mut().chain(end_lungo.iter_mut()).for_each(|v| *v -= spc[j]);
        if j == m {
            break;
        }
        for k in 0..kk {
            let (mut a, mut ab, mut c, mut cb) = (NEG, 0u8, NEG, 0u8);
            for b in 0..bassi(k) {
                let x = end[k * 12 + b];
                if x > a {
                    (c, cb, a, ab) = (a, ab, x, b as u8);
                } else if x > c {
                    (c, cb) = (x, b as u8);
                }
            }
            (bk[k], bkb[k]) = (a, ab);
            primi[j * kk + k] = (ab, cb);
            for b in 0..bassi(k) {
                let x = k * 12 + b;
                if k != nn {
                    let altro = if b as u8 == ab { c } else { a };
                    solo_basso[j * q + x] = altro - g.cambio_basso - estraneo[x] + abito[x] + pos_b[j] + g_resta[j];
                }
                seguito[j * q + x] = end_lungo[x] + g_resta[j];
            }
        }
        let tr = &trans[tonica[j] as usize * kk * kk..][..kk * kk];
        for k in 0..kk {
            let (mut a, mut chi) = (NEG, 0usize);
            for p in 0..kk {
                let x = bk[p] + tr[p * kk + k];
                if x > a {
                    (a, chi) = (x, p);
                }
            }
            prima_k[j * kk + k] = (chi as u32, bkb[chi]);
            for b in 0..bassi(k) {
                nuovo[j * q + k * 12 + b] = a - g.cambio + pos_c[j] + g_acc[j] + abito[k * 12 + b];
            }
        }
    }
    // Dall'ultimo tratto all'indietro.
    let (chi, basso) = (slice_mut(chi, m), slice_mut(basso, m));
    let mut x = 0;
    for y in 1..nn * 12 + 1 {
        if end[y] > end[x] {
            x = y;
        }
    }
    let (mut k, mut b, mut j, mut lungo) = (x / 12, x % 12, m, false);
    while j > 0 {
        let (i, tipo) = if lungo { da_lungo[j * q + k * 12 + b] } else { da[j * q + k * 12 + b] };
        let i = i as usize;
        chi[i..j].fill(k as i64);
        basso[i..j].fill(b as i64);
        if i == 0 {
            break;
        }
        lungo = tipo == 2;
        if tipo == 0 {
            let (p, pb) = prima_k[i * kk + k];
            (k, b) = (p as usize, pb as usize);
        } else if tipo == 1 {
            let (a, c) = primi[i * kk + k];
            b = if a as usize == b { c } else { a } as usize;
        }
        j = i;
    }
}
