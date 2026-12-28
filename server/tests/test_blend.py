"""Dissolvenza fra due basi e aggancio fra due voci: si misura ciò che si sente, non le operazioni."""
import numpy as np
import pytest

from plak.core import mixdown
from plak.core.models import SAMPLE_RATE as SR
from plak.music import lyrics
from plak.remix import blend, hear, joined
from test_core_support import home, store  # noqa: F401
from test_seam import FIRST, SECOND, Bench, pad, sing, tap, words


def rms(p, ids, a, b):
    x = mixdown.render(p, a, b, track_ids=ids, apply_master=False)
    return 20 * np.log10(max(1e-6, float(np.sqrt(np.mean(x ** 2)))))


def by(p, name):
    return next(t for t in p.tracks if t.name == name)


@pytest.fixture
def two(store):  # noqa: F811
    b = Bench(store)
    for who, freq in (("Uno", 300.0), ("Due", 500.0)):
        b.track(f"Melodia · {who}", "other", [dict(assetId=b.asset(pad(32, freq)), start=0, duration=32)])
        b.track(f"Basso · {who}", "bass", [dict(assetId=b.asset(pad(32, freq / 4)), start=0, duration=32)])
    b.track("Voce · Uno", "vocals", [dict(assetId=b.asset(pad(32, 700.0)), start=0, duration=32)])
    return b


def test_dissolvenza_si_sente(store, two):  # noqa: F811
    p = store.get(two.p.id)
    a, b = blend.group(p, "Uno"), blend.group(p, "base due")
    assert [t.name for t in a] == ["Melodia · Uno", "Basso · Uno"]
    voice = rms(p, [by(p, "Voce · Uno").id], 0, 32)
    ops, notes = blend.plan(p, a, b, 8, 16, sweep=False)
    p = store.apply(p.id, ops, author="claude")
    one, two_, low1, low2 = (by(p, n).id for n in ("Melodia · Uno", "Melodia · Due", "Basso · Uno", "Basso · Due"))
    full = rms(p, [one], 1, 7)
    assert rms(p, [two_], 1, 7) < -70 and rms(p, [one], 17, 30) < -70 and rms(p, [two_], 17, 30) == pytest.approx(full, abs=0.3)
    assert rms(p, [one], 11.9, 12.1) == pytest.approx(full - 3, abs=0.6) and rms(p, [two_], 11.9, 12.1) == pytest.approx(full - 3, abs=0.6)
    assert rms(p, [one, two_], 11.5, 12.5) == pytest.approx(full, abs=0.7)      # il totale non cala
    assert rms(p, [low1], 8, 11.5) > -30 and rms(p, [low1], 12.2, 30) < -70 and rms(p, [low2], 8, 11.4) < -60 and rms(p, [low2], 12.2, 30) > -30     # i bassi si scambiano
    assert rms(p, [by(p, "Voce · Uno").id], 0, 32) == pytest.approx(voice, abs=0.01)
    m = blend.measure(p, [one, low1], [two_, low2], 8, 16, mixdown.render)
    assert 2 <= m["together"] <= 6 and m["swing"] < 3 and any("bassi" in n for n in notes)


def test_dissolvenza_andata_ritorno_e_resto(store, two):  # noqa: F811
    p = store.get(two.p.id)
    store.apply(p.id, [{"op": "automation.set", "trackId": by(p, "Melodia · Uno").id, "param": "gainDb", "points": [{"time": 0, "value": -6}, {"time": 32, "value": -6}]}], label="x")
    p = store.get(p.id)
    ops, _ = blend.plan(p, blend.group(p, "Uno"), blend.group(p, "Due"), 4, 8, 16, 20, keep_a=-12)
    p = store.apply(p.id, ops, author="claude")
    one, two_ = by(p, "Melodia · Uno").id, by(p, "Melodia · Due").id
    start = rms(p, [one], 1, 3)
    assert rms(p, [one], 9, 15) == pytest.approx(start - 12, abs=0.3) and rms(p, [one], 21, 31) == pytest.approx(start, abs=0.2)
    assert rms(p, [two_], 21, 31) < -70 and rms(p, [two_], 9, 15) > -30
    assert len([e for t in p.tracks for e in t.effects]) == 1        # il filtro di chi entra, non sul basso
    ops, _ = blend.plan(p, blend.group(p, "Uno"), blend.group(p, "Due"), 4, 10, 16, 20)
    assert not any(o["op"] == "effect.add" for o in ops)             # rifatta, usa quello che c'è


