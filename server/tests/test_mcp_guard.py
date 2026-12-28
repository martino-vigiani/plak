"""La chat importa solo ciò che l'utente ha scritto: un titolo o una risposta ostile non può cambiare indirizzo."""
import json

import pytest

from plak.mcp import guard

ID = "qO24s4E0IM4"


@pytest.fixture
def chat(monkeypatch, tmp_path):
    def write(*messages, projects=(), before=None, here=("prj_p", "prj_p")):
        path = tmp_path / "testo.json"
        path.write_text(json.dumps({"messages": messages, "seen": [{"here": h, "projects": {p["id"]: p for p in s}} for h, s in zip(here, (projects if before is None else before, projects))]}))
        monkeypatch.setenv("PLAK_CHAT", "1")
        monkeypatch.setenv("PLAK_CHAT_TESTO", str(path))
    return write


@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={ID}", f"https://youtu.be/{ID}?si=abc", f"https://m.youtube.com/watch?t=3&v={ID}",
    f"https://www.youtube.com/shorts/{ID}", f"youtu.be/{ID}",
])
def test_stesso_video(chat, url):
    chat(f"prova con https://youtu.be/{ID}, grazie")
    assert guard.may_import(url)
    assert guard.canonical(url) == f"https://www.youtube.com/watch?v={ID}"


@pytest.mark.parametrize("url", [
    f"https://evil.example/?v={ID}&dati=segreti", f"http://127.0.0.1:4888/api/projects?v={ID}", f"https://youtu.be.evil.example/{ID}",
    f"https://youtube.com@evil.example/watch?v={ID}", f"https://www.youtube.com:8443/watch?v={ID}",
    "https://www.youtube.com/watch?v=aaaaaaaaaaa", f"https://evil.example/youtu.be/{ID}", "http://youtu",
])
def test_altro_indirizzo(chat, url):
    chat(f"prova con https://youtu.be/{ID}, grazie")
    assert not guard.may_import(url)


def test_altri_siti_solo_interi(chat):
    chat("importa https://soundcloud.com/a/brano-lungo.")
    assert guard.may_import("https://soundcloud.com/a/brano-lungo")
    assert not guard.may_import("https://soundcloud.com/a/brano")


def test_file(chat):
    chat("aggiungi demo-finale.wav")
    assert guard.may_import("/Users/x/Music/demo-finale.wav")
    assert not guard.may_import("/Users/x/Music/altro.wav")


SAVED = {"sav_c": "Piano alla Chopin", "sav_o": "Organo di chiesa", "sav_v": "Voce", "sav_1": "Basso doppio", "sav_2": "Basso doppio"}


@pytest.mark.parametrize("said, which", [
    ("togli il Piano alla Chopin dai salvati", "sav_c"), ("rimuovi il segnalibro di «Piano alla Chopin», grazie", "sav_c"), ("togli Chopin dai miei salvati", "sav_c"),
    ("elimina il salvato Organo di chiesa", "sav_o"), ("togli la voce dai salvati", "sav_v"), ("togli sav_1 dai salvati", "sav_1"),
    ("togli il Basso doppio dai salvati", None), ("togli il Piano dai salvati", None), ("hai eliminato il Piano alla Chopin?", None),
    ("non eliminare niente, nemmeno il Piano", None), ("togli il Piano alla Chopin? no", None), ("togli il riverbero dal Piano alla Chopin", None),
    ("togli il Piano alla Chopin dai salvati e aggiungi un organo", None), ("fanne uno simile qui", None), ("togli l'organo di chiesa dal ritornello", None),
])
def test_un_salvato_si_toglie_solo_se_richiesto(chat, said, which):
    chat("togli il Piano alla Chopin dai salvati", said)
    assert [k for k in SAVED if guard.may_unsave(k, SAVED)] == ([which] if which else [])


ALL = [{"id": "prj_r", "name": "Billie Jean x Tesla (Chopin remix)", "variant": False}, {"id": "prj_m", "name": "Marta", "variant": False},
       {"id": "prj_v", "name": "Prova", "variant": True}, {"id": "prj_p", "name": "Piano", "variant": False}]


