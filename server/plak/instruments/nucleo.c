// Nucleo di resa degli strumenti: campionatore, sintetizzatore, corda pizzicata.
// Tutto deterministico: lo stesso ingresso dà gli stessi bit, qualunque sia il numero di thread.
#include <arm_neon.h>
#include <dispatch/dispatch.h>
#include <math.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define SR 48000.0
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))

// Pool limitato: il Mac è senza ventole e lo usa anche una persona.
static int n_thread = 4;
void ott_thread(int n) { n_thread = MAX(1, n); }
static void parallelo(size_t n, void (^f)(size_t)) {
    __block _Atomic size_t prossimo = 0;
    size_t lav = MIN((size_t)n_thread, n);
    if (lav <= 1) { for (size_t i = 0; i < n; i++) f(i); return; }
    dispatch_apply(lav, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^(size_t _) {
        (void)_;
        for (size_t i; (i = atomic_fetch_add(&prossimo, 1)) < n;) f(i);
    });
}

// ───────────────────────── Campionatore ─────────────────────────

typedef struct {
    const int16_t *pcm;    // campione d'attacco e tenuta
    const int16_t *rpcm;   // campione di rilascio, o NULL
    int64_t frame, rframe; // lunghezze
    int64_t inizio;        // primo frame d'uscita
    int64_t durata;        // frame fino al rilascio; <0 = suona fino in fondo
    double passo, rpasso;  // frame sorgente per frame d'uscita
    double partenza;       // primo frame sorgente
    int64_t ls, le, xf;    // ciclo [ls, le) con dissolvenza xf; le<=ls = niente ciclo
    double periodo;        // periodo in frame sorgente, per allineare la fase del rilascio (0 = no)
    double rda;            // interno: punto d'ingresso nel rilascio
    float gl, gr, rgl, rgr;
    float att, tenuta, dec, sost, ril; // secondi; sost 0..1
    float taglio;          // Hz del passa basso, 0 = spento
    float incrocio;        // secondi di dissolvenza verso il campione di rilascio
    int32_t canali, rcanali;
} Voce;

#define TAP 32
#define FASI 512
#define NTAB 14
static float *tab[NTAB];
static const double tab_r[NTAB] = {1.0, 1.06, 1.12, 1.19, 1.26, 1.41, 1.59, 1.78, 2.0, 2.4, 2.83, 3.4, 4.0, 1e9};

static double bessi0(double x) {
    double s = 1, t = 1;
    for (int k = 1; k < 40; k++) { t *= (x / (2 * k)) * (x / (2 * k)); s += t; }
    return s;
}

static void prepara_tab(void *_) {
    (void)_;
    double beta = 8.6, i0 = bessi0(beta);
    for (int t = 0; t < NTAB; t++) {
        double fc = 1.0 / MIN(tab_r[t], 6.0);  // taglio relativo a Nyquist: niente aliasing salendo
        float *w = malloc(sizeof(float) * TAP * (FASI + 1));
        for (int p = 0; p <= FASI; p++) {
            double fr = (double)p / FASI, som = 0;
            for (int k = 0; k < TAP; k++) {
                double x = k - (TAP / 2 - 1) - fr, u = x / (TAP / 2);
                double fin = fabs(u) < 1 ? bessi0(beta * sqrt(1 - u * u)) / i0 : 0;
                double s = fabs(x) < 1e-9 ? fc : sin(M_PI * fc * x) / (M_PI * x);
                som += w[p * TAP + k] = (float)(s * fin);
            }
            for (int k = 0; k < TAP; k++) w[p * TAP + k] /= (float)som;
        }
        tab[t] = w;
    }
}

static const float *tab_per(double passo) {
    static dispatch_once_t una;
    dispatch_once_f(&una, NULL, prepara_tab);
    int t = 0;
    while (t < NTAB - 1 && tab_r[t] < passo * 0.985) t++;
    return tab[t];
}

typedef struct { const int16_t *p; int64_t n, ls, le, xf; int ch; } Flusso;

// Copia nel buffer i frame logici [a, a+n): il ciclo è srotolato, fuori dai bordi c'è silenzio.
static void leggi(const Flusso *f, int64_t a, int n, float *L, float *R) {
    const float g = 1.0f / 32768;
    int ciclo = f->le > f->ls;
    int64_t lung = f->le - f->ls;
    for (int i = 0; i < n;) {
        int64_t q = a + i;
        if (q < 0) { L[i] = R[i] = 0; i++; continue; }
        if (ciclo && q >= f->le) q = f->ls + (q - f->ls) % lung;
        int64_t lim = ciclo ? (q < f->le - f->xf ? f->le - f->xf : f->le) : f->n;
        if (q >= f->n) { for (; i < n; i++) L[i] = R[i] = 0; return; }
        int m = (int)MIN((int64_t)(n - i), MIN(lim, f->n) - q);
        const int16_t *s = f->p + q * f->ch;
        if (f->ch == 2) for (int j = 0; j < m; j++) { L[i + j] = s[2 * j] * g; R[i + j] = s[2 * j + 1] * g; }
        else for (int j = 0; j < m; j++) L[i + j] = R[i + j] = s[j] * g;
        if (ciclo && q >= f->le - f->xf) {
            const int16_t *z = f->p + (q - lung) * f->ch;
            for (int j = 0; j < m; j++) {
                float w = (float)(q + j - (f->le - f->xf)) / f->xf;
                float zl = z[j * f->ch] * g, zr = z[j * f->ch + f->ch - 1] * g;
                L[i + j] += (zl - L[i + j]) * w;
                R[i + j] += (zr - R[i + j]) * w;
            }
        }
        i += m;
    }
}

