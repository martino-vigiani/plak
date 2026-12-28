# Plak

Studio musicale locale. Prima di toccare qualcosa: `docs/CONTRACT.md` (moduli, dati, API, regole) e, per la UI, `DESIGN.md`.

- Lingua: italiano nella UI e nei commenti; testi impersonali e brevi, mai nomi tecnici o id davanti all'utente.
- Dati fuori dal repo, in `~/Library/Application Support/Plak/`. Per le prove: `PLAK_HOME` temporanea, porta propria, `PLAK_MODELS` e `PLAK_INSTRUMENTS` puntati a quelli veri. La 4888 è quella vera, in uso: prima di `plak restart` si guarda `/api/ui` e `/api/jobs`.
- Lavori pesanti solo con `scripts/heavy.sh` (3 thread, uno alla volta): il Mac resta usabile.
- Browser di prova sempre muto: `agent-browser --args "--mute-audio"`.

Trappole:
- Cambiato `engine/src`: `scripts/heavy.sh engine/build.sh`, poi build di `web/`. Altrimenti il browser suona il motore vecchio.
- Cambiato il suono di uno strumento o di `stretch`: alzare `RENDER_VERSION` in `core/rendering.py`, o la cache restituisce il vecchio.
- `web/dist` è ciò che serve la 4888: una build arriva alla prima ricarica.
- I volumi dei beat (`music/patterns_levels.py`) dipendono da `instruments/taratura.json`: se cambia, vanno rimisurati.
- Prove: `cd server && ../scripts/heavy.sh uv run pytest -q tests/test_<modulo>*.py`; `cd web && npm run check`; `cd engine && ../scripts/heavy.sh cargo test --release`.
