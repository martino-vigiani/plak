"""Songs that are not in Plak: the catalog and the lyrics are made up here, nothing goes online."""
import re
import threading

import pytest

from plak.core.errors import NotFound
from plak.core.jobs import JobError, JobContext
from plak.core.models import Job
from plak.songs import handlers, library, match

REST = handlers._go_on
LYRICS = {
    1: "[00:10.00] Conto le stelle dal balcone\n[00:13.00] La luna non mi dice il nome\n[00:16.00]\n[00:20.00] Giro la chiave nella serratura\n[00:23.00] (yeah)",
    2: "[00:05.00] Serratura rotta, porta aperta\n[00:08.00] Cammino piano sulla coperta (ehi)\n[00:20.00] Serratura rotta, porta aperta",
    3: "[00:05.00] Niente da dire a nessuno\n[00:08.00] Sempre la solita gente\n[00:11.00] Lanterna spenta nel fumo",
}
TRACKS = [
    {"id": 1, "title": "Balcone", "duration": 180, "rank": 9, "artist": {"name": "Nora"}, "contributors": [{"name": "Nora"}]},
    {"id": 11, "title": "Balcone (Live)", "duration": 200, "rank": 8, "artist": {"name": "Nora"}},
    {"id": 2, "title": "Porta (feat. Elio)", "title_short": "Porta", "duration": 170, "rank": 7, "artist": {"name": "Nora"}, "contributors": [{"name": "Nora"}, {"name": "Elio"}]},
    {"id": 3, "title": "Fumo", "duration": 160, "rank": 5, "artist": {"name": "Nora"}},
]


@pytest.fixture
def online(monkeypatch, tmp_path):
    asked = []

    def get(url, **params):
        asked.append((url, params))
        if url.endswith("/search/artist"):
            return {"data": [{"id": 7, "name": "Nora", "nb_fan": 1000}] if params["q"].lower().startswith("nora") else []}
        if url.endswith("/top"):
            return {"data": TRACKS}
        if url.endswith("/related"):
            return {"data": [{"name": "Elio"}, {"name": "Zeno"}]}
        if url.endswith("/api/get"):
            return {"syncedLyrics": next((LYRICS[t["id"]] for t in TRACKS if params["track_name"] == t.get("title_short", t["title"]) and t["id"] in LYRICS), None)}
        return {"data": []} if url.endswith("/search") and "deezer" in url else []

    monkeypatch.setenv("PLAK_HOME", str(tmp_path))
    monkeypatch.setattr(library, "_get", get)
    monkeypatch.setattr(library, "FEW", 0)
    monkeypatch.setattr(library, "measure", lambda track: {1: (140.0, "A minor"), 2: (71.0, "A minor"), 3: (100.0, "D# minor")}[track])
    library._seen.clear()
    monkeypatch.setattr(handlers, "_go_on", lambda ctx: None)
    handlers._unknown.clear()
    return asked


class Store:
    def __init__(self, project=None, source=()):
        self.project, self.source = project, source

    def get(self, pid):
        if not self.project:
            raise NotFound(pid)
        return self.project

    def list_projects(self):
        return [{"source": {"url": "https://x", "artist": a}} for a in self.source]


def ask(store=None, **params):
    return handlers.find(JobContext(Job(type="songs.find"), store or Store()), **params)


def test_an_artist_is_learned_once_without_live_and_remixes(online):
    shelf = library.learn("nora")
    assert [t["title"] for t in shelf["tracks"]] == ["Balcone", "Porta", "Fumo"]
    assert shelf["tracks"][1]["artists"] == ["Nora", "Elio"] and shelf["tracks"][0]["lines"][0] == [10.0, "Conto le stelle dal balcone"]
    assert library.missing(["NORA", "Elio"]) == ["Elio"]
    before = sum("/api/" in url for url, _ in online)
    library.learn("nora")
    assert sum("/api/" in url for url, _ in online) == before       # the lyrics are not asked again


def test_a_stop_halfway_keeps_what_there_is(online, monkeypatch):
    def broken(*_):
        raise library.SongsError("no")

    monkeypatch.setattr(library, "_lyrics", broken)
    with pytest.raises(library.SongsError):
        library.learn("Nora")
    assert library.missing(["Nora"]) == ["Nora"] and len(library.shelf_of("Nora")["tracks"]) == 3


def test_who_says_these_words(online):
    got = ask(artists=["Nora"], words=["serrature", "luna"])
    assert [s["title"] for s in got["songs"]] == ["Balcone", "Porta"]
    assert [(x["t"], x["times"]) for x in got["songs"][1]["lines"]] == [(5.0, 2)]          # the plural counts, a repeated line is one
    assert [s["bpm"] for s in got["songs"]] == [140, 71] and not library.find_title("Fumo").get("measured")      # only those worth it, before answering
    assert ask(words=["mongolfiera"])["songs"] == []


