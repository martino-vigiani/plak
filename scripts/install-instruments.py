#!/usr/bin/env python3
"""Installa le librerie di strumenti di Plak, in modo ripetibile.

  cd server && uv run python ../scripts/install-instruments.py            tutto
  … --solo pianoforte,sso     solo alcuni pacchi, o quelli fatti con certe fonti: si rifanno
  … --rifai                   rifà anche i pacchi che ci sono già
  … --blocca                  riscrive gli sha256 nel file delle fonti (dopo una verifica a mano)

Un pacco alla volta: scarica le sue fonti, lo costruisce e toglie le fonti che non servono più a nessuno, così sul disco non sta mai
tutto insieme. Interrotto, riprende dal pacco dov'era.

Gli archivi sono dati non fidati: si leggono, non si esegue nulla di ciò che contengono.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

QUI = Path(__file__).resolve().parent
sys.path.insert(0, str(QUI.parent / "server"))
import certifi  # noqa: E402
from plak.core.lang import language  # noqa: E402
from plak.core.paths import cache_dir, instruments_dir  # noqa: E402

FONTI = QUI / "install-instruments-fonti.json"
SRC = cache_dir() / "instruments-src"
AGENTE = "plak-installer/1.0"
TLS = ssl.create_default_context(cafile=certifi.where())
MAX_ESTRATTO = 6_000_000_000  # difesa dalle bombe di compressione
SPACE = 5_000_000_000   # the most that sources and packs take together while it works, plus some room


def say(en: str, it: str, /, **values: object) -> str:
    """The text in the user's language. The two versions sit side by side: this script is outside the catalogs."""
    return (it if language() == "it" else en).format(**values)


def sha256(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def impronta_cartella(d: Path) -> str:
    """Una sola impronta per molti file: sha256 di (percorso, sha256) in ordine."""
    h = hashlib.sha256()
    for p in sorted(d.rglob("*")):
        r = p.relative_to(d).as_posix()
        if p.is_file() and not p.is_symlink() and not r.startswith(".git/"):
            h.update(f"{r}\0{sha256(p)}\n".encode())
    return h.hexdigest()


def scarica_http(url: str, dest: Path) -> None:
    """Riprende da dove era rimasto: alcuni server chiudono la connessione dopo pochi MB."""
    if dest.exists():
        return
    parte = dest.with_name(dest.name + ".parte")
    fermi, errore = 0, None
    while True:
        da = parte.stat().st_size if parte.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE, **({"Range": f"bytes={da}-"} if da else {})})
        try:
            with urllib.request.urlopen(req, timeout=60, context=TLS) as r:
                if da and r.status != 206:
                    da = 0
                tot = da + int(r.headers.get("Content-Length") or 0)
                with parte.open("ab" if da else "wb") as f:
                    while blocco := r.read(1 << 16):
                        f.write(blocco)
        except urllib.error.HTTPError as e:
            if e.code != 416:
                raise
            tot = da
        except (OSError, http.client.HTTPException) as e:
            tot, errore = -1, e
        ora = parte.stat().st_size if parte.exists() else 0
        if tot >= 0 and ora >= tot:
            break
        fermi = 0 if ora > da else fermi + 1
        if fermi > 15:
            raise RuntimeError(say("{url}: download stuck at {size} bytes ({error})", "{url}: scaricamento fermo a {size} byte ({error})",
                                   url=url, size=ora, error=errore))
        time.sleep(0.2 if ora > da else 4)
    parte.rename(dest)


def scarica_git(f: dict, dest: Path) -> None:
    """Solo il commit indicato e solo i percorsi utili. Niente hook, niente filtri, niente symlink."""
    if (dest / ".fatto").exists():
        return
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}

    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(dest), "-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false",
                        "-c", "protocol.file.allow=never", "-c", "core.autocrlf=false", *a], check=True, env=env,
                       stdout=subprocess.DEVNULL)
    git("init", "-q")
    git("remote", "add", "origin", f["url"])
    if f.get("percorsi"):
        git("sparse-checkout", "init", "--no-cone")
        (dest / ".git/info/sparse-checkout").write_text("\n".join(f["percorsi"]) + "\n")
    git("fetch", "-q", "--depth", "1", *(["--filter=blob:none"] if f.get("percorsi") else []), "origin", f["commit"])
    git("checkout", "-q", "FETCH_HEAD")
    shutil.rmtree(dest / ".git")
    (dest / ".fatto").write_text(f["commit"])


def dentro(base: Path, nome: str) -> Path | None:
    """Percorso di estrazione sicuro, o None se il nome esce dalla cartella."""
    if not nome or nome.startswith(("/", "\\")) or "\0" in nome or ":" in nome.split("/")[0]:
        return None
    p = (base / nome).resolve()
    return p if p.is_relative_to(base.resolve()) else None


