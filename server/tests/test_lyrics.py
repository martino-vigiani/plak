"""Le parole cantate senza il modello: rime, ricerca, versi e il loro posto sulla timeline."""
import numpy as np
import pytest

from plak.core.models import Clip, Project, Track
from plak.music import lyrics
from plak.remix.handlers import _carry
from test_core_support import home, store  # noqa: F401


def word(text, start, end=None, row=0, sure=0.9):
    return {"text": text, "start": start, "end": end or start + 0.3, "row": row, "sure": sure}


def verse(text, start=0.0, sure=0.9):
    words = [{"start": start + i * 0.4, "end": start + i * 0.4 + 0.3, "text": w} for i, w in enumerate(text.split())]
    return {"start": words[0]["start"], "end": words[-1]["end"], "text": text, "sure": sure, "words": words}


@pytest.mark.parametrize("text,tail", [("dito", "ito"), ("Città!", "a"), ("perché", "e"), ("l'amore", "ore"), ("no", "o"), ("escort", "escort"), ("esco,", "esco")])
def test_rima(text, tail):
    assert lyrics.rhyme(text) == tail


def test_rime_fra_due_testi():
    found = lyrics.rhymes([verse("mi taglia un dito"), verse("aspettano che esco", 10)], [verse("la tua amica l'ho capito"), verse("un dito", 5), verse("vado a letto", 9)])
    assert [(r["sound"], r["second"]["text"]) for r in found] == [("ito", "la tua amica l'ho capito")]    # la stessa parola non è una rima


def test_si_trova_anche_scritto_male():
    verses = [verse("E non dico, aspettano tutti che esco", 10), verse("mi sento come Pablo, esco", 30)]
    hit = lyrics.find(verses, "aspetano tutti")[0]
    assert hit["text"] == "aspettano tutti" and hit["start"] == pytest.approx(11.2) and hit["like"] > 0.9
    assert lyrics.find(verses, "che esco mi sento")[0]["text"] == "che esco mi sento"      # a cavallo di due versi
    assert lyrics.find(verses, "zebra") == [] and lyrics.find(verses, "«»") == []


def test_versi_e_doppioni():
    words = lyrics._tidy([word(" ciao", 1), word("ciao", 1.05), word("...", 1.4), word("mondo", 1.5), word("poi", 4, row=1)])
    assert [w["text"] for w in words] == ["ciao", "mondo", "poi"]
    assert lyrics.lines(words) == [[0, 1], [2, 2]]


def test_si_ascolta_solo_dove_si_canta():
    mono = np.zeros(16_000 * 6, np.float32)
    mono[16_000:32_000] = 0.5
    assert lyrics.spans(mono) == [(pytest.approx(0.7, abs=0.05), pytest.approx(2.4, abs=0.05))]
    assert lyrics.spans(np.zeros(10, np.float32)) == []


def test_le_parole_seguono_le_clip(store):
    words = [word("uno", 1), word("due", 2), word("tre", 5), word("quattro", 6)]
    lyrics.remember("ast_v", {"language": "it", "words": words, "lines": [[0, 1], [2, 3]], "version": lyrics.VERSION})
    p = Project(name="x", tracks=[Track(name="Voce", kind="audio", role="vocals", clips=[
        Clip(name="a", start=10, offset=1.5, duration=4, asset_id="ast_v"), Clip(name="b", start=20, offset=0, duration=14, asset_id="ast_v", stretch=2)])])
    rows = lyrics.sheet(p)
    assert [r["text"] for r in rows] == ["due", "tre", "uno due", "tre quattro"]
    assert rows[0]["start"] == pytest.approx(10.5) and rows[2]["start"] == pytest.approx(22)
    # l'audio raddrizzato eredita le parole, coi tempi nuovi
    q = Project(name="y", tracks=[Track(name="Voce", kind="audio", role="vocals", clips=[Clip(name="a", start=0, duration=8, asset_id="ast_v")])])
    _carry(q, q.tracks[0].id, "ast_n", lambda t: t * 1.5)
    q.tracks[0].clips = [Clip(name="n", start=2, duration=12, asset_id="ast_n")]
    assert [w["start"] for r in lyrics.sheet(q) for w in r["words"]] == pytest.approx([3.5, 5, 9.5, 11])