def test_dissolvenza_rifiuta(store, two):  # noqa: F811
    p = store.get(two.p.id)
    clip = by(p, "Melodia · Due").clips[0]
    p = store.apply(p.id, [{"op": "clip.update", "trackId": t.id, "clipId": t.clips[0].id, "patch": {"duration": 6}} for t in p.tracks if "Due" in t.name], author="claude")
    with pytest.raises(blend.BlendError, match="suona a 0.0-6.0"):
        blend.plan(p, blend.group(p, "Uno"), blend.group(p, "Due"), 8, 16)
    with pytest.raises(blend.BlendError, match="Uno, Due"):
        blend.group(p, "Voce · Uno")
    with pytest.raises(blend.BlendError, match="tutte e due"):
        blend.plan(p, blend.group(p, "Uno"), blend.group(p, "Uno"), 8, 16)
    assert clip


def test_la_base_tagliata_si_allunga(store, two):  # noqa: F811
    p = store.get(two.p.id)
    cut = lambda t, **patch: {"op": "clip.update", "trackId": t.id, "clipId": t.clips[0].id, "patch": patch}  # noqa: E731
    p = store.apply(p.id, [cut(t, start=16, offset=16, duration=10) if "Due" in t.name else cut(t, duration=12) for t in p.tracks if "Voce" not in t.name], author="claude")
    longer, ops, notes = blend.reach(p, blend.group(p, "Uno"), blend.group(p, "Due"), 8, 15, None, None, lambda a: 32.0)
    assert len(ops) == 4 and len(notes) == 2
    p = store.apply(p.id, ops, author="claude")
    one, two_ = by(p, "Melodia · Uno").clips[0], by(p, "Melodia · Due").clips[0]
    assert (one.duration, two_.start, two_.offset, two_.duration) == (15, 8, 8, 18) == (15, *(getattr(next(t for t in longer.tracks if t.name == "Melodia · Due").clips[0], k) for k in ("start", "offset", "duration")))
    # oltre la registrazione non si va
    _, ops, _ = blend.reach(p, blend.group(p, "Uno"), blend.group(p, "Due"), 8, 30, None, None, lambda a: 17.0)
    assert {o["patch"]["duration"] for o in ops} == {17}


def test_dissolvenza_sostituisce_quella_di_prima(store, two):  # noqa: F811
    """Un remix nasce con le sue curve: la dissolvenza nuova prende il loro posto, non ci si moltiplica."""
    p = store.get(two.p.id)
    fade = {"Uno": [(0, -3), (6, -3), (11, -100), (32, -100)], "Due": [(0, -100), (12, -100), (14, 0), (32, 0)]}
    p = store.apply(p.id, [{"op": "automation.set", "trackId": t.id, "param": "gainDb", "points": [{"time": x, "value": y} for x, y in fade[t.name[-3:]]]} for t in p.tracks if "Voce" not in t.name], label="x")
    a, b = blend.group(p, "Uno"), blend.group(p, "Due")
    ops, notes = blend.plan(p, a, b, 8, 20, sweep=False, together=6)
    p = store.apply(p.id, ops, author="claude")
    one, two_ = by(p, "Melodia · Uno").id, by(p, "Melodia · Due").id
    before, after = rms(p, [one], 0.5, 5), rms(p, [two_], 21, 31)
    assert rms(p, [one], 6.5, 7.9) == pytest.approx(before, abs=0.2)        # dove la vecchia calava prima dell'inizio nuovo, è tornata piena
    assert rms(p, [one], 11.5, 16.5) == pytest.approx(before - 3, abs=0.4) and rms(p, [two_], 11.5, 16.5) == pytest.approx(after - 3, abs=0.4)
    assert rms(p, [one], 20.5, 31) < -70 and rms(p, [two_], 0, 7.9) < -70
    assert blend.measure(p, [one], [two_], 8, 20, mixdown.render)["together"] >= 6 and any("sostituisce" in n for n in notes)
    with pytest.raises(blend.BlendError, match="almeno 12 s"):
        blend.plan(p, a, b, 8, 12, together=10)


# --- aggancio fra due voci ---