def estrai(archivio: Path, dest: Path) -> None:
    if (dest / ".fatto").exists():
        return
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    tot = 0

    def copia(src, nome: str, dimensione: int) -> None:
        nonlocal tot
        p = dentro(dest, nome)
        if p is None:
            raise RuntimeError(say("{archive}: suspicious path {path}", "{archive}: percorso sospetto {path}", archive=archivio.name, path=repr(nome)))
        tot += dimensione
        if tot > MAX_ESTRATTO:
            raise RuntimeError(say("{archive}: the content is too large", "{archive}: contenuto troppo grande", archive=archivio.name))
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)

    if zipfile.is_zipfile(archivio):
        with zipfile.ZipFile(archivio) as z:
            for i in z.infolist():
                if not i.is_dir() and (i.external_attr >> 28) != 0xA:  # niente symlink
                    with z.open(i) as s:
                        copia(s, i.filename, i.file_size)
    else:
        with tarfile.open(archivio) as t:
            for m in t:
                if m.isfile():  # niente link né dispositivi
                    copia(t.extractfile(m), m.name, m.size)
    (dest / ".fatto").write_text("ok")


def scarica(fonti: list[dict], blocca: bool) -> None:
    SRC.mkdir(parents=True, exist_ok=True)
    for f in fonti:
        t = time.time()
        if f["tipo"] == "git":
            d = SRC / f["id"]
            scarica_git(f, d)
            h = impronta_cartella(d)
        elif f["sha256"] and extracted(SRC / f["id"]) == f["sha256"]:
            h = f["sha256"]
        else:
            a = SRC / f["file"]
            scarica_http(f["url"], a)
            h = sha256(a)
        if f["sha256"] and h != f["sha256"]:
            if f["tipo"] == "git":
                shutil.rmtree(SRC / f["id"], ignore_errors=True)
            else:
                (SRC / f["file"]).unlink(missing_ok=True)  # al prossimo giro si riscarica
            raise SystemExit(say("{id}: sha256 does not match.\n  expected {expected}\n  found {found}",
                                 "{id}: sha256 diverso da quello atteso.\n  atteso {expected}\n  trovato {found}",
                                 id=f["id"], expected=f["sha256"], found=h))
        if not f["sha256"] and not blocca:
            raise SystemExit(say("{id}: no sha256 in the sources file", "{id}: sha256 mancante nel file delle fonti", id=f["id"]))
        f["sha256"] = h
        if f["tipo"] == "http" and zip_o_tar(f["file"]) and (SRC / f["file"]).exists():
            estrai(SRC / f["file"], SRC / f["id"])
            (SRC / f["id"] / ".fatto").write_text(h)
            (SRC / f["file"]).unlink()      # the archive and what was in it do not stay together
        print(f"  ok {f['id']:32s} {h[:16]}  {time.time() - t:6.1f}s", flush=True)


def extracted(d: Path) -> str:
    """The sha256 of the archive this folder comes from, or nothing."""
    p = d / ".fatto"
    return p.read_text() if p.exists() else ""


def throw_away(f: dict) -> None:
    shutil.rmtree(SRC / f["id"], ignore_errors=True)
    if f["tipo"] == "http":
        (SRC / f["file"]).unlink(missing_ok=True)


def zip_o_tar(nome: str) -> bool:
    return nome.endswith((".zip", ".orgue", ".tar.xz", ".tar.gz"))


def base() -> None:
    """Il banco General MIDI e la risposta all'impulso della chiesa."""
    import numpy as np

    from plak.instruments.spazio import prepara_chiesa
    d = instruments_dir()
    shutil.copyfile(SRC / "MuseScore_General.sf2", d / "MuseScore_General.tmp")
    (d / "MuseScore_General.tmp").replace(d / "MuseScore_General.sf2")
    (d / "riverberi").mkdir(exist_ok=True)
    x = prepara_chiesa(SRC / "minster1_000_ortf_48k.wav")
    np.save(d / "riverberi" / "chiesa.npy", x)
    print(say("  General MIDI bank and church reverb ({seconds} s)", "  banco General MIDI e riverbero di chiesa ({seconds} s)",
              seconds=f"{len(x) / 48000:.1f}"), flush=True)


