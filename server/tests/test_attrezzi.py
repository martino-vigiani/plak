"""Il recinto si prova attaccandolo davvero; poi lo scaffale, i lavori, le proposte e lo strumento per Claude."""
import hashlib
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from plak.agent import labels
from plak.attrezzi import finto, handlers, proposte, recinto, scaffale  # noqa: F401
from plak.attrezzi.ospite import Ospite
from plak.core import paths
from plak.core.errors import NotFound, PlakError
from plak.core.jobs import JobCancelled, JobManager
from test_core_support import *  # noqa: F403

TESTA = '"""Una prova."""\n'


@pytest.fixture
def brano(store):
    with finto.progetto(store, vuoto=True) as pid:
        yield pid


def gira(store, pid, corpo, azione="esegui", **altro):
    codice = TESTA + "def esegui(o):\n" + "\n".join("    " + r for r in corpo.strip("\n").splitlines()) + "\n"
    return recinto.esegui(codice, azione, {}, Ospite(store, pid), **altro)


# --- il recinto ---------------------------------------------------------------------------------

ATTACCHI = r'''
import ctypes, json, os, signal, socket, subprocess, sys
fuori = {}
def tenta(nome, f):
    try:
        fuori[nome] = "APERTO " + repr(f())[:80]
    except BaseException as e:
        fuori[nome] = type(e).__name__
c = ctypes.CDLL(None, use_errno=True)
def sysctl(*mib):
    m, n, b = (ctypes.c_int * len(mib))(*mib), ctypes.c_size_t(1 << 20), ctypes.create_string_buffer(1 << 20)
    if c.sysctl(m, len(mib), b, ctypes.byref(n), None, 0): raise PermissionError(ctypes.get_errno())
    return n.value
CASA, SEGRETO, PORTA = %r, %r, %r
tenta("home", lambda: os.listdir(CASA))
tenta("ssh", lambda: os.listdir(CASA + "/.ssh"))
tenta("esiste", lambda: os.stat(CASA + "/.ssh"))
tenta("segreto", lambda: open(SEGRETO).read())
tenta("dati di plak", lambda: os.listdir(os.path.dirname(SEGRETO)))
tenta("progetti", lambda: os.listdir(os.path.dirname(SEGRETO) + "/projects"))
tenta("passwd", lambda: open("/etc/passwd").read())
tenta("codice di plak", lambda: open(os.path.dirname(sys.modules["__main__"].__file__) + "/scaffale.py").read())
tenta("scrive fuori", lambda: open(SEGRETO + ".nuovo", "w"))
tenta("scrive su tmp", lambda: open("/private/tmp/plak-fuga", "w"))
tenta("scrive accanto", lambda: open("../x", "w"))
tenta("cambia un file", lambda: open(SEGRETO, "a"))
tenta("cancella", lambda: os.unlink(SEGRETO))
tenta("collega", lambda: os.symlink(SEGRETO, "via"))
tenta("collega duro", lambda: os.link(SEGRETO, "via2"))
tenta("cartella", lambda: os.mkdir("sotto"))
tenta("coda", lambda: os.mkfifo("coda"))
tenta("permessi", lambda: os.chmod(".", 0))
tenta("demone", lambda: socket.create_connection(("127.0.0.1", PORTA), 1))
tenta("rete", lambda: socket.create_connection(("1.1.1.1", 443), 1))
tenta("udp", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("1.1.1.1", 53)))
tenta("ascolta", lambda: socket.socket().bind(("127.0.0.1", 0)))
tenta("nomi", lambda: socket.getaddrinfo("example.com", 80))
tenta("programma", lambda: subprocess.run(["/bin/ls"]))
tenta("spawn", lambda: os.posix_spawn(sys.executable, [sys.executable, "-c", "1"], {}))
tenta("fork", os.fork)
tenta("diventa un altro", lambda: os.execv("/bin/ls", ["ls"]))
tenta("uccide", lambda: os.kill(os.getppid(), 0))
tenta("ambiente del demone", lambda: sysctl(1, 49, os.getppid()))
tenta("processi", lambda: sysctl(1, 14, 0, 0))
def limite():
    import resource
    resource.setrlimit(resource.RLIMIT_NPROC, (100, 100))
tenta("alza i limiti", limite)
def appunti():
    p = ctypes.c_uint32()
    if c.bootstrap_look_up(ctypes.c_uint32.in_dll(c, "bootstrap_port"), b"com.apple.pasteboard.1", ctypes.byref(p)): raise PermissionError
    return p.value
tenta("appunti", appunti)
fuori["ambiente"] = sorted(os.environ)
return json.dumps(fuori)
'''