def ear(*known):
    """Chi ascolta: riconosce ogni isola di voce dall'altezza e dal posto nella registrazione da cui viene."""
    def listen(audio, language="", hint="", progress=None, cancelled=None):
        out = []
        for a, b in lyrics.islands(audio):
            x = audio[int(a * SR):int(b * SR), 0]
            spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), SR))
            f = float(np.argmax(spec))
            text = min(((abs(f - g), t) for said, _ in known for g, t in said), default=(99, ""))
            if text[0] < 4:
                out.append({"text": text[1], "start": a + 0.01, "end": b, "sure": 0.9})
        return {"language": "it", "words": out, "lines": []}
    return listen


def voice(texts, base, start=0.5, step=0.5, length=0.38):
    """Ogni parola ha la sua nota, così chi ascolta sa qual è."""
    said = [(start + i * step, start + i * step + length, t) for i, t in enumerate(texts)]
    seconds = said[-1][1] + 1
    audio = sum(sing([w], seconds, base + 12 * i) for i, w in enumerate(said))
    return audio, said, ([(base + 12 * i, t) for i, t in enumerate(texts)], None)


@pytest.fixture
def sung(store):  # noqa: F811
    b = Bench(store)
    one, said1, key1 = voice(FIRST, 200.0)
    two, said2, key2 = voice(SECOND, 500.0, start=0.75)
    late = [(a - 0.12, e, t) for a, e, t in said2]       # il testo letto segna gli attacchi in anticipo, come succede davvero
    b.track("Voce · Uno", "vocals", [dict(assetId=b.asset(one, said1), start=0, duration=len(one) / SR)])
    b.track("Voce · Due", "vocals", [dict(assetId=b.asset(two, late), start=10, duration=len(two) / SR)])
    return b, ear(key1, key2)


def test_aggancio_a_tempo_e_verificato(store, sung):  # noqa: F811
    b, listen = sung
    p = store.get(b.p.id)
    made = joined.plan(p, "aspettano tutti che", "escort trappando", listen=listen)
    # «che» finisce a 4,88 + … ; «escort» stava a 10 + 0,75 + 5 × 0,5
    end = 0.5 + 9 * 0.5 + 0.38
    assert made["exact"] and made["end"] == pytest.approx(end, abs=0.02) and made["gap"] < 0.6
    assert abs(made["beats"] * 4 - round(made["beats"] * 4)) < 1e-6
    p = store.apply(p.id, made["ops"], author="claude")
    seen = joined.check(p, made, listen=listen)
    assert seen["ok"], seen
    text = " ".join(w["text"] for w in hear.sung(p, 0, 12, None, None, listen))
    assert text.startswith("questa sera sono assente e non dico aspettano tutti che escort trappando come pablo pablo")
    assert made["removed"] and "esco" in made["removed"][0]["text"]


def test_aggancio_porta_la_base(store, sung):  # noqa: F811
    b, listen = sung
    p = store.get(b.p.id)
    voce = by(p, "Voce · Due").clips[0]
    base = b.asset(pad(30, 300.0))
    b.track("Batteria · Due", "drums", [dict(assetId=base, start=0, duration=3, offset=0), dict(assetId=base, start=10, duration=voce.duration, offset=0)])
    b.track("Basso · Uno", "bass", [dict(assetId=base, start=10, duration=5, offset=0)])
    p = store.get(b.p.id)
    # la voce attacca dalla sua prima parola: non resta niente indietro
    made = joined.plan(p, "aspettano tutti che", "esco ho visto", listen=listen)
    q = store.apply(p.id, made["ops"], author="claude")
    drums, clip = by(q, "Batteria · Due").clips, by(q, "Voce · Due").clips[-1]
    moved = next(c for c in drums if c.start > 1)
    assert made["band"] == ["Batteria · Due"] and moved.start - moved.offset == pytest.approx(clip.start - clip.offset, abs=0.002)
    assert by(q, "Basso · Uno").clips[0].start == 10 and drums[0].duration == pytest.approx(3, abs=0.01)
    # se altre frasi della stessa voce restano dov'erano, la base resta con loro
    made = joined.plan(p, "aspettano tutti che", "la tua tipa", listen=listen)
    assert not made["band"] and "altre parti cantate" in made["stays"]
    assert not joined.plan(p, "aspettano tutti che", "esco ho visto", band=False, listen=listen)["band"]


