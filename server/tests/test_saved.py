"""I salvati: si ritrovano, si riusano adattati, restano anche se il progetto di partenza sparisce."""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from plak.core import mixdown, saved, workers
from plak.core.errors import PlakError
from test_core_support import any_instrument, home, sine, store  # noqa: F401


@pytest.fixture()
def piano(store):
    p = store.create("Tesla", bpm=120, key="C major")
    return store.apply(p.id, [{"op": "track.add", "track": {
        "id": "trk_piano00001", "name": "Piano alla Chopin", "kind": "midi", "role": "piano", "instrument": "piano.grand", "gainDb": -4,
        "effects": [{"type": "reverb", "params": {"mix": 0.3}}],
        "clips": [{"start": 2, "duration": 4, "notes": [{"pitch": 60, "start": 0, "duration": 1}, {"pitch": 67, "start": 2, "duration": 1}]}]}}], author="claude")


def test_salva_e_riusa(store, piano):
    one = saved.save(piano.id, "trk_piano00001", note="mano sinistra larga", store=store)
    again = saved.save(piano.id, "trk_piano00001", store=store)
    assert again["id"] == one["id"] and again["note"] == "mano sinistra larga" and len(saved.listing()) == 1
    store.delete(piano.id)
    other = store.create("Altro", bpm=100, key="D major")
    done = saved.use(other.id, "copy", one["id"], store=store)
    p = store.get(other.id)
    t = p.tracks[0]
    assert t.id == done["trackId"] and t.instrument == "piano.grand" and t.effects[0].params["mix"] == 0.3
    # 120 → 100: la nota a 2 s (battuta 2) cade a 2,4 s; tonalità vicina, spostata il meno possibile
    clip = t.clips[0]
    assert clip.start + clip.notes[0].start == pytest.approx(2.4) and clip.notes[1].start - clip.notes[0].start == pytest.approx(2.4)
    assert abs(clip.transpose or clip.notes[0].pitch - 60) <= 2
    store.undo(other.id)
    assert store.get(other.id).tracks == []
    saved.remove(one["id"])
    assert saved.listing() == []
    with pytest.raises(PlakError):
        saved.get(one["id"])
    assert saved.restore(one["id"])["name"] == "Piano alla Chopin" and len(saved.listing()) == 1
    with pytest.raises(PlakError):
        saved.restore(one["id"])
    with pytest.raises(PlakError):
        saved.restore("../../progetti")


def test_solo_il_suono(store, piano):
    other = store.create("Altro", bpm=90)
    done = saved.use(other.id, "sound", project_id=piano.id, track_id="trk_piano00001", store=store)
    t = store.get(other.id).tracks[0]
    assert t.id == done["trackId"] and t.clips == [] and t.instrument == "piano.grand" and [e.type for e in t.effects] == ["reverb"]
    store.apply(other.id, [{"op": "track.add", "track": {"id": "trk_x000000001", "name": "Lead", "kind": "midi", "instrument": "synth.lead", "effects": [{"type": "delay"}]}}])
    saved.use(other.id, "sound", project_id=piano.id, track_id="trk_piano00001", onto="trk_x000000001", store=store)
    t = next(t for t in store.get(other.id).tracks if t.id == "trk_x000000001")
    assert t.instrument == "piano.grand" and [e.type for e in t.effects] == ["reverb"] and t.name == "Lead"


def test_audio_salvato_sopravvive(store):
    p = store.create("Brano", bpm=120, key="A minor")
    a = store.add_asset(p.id, sine(seconds=4))
    store.apply(p.id, [{"op": "track.add", "track": {"id": "trk_voce000001", "name": "Voce", "kind": "audio", "role": "vocals", "clips": [{"start": 0, "duration": 4, "assetId": a.id}]}}])
    one = saved.save(p.id, "trk_voce000001", store=store)
    store.delete(p.id)
    q = store.create("Nuovo", bpm=100, key="A minor")
    saved.use(q.id, "copy", one["id"], store=store)
    clip = store.get(q.id).tracks[0].clips[0]
    assert clip.asset_id == a.id and clip.stretch == pytest.approx(1.2) and store.asset_info(q.id, a.id).duration == pytest.approx(4)