def licenze(fonti: list[dict]) -> None:
    r = [say("# Plak instrument libraries", "# Librerie di strumenti di Plak"), "",
         say("Free sounds, usable in music, commercial music too. Some licenses ask you to credit the author if you redistribute the samples.",
             "Suoni liberi, usabili nella musica anche commerciale. Alcune licenze chiedono di citare l'autore se si ridistribuiscono i campioni."),
         say("CC Sampling Plus 1.0 (Sonatina Symphonic Orchestra, G-Town Church) allows music, sold music too, but not use in advertising.",
             "La CC Sampling Plus 1.0 (Sonatina Symphonic Orchestra, G-Town Church) permette la musica, anche venduta, ma non l'uso in pubblicità."), "",
         say("| Library | License | Authors | Source | sha256 |", "| Libreria | Licenza | Autori | Fonte | sha256 |"), "| --- | --- | --- | --- | --- |"]
    for f in fonti:
        dove = f["url"].removesuffix(".git") + (f"/tree/{f['commit']}" if f["tipo"] == "git" else "")
        r.append(f"| {f['nome']} | {f['licenza']} | {f['credito']} | {dove} | `{f['sha256'][:16]}…` |")
    r += ["", say("Synths, electronic drum kits (808, 909, lo-fi, trap, house) and plucked string models: written for Plak.",
                  "Sintetizzatori, batterie elettroniche (808, 909, lo-fi, trap, house) e modelli a corda pizzicata: scritti per Plak."),
          say("The samples were trimmed, converted to 16 bit, tuned to A440 and normalized; the CC BY-SA organ sets keep the same license in this form too.",
              "I campioni sono stati tagliati, portati a 16 bit, intonati ad A440 e normalizzati; i set d'organo CC BY-SA mantengono la stessa licenza anche in questa forma."), ""]
    (instruments_dir() / "LICENZE.md").write_text("\n".join(r))


def main() -> None:
    ap = argparse.ArgumentParser(description=say("""Installs Plak's instrument libraries; running it again is safe.

  cd server && uv run python ../scripts/install-instruments.py            everything
  … --solo pianoforte,sso     only some packs, or those made from some sources: they are made again
  … --rifai                   makes again the packs already there, too
  … --blocca                  rewrites the sha256 values in the sources file (after checking by hand)

One pack at a time: it downloads its sources, builds it and removes the sources nobody needs any more, so the disk never holds everything
at once. If it stops, it goes on from the pack where it was.

The archives are untrusted data: they are read, nothing inside them is run.
""", __doc__.replace("{", "{{").replace("}", "}}")), formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solo", default="")
    ap.add_argument("--rifai", action="store_true")
    ap.add_argument("--blocca", action="store_true")
    ap.add_argument("--tieni", action="store_true", help=say("keep the downloaded sources at the end", "non cancella le fonti scaricate alla fine"))
    a = ap.parse_args()
    from plak.instruments import build, calibra, packfile
    from plak.instruments.ricette import PACCHI
    tutte = json.loads(FONTI.read_text())
    fonti, solo = {f["id"]: f for f in tutte}, set(filter(None, a.solo.split(",")))
    if ignoti := solo - {"base", *PACCHI, *fonti}:
        raise SystemExit(say("Unknown names: {names}", "Nomi sconosciuti: {names}", names=", ".join(sorted(ignoti))))

    def mark_of(pack: str) -> str:
        return hashlib.sha256("".join(fonti[f]["sha256"] for f in PACCHI[pack][0]).encode()).hexdigest()[:16]

    def wanted(name: str, sources: list[str], there: bool) -> bool:
        return bool({name, *sources} & solo) if solo else a.rifai or not there
    di_base = ["gm", "gm-licenza", "ir-york"]
    d = instruments_dir()
    lavori = [("base", di_base)] if wanted("base", di_base, (d / "MuseScore_General.sf2").exists() and (d / "riverberi/chiesa.npy").exists()) else []
    lavori += [(n, elenco) for n, (elenco, _) in PACCHI.items() if wanted(n, elenco, packfile.installed(n, mark_of(n)))]
    if lavori and shutil.disk_usage(d).free < SPACE:
        raise SystemExit(say("At least {size} GB of free space are needed while it works; most of it is given back at the end.",
                             "Mentre lavora servono almeno {size} GB liberi; alla fine ne restituisce la maggior parte.", size=round(SPACE / 1e9)))
    for i, (nome, elenco) in enumerate(lavori):
        print(f"== {i + 1}/{len(lavori)} {nome}", flush=True)
        try:
            scarica([fonti[f] for f in elenco], a.blocca)
        finally:
            if a.blocca:
                FONTI.write_text(json.dumps(tutte, ensure_ascii=False, indent=1) + "\n")
        base() if nome == "base" else build.costruisci(SRC, nome, mark_of(nome))
        if not a.tieni:
            dopo = {f for _, altri in lavori[i + 1:] for f in altri}
            for f in set(elenco) - dopo:
                throw_away(fonti[f])
    if da_tarare := calibra.da_tarare({n for n, _ in lavori}):
        print(say("== volumes and tuning", "== volumi e intonazione"), flush=True)
        calibra.tara(da_tarare)
    licenze(tutte)
    if not a.tieni:
        shutil.rmtree(SRC, ignore_errors=True)


if __name__ == "__main__":
    main()