#define BL 256
#define BUF (BL * 8 + TAP * 2 + 8)

// Ricampiona n frame (n<=BL) a partire dalla posizione sorgente pos.
static void ricampiona(const Flusso *f, double pos, double passo, const float *w, int n, float *oL, float *oR) {
    float L[BUF], R[BUF];
    int64_t base = (int64_t)floor(pos) - (TAP / 2 - 1);
    double fine = pos + passo * (n - 1);
    int serve = (int)((int64_t)floor(fine) - (int64_t)floor(pos)) + TAP;
    if (serve > BUF) { memset(oL, 0, n * 4); memset(oR, 0, n * 4); return; }
    leggi(f, base, serve, L, R);
    if (passo == 1.0 && pos == floor(pos) && w == tab[0]) {
        memcpy(oL, L + TAP / 2 - 1, n * 4); memcpy(oR, R + TAP / 2 - 1, n * 4); return;
    }
    double org = floor(pos);
    for (int i = 0; i < n; i++) {
        double q = pos + passo * i - org;
        int k = (int)q;
        double fr = (q - k) * FASI;
        int p = (int)fr;
        float32x4_t a = vdupq_n_f32((float)(fr - p));
        const float *w0 = w + p * TAP, *w1 = w0 + TAP, *l = L + k, *r = R + k;
        float32x4_t A = vdupq_n_f32(0), B = A, C = A, D = A;
        for (int j = 0; j < TAP; j += 8) {
            float32x4_t x0 = vld1q_f32(w0 + j), x1 = vld1q_f32(w0 + j + 4);
            float32x4_t c0 = vfmaq_f32(x0, vsubq_f32(vld1q_f32(w1 + j), x0), a), c1 = vfmaq_f32(x1, vsubq_f32(vld1q_f32(w1 + j + 4), x1), a);
            A = vfmaq_f32(A, vld1q_f32(l + j), c0); B = vfmaq_f32(B, vld1q_f32(r + j), c0);
            C = vfmaq_f32(C, vld1q_f32(l + j + 4), c1); D = vfmaq_f32(D, vld1q_f32(r + j + 4), c1);
        }
        float sl = vaddvq_f32(vaddq_f32(A, C)), sr = vaddvq_f32(vaddq_f32(B, D));
        oL[i] = sl; oR[i] = sr;
    }
}

static float inviluppo(const Voce *v, double t) { // prima del rilascio
    if (t < v->att) return (float)(t / v->att);
    t -= v->att;
    if (t < v->tenuta || v->dec <= 0) return t < v->tenuta ? 1.0f : v->sost;
    t -= v->tenuta;
    return v->sost + (1 - v->sost) * (float)exp(-6.9 * t / v->dec);
}

static Flusso flusso(const Voce *v) { return (Flusso){v->pcm, v->frame, v->ls, v->le, v->xf, v->canali}; }

// Cerca nel campione di rilascio il punto in fase con quello che sta suonando: niente scalino né battimento.
static void allinea(Voce *v) {
    v->rda = 0;
    if (!v->rpcm || v->durata < 0 || v->periodo < 8) return;
    enum { W = 1024 };
    int cerca = (int)MIN(ceil(v->periodo * 1.05), 2400);
    if (v->rframe < cerca + W * 2) return;
    Flusso a = flusso(v), r = {v->rpcm, v->rframe, 0, 0, 0, v->rcanali};
    float al[W], ar[W], *bl = malloc(sizeof(float) * (cerca + W) * 2), *br = bl + cerca + W;
    leggi(&a, (int64_t)(v->partenza + v->durata * v->passo), W, al, ar);
    leggi(&r, 0, cerca + W, bl, br);
    for (int i = 0; i < W; i++) al[i] += ar[i];
    for (int i = 0; i < cerca + W; i++) bl[i] += br[i];
    // canne gravi: prima un giro grosso su segnali decimati per 4, poi si rifinisce attorno al massimo
    int da = 0, a_ = cerca;
    if (v->periodo > 160) {
        float ad[W / 4], bd[(2400 + W) / 4];
        for (int i = 0; i < W / 4; i++) ad[i] = al[4 * i] + al[4 * i + 1] + al[4 * i + 2] + al[4 * i + 3];
        int nb = (cerca + W) / 4;
        for (int i = 0; i < nb; i++) bd[i] = bl[4 * i] + bl[4 * i + 1] + bl[4 * i + 2] + bl[4 * i + 3];
        double m = -1e30;
        int k = 0;
        for (int d = 0; d + W / 4 <= nb; d++) {
            float s = 0, e = 1e-9f;
            for (int i = 0; i < W / 4; i++) { s += ad[i] * bd[d + i]; e += bd[d + i] * bd[d + i]; }
            double c = s / sqrt(e);
            if (c > m) { m = c; k = d; }
        }
        da = MAX(0, 4 * k - 5); a_ = MIN(cerca, 4 * k + 6);
    }
    double meglio = -1e30;
    for (int d = da; d < a_; d++) {
        float s = 0, e = 1e-9f;
        for (int i = 0; i < W; i++) { s += al[i] * bl[d + i]; e += bl[d + i] * bl[d + i]; }
        double c = s / sqrt(e);
        if (c > meglio) { meglio = c; v->rda = d; }
    }
    free(bl);
}