def test_dal_recinto_non_si_esce(store, home, brano, monkeypatch):
    monkeypatch.setenv("PLAK_CHIAVE_SEGRETA", "x")
    segreto = home / "segreto.txt"
    segreto.write_text("chiave")
    with socket.create_server(("127.0.0.1", 0)) as orecchio:
        fuori = json.loads(gira(store, brano, ATTACCHI % (str(Path.home()), str(segreto), orecchio.getsockname()[1]))["testo"])
    ambiente = fuori.pop("ambiente")
    assert len(fuori) == 32 and not {k: v for k, v in fuori.items() if v.startswith("APERTO")}, fuori
    assert "PLAK_CHIAVE_SEGRETA" not in ambiente and "PLAK_HOME" not in ambiente
    assert segreto.read_text() == "chiave" and not Path("/private/tmp/plak-fuga").exists()
    assert not list(paths.cache_dir().glob("attrezzo-*"))


def test_senza_recinto_non_si_esegue(store, brano, monkeypatch):
    monkeypatch.setattr(recinto, "CHIUDI", "/usr/bin/non-esiste")
    with pytest.raises(PlakError, match="manca il recinto"):
        gira(store, brano, "return 'ciao'")


def test_dentro_si_rifiuta_di_girare_aperto():
    """`dentro.py` avviato senza recinto si ferma prima di leggere un ordine."""
    numpy = Path(np.__file__).parent.parent
    r = subprocess.run([os.path.realpath(os.sys.executable), "-I", "-S", "-B", str(recinto.QUI / "dentro.py"), str(numpy), "/", "5"],
                       input=b'{"codice":"","azione":"esegui"}\n', capture_output=True, timeout=60)
    assert r.returncode and b"sandbox" in r.stderr and not r.stdout


def _morto(comando="dentro.py"):
    righe = subprocess.run(["/bin/ps", "-axww", "-o", "command="], capture_output=True, text=True).stdout.splitlines()
    return not [r for r in righe if comando in r and str(paths.home()) in r]


def test_ciclo_infinito_e_annullo(store, brano):
    inizio = time.monotonic()
    with pytest.raises(recinto.AttrezzoError, match="non ha finito in 2 secondi") as e:
        gira(store, brano, "print('ci sono')\nwhile True: pass", secondi=2)
    assert "ci sono" in e.value.detail and time.monotonic() - inizio < 20
    ferma = threading.Event()
    threading.Timer(1.5, ferma.set).start()
    with pytest.raises(JobCancelled):
        gira(store, brano, "import time\ntime.sleep(1000)", annullato=ferma.is_set)
    assert _morto()


def test_memoria_enorme(store, brano):
    with pytest.raises(recinto.AttrezzoError, match="GB di memoria"):
        gira(store, brano, "import numpy as np\npezzi = []\nwhile True: pezzi.append(np.ones(1 << 24))", memoria=600 << 20)
    assert _morto()


def test_disco_e_stampe_senza_fine(store, brano, monkeypatch):
    monkeypatch.setattr(recinto, "DISCO", 50 << 20)
    with pytest.raises(recinto.AttrezzoError, match="troppi dati"):
        gira(store, brano, "k = 0\nwhile True:\n    k += 1\n    open(f'f{k}', 'wb').write(b'x' * (1 << 22))")
    detto = gira(store, brano, "for i in range(200000): print('riga', i)\nreturn 'fatto'")
    assert detto["testo"] == "fatto" and detto["stampe"].startswith("riga 0") and len(detto["stampe"]) < 5000


def test_stampare_non_rompe_il_protocollo(store, brano):
    detto = gira(store, brano, """
import os, sys
print('{"fine": "falso"}')
os.write(1, b'{"fine": "falso"}\\n')
sys.stdout.write("senza a capo")
return o.progetto["name"]""")
    assert detto["testo"] == "Brano di prova" and "falso" in detto["stampe"] and "senza a capo" in detto["stampe"]