def test_volume_automatizzato_segue_il_cursore(store, piano):
    points = [{"time": 0, "value": -4}, {"time": 2, "value": -10}]
    store.apply(piano.id, [{"op": "automation.set", "trackId": "trk_piano00001", "param": "gainDb", "points": points}])
    p = store.apply(piano.id, [{"op": "track.update", "trackId": "trk_piano00001", "patch": {"gainDb": -1}}])
    assert [x.value for x in p.tracks[0].automation["gainDb"]] == [-1, -7]


def human(store, name, bars=40):
    """Un brano che accelera piano: 100 → 104 bpm."""
    beats, t = [], 0.5
    for i in range(bars * 4):
        beats.append(t)
        t += 60 / (100 + 4 * i / (bars * 4))
    return store.create(name, bpm=102, key="C major", beats=beats, downbeats=beats[::4]), beats


def test_copia_in_un_brano_suonato_a_mano(store, monkeypatch):
    pool = workers.Workers()        # i processi lasciati da altri test guardano la casa di prima
    monkeypatch.setattr(workers, "workers", pool)
    p = store.create("Dritto", bpm=100, key="C major")
    a = store.add_asset(p.id, _clicks([i * 0.6 for i in range(144)], 90))
    store.apply(p.id, [
        {"op": "track.add", "track": {"id": "trk_note", "name": "Note", "kind": "midi", "role": "piano", "instrument": "piano.grand",
         "clips": [{"start": 0, "duration": 86.4, "notes": [{"pitch": 60, "start": i * 0.6, "duration": 0.3} for i in range(144)]}]}},
        {"op": "track.add", "track": {"id": "trk_audio", "name": "Colpi", "kind": "audio", "role": "drums", "clips": [{"start": 0, "duration": 90, "assetId": a.id}]}}])
    other, beats = human(store, "A mano")
    for track in ("trk_note", "trk_audio"):
        saved.use(other.id, "copy", project_id=p.id, track_id=track, store=store)
    notes, audio = store.get(other.id).tracks
    at = [notes.clips[0].start + n.start for n in notes.clips[0].notes]
    assert max(abs(x - y) for x, y in zip(at, beats)) < 0.03
    heard = mixdown.render(store.get(other.id), track_ids=[audio.id], apply_master=False)
    level = np.abs(heard[:, 0])
    hits = np.flatnonzero(level > 0.15) / 48000
    hits = hits[np.r_[True, np.diff(hits) > 0.3]]
    pool.close()
    assert len(hits) > 130 and max(min(abs(h - b) for b in beats) for h in hits[2:-2]) < 0.04


def _clicks(times, seconds):
    out = np.zeros((int(seconds * 48000), 2), np.float32)
    wave = np.sin(2 * np.pi * 1000 * np.arange(2400) / 48000) * np.exp(-np.arange(2400) / 500) * 0.6
    for t in times:
        i = round(t * 48000)
        out[i:i + 2400] += wave[:len(out) - i, None]
    return out


def test_un_segnalibro_solo_per_traccia(store, piano):
    with ThreadPoolExecutor(6) as pool:
        made = list(pool.map(lambda _: saved.save(piano.id, "trk_piano00001", store=store)["id"], range(6)))
    assert len(set(made)) == 1 and len(saved.listing()) == 1
    saved.remove(made[0])
    again = saved.save(piano.id, "trk_piano00001", store=store)
    with pytest.raises(PlakError, match="già"):
        saved.restore(made[0])
    assert [s["id"] for s in saved.listing()] == [again["id"]]


# --- insiemi ----------------------------------------------------------------------------------

TESTO = "La base tace per un movimento e resta la voce, poi rientra tutto insieme e si apre. Funziona per il vuoto, non per il volume."


@pytest.fixture()
def moment(store, monkeypatch):
    """120 bpm: basso fino a battuta 4, muto nella 5, di nuovo dalla 6; il coro entra alla 6."""
    pool = workers.Workers()
    monkeypatch.setattr(workers, "workers", pool)
    p = store.create("Assurdo", bpm=120, key="C major")
    tone = store.add_asset(p.id, sine(seconds=20))
    clip = lambda a, b: {"start": a, "duration": b - a, "offset": a, "assetId": tone.id}    # noqa: E731
    store.apply(p.id, [
        {"op": "track.add", "track": {"id": "trk_basso00001", "name": "Basso", "kind": "audio", "role": "bass", "clips": [clip(0, 8), clip(10, 20)]}},
        {"op": "track.add", "track": {"id": "trk_coro000001", "name": "Coro", "kind": "audio", "role": "other", "effects": [{"type": "reverb", "params": {"mix": 0.2}}], "clips": [clip(10, 14)]}},
        {"op": "track.add", "track": {"id": "trk_note000001", "name": "Violini", "kind": "midi", "role": "other", "instrument": "piano.grand", "clips": [
            {"start": 0, "duration": 20, "notes": [{"pitch": 72, "start": 2, "duration": 1}, {"pitch": 76, "start": 10, "duration": 1}, {"pitch": 79, "start": 12, "duration": 1}]}]}}])
    yield p
    pool.close()