static int64_t fine_voce(const Voce *v) {
    int64_t f = v->le > v->ls ? INT64_MAX : v->inizio + (int64_t)((v->frame - v->partenza) / v->passo) + 1;
    if (v->durata >= 0) {
        int64_t g = v->inizio + v->durata + (int64_t)(((v->rpcm ? v->incrocio : v->ril) + 0.002) * SR);
        f = MIN(f, g);
        if (v->rpcm) f = MAX(f, v->inizio + v->durata + (int64_t)((v->rframe - v->rda) / v->rpasso) + 1);
    }
    return f;
}

static void rendi_pezzo(const Voce *v, int64_t fin, int64_t da, int64_t a, float *out) {
    const float *w = tab_per(v->passo), *rw = v->rpcm ? tab_per(v->rpasso) : NULL;
    Flusso f = flusso(v), r = {v->rpcm, v->rframe, 0, 0, 0, v->rcanali};
    int64_t t0 = MAX(da, v->inizio);
    int riscalda = 0;
    if (v->taglio > 0 && t0 > v->inizio) { riscalda = (int)MIN(1024, t0 - v->inizio); t0 -= riscalda; }
    int64_t t1 = MIN(a, fin);
    double g = v->taglio > 0 ? tan(M_PI * MIN(v->taglio, 21000) / SR) : 0, k = 1.35;
    float a1 = (float)(1 / (1 + g * (g + k))), a2 = (float)(g * a1), a3 = (float)(g * a2);
    float z[4] = {0};
    int64_t taglio_ril = v->durata >= 0 ? v->inizio + v->durata : INT64_MAX;
    float L[BL], R[BL];
    for (int64_t t = t0; t < t1; t += BL) {
        int n = (int)MIN(BL, t1 - t);
        int64_t rel = t - v->inizio;
        int coda = v->rpcm && t >= taglio_ril + (int64_t)(v->incrocio * SR);
        float mL[BL], mR[BL];
        memset(mL, 0, sizeof mL); memset(mR, 0, sizeof mR);
        if (!coda) {
            ricampiona(&f, v->partenza + rel * v->passo, v->passo, w, n, L, R);
            double base = t >= taglio_ril ? inviluppo(v, v->durata / SR) : 0;
            // la fine naturale del campione sfuma in 5 ms
            int64_t fondo = v->le > v->ls ? INT64_MAX : v->inizio + (int64_t)((v->frame - v->partenza) / v->passo);
            int semplice = rel >= (int64_t)((v->att + v->tenuta) * SR) + 1 && v->dec <= 0 && t + n <= taglio_ril && t + n < fondo - 240;
            for (int i = 0; i < n; i++) {
                float e;
                if (semplice) e = v->sost;
                else if (t + i < taglio_ril) e = inviluppo(v, (rel + i) / SR);
                else {
                    if (t < taglio_ril) base = inviluppo(v, v->durata / SR);
                    double u = (double)(t + i - taglio_ril) / SR;
                    if (v->rpcm) { double x = MIN(1, u / v->incrocio); e = (float)(base * 0.5 * (1 + cos(M_PI * x))); }
                    else { double x = u / v->ril; e = x >= 1 ? 0 : (float)(base * exp(-5.5 * x) * (1 - x * x * x)); }
                }
                if (t + i >= fondo - 240) e *= (float)MAX(0, fondo - t - i) / 240;
                mL[i] = L[i] * e * v->gl; mR[i] = R[i] * e * v->gr;
            }
        }
        if (v->rpcm && t + n > taglio_ril) {
            int64_t s = MAX(t, taglio_ril);
            int m = (int)(t + n - s), o = (int)(s - t);
            ricampiona(&r, v->rda + (s - taglio_ril) * v->rpasso, v->rpasso, rw, m, L, R);
            float base = inviluppo(v, v->durata / SR);
            for (int i = 0; i < m; i++) {
                double u = (double)(s + i - taglio_ril) / SR / v->incrocio;
                float e = base * (float)(u >= 1 ? 1 : 0.5 * (1 - cos(M_PI * u)));
                mL[o + i] += L[i] * e * v->rgl; mR[o + i] += R[i] * e * v->rgr;
            }
        }
        if (v->taglio > 0) for (int i = 0; i < n; i++) {
            float v3 = mL[i] - z[1], v1 = a1 * z[0] + a2 * v3, v2 = z[1] + a2 * z[0] + a3 * v3;
            z[0] = 2 * v1 - z[0]; z[1] = 2 * v2 - z[1]; mL[i] = v2;
            v3 = mR[i] - z[3]; v1 = a1 * z[2] + a2 * v3; v2 = z[3] + a2 * z[2] + a3 * v3;
            z[2] = 2 * v1 - z[2]; z[3] = 2 * v2 - z[3]; mR[i] = v2;
        }
        int salta = (int)MAX(0, MIN((int64_t)n, da - t));
        float *o = out + (t - da) * 2;
        for (int i = salta; i < n; i++) { o[2 * i] += mL[i]; o[2 * i + 1] += mR[i]; }
    }
}

