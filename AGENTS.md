# Plak

A local music studio. Before touching anything: `docs/CONTRACT.md` (modules, data, API, rules) and, for the UI, `DESIGN.md`.

- Language: the interface is English by default, Italian on request; texts are impersonal and short, never technical names or ids in front of the user. Code comments: the existing ones are in Italian and stay; new ones in English.
- Every text the user reads (UI, errors, job progress, history labels, names given to tracks, sections and projects, CLI output) goes through `t()`, with its Italian in the catalog (`server/plak/locales/it/`, `web/src/locales/it/`). What Claude reads (tool descriptions, parameters, tool output, guides, prompts) is English only, without `t()`.
- What people and Claude write (names of sections, tracks, instruments, styles) is recognized in both languages: saved projects have Italian names.
- Data lives outside the repo, in `~/Library/Application Support/Plak/`. For tests: a temporary `PLAK_HOME`, your own port, `PLAK_MODELS` and `PLAK_INSTRUMENTS` pointed at the real ones. 4888 is the real one, in use: before `plak restart` look at `/api/ui` and `/api/jobs`.
- Heavy work only with `scripts/heavy.sh` (3 threads, one at a time): the Mac stays usable.
- The test browser is always muted: `agent-browser --args "--mute-audio"`.

Traps:
- Changed `engine/src`: `scripts/heavy.sh engine/build.sh`, build `web/`, and commit `engine/prebuilt` too. Otherwise the browser plays the old engine, and whoever installs without Rust cannot start.
- Changed the sound of an instrument or of `stretch`: raise `RENDER_VERSION` in `core/rendering.py`, or the cache gives back the old one.
- `web/dist` is what 4888 serves: a build arrives at the first reload.
- The beat volumes (`music/patterns_levels.py`) depend on `instruments/taratura.json`: if it changes, they must be measured again. <!-- it -->
- Tests: `cd server && ../scripts/heavy.sh uv run pytest -q tests/test_<module>*.py`; `cd web && npm run check`; `cd engine && ../scripts/heavy.sh cargo test --release`.
- Changing what Claude reads or its tools: measure it with `bench/` (`bench/README.md`), before and after.
- Before committing run both language checks: `python3 scripts/check-language.py` and `node web/check-language.mjs`.