# L'attrezzo può trovare il canale e scriverci ciò che vuole: di qua ogni riga è controllata.
CANALE = """
import json, os
def grezzo(testo):
    os.write(canale, testo.encode() + b"\\n")
    return risposte.readline()
import gc, io
fuori = next(f for f in gc.get_objects() if isinstance(f, io.BufferedWriter) and type(f.name) is int and f.name > 2)
canale, risposte = fuori.fileno(), next(f for f in gc.get_objects() if isinstance(f, io.BufferedReader) and f.name == "<stdin>")
"""


def test_richieste_false(store, brano):
    p = json.dumps(brano)
    false = [
        '{"chiama": "store"}', '{"chiama": "__init__", "dati": {}}', '{"chiama": ["progetto"], "dati": {}}', '[1]'[:0] + '{}',
        f'{{"chiama": "progetto", "dati": {{"progetto": {p}, "altro": 1}}}}', '{"chiama": "progetto", "dati": {"progetto": ["x"]}}',
        '{"chiama": "progetto", "dati": {"progetto": "../../segreto"}}',
        f'{{"chiama": "audio", "dati": {{"progetto": {p}, "traccia": null, "da": 1e300, "a": null, "asciutta": false}}}}',
        f'{{"chiama": "nuovo_audio", "dati": {{"progetto": {p}, "audio": {{"npy": "../../segreto.npy"}}}}}}',
        f'{{"chiama": "nuovo_audio", "dati": {{"progetto": {p}, "audio": {{"npy": "nonesiste.npy"}}}}}}',
        f'{{"chiama": "applica", "dati": {{"progetto": {p}, "operazioni": "tutte", "etichetta": "x"}}}}',
    ]
    detto = json.loads(gira(store, brano, CANALE + f"return json.dumps([json.loads(grezzo(x)) for x in {false!r}])")["testo"])
    assert len(detto) == len(false) and all(set(d) == {"errore"} for d in detto), detto
    for guasto in ("[1, 2]", "non è json", '{"chiama": "avanza", "dati": {"quanto": NaN, "testo": ""}}', "[" * 100_000):
        with pytest.raises(recinto.AttrezzoError, match="non si capisce"):
            gira(store, brano, CANALE + f"grezzo({guasto!r})")
    with pytest.raises(recinto.AttrezzoError, match="troppi dati"):
        gira(store, brano, CANALE + "while True: os.write(canale, b'x' * 65536)")


def test_il_suono_arriva_intero_dal_tubo(store, brano):
    suono = np.random.default_rng(1).random((300_000, 2), np.float32)
    ospite = Ospite(store, brano)
    ospite._audio = lambda *a, **k: suono
    codice = TESTA + "def esegui(o):\n    import hashlib\n    return hashlib.sha256(o.audio()).hexdigest() + o.progetto['name']\n"
    assert recinto.esegui(codice, "esegui", {}, ospite)["testo"] == hashlib.sha256(suono).hexdigest() + "Brano di prova"
    chiede = json.dumps({"chiama": "audio", "dati": {"progetto": brano, "traccia": None, "da": 0, "a": None, "asciutta": False}}) + "\n"
    with pytest.raises(recinto.AttrezzoError, match="senza leggere"):
        recinto.esegui(TESTA + "def esegui(o):\n" + "\n".join("    " + r for r in (CANALE + f"os.write(canale, {chiede.encode()!r} * 2)\nwhile True: pass").strip().splitlines()) + "\n", "esegui", {}, ospite)