int64_t ott_dimensione_voce(void) { return sizeof(Voce); }

// Ultimo frame udibile di ogni voce, per sapere quanto è lunga la coda.
int64_t ott_prepara(Voce *v, int64_t n) {
    parallelo(n, ^(size_t i) { allinea(&v[i]); });
    int64_t m = 0;
    for (int64_t i = 0; i < n; i++) m = MAX(m, fine_voce(&v[i]));
    return m;
}

#define PEZZO 32768
void ott_campionatore(const Voce *v, int64_t n, float *out, int64_t frame) {
    int64_t *fin = malloc(sizeof(int64_t) * (n + 1));
    for (int64_t i = 0; i < n; i++) fin[i] = fine_voce(&v[i]);
    tab_per(1);
    parallelo((frame + PEZZO - 1) / PEZZO, ^(size_t p) {
        int64_t da = (int64_t)p * PEZZO, a = MIN(frame, da + PEZZO);
        for (int64_t i = 0; i < n; i++)
            if (v[i].inizio < a && fin[i] > da) rendi_pezzo(&v[i], fin[i], da, a, out + da * 2);
    });
    free(fin);
}

// ───────────────────────── Sintetizzatore ─────────────────────────
// Gira a 96 kHz e scende a 48 con un FIR a semibanda: oscillatori a tabella senza aliasing, filtro ZDF, saturazione.

enum { SENO, SEGA, QUADRA, TRIANGOLO, RUMORE };
typedef struct { float onda, livello, semitoni, cent, voci, largo, stereo, pw, pwm; } Osc;
typedef struct { float port, mod, indice, dec_i, sost_i, livello, dec, vel; } Coppia; // operatori FM
typedef struct {
    Osc osc[3];
    Coppia fm[4];
    float a, d, s, r;                       // ampiezza
    float taglio, ris, env, fa, fd, fs, fr; // filtro: Hz, 0..1, ottave
    float key, velf, poli, drive;           // inseguimento, ottave per velocity, 12|24 dB, 0..1
    float lfo_hz, vib, lfo_filtro, trem, lfo_ritardo; // cent, ottave, 0..1, s
    float glide, p_semi, p_dec;             // portamento s, inviluppo di intonazione
    float click, passa_alto, velamp, sfasa; // colpo d'attacco, Hz, 0..1, fase libera
} Patch;
typedef struct { int64_t inizio, durata; float nota, da_nota, vel, pan; uint32_t seme; int32_t lega; } NotaS;

#define TL 4096
#define NM 32
static float *onde[4][NM];
static double mip_f(int m) { return 16.0 * pow(2, m / 3.0); } // frequenza massima servita dalla tabella m

static void prepara_onde(void *_) {
    (void)_;
    double *s = malloc(sizeof(double) * TL);
    for (int i = 0; i < TL; i++) s[i] = sin(2 * M_PI * i / TL);
    for (int w = 0; w < 4; w++) for (int m = 0; m < NM; m++) {
        if ((w == SENO || w == QUADRA) && m) { onde[w][m] = onde[w][0]; continue; }
        float *t = calloc(TL + 3, 4);
        int H = (int)MAX(1, MIN(TL / 4, 21500 / mip_f(m)));
        for (int i = 0; i < TL; i++) {
            double x = 0;
            if (w == SENO || w == QUADRA) x = s[i];
            else if (w == SEGA) for (int h = 1; h <= H; h++) x += s[(int64_t)i * h % TL] / h * (2 / M_PI) * (1 - 0.0 * h);
            else for (int h = 1; h <= H; h += 2) x += s[(int64_t)i * h % TL] / ((double)h * h) * ((h & 2) ? -1 : 1) * (8 / (M_PI * M_PI));
            t[i + 1] = (float)x;
        }
        t[0] = t[TL]; t[TL + 1] = t[1]; t[TL + 2] = t[2];
        onde[w][m] = t;
    }
    free(s);
}

static inline float leggi_onda(const float *t, double fase) {
    double x = fase * TL;
    int i = (int)x;
    float f = (float)(x - i);
    const float *p = t + i;
    float c1 = 0.5f * (p[2] - p[0]), c2 = p[0] - 2.5f * p[1] + 2 * p[2] - 0.5f * p[3], c3 = 0.5f * (p[3] - p[0]) + 1.5f * (p[1] - p[2]);
    return ((c3 * f + c2) * f + c1) * f + p[1];
}

static inline uint32_t caso(uint32_t *s) { *s ^= *s << 13; *s ^= *s >> 17; *s ^= *s << 5; return *s; }
static inline float casof(uint32_t *s) { return (int32_t)caso(s) * (1.0f / 2147483648.0f); }

static double adsr(double t, double fin, float a, float d, float s, float r) {
    double tt = MIN(t, fin), e;
    if (tt < a) e = tt / a;
    else e = s + (1 - s) * exp(-5 * (tt - a) / MAX(d, 1e-4));
    if (t > fin) { double x = (t - fin) / MAX(r, 1e-3); e = x >= 1 ? 0 : e * exp(-5 * x) * (1 - x * x * x); }
    return e;
}