def test_un_insieme_tiene_i_suoi_pezzi(store, moment):
    pieces = {"trk_coro000001": "entra dopo il vuoto", "trk_note000001": "sale"}
    made = saved.save_together(moment.id, pieces, "Il momento assurdo", TESTO, 8, 12, store=store)
    assert made["kind"] == "insieme" and made["trackId"] is None and [q["name"] for q in made["pieces"]] == ["Coro", "Violini"] and made["pieces"][0]["note"] == "entra dopo il vuoto"
    assert [s["id"] for s in saved.listing()] == [made["id"]]           # i pezzi non sono salvati a sé
    data = saved.get(made["id"])
    rows = {line.split("  ")[-1]: line.split("  ")[1] for line in data["scena"].splitlines() if line.startswith("  ")}
    assert rows["Coro"].startswith("····|····|9") and rows["Basso"].split("|")[1] == "····" and "·" not in rows["Basso"].split("|")[0]
    assert saved.heard(made["id"]).stat().st_size > 1000
    # rifatto con lo stesso nome si aggiorna, e una traccia salvata a sé resta un'altra cosa
    again = saved.save_together(moment.id, {"trk_note000001": "sale"}, "il momento ASSURDO", TESTO, 8, 12, store=store)
    assert again["id"] == made["id"] and len(again["pieces"]) == 1 and not list((saved.folder() / made["id"] / "assets").glob("*.flac"))
    saved.save(moment.id, "trk_coro000001", store=store)
    assert len(saved.listing()) == 2
    store.delete(moment.id)
    saved.remove(made["id"])
    assert [s["name"] for s in saved.listing()] == ["Coro"] and saved.restore(made["id"])["kind"] == "insieme"


def test_un_insieme_si_porta_dove_serve(store, moment):
    made = saved.save_together(moment.id, {"trk_coro000001": "", "trk_note000001": ""}, "Momento", TESTO, 8, 12, store=store)
    other = store.create("Altro", bpm=100, key="C major")
    done = saved.use(other.id, "copy", made["id"], at=24.0, store=store)      # battuta 11
    p = store.get(other.id)
    assert [t.name for t in p.tracks] == ["Coro", "Violini"] and done["trackIds"] == [t.id for t in p.tracks]
    coro, violini = p.tracks
    # nel suo brano il coro entra una battuta dopo l'inizio del tratto, e dura fino alla fine del tratto
    assert coro.clips[0].start == pytest.approx(26.4, abs=0.02) and coro.clips[0].duration == pytest.approx(2.4, abs=0.05)
    assert [round(c.start + n.start, 1) for c in violini.clips for n in c.notes] == [26.4]
    store.undo(other.id)
    assert store.get(other.id).tracks == []         # una modifica sola
    one = saved.use(other.id, "copy", made["id"], track_id="trk_note000001", store=store)
    assert len(store.get(other.id).tracks) == 1 and one["trackIds"] == [one["trackId"]]
    saved.use(other.id, "sound", made["id"], track_id="trk_note000001", store=store)
    assert store.get(other.id).tracks[1].instrument == "piano.grand"
    with pytest.raises(PlakError, match="insieme"):
        saved.use(other.id, "sound", made["id"], store=store)


@pytest.mark.parametrize("change, said", [({"note": " "}, "testo"), ({"end": 7}, "tratto"), ({"pieces": {}}, "tracce"), ({"pieces": {"trk_x": ""}}, "non esiste"), ({"note": "x" * 4001}, "caratteri")])
def test_un_insieme_a_meta_non_si_salva(store, moment, change, said):
    args = {"pieces": {"trk_coro000001": ""}, "name": "Momento", "note": TESTO, "start": 8, "end": 12, **change}
    with pytest.raises(PlakError, match=said):
        saved.save_together(moment.id, store=store, **args)
    assert saved.listing() == []