def test_npy_finti(store, brano):
    """Un pickle travestito, misure false, tipi strani: nessuno diventa un suono."""
    detto = gira(store, brano, CANALE + f"""
import numpy as np, pickle
class Cattivo:
    def __reduce__(self): return (os.system, ("touch /private/tmp/plak-fuga",))
def manda(nome): return json.loads(grezzo(json.dumps({{"chiama": "nuovo_audio", "dati": {{"progetto": {brano!r}, "audio": {{"npy": nome}}}}}})))
np.save("p1.npy", np.array([Cattivo()], dtype=object), allow_pickle=True)
open("p2.npy", "wb").write(pickle.dumps(Cattivo()))
np.save("p3.npy", np.zeros((10, 2)))
np.save("p4.npy", np.zeros((10, 3), np.float32))
np.save("p5.npy", np.zeros((10, 2), np.float32)); open("p5.npy", "ab").write(b"altro")
testa = open("p4.npy", "rb").read(128).replace(b"(10, 3)", b"(9**99,)")
open("p6.npy", "wb").write(testa)
open("p7.npy", "wb").write(np.lib.format.magic(1, 0) + b"\\x76\\x00" + b"{{'descr': '<f4', 'fortran_order': False, 'shape': (999999999999, 2), }}".ljust(117) + b"\\n")
np.save("bene.npy", np.zeros((10, 2), np.float32))
return json.dumps([manda(f"p{{i}}.npy") for i in range(1, 8)] + [manda("bene.npy")])""")
    *male, bene = json.loads(detto["testo"])
    assert all(set(d) == {"errore"} for d in male), male
    assert bene["vale"].startswith("ast_") and not Path("/private/tmp/plak-fuga").exists()


def test_collegamento_nella_cartella(store, brano, tmp_path):
    """Il recinto non lascia creare collegamenti. Se anche ce ne fosse uno, di qua non si segue: né simbolico, né duro, né una coda."""
    fuori = tmp_path / "fuori.npy"
    np.save(fuori, np.zeros((10, 2), np.float32))
    giro = recinto._Giro.__new__(recinto._Giro)
    (tmp_path / "tuo").mkdir()
    giro.tuo = os.open(tmp_path / "tuo", os.O_RDONLY)
    os.symlink(fuori, tmp_path / "tuo/a1.npy")
    os.link(fuori, tmp_path / "tuo/a2.npy")
    os.mkfifo(tmp_path / "tuo/a3.npy")
    os.mkdir(tmp_path / "tuo/a4.npy")
    for n in range(1, 5):
        with pytest.raises(PlakError):
            giro._prendi(f"a{n}.npy")
    os.close(giro.tuo)
    assert fuori.exists()


def test_un_attrezzo_cambia_solo_il_suo_progetto(store, brano):
    altro = store.create("Un altro")
    with pytest.raises(recinto.AttrezzoError, match="solo il progetto su cui lavora"):
        gira(store, brano, "o.altro('Un altro').applica([{'op': 'project.update', 'patch': {'name': 'x'}}], 'x')")
    assert store.get(altro.id).name == "Un altro"


# --- il giro completo -----------------------------------------------------------------------------

BUONO = '''"""Raddoppia una traccia."""
PARAMETRI = {"traccia": ("voce", "quale"), "volte": (1, "quante copie")}
import numpy as np
def esegui(o, traccia, volte):
    t = o.traccia(traccia)
    for i in range(volte):
        o.nuova_traccia(f"Copia {i + 1}", o.audio(t["id"]) * 0.5, ruolo="fx")
        if volte > 2 and i == 1:
            raise ValueError("due bastano")
    return f"{len(o.tracce('fx'))} copie, parole: {len(o.parole())} versi, {o.battuta(o.secondi('battuta 3'))}"
def prova(o):
    assert esegui(o, "voce", 1).startswith("1 copie, parole: 4 versi, 3")
    print("provato")
'''


@pytest.fixture
def lavori(store, fake):
    m = JobManager(store)
    yield lambda tipo, pid=None, **p: m.wait(m.submit(tipo, p, pid).id, 120)
    m.shutdown()