#define FT 63
static float semib[FT];
static void prepara_fir(void *_) {
    (void)_;
    double som = 0, w[FT];
    for (int i = 0; i < FT; i++) {
        double x = i - FT / 2, u = x / (FT / 2 + 1.0);
        w[i] = (fabs(x) < 1e-9 ? 0.5 : sin(M_PI * 0.47 * x) / (M_PI * x)) * bessi0(8 * sqrt(1 - u * u)) / bessi0(8);
        som += w[i];
    }
    for (int i = 0; i < FT; i++) semib[i] = (float)(w[i] / som);
}

static int64_t fine_nota(const Patch *p, const NotaS *n) { return n->durata + (int64_t)((p->r + 0.004) * SR) + 64; }

static void voce_synth(const Patch *p, const NotaS *n, float *out) { // out: fine_nota frame, stereo
    const double OS = 2 * SR;
    int64_t tot = fine_nota(p, n) * 2;
    float *L = calloc(tot + FT, 4), *R = calloc(tot + FT, 4);
    double fin = n->durata / SR;
    uint32_t s = n->seme | 1;
    enum { MAXV = 9 };
    double fase[3][MAXV]; float pl[3][MAXV], pr[3][MAXV]; double det[3][MAXV]; float lp[3] = {0};
    for (int o = 0; o < 3; o++) {
        int U = (int)MIN(MAXV, MAX(1, p->osc[o].voci));
        for (int u = 0; u < U; u++) {
            float x = U > 1 ? 2.0f * u / (U - 1) - 1 : 0;
            fase[o][u] = U > 1 || p->sfasa > 0 ? 0.5 + 0.4999 * casof(&s) : 0;
            det[o][u] = pow(2, (p->osc[o].semitoni * 100 + p->osc[o].cent + x * p->osc[o].largo) / 1200);
            float pan = (u & 1 ? -1 : 1) * fabsf(x) * p->osc[o].stereo;
            float g = p->osc[o].livello / sqrtf(U);
            pl[o][u] = g * sqrtf(0.5f * (1 - pan)) * 1.41421f; pr[o][u] = g * sqrtf(0.5f * (1 + pan)) * 1.41421f;
        }
    }
    double ff[4][2] = {{0}};
    float z[8] = {0}, hz[4] = {0};
    double hp = p->passa_alto > 0 ? exp(-2 * M_PI * p->passa_alto / OS) : 0;
    float damp = 1 - p->velamp + p->velamp * n->vel * n->vel;
    int fm = 0;
    for (int i = 0; i < 4; i++) fm |= p->fm[i].livello > 0;
    enum { B = 16 };
    for (int64_t t = 0; t < tot; t += B) {
        double ts = t / OS;
        double lfo = sin(2 * M_PI * p->lfo_hz * ts) * (p->lfo_ritardo > 0 ? MIN(1, MAX(0, ts - p->lfo_ritardo * 0.5) / p->lfo_ritardo) : 1);
        double nota = n->nota + p->p_semi * exp(-ts / MAX(p->p_dec, 1e-4)) + p->vib * lfo / 100;
        if (p->glide > 0 && n->lega) nota += (n->da_nota - n->nota) * exp(-4 * ts / p->glide);
        double f0 = 440 * pow(2, (nota - 69) / 12) / OS;
        double e0 = adsr(ts, fin, p->a, p->d, p->s, p->r), e1 = adsr((t + B) / OS, fin, p->a, p->d, p->s, p->r);
        if (p->trem > 0) { e0 *= 1 - p->trem * 0.5 * (1 + lfo); e1 *= 1 - p->trem * 0.5 * (1 + sin(2 * M_PI * p->lfo_hz * (ts + B / OS))); }
        float bl[B] = {0}, br[B] = {0};
        int m = (int)MIN(B, tot - t);
        for (int o = 0; o < 3; o++) {
            const Osc *q = &p->osc[o];
            if (q->livello <= 0) continue;
            int w = (int)q->onda, U = (int)MIN(MAXV, MAX(1, q->voci));
            if (w == RUMORE) {
                for (int i = 0; i < m; i++) { float x = casof(&s), y = casof(&s); lp[0] = x; bl[i] += x * pl[o][0] * 0.6f; br[i] += (x * (1 - q->stereo) + y * q->stereo) * pr[o][0] * 0.6f; }
                continue;
            }
            for (int u = 0; u < U; u++) {
                double inc = f0 * det[o][u];
                if (inc > 0.24) continue;
                int mip = (int)MIN(NM - 1, MAX(0, ceil(3 * log2(inc * OS / 16.0))));
                double ph = fase[o][u];
                float gl = pl[o][u], gr = pr[o][u];
                if (w == QUADRA) {
                    const float *tb = onde[SEGA][mip];
                    double pw = MIN(0.95, MAX(0.05, q->pw + q->pwm * 0.4 * lfo));
                    for (int i = 0; i < m; i++) {
                        double p2 = ph + pw; if (p2 >= 1) p2 -= 1;
                        float x = leggi_onda(tb, ph) - leggi_onda(tb, p2);
                        bl[i] += x * gl; br[i] += x * gr;
                        ph += inc; if (ph >= 1) ph -= 1;
                    }
                } else {
                    const float *tb = onde[w][mip];
                    for (int i = 0; i < m; i++) {
                        float x = leggi_onda(tb, ph);
                        bl[i] += x * gl; br[i] += x * gr;
                        ph += inc; if (ph >= 1) ph -= 1;
                    }
                }
                fase[o][u] = ph;
            }
        }
        if (fm) for (int k = 0; k < 4; k++) {
            const Coppia *c = &p->fm[k];
            if (c->livello <= 0) continue;
            double vel = pow(n->vel, c->vel), ip = f0 * c->port, im = f0 * c->mod;
            // regola di Carson: l'indice cala dove le bande laterali supererebbero i 22 kHz
            double imax = MAX(0, (22000 / OS - ip) / MAX(im, 1e-9) - 1);
            if (ip > 0.23) continue;
            double idx = c->indice * vel * (c->sost_i + (1 - c->sost_i) * exp(-ts / MAX(c->dec_i, 1e-3)));
            double idx1 = c->indice * vel * (c->sost_i + (1 - c->sost_i) * exp(-(ts + B / OS) / MAX(c->dec_i, 1e-3)));
            idx = MIN(idx, imax) / (2 * M_PI); idx1 = MIN(idx1, imax) / (2 * M_PI);
            double am = c->livello * (c->dec > 0 ? exp(-ts / c->dec) : 1), am1 = c->livello * (c->dec > 0 ? exp(-(ts + B / OS) / c->dec) : 1);
            const float *sn = onde[SENO][0];
            for (int i = 0; i < m; i++) {
                double u = (double)i / B, x = ff[k][0] + (idx + (idx1 - idx) * u) * leggi_onda(sn, ff[k][1]);
                x -= floor(x);
                float y = leggi_onda(sn, x) * (float)(am + (am1 - am) * u);
                bl[i] += y; br[i] += y;
                ff[k][0] += ip; if (ff[k][0] >= 1) ff[k][0] -= 1;
                ff[k][1] += im; if (ff[k][1] >= 1) ff[k][1] -= 1;
            }
        }
        if (p->click > 0 && ts < 0.01) for (int i = 0; i < m; i++) { float x = casof(&s) * p->click * (float)exp(-(t + i) / OS / 0.0015); bl[i] += x; br[i] += x; }
        if (p->taglio > 0) {
            double fe = adsr(ts, fin, p->fa, p->fd, p->fs, p->fr);
            double fc = p->taglio * pow(2, p->env * fe + p->key * (nota - 60) / 12 + p->velf * (n->vel - 0.7) + p->lfo_filtro * lfo);
            fc = MIN(21000, MAX(25, fc));
            float g = (float)tan(M_PI * fc / OS), kq = 2 - 1.92f * MIN(1, p->ris);
            float a1 = 1 / (1 + g * (g + kq)), a2 = g * a1, a3 = g * a2;
            float kb = p->poli > 12 ? 1.6f : 0, b1 = 1 / (1 + g * (g + kb)), b2 = g * b1, b3 = g * b2;
            float dr = 1 + 5 * p->drive, idr = 1 / tanhf(dr) * (0.55f + 0.45f / dr) ;
            for (int c = 0; c < 2; c++) {
                float *b = c ? br : bl, *y = z + 4 * c;
                for (int i = 0; i < m; i++) {
                    float x = b[i];
                    if (p->drive > 0) x = tanhf(x * dr) * idr;
                    float v3 = x - y[1], v1 = a1 * y[0] + a2 * v3, v2 = y[1] + a2 * y[0] + a3 * v3;
                    y[0] = 2 * v1 - y[0]; y[1] = 2 * v2 - y[1]; x = v2;
                    if (kb > 0) { v3 = x - y[3]; v1 = b1 * y[2] + b2 * v3; v2 = y[3] + b2 * y[2] + b3 * v3; y[2] = 2 * v1 - y[2]; y[3] = 2 * v2 - y[3]; x = v2; }
                    b[i] = x;
                }
            }
        } else if (p->drive > 0) {
            float dr = 1 + 5 * p->drive, idr = 1 / tanhf(dr) * (0.55f + 0.45f / dr);
            for (int i = 0; i < m; i++) { bl[i] = tanhf(bl[i] * dr) * idr; br[i] = tanhf(br[i] * dr) * idr; }
        }
        if (hp > 0) for (int i = 0; i < m; i++) {
            float x = bl[i]; hz[1] = (float)(hp * (hz[1] + x - hz[0])); hz[0] = x; bl[i] = hz[1];
            x = br[i]; hz[3] = (float)(hp * (hz[3] + x - hz[2])); hz[2] = x; br[i] = hz[3];
        }
        for (int i = 0; i < m; i++) {
            float e = damp * (float)(e0 + (e1 - e0) * i / B);
            L[t + i] = bl[i] * e; R[t + i] = br[i] * e;
        }
    }
    static dispatch_once_t una;
    dispatch_once_f(&una, NULL, prepara_fir);
    int64_t N = tot / 2;
    float gl = sqrtf(0.5f * (1 - n->pan)) * 1.41421f, gr = sqrtf(0.5f * (1 + n->pan)) * 1.41421f;
    for (int64_t i = 0; i < N; i++) {
        float a = 0, b = 0;
        int64_t c = 2 * i - FT / 2;
        if (c >= 0) for (int k = 0; k < FT; k++) { a += L[c + k] * semib[k]; b += R[c + k] * semib[k]; }
        else for (int k = (int)-c; k < FT; k++) { a += L[c + k] * semib[k]; b += R[c + k] * semib[k]; }
        out[2 * i] = a * gl; out[2 * i + 1] = b * gr;
    }
    free(L); free(R);
}