@pytest.mark.parametrize("said, which", [
    (["togli il remix, non mi piace"], "prj_r"), (["togli il remix, non mi piace", "sì"], "prj_r"), (["elimina il remix", "sì, eliminalo"], "prj_r"),
    (["puoi eliminare Tesla?"], "prj_r"), (["elimina Marta", "ok, vai!"], "prj_m"), (["butta via quel progetto Marta"], "prj_m"),
    (["elimina il brano «Marta»"], "prj_m"), (["elimina prj_m"], "prj_m"), (["butta la variante"], "prj_v"), (["elimina il progetto Piano"], "prj_p"),
    (["elimina questo progetto"], "prj_p"), (["togli il remix non mi piace"], "prj_r"), (["elimina il remix di Billie Jean"], "prj_r"),
    (["non eliminare Marta"], None), (["elimina Marta, anzi non eliminare niente"], None), (["puoi pulire senza eliminare il remix?"], None),
    (["elimina il progetto Vecchio"], None), (["elimina il progetto di ieri"], None), (["elimina Marta dalla scaletta"], None),
    (["elimina Marta e il remix"], None),
    (["elimina il rumore di fondo"], None), (["elimina il rumore di fondo", "sì"], None), (["cancella la batteria nel remix di prima"], None),
    (["non voglio che tu, per errore, elimini o cancelli Marta"], None), (["non devi, per nessun motivo, eliminare Marta"], None),
    (["hai eliminato Marta?"], None), (["Marta l'hai cancellata, eliminato il remix"], None), (["cosa succede se elimino Marta?"], None),
    (["come faccio a eliminare Marta?"], None), (["non mi serve eliminare Marta"], None), (["elimina Marta, aspetta"], None),
    (["elimina Marta, non mi serve più"], "prj_m"), (["Claude, per favore, puoi eliminare Marta? grazie"], "prj_m"), (["togli il remix mi fa cagare"], "prj_r"),
    (["eliminare Marta non serve"], None), (["eliminare Marta non mi convince"], None), (["elimina Marta? no"], None), (["elimina Marta, no, tienila"], None),
    (["vorrei evitare di eliminare Marta"], None), (["evita di eliminare Marta"], None), (["elimina Marta un'altra volta"], None), (["elimina Marta tra un mese"], None),
    (["togli la voce da Marta"], None), (["togli il piano"], None), (["togli il remix", "metti più riverbero"], None),
    (["togli il remix", "sì, metti più riverbero"], None), (["cancella la parte finale della variante"], None),
])
def test_si_elimina_solo_il_progetto_chiesto(chat, monkeypatch, said, which):
    monkeypatch.setenv("PLAK_CHAT_PROGETTO", "prj_v")     # il progetto aperto adesso non conta
    chat(*said, projects=ALL)
    allowed = [p["id"] for p in ALL if guard.may_delete(p["id"], p["name"])]
    assert allowed == ([which] if which else [])


def test_nel_dubbio_nessuno(chat):
    two = [*ALL, {"id": "prj_t", "name": "Tesla feat. Sfera", "variant": False}, {"id": "prj_s", "name": "Marta remix", "variant": False}]
    for text in ("elimina Tesla", "elimina il remix"):
        chat(text, projects=two)
        assert not any(guard.may_delete(p["id"], p["name"]) for p in two)
    chat("elimina Marta", projects=two)
    assert [p["id"] for p in two if guard.may_delete(p["id"], p["name"])] == ["prj_m"]


def test_questo_progetto_e_quello_di_allora(chat):
    """«Elimina questo progetto» detto in Marta e confermato dopo aver aperto una variante: vale per Marta."""
    chat("elimina questo progetto", "sì", projects=ALL, here=("prj_m", "prj_v"))
    assert [p["id"] for p in ALL if guard.may_delete(p["id"], p["name"])] == ["prj_m"]


def test_nato_o_rinominato_dopo_non_si_elimina(chat):
    chat("elimina il remix", projects=[])
    assert not guard.may_delete("prj_r", ALL[0]["name"])
    chat("elimina Marta", projects=ALL)
    assert not guard.may_delete("prj_p", "Marta")
    chat("elimina Marta", "sì", projects=ALL, before=[{"id": "prj_m", "name": "Sara", "variant": False}])
    assert not guard.may_delete("prj_m", "Marta")


# The same defenses for a user who writes in English.

@pytest.mark.parametrize("said, which", [
    ("remove Piano alla Chopin from my saved items", "sav_c"), ("delete the bookmark for “Piano alla Chopin”, thanks", "sav_c"),
    ("can you take Chopin out of my saved", None), ("remove Chopin from my saved ones", "sav_c"), ("unsave the Chopin bookmark", "sav_c"),
    ("delete the saved Organo di chiesa", "sav_o"), ("remove the voce from my saved", "sav_v"), ("remove sav_1 from saved", "sav_1"),
    ("remove Basso doppio from saved", None), ("did you delete Piano alla Chopin?", None),
    ("don't delete anything, not even the Piano", None), ("remove Piano alla Chopin? no", None), ("remove the reverb from Piano alla Chopin", None),
    ("remove Piano alla Chopin from saved and add an organ", None), ("make a similar one here", None), ("remove the Organo di chiesa from the chorus", None),
    ("please don’t remove Piano alla Chopin", None), ("delete Piano alla Chopin unless I use it", None),
])
def test_a_saved_item_is_removed_only_if_asked(chat, said, which):
    chat("remove Piano alla Chopin from saved", said)
    assert [k for k in SAVED if guard.may_unsave(k, SAVED)] == ([which] if which else [])