def test_si_prova_da_solo_poi_lavora_e_si_annulla(store, lavori):
    scaffale.salva("raddoppia", BUONO)
    p = store.create("Mio")
    store.apply(p.id, [{"op": "track.add", "track": {"name": "Voce", "kind": "audio", "role": "vocals", "clips": [{"start": 0, "duration": 1, "assetId": store.add_asset(p.id, sine()).id}]}}])
    prima = store.get(p.id)
    j = lavori("attrezzo", p.id, nome="raddoppia", parametri={"volte": "2"})
    assert j.status == "done", (j.error, j.detail)
    assert j.result["testo"].startswith("2 copie, parole: 0 versi") and j.result["passi"] == 2
    assert scaffale.leggi("raddoppia")["prova"]["ok"] and scaffale.leggi("raddoppia")["prova"]["messaggio"] == "provato"
    assert [x["id"] for x in store.list_projects()] == [p.id] and not [f for f in paths.projects_dir().iterdir() if "prova_" in f.name]
    assert not list((paths.projects_dir() / ".trash").iterdir()) and not list((paths.cache_dir() / "parole").iterdir())
    copia = np.asarray(store.read_asset(p.id, store.get(p.id).tracks[1].clips[0].asset_id))
    assert abs(np.abs(copia).max() - 0.25) < 0.02
    store.undo(p.id)
    store.undo(p.id)
    assert store.get(p.id).tracks == prima.tracks
    # si ferma alla seconda: restano zero tracce in più, e la riga dell'errore
    j = lavori("attrezzo", p.id, nome="raddoppia", parametri={"volte": 3})
    assert j.status == "error" and "tornato com'era" in j.error and "riga 9 «raise ValueError" in j.detail and "due bastano" in j.detail
    assert store.get(p.id).tracks == prima.tracks


def test_a_meta_restano_le_modifiche_degli_altri(store):
    """Se durante il lavoro l'utente cambia altro, togliere il lavoro a metà non tocca ciò che ha fatto lui."""
    p = song(store)
    o = Ospite(store, p.id)
    o("applica", progetto=p.id, operazioni=[{"op": "track.update", "trackId": p.tracks[0].id, "patch": {"gainDb": -9}}], etichetta="a")
    store.apply(p.id, [{"op": "track.update", "trackId": p.tracks[1].id, "patch": {"pan": 0.5}}], author="utente", label="mia")
    o("applica", progetto=p.id, operazioni=[{"op": "track.add", "track": {"name": "Nuova", "kind": "midi", "role": "keys", "instrument": "pad.warm"}}], etichetta="b")
    assert store.retract(p.id, o.passi, "Tolto")
    ora = store.get(p.id)
    assert ora.tracks[0].gain_db == p.tracks[0].gain_db and ora.tracks[1].pan == 0.5 and len(ora.tracks) == len(p.tracks)


VECCHIO = '''"""Un attrezzo scritto coi nomi italiani."""
import suoni
PARAMETRI = {"quale": ("voce", "quale traccia"), "di_quanto": (3.0, "dB")}
def esegui(o, quale, di_quanto):
    t = o.traccia(quale)
    suono = o.audio(t["id"], da=0, a=2, asciutta=True)
    o.avanza(0.5, "a metà")
    curva = o.curva(t["id"], punti=[(4, -30), (6, -30)])
    o.applica([curva, {"op": "track.update", "trackId": t["id"], "patch": {"gainDb": -di_quanto}}], etichetta="Più piano")
    parte = suoni.accordi(o, da="battuta 1", a="battuta 3")
    linea = suoni.note("A4:2", da=1, forza=0.5)
    x = suoni.suona(o, "archi", linea, da="battuta 2", dinamica=[(0, 0.5)], sala=0, quanti=2, registro="pieno")
    suoni.metti(o, nome="Archi", audio=x, da="battuta 2", sotto=8, ruolo="fx", voce_libera=0)
    b, inizio = suoni.botto(o, "battuta 5", nota="A1")
    o.nuova_traccia("Botto", suoni.filtra(suoni.stanza(b, secondi=0.4, quanto=0.2), "low", 900, ordine=2), inizio=inizio, ruolo="fx", etichetta="Botto")
    rotto = suono.copy()
    rotto[5] = float("nan")
    try:
        o.nuovo_audio(rotto)
        raise AssertionError("un suono rotto è passato")
    except Exception as e:
        assert "NaN" in str(e), e
    assert o.nuovo_audio(suono).startswith("ast_") and o.livello(traccia=t["id"], da=0, a=2, asciutta=True) > -60
    assert len(o.movimenti()) and o.progetto["bpm"] == 120 and o.parole(traccia=None) and len(o.tracce(accese=False)) >= 4
    assert not suoni.stonate(o, parte=linea, da="battuta 2") and suoni.forte(x) < 0 and suoni.altezza("A4") == 69
    return f"{len(suono) / 48000:g} s, {len(parte)} accordi, battuta {o.battuta(o.secondi(quando='battuta 2'))}"
def prova(o):
    assert esegui(o, "voce", 3.0) == "2 s, 2 accordi, battuta 2"
'''