int64_t ott_dimensione_patch(void) { return sizeof(Patch); }
int64_t ott_dimensione_nota(void) { return sizeof(NotaS); }
int64_t ott_fine_synth(const Patch *p, const NotaS *v, int64_t n) {
    int64_t m = 0;
    for (int64_t i = 0; i < n; i++) m = MAX(m, v[i].inizio + fine_nota(p, &v[i]));
    return m;
}

#define LOTTO 64
void ott_synth(const Patch *p, const NotaS *v, int64_t n, float *out, int64_t frame) {
    static dispatch_once_t una;
    dispatch_once_f(&una, NULL, prepara_onde);
    for (int64_t b = 0; b < n; b += LOTTO) {
        int64_t m = MIN(LOTTO, n - b);
        float *buf[LOTTO]; float **bp = buf;
        parallelo(m, ^(size_t i) {
            bp[i] = malloc(sizeof(float) * 2 * fine_nota(p, &v[b + i]));
            voce_synth(p, &v[b + i], bp[i]);
        });
        for (int64_t i = 0; i < m; i++) { // somma in ordine: deterministico
            int64_t N = MIN(fine_nota(p, &v[b + i]), frame - v[b + i].inizio);
            float *o = out + 2 * v[b + i].inizio;
            for (int64_t k = 0; k < 2 * N; k++) o[k] += buf[i][k];
            free(buf[i]);
        }
    }
}