def test_the_lines_of_one_song(online):
    library.learn("Nora")
    got = ask(song="porta nora", start=8, end=19)
    assert got["song"]["title"] == "Porta" and got["song"]["bpm"] == 71 and got["lines"] == [[8.0, "Cammino piano sulla coperta (ehi)"]]


def test_where_two_songs_meet(monkeypatch):
    monkeypatch.setattr(match, "WORDS", 0)
    one = match.mine([{"start": 30, "end": 32, "text": "ho cambiato pure la serratura", "sure": 0.9}, {"start": 34, "end": 36, "text": "dormo sotto una coperta", "sure": 0.9}])
    texts = [match.verses(library.parse(LYRICS[n])) for n in (1, 2, 3)]
    rare = match.Rarity(texts)
    meet = match.best(match.meetings(one, texts[1], rare))
    assert (meet[0]["kind"], meet[0]["what"], meet[0]["one"]["end"], meet[0]["two"]["t"]) == ("chain", "serratura", 32, 5.0)
    assert not match.meetings(one, texts[2], rare)
    assert match.is_same_song(texts[0] * 2, texts[0]) and not match.is_same_song(texts[0], texts[1])


def test_words_and_plurals():
    assert match.same("fratello", "fratelli") and match.same("rosa", "rose") and not match.same("testa", "testo") and not match.same("testi", "testa")


def test_the_same_flow_stands_out():
    beat = 0.5
    song = lambda pattern: match.verses([[i * 2.0, " ".join(["la"] * n)] for i, n in enumerate(pattern * 6)])  # noqa: E731
    mine, twin, other = song([4, 12, 3, 9]), song([4, 12, 3, 9]), [song([n, 8, 8, n]) for n in (6, 7, 8, 9, 10)]
    got = match.flows(match.shape(mine, beat), [match.shape(s, beat) for s in (*other, twin)])
    assert max(got, key=lambda j: got[j]["score"]) == 5 and got[5]["what"] == 100
    assert match.shape([], beat)[0] == [] and match.flows(match.shape([], beat), [match.shape(twin, beat)]) == {}


def test_half_and_double_are_the_same_tempo():
    assert match.tempo(70, 140) == 0 and round(match.tempo(140, 71), 1) == -1.4 and match.beat_of(140) == match.beat_of(70)
    assert match.move("A minor", "C major") == 0 and match.move("A minor", "") is None


def test_the_artists_of_the_user_come_by_themselves_and_channels_do_not_stop_it(online):
    got = ask(Store(source=["Nora - Topic", "SomeChannel"]), words=["luna"])
    assert got["songs"][0]["title"] == "Balcone" and got["notes"] == [] and got["near"] == ["Elio", "Zeno"]
    handlers._unknown.clear()
    ask(Store(source=["Nora - Topic", "Norah x Zed"]), words=["luna"])       # the catalog answers with somebody else
    assert [s["name"] for s in library.shelves()] == ["Nora"]
    handlers._unknown.add("somechannel")
    asked = len(online)
    ask(Store(source=["Nora - Topic", "SomeChannel"]), words=["luna"])
    assert len(online) == asked        # neither is looked for again


def test_an_unknown_artist_is_said(online):
    with pytest.raises(JobError, match="Zzz"):
        ask(artists=["Zzz"], words=["luna"])


def test_waits_when_the_catalog_says_so(monkeypatch):
    import io
    import urllib.error

    answers, slept = [urllib.error.HTTPError("u", 429, "", {"Retry-After": "7"}, None), io.BytesIO(b'{"a": 1}')], []

    def opened(*_, **__):
        x = answers.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    monkeypatch.setattr(library.urllib.request, "urlopen", opened)
    monkeypatch.setattr(library.time, "sleep", slept.append)
    assert library._get("https://lrclib.net/api/get") == {"a": 1} and 7 <= slept[0] <= 9.2


def test_nothing_personal_goes_online():
    assert not re.search(r"plak|@", " ".join(library.AGENT.values()), re.I)



def test_the_other_songs_are_measured_after_the_answer(online, monkeypatch):
    library.learn("Nora")
    REST(JobContext(Job(type="songs.find"), Store()))
    for t in [t for t in threading.enumerate() if t.name == "songs"]:
        t.join(5)
    assert {x["title"]: x["bpm"] for x in library.songs()} == {"Balcone": 140, "Porta": 71, "Fumo": 100} and not library.missing(["Nora"])