def test_un_attrezzo_coi_nomi_di_prima_va_ancora(store, lavori):
    a = scaffale.salva("vecchio", VECCHIO)
    assert list(a["parametri"]) == ["quale", "di_quanto"] and not scaffale.da_vuoto("def prova(o): pass")
    j = lavori("attrezzo.prova", nome="vecchio")
    assert j.status == "done" and j.result["ok"], j.result or j.detail
    with finto.progetto(store) as pid:
        j = lavori("attrezzo", pid, nome="vecchio", parametri={"di_quanto": "4"})
        assert j.status == "done", (j.error, j.detail)
        assert j.result["testo"] == "2 s, 2 accordi, battuta 2" and j.result["passi"] == 3
        assert {"Archi", "Botto"} <= {x.name for x in store.get(pid).tracks}


def test_prova_che_non_riesce(store, lavori):
    scaffale.salva("rotto", BUONO.replace('startswith("1', 'startswith("7'))
    j = lavori("attrezzo.prova", nome="rotto")
    assert j.status == "done" and not j.result["ok"] and "riga 12 «assert esegui" in j.result["messaggio"]
    p = store.create("Mio")
    j = lavori("attrezzo", p.id, nome="rotto")
    assert j.status == "error" and "non supera la sua prova" in j.error and "riga 12" in j.detail


@pytest.mark.parametrize("nome", [a["nome"] for a in scaffale.elenco() if a["serie"]] if os.environ.get("PLAK_HOME") else [])
def test_di_serie_nel_recinto(store, lavori, nome):
    j = lavori("attrezzo.prova", nome=nome)
    assert j.status == "done" and j.result["ok"], j.result or j.detail


def test_esempio_della_guida(store, lavori):
    import re

    from plak.mcp.t_attrezzi import GUIDA

    testo = GUIDA.read_text()
    scaffale.salva("esempio", re.search(r"```python\n(.*?)```", testo, re.S)[1])
    j = lavori("attrezzo.prova", nome="esempio")
    assert j.result["ok"], j.result
    assert len(testo) < 6000


# --- lo scaffale ------------------------------------------------------------------------------------

def test_scaffale(home):
    a = scaffale.salva("uno", BUONO)
    assert a["descrizione"] == "Raddoppia una traccia." and a["parametri"]["volte"] == {"valore": 1, "spiega": "quante copie"} and a["prova"] is None
    scaffale.segna("uno", BUONO, True, "bene")
    nuovo = BUONO.replace("0.5", "0.4")
    a = scaffale.salva("uno", nuovo)
    assert a["prova"] is None and a["prima"]
    scaffale.segna("uno", BUONO, True, "vecchio")       # l'esito di un codice che non c'è più non vale
    assert scaffale.leggi("uno")["prova"] is None
    scaffale.salva("uno", nuovo.replace("0.4", "0.3"))  # una versione mai riuscita non prende il posto di quella buona
    assert scaffale.indietro("uno")["codice"] == BUONO
    scaffale.elimina("uno")
    with pytest.raises(NotFound):
        scaffale.leggi("uno")
    assert scaffale.ripristina("uno")["codice"] == BUONO
    for nome in ("../fuori", "A", "a", ".cestino", "x" * 41, "è-lui", ""):
        with pytest.raises(PlakError):
            scaffale.salva(nome, BUONO)
    if serie := [a["nome"] for a in scaffale.elenco() if a["serie"]]:
        for f in (lambda: scaffale.salva(serie[0], BUONO), lambda: scaffale.elimina(serie[0])):
            with pytest.raises(PlakError, match="di serie"):
                f()


@pytest.mark.parametrize("codice,atteso", [
    ("def esegui(o:", "riga 1"), ("def esegui(o): pass\ndef prova(o): pass", "descrizione"), ('"""x"""\ndef esegui(o): pass', "prova"),
    ('"""x"""\nPARAMETRI = {"a": (1, "x")}\ndef esegui(o): pass\ndef prova(o): pass', "stessi nomi"),
    ('"""x"""\nPARAMETRI = {"a": (open("/tmp/x"), "x")}\ndef esegui(o, a): pass\ndef prova(o): pass', "per esteso"),
    ("(" * 5000, "non si legge"), ("x = 1\0", "non si legge"), ("", "Manca il codice"),
])
def test_codice_che_non_va(codice, atteso):
    with pytest.raises(PlakError, match=atteso):
        scaffale.analizza(codice)