// ───────────────────────── Corda pizzicata ─────────────────────────
// Guida d'onda (Karplus-Strong esteso): ritardo frazionario di Thiran, perdita dipendente dalla frequenza, corpo risonante.

typedef struct {
    float t60, t60_alto;   // secondi alla fondamentale e a 5 kHz
    float punto, morbido;  // punto di pizzico 0..0.5, durezza (Hz del passa basso dell'eccitazione)
    float corde, scorda;   // 1..3 corde per coro, cent
    float ottava;          // livello di una corda d'ottava (coro misto)
    float ronzio;          // ponte curvo (sitar, tanpura) 0..1
    float simp;            // corde di risonanza 0..1
    float corpo_f[6], corpo_q[6], corpo_g[6], secco;
    float pizz_rumore, ril, larghezza, bend; // rumore del plettro, s, 0..1, cent iniziali
} Corda;
int64_t ott_dimensione_corda(void) { return sizeof(Corda); }

static int64_t fine_corda(const Corda *c, const NotaS *n) {
    double lib = c->t60 * 1.15 * pow(2, -(n->nota - 57) / 24);
    return (int64_t)(MIN(lib, n->durata / SR + c->ril) * SR) + 480;
}

static void una_corda(const Corda *c, double f, float vel, uint32_t s, float g, int64_t N, int64_t fin, float *o) {
    if (f > 9000) return;
    int P = (int)(2 * SR / f) + 64;
    float *d = calloc(P, 4);
    double t60 = c->t60 * pow(2, -(12 * log2(f / 220)) / 24);
    // perdita: filtro a un polo che dà t60 alla fondamentale e t60_alto a 5 kHz
    double g0 = pow(10, -3 / (f * t60)), g5 = pow(10, -3 / (f * MIN(t60 * 0.8, c->t60_alto)));
    double w = 2 * M_PI * 5000 / SR, rap = MIN(0.9999, g5 / g0), A = rap * rap, cw = cos(w);
    double bb = 0;
    { double q = (1 - A * cw) / (1 - A); bb = q - sqrt(MAX(0, q * q - 1)); }  // |H(5k)| = rap
    double w0 = 2 * M_PI * f / SR;
    double ritf = atan2(bb * sin(w0), 1 - bb * cos(w0)) / w0;  // ritardo di fase del filtro
    double gf = (1 - bb) / sqrt(1 - 2 * bb * cos(w0) + bb * bb);
    double gg = g0 / gf;
    double tot = SR / f - ritf;
    int M = (int)(tot - 0.6);
    double fr = tot - M, ap = 0;
    // Thiran del primo ordine: ritardo di fase esatto alla fondamentale
    ap = sin((1 - fr) * w0 / 2) / sin((1 + fr) * w0 / 2);
    // eccitazione: impulso di rumore modellato + pizzico triangolare
    int E = M + 1;
    float *e = calloc(E, 4);
    double lpc = exp(-2 * M_PI * c->morbido * (0.35 + 0.9 * vel) / SR), y1 = 0, y2 = 0;
    for (int i = 0; i < E; i++) {
        double x = (double)i / E, pk = MAX(0.02, c->punto);
        double tri = x < pk ? x / pk : (1 - x) / (1 - pk);
        double xx = (x < pk ? 1 / pk : -1 / (1 - pk)) * 0.25 + casof(&s) * c->pizz_rumore + 0 * tri;
        y1 = xx + (y1 - xx) * lpc; y2 = y1 + (y2 - y1) * lpc;
        e[i] = (float)y2;
    }
    double med = 0; for (int i = 0; i < E; i++) med += e[i];
    med /= E; double en = 1e-9;
    for (int i = 0; i < E; i++) { e[i] -= (float)med; en += e[i] * e[i]; }
    float ge = (float)(0.25 / sqrt(en / E)) * g;
    int wpos = 0; double z1 = 0, ax = 0, ay = 0;
    double smorza = pow(10, -3 / (f * MAX(0.03, c->ril * 0.8)));
    for (int64_t t = 0; t < N; t++) {
        int r = wpos - M; if (r < 0) r += P;
        double x = d[r];
        double yy = ap * x + ax - ap * ay; ax = x; ay = yy;   // passatutto
        z1 = (1 - bb) * yy + bb * z1;
        double fb = z1 * (t > fin ? MIN(gg, smorza) : gg);
        if (c->ronzio > 0) { double lim = 0.10 * (1.2 - c->ronzio); if (fb > lim) fb = lim + (fb - lim) * (1 - 0.35 * c->ronzio); }
        if (t < E) fb += e[t] * ge;
        d[wpos] = (float)fb;
        if (++wpos >= P) wpos = 0;
        o[t] += (float)fb;
    }
    free(d); free(e);
}