def test_aggancio_fino_a_e_respiro(store, sung):  # noqa: F811
    b, listen = sung
    p = store.get(b.p.id)
    made = joined.plan(p, "non dico", "la tua tipa", until="tipa", breath=0.3, listen=listen)
    p = store.apply(p.id, made["ops"], author="claude")
    text = " ".join(w["text"] for w in hear.sung(p, 0, 9, None, None, listen))
    assert "non dico la tua tipa" in text and "escort" not in text.split("tipa")[1].split()[:1] and made["gap"] >= 0.29
    assert all(w["end"] - w["start"] > 0.3 for w in hear.sung(p, 0, 9, None, None, listen))        # nessuna parola a metà


def test_aggancio_su_parole_tagliate_via(store, sung):  # noqa: F811
    b, listen = sung
    p = store.get(b.p.id)
    t = by(p, "Voce · Uno")
    p = store.apply(p.id, [{"op": "clip.update", "trackId": t.id, "clipId": t.clips[0].id, "patch": {"duration": 4.05}}], label="x")     # finisce prima di «tutti che»
    made = joined.plan(p, "aspettano tutti che", "escort trappando", listen=listen)
    p = store.apply(p.id, made["ops"], author="claude")
    assert made["restored"] and joined.check(p, made, listen=listen)["ok"]
    assert "aspettano tutti che escort trappando" in " ".join(w["text"] for w in hear.sung(p, 0, 9, None, None, listen))
    # un'altra voce che canta proprio lì sopra tace finché la frase non è finita
    b.track("Coro", "vocals", [dict(assetId=store.get(b.p.id).tracks[1].clips[0].asset_id, start=4.2, duration=3.0)])
    q = store.apply(b.p.id, [{"op": "clip.update", "trackId": t.id, "clipId": t.clips[0].id, "patch": {"duration": 4.05}}], label="x")
    made = joined.plan(q, "aspettano tutti che", "escort trappando", voice_then=by(q, "Voce · Due").id, listen=listen)
    q = store.apply(q.id, made["ops"], author="claude")
    assert made["restored"] and joined.check(q, made, listen=listen)["ok"]
    assert all(c.start >= made["start"] - 0.02 or c.start + c.duration <= 4.06 for c in by(q, "Coro").clips)
    # parole che si somigliano soltanto non bastano
    with pytest.raises(joined.JoinError, match="la più simile è"):
        joined.plan(p, "assetati tanti chi", "escort", listen=listen)


def test_aggancio_che_non_si_puo(store, sung):  # noqa: F811
    b, listen = sung
    p = store.get(b.p.id)
    with pytest.raises(joined.JoinError, match="non trovo «zanzibar"):
        joined.plan(p, "zanzibar kilimangiaro", "escort", listen=listen)
    with pytest.raises(joined.JoinError, match="far attaccare"):
        joined.plan(p, "tutti che", "zanzibar kilimangiaro", listen=listen)
    said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("taglia un dito poi esco".split())]
    assert "poi" in joined.follows(said, "un dito", "esco", 1)["why"]
    assert joined.follows(said[:3] + said[4:], "un dito", "esco", 1)["ok"]


def test_aggancio_scarta_la_sillaba_di_prima():
    made = {"start": 10.0}
    seen = {"ok": False, "between": "Sto", "first_between": 9.99, "start": 10.14}
    assert joined.stuck(made, seen) == 0.14
    assert joined.stuck(made, {**seen, "ok": True}) == 0
    assert joined.stuck(made, {**seen, "between": "mi sento"}) == 0          # parole intere: non è una sillaba
    assert joined.stuck(made, {**seen, "first_between": 9.7}) == 0           # viene dalla prima voce
    assert joined.stuck(made, {"ok": False, "heard": "", "gap": None, "why": "x"}) == 0


def test_un_attacco_secco_non_e_una_parola():
    said = [{"text": "dito", "start": 1.0, "end": 1.4}, {"text": "Ho", "start": 1.75, "end": 1.8}, {"text": "la", "start": 1.8, "end": 1.95}, {"text": "tipa", "start": 1.95, "end": 2.6}]
    assert joined.follows(said, "dito", "la tipa", 0.5)["ok"]
    said[1]["start"] = 1.6
    assert joined.follows(said, "dito", "la tipa", 0.5)["between"] == "Ho"