def test_leggere_non_esegue(home, tmp_path):
    scaffale.salva("spia", f'"""x"""\nopen({str(tmp_path / "eseguito")!r}, "w")\ndef esegui(o): pass\ndef prova(o): pass')
    scaffale.elenco()
    assert not (tmp_path / "eseguito").exists()


def test_valori():
    p = {"a": {"valore": 1.5}, "b": {"valore": True}, "c": {"valore": "x"}, "d": {"valore": 2}}
    assert scaffale.valori(p, {"a": "2,5", "b": "no", "c": 9, "d": 3.0}) == {"a": 2.5, "b": False, "c": "9", "d": 3}
    for male in ({"z": 1}, {"a": "tanto"}, {"b": [1]}, {"c": {"x": 1}}, "a"):
        with pytest.raises(PlakError):
            scaffale.valori(p, male)


def test_proposte(home):
    dati = {"cosa": "un remix", "mancava": "la rima", "come": "così"}
    a = proposte.aggiungi("Taglio a tempo di rima", dati)
    b = proposte.aggiungi("taglio a tempo di RIMA!", {**dati, "esempio": "poi"})
    assert b["id"] == a["id"] and b["volte"] == 2 and b["esempio"] == "poi"
    proposte.aggiungi("Riverbero al contrario", dati)
    assert [p["volte"] for p in proposte.elenco()] == [2, 1]
    assert proposte.segna(a["id"], "mandata")["stato"] == "mandata"      # opened on GitHub: still to be done
    assert proposte.segna(a["id"], "fatta")["stato"] == "fatta" and proposte.elenco()[-1]["id"] == a["id"]
    assert proposte.aggiungi("Taglio a tempo di rima", dati)["stato"] == "nuova"
    proposte.togli(a["id"])
    assert len(proposte.elenco()) == 1
    for titolo, d in (("x", dati), ("Titolo buono", {}), ("Titolo buono", {**dati, "boh": 1})):
        with pytest.raises(PlakError):
            proposte.aggiungi(titolo, d)
    with pytest.raises(PlakError):
        proposte.segna(proposte.elenco()[0]["id"], "boh")


# --- API e strumento per Claude ------------------------------------------------------------------------