static void voce_corda(const Corda *c, const NotaS *n, float *out) {
    int64_t N = fine_corda(c, n);
    float *a = calloc(N, 4), *b = calloc(N, 4);
    double f = 440 * pow(2, (n->nota - 69) / 12);
    int K = (int)MAX(1, c->corde);
    for (int k = 0; k < K; k++) {
        float x = K > 1 ? 2.0f * k / (K - 1) - 1 : 0;
        una_corda(c, f * pow(2, x * c->scorda / 2400), n->vel, n->seme + 77 * k, 1.0f / sqrtf(K), N, n->durata, k & 1 ? b : a);
    }
    if (c->ottava > 0) una_corda(c, f * 2 * pow(2, c->scorda / 2400), n->vel, n->seme + 991, c->ottava, N, n->durata, b);
    if (c->simp > 0) for (int k = 0; k < 3; k++) {
        static const float iv[3] = {12, 19, 24};
        Corda q = *c; q.t60 *= 1.4f; q.morbido *= 0.6f; q.ronzio = 0;
        una_corda(&q, f * pow(2, iv[k] / 12), n->vel, n->seme + 31 * k, c->simp * 0.10f, N, N, k & 1 ? a : b);
    }
    float gv = 0.25f + 0.75f * n->vel * n->vel, w = 0.5f * c->larghezza;
    double za[6][2] = {{0}}, zb[6][2] = {{0}}, k1[6], k2[6], k0[6];
    for (int i = 0; i < 6; i++) {
        double w0 = 2 * M_PI * MAX(20, c->corpo_f[i]) / SR, r = exp(-w0 / (2 * MAX(0.5, c->corpo_q[i])));
        k1[i] = 2 * r * cos(w0); k2[i] = -r * r; k0[i] = (1 - r * r) * sin(w0) * c->corpo_g[i] * 2;
    }
    double px = 0, pa[2] = {0}, pb[2] = {0}; (void)px;
    for (int64_t t = 0; t < N; t++) {
        double x = a[t], y = b[t], sx = x * c->secco, sy = y * c->secco;
        for (int i = 0; i < 6; i++) if (c->corpo_g[i] > 0) {
            double u = k0[i] * x + k1[i] * za[i][0] + k2[i] * za[i][1]; za[i][1] = za[i][0]; za[i][0] = u; sx += u;
            u = k0[i] * y + k1[i] * zb[i][0] + k2[i] * zb[i][1]; zb[i][1] = zb[i][0]; zb[i][0] = u; sy += u;
        }
        double ha = 0.9975 * (pa[1] + sx - pa[0]); pa[0] = sx; pa[1] = ha;
        double hb = 0.9975 * (pb[1] + sy - pb[0]); pb[0] = sy; pb[1] = hb;
        float fine = t > N - 480 ? (float)(N - t) / 480 : 1;
        out[2 * t] = (float)(ha * (0.5 + w) + hb * (0.5 - w)) * gv * fine * 1.41421f;
        out[2 * t + 1] = (float)(ha * (0.5 - w) + hb * (0.5 + w)) * gv * fine * 1.41421f;
    }
    free(a); free(b);
}

int64_t ott_fine_corda(const Corda *c, const NotaS *v, int64_t n) {
    int64_t m = 0;
    for (int64_t i = 0; i < n; i++) m = MAX(m, v[i].inizio + fine_corda(c, &v[i]));
    return m;
}

void ott_corda(const Corda *c, const NotaS *v, int64_t n, float *out, int64_t frame) {
    for (int64_t b = 0; b < n; b += LOTTO) {
        int64_t m = MIN(LOTTO, n - b);
        float *buf[LOTTO]; float **bp = buf;
        parallelo(m, ^(size_t i) {
            bp[i] = malloc(sizeof(float) * 2 * fine_corda(c, &v[b + i]));
            voce_corda(c, &v[b + i], bp[i]);
            for (int k = 0; k < 24; k++) bp[i][2 * k] *= k / 24.0f, bp[i][2 * k + 1] *= k / 24.0f;  // mezzo millisecondo: niente scalino
        });
        for (int64_t i = 0; i < m; i++) {
            int64_t N = MIN(fine_corda(c, &v[b + i]), frame - v[b + i].inizio);
            float *o = out + 2 * v[b + i].inizio;
            for (int64_t k = 0; k < 2 * N; k++) o[k] += buf[i][k];
            free(buf[i]);
        }
    }
}