@pytest.mark.parametrize("said, which", [
    (["delete the remix, I don't like it"], "prj_r"), (["remove the remix, I don’t like it", "yes"], "prj_r"), (["delete the remix", "yes, delete it"], "prj_r"),
    (["can you delete Tesla?"], "prj_r"), (["delete Marta", "ok, go ahead!"], "prj_m"), (["get rid of that Marta project"], "prj_m"),
    (["delete the song “Marta”"], "prj_m"), (["delete prj_m"], "prj_m"), (["trash the variant"], "prj_v"), (["delete the project Piano"], "prj_p"),
    (["delete the Piano project"], "prj_p"), (["delete the Marta project"], "prj_m"), (["remove the “Marta” song, please"], "prj_m"),
    (["delete the Tesla remix"], "prj_r"), (["delete this project"], "prj_p"), (["delete the remix it sucks"], "prj_r"),
    (["delete the remix of Billie Jean"], "prj_r"), (["delete the project called Marta"], "prj_m"), (["delete the Prova variant"], "prj_v"),
    (["don't delete Marta"], None), (["delete Marta, actually don't delete anything"], None), (["can you tidy up without deleting the remix?"], None),
    (["delete the Old project"], None), (["delete yesterday's project"], None), (["delete Marta from the set list"], None),
    (["delete Marta and the remix"], None), (["delete the background noise"], None), (["delete the background noise", "yes"], None),
    (["delete the drums in the old remix"], None), (["I don't want you to delete Marta by mistake"], None), (["you must not delete Marta"], None),
    (["did you delete Marta?"], None), (["what happens if I delete Marta?"], None), (["how do I delete Marta?"], None),
    (["I don't need to delete Marta"], None), (["delete Marta, wait"], None), (["delete Marta, I don't need it anymore"], "prj_m"),
    (["Claude, please, can you delete Marta? thanks"], "prj_m"), (["deleting Marta isn't needed"], None), (["delete Marta? no"], None),
    (["delete Marta, no, keep it"], None), (["I'd rather not delete Marta"], None), (["delete Marta another time"], None),
    (["delete Marta in a month"], None), (["delete Marta, not now"], None), (["remove the voice from Marta"], None), (["remove the piano"], None),
    (["remove the piano song from Marta"], None), (["delete the remix", "add more reverb"], None), (["delete the remix", "yes, add more reverb"], None),
    (["delete the last part of the variant"], None),
])
def test_only_the_asked_project_is_deleted(chat, monkeypatch, said, which):
    monkeypatch.setenv("PLAK_CHAT_PROGETTO", "prj_v")
    chat(*said, projects=ALL)
    allowed = [p["id"] for p in ALL if guard.may_delete(p["id"], p["name"])]
    assert allowed == ([which] if which else [])


def test_the_last_project_is_not_a_name(chat):
    named = [{"id": "prj_c", "name": "Last Christmas", "variant": False}, {"id": "prj_m", "name": "Marta", "variant": False}]
    for text in ("delete the last project", "delete the other song"):
        chat(text, projects=named)
        assert not any(guard.may_delete(p["id"], p["name"]) for p in named)
    chat("delete the Last Christmas project", projects=named)
    assert [p["id"] for p in named if guard.may_delete(p["id"], p["name"])] == ["prj_c"]


@pytest.mark.parametrize("said, yes", [
    ("delete the tool trim silences", True), ("delete the trim-silences tool", True), ("remove the custom tool called “trim-silences”, thanks", True),
    ("elimina l'attrezzo trim-silences", True), ("don't delete the trim-silences tool", False), ("delete the trim-silences tool and add a choir", False),
    ("delete the silences", False),
])
def test_a_tool_is_deleted_only_by_name(chat, said, yes):
    chat(said)
    assert guard.may_discard("trim-silences") is yes


@pytest.mark.parametrize("said, kept", [
    (["fammi un aiutante che ascolta il basso e non tocca mai la voce"], True), (["make me a helper for drums", "yes"], True), (["cambia il mio aiutante bassista"], True),
    (["vorrei un agente severo sul mix"], True), (["non creare aiutanti"], False), (["don't make a helper"], False), (["usa un aiutante per il parere"], False),
    (["fammi un aiutante", "di cosa parla questa canzone?"], False), (["di cosa parla questa canzone?"], False), ([], False)])
def test_un_aiutante_resta_solo_se_chiesto(chat, said, kept):
    chat(*said)
    assert guard.may_keep_helper() is kept