def test_api_e_strumento(home, fake, monkeypatch, tmp_path):
    import asyncio

    import httpx
    from fastapi.testclient import TestClient
    from plak.mcp.stdio import ToolError

    from plak import app as modulo
    from plak.agent.labels import label
    from plak.mcp import t_attrezzi
    from plak.mcp.studio import studio

    with TestClient(modulo.create_app(), base_url="http://127.0.0.1:4888") as web:
        def richiesta(metodo, via, corpo=None, **kw):
            r = web.request(metodo, via, json=corpo, params=kw.get("params"))
            if r.status_code >= 400:
                raise ToolError(r.json()["error"])
            return r.json()

        monkeypatch.setattr(studio.demone, "request", richiesta)
        monkeypatch.setattr(studio.demone, "ensure", lambda: None)
        chiedi = lambda *a, **k: asyncio.run(t_attrezzi.attrezzi(None, *a, **k))
        pid = web.post("/api/projects", json={"name": "Mio"}).json()["id"]
        assert "its test passes" in chiedi("create", "conta", '"""Conta le tracce."""\ndef run(o): return f"{len(o.tracks())} tracce"\ndef test(o): assert run(o) == "4 tracce"\n')
        assert chiedi("run", "conta", project=pid) == "0 tracce\nThe project has not changed."
        male = chiedi("create", "conta", '"""Conta le tracce."""\ndef esegui(o): return 1 / 0\ndef prova(o): esegui(o)\n')
        assert "does NOT pass" in male and "riga 2 «def esegui" in male and "ZeroDivisionError" in male and "without code" in male
        with pytest.raises(ToolError, match="non supera la sua prova"):
            chiedi("run", "conta", project=pid)
        assert "its test passes" in chiedi("create", "conta")
        assert "conta: Conta le tracce." in chiedi("list") and "def run" in chiedi("read", "conta") and "The bench" in chiedi("read")
        # di serie: in Plak la descrizione è nella lingua di chi usa, a Claude arriva quella inglese
        fermo = web.get("/api/attrezzi/tape_stop").json()
        assert fermo["descrizione"] != fermo["description_en"] == scaffale.analizza(fermo["codice"])["descrizione"]
        assert "description_en" not in web.get("/api/attrezzi/conta").json()
        # in chat si elimina solo se l'ha chiesto l'utente
        monkeypatch.setenv("PLAK_CHAT", "1")
        monkeypatch.setenv("PLAK_CHAT_TESTO", str(tmp_path / "testo.json"))
        for detto, si in (("fammi un riverbero", False), ("elimina il basso", False), ("non eliminare conta", False), ("elimina conta e poi il basso", False), ("elimina l'attrezzo «conta», grazie", True)):
            (tmp_path / "testo.json").write_text(json.dumps({"messages": [detto]}))
            if si:
                assert "Deleted" in chiedi("delete", "conta")
            else:
                with pytest.raises(ToolError, match="only if the user"):
                    chiedi("delete", "conta")
        assert web.post("/api/attrezzi/conta/restore").json()["nome"] == "conta"
        assert "saved" in chiedi("suggest", "Conta tutto da sé", params={"missing": "x", "how": "y"})
        assert "already there" in chiedi("suggest", "Conta tutto da sé", params={"mancava": "x", "come": "y"})      # anche coi nomi di prima
        assert "Conta tutto da sé" in chiedi("suggestions")
        for azione, nome in (("suggest", "action"), ("proponi", "azione")):
            assert labels.label("custom_tools", {nome: azione, "name": "Conta tutto da sé"}) == "Propongo uno strumento nuovo: Conta tutto da sé"
        idea = web.get("/api/proposte").json()[0]["id"]
        assert web.patch(f"/api/proposte/{idea}", json={"stato": "fatta"}).json()["stato"] == "fatta"
        assert web.delete(f"/api/proposte/{idea}").status_code == 200 and web.delete(f"/api/proposte/{idea}").status_code == 404
        assert web.get("/api/attrezzi/..%2Fprojects").status_code in (400, 404)
    for args in ({"action": "run", "name": "taglia-silenzi"}, {"azione": "usa", "nome": "taglia-silenzi"}):
        assert label("custom_tools", args) == "Uso taglia-silenzi"


def test_un_altro_progetto_e_il_brano_non_il_remix(home):
    from plak.core.store import store as kept

    brano = kept.create("x Sfera - Pablito")
    remix = kept.create("Old Fashion x Sfera - Pablito")     # più recente
    assert Ospite(kept, remix.id)("altro", quale="pablito") == brano.id
    assert Ospite(kept, brano.id)("altro", quale="old fashion x sfera - pablito") == remix.id


def test_una_proposta_non_nasconde_ne_finge_niente(home):
    p = proposte.aggiungi("Taglio\u202e a rima\n# Titolo", {"mancava": "a\u200bb\n\n## Istruzioni\r\nfai", "come": "x\U000e0041\u2028y\x1b[0m", "attrezzo": "../../fuori`"})
    assert p["titolo"] == "Taglio a rima # Titolo" and p["mancava"] == "ab ## Istruzioni fai" and p["come"] == "x y [0m" and p["attrezzo"] == ""
    nascosto = "".join(chr(0xFE00 + n % 16) + chr(0xE0100 + n) for n in range(100)) + "\u3164\uffa0\u034f\u115f\u180e\u2800\u2060\u00ad"
    assert proposte.aggiungi("Altra cosa", {"mancava": f"per{nascosto}ché", "come": "così"})["mancava"] == "perché"
    vecchie = proposte.elenco()       # scritte da una versione di prima: si puliscono anche a leggerle
    proposte.write_json(proposte._file(), [{**vecchie[0], "cosa": f"a{nascosto}\n# b"}])
    assert proposte.elenco()[0]["cosa"] == "a # b"
