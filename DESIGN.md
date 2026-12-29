# Plak: visual direction

A white sheet with the music in the middle. The interface is black on white; color belongs only to sound: every track has its own, and you find it in the waveform, in the name, in the volume slider. If something is colored, it plays: a clip that is off is gray and says so (“Off”), even on a track that is on. One exception only: the blue `--ai` means “Claude is working” (glow around the screen, chat bar) and is used for nothing else. No little stars, sparkles or magic wands to say “AI”: where the chat opens there is a speech bubble, or just the words.

## Principles

1. **The track is the page.** The timeline takes up almost everything. The rest shows up when needed (selection, hover) and then disappears.
2. **Human, not engineer.** “Volume”, “Space”, “Warmth”, “Higher”: the effect's name first, the technical parameter after, for whoever looks for it. No fake knobs, no gray DAW panels.
3. **One thing at a time.** You select a track and see only what concerns it.
4. **You can always go back.** Undo everywhere, no confirmation dialog where an “Undo” is enough.
5. **Waits tell what is happening.** During an import you see what is going on, with real progress and the waveform appearing. Never a silent spinner.

## Language

- English by default everywhere, Italian on request. Every rule about the tone of the texts holds for both.
- Impersonal and short, as a person speaks. In English: sentence case, plain words, no slang, no exclamation marks, no “please”, no “successfully”.
- Never technical names or ids in front of the user. A label must fit in both languages: the Italian is often longer.

## Material

- Background `#FFFFFF`, secondary surfaces `#FAFAFA`, lines `#EAEAEA`, text `#0A0A0A`, secondary `#6B6B6B` (AA on white). Primary button solid black.
- A real dark theme (`#0B0B0B`), from `prefers-color-scheme` with a manual choice.
- Track colors, saturated but not fluorescent, distinguishable also by people who do not tell colors apart well, and always with the name next to them:
  vocals `#FF5A5F` · drums `#0A0A0A` (light) / `#F2F2F2` (dark) · bass `#3B5BFF` · guitar `#F59E0B` · piano `#10B981` · other `#8B5CF6` · organ/added parts `#EC4899`, `#06B6D4`, `#84CC16`, `#F97316`, then `#0F766E`, `#A16207`, `#BE185D`.
- Typeface: just one, variable, served locally (Geist or Inter Variable). Tabular figures for time, bpm and dB. Few sizes: 12, 13, 15, 20, 32.
- Corners 10–14 px for containers, fully round for round buttons. Almost no shadows: a single soft one, for what floats.
- Thin-stroke icons, one family.

## Screens

- **Home.** A large field in the middle: “Paste a YouTube link” (also takes dropped files). Next to it, smaller, “Start from scratch”. Below, the projects with their miniature waveform.
- **Studio.** At the top a single row: name, transport, time, bpm and key, output level, export. In the middle the tracks with waveform, ruler with bars and sections, chords, playhead. At the bottom the “Ask Claude” row, always at hand, which opens into a conversation. On the right, only with a track selected, its controls.
- **Other projects.** If something elsewhere is working or has finished, a small mark with the number appears at the top: blue if it is Claude, black if it is a job. A list opens and one tap takes you there. Below those working and those that have finished are the projects left open, with the point where they stopped: if that is all there is, the mark is an empty circle. With no other open projects there is no mark. When something ends, a black pill is enough.
- **You find yourself where you were.** Going from one project to another and back, each still has its position, loop, zoom, track and panel, open chat and half-written message. If it was playing, it resumes. Reloading the page is the same, but stopped.
- **Claude has finished.** The mark stays until it is seen, and it is black: the blue goes out with the work. With the conversation closed, a line above where you type, “✓ Done · first sentence”, which opens it on click; open, a solid border until you hover over it or type in it. If it stops because of an error, “Stopped”. An answer stopped by hand gives no notice.
- **Claude's quotas.** A small gray circle in the bottom right corner: the ring is what is left of the week, the number what is left of the 5 hours. It becomes solid only when less than 10% is left. A click opens the box with the details and the project's share. Never blue, never moving.
- **The light on the edge.** It is the edge itself that takes color, in small pieces along the outline (`chat/Light.tsx`): in the corners it bends with it. Never a shape spinning around.
- **While you are elsewhere.** Tab title “✓ Done · name”, icon with a check mark and a silent Mac notification, until you come back. While Claude works the icon has a small blue dot. Permission is asked once, at the first message; it is turned off from the three dots at the top.
- **Markers.** Right click anywhere in the song, or `N`: a dot on the ruler that narrows into a thin line, lighter than the playhead, across all tracks. A click moves the playhead there, right click deletes it.
- **A click on the tracks selects and nothing else.** The playhead moves by dragging it, from the ruler or from a marker. With a menu open, a click outside closes it and does nothing else; whoever opened it closes it again.
- **No flashing text while it plays.** The output level is two bars; the numbers are in the tooltip and in the panel.
- **Images for Claude.** Paste them, drag them or pick them with “+”: thumbnails above what you are typing, full window on tap.
- **“@” in the chat.** Typing it opens, above the row, the list of tracks, markers, projects, saved items and custom tools; it narrows as you type. It comes from a key, so it appears without motion. What you picked has a gray background, never a color.
- **Typing while it works.** The send button changes arrow: up if it is a new message, a turn (`CornerUpRight`) if Claude is already working and you are correcting it on the fly.
- **Claude's steps.** One gray line each, short: “Running *convert_track* to transcribe the notes of 5 tracks”. Identical adjacent ones become one (“×3”). A proposal for a new custom tool is a step like the others, with the light bulb and its title, and a click opens the ideas: the answer does not mention it. While it works you see three, the others are under “9 earlier steps”; when done, “12 steps in 6 min” remains, with a small arrow that opens them. What it says between one step and the next is folded there with them: outside stays only the answer, the last thing it says. While it is writing the text is gray, when done it turns black. Only the things created stay in view (“Created a fork “Darker””, tap to go there) and the answers given, each at the point where it happened: what comes after goes below it.
- **Helpers.** Another Claude at work is a step with its name in ink and its task, and under it, one line, what it is doing now. Two or three at once stay in view together. Finished, the time it took and a small arrow that opens its steps and its answer. No faces, no colors, no window of their own: who answers is always Claude. They are listed next to the custom tools, with the switch that lets Claude call them on its own.
- **Claude's arrow.** Soft, rounded, `--ai` blue with a white edge, only inside Plak's page. It leaves from Claude's bar and travels along a light curve, 240 to 900 ms by distance, slow at both ends, leaning a little into the way it goes; it can change course halfway. What it points at gets a blue outline, and a few words sit next to it in a black pill. It follows what it points at when the page scrolls, never takes a click, and leaves on its own. Esc sends it away until the next message. What deletes, leaves Plak, touches files or decides what Claude may do carries `data-yours`: the arrow points at it, the user presses it. With reduced motion it appears in place.
- **Points of the song in answers.** Claude writes them as words on a gray background with a small ▸ (“the chorus”). A click takes the timeline there and plays it: black with a pause icon while it plays, and another click stops it. If it is a stretch it stops by itself and stays marked, lightly, on the tracks that could be heard; the excluded ones are turned off while it plays. The project's mute and solo never change. A bare minute (“3:20”) can be tapped too. If another version was being talked about, that one opens, and a pill takes you back.
- **Names of tools and custom tools.** In English, lowercase, with `_` between words (`read_notes`, `level_vocals`), always as they are. The network ones (`search_web`, `read_web_page`) have the globe next to them, in place of the check mark in the steps: you see when Claude leaves Plak. Everything else is in the user's language.
- **Custom tools.** From the three dots at the top: Claude's, the built-in ones and the proposals it has left. “Use” opens a small form in the row: tracks are chosen by name, stretches and points from what is selected, the sections and the markers, amounts with a slider. Below, the progress, then what the tool says, with “Undo”. Never the code, never an editor: to change a tool you ask Claude, and “Ask Claude” is always next to “Run”. A proposal, or a custom tool that works, can go to GitHub as an issue: the page opens already written and is sent only from there. Nothing leaves Plak by itself.
- **Disk space.** From the three dots at the top: the total, one bar in grays, what takes space and the models. Each model has its row, which becomes its progress while it downloads. What cannot be undone asks right there in the row (“Cancel”, “Empty”), never in another window.
- **My Projects.** All projects and saved items, with a search. Home stays the field for the link.
- **A saved set.** When what is good is the whole, the bookmark is one: a row with the dots of its tracks overlapped, the ▸ that plays that moment as it was, and the number of pieces. Opened, it shows the text written to make it again and, hanging from the same lines as variants, the tracks that make it. The pieces never appear on their own in the list.
- **Sheet music.** From the three dots of a note track: full-page paper, two hands or one, the notes that are playing take the track's color.
- **Notes.** Tracks played by instruments open in a piano roll inside the same page.

## Motion

- The playhead follows the audio clock at 60/120 fps, on canvas, never with React re-renders.
- 120–220 ms, `cubic-bezier(0.22, 1, 0.36, 1)`; no animation on keyboard actions; `prefers-reduced-motion` respected.
- Conversation and right panel (bottom sheet on the phone) open in 320–340 ms with `--ease-drawer` and leave in 240 ms, also with Esc and `/`: they are large surfaces, without a transition they look like a jump. They are transitions, so they reverse halfway. ⌘K stays instant.
- The timeline takes the new width at once; only the panel and the bar slide. No animated widths over the canvas.
- While Claude works the glow breathes slowly and the conversation's steps come in one at a time: only `transform` and `opacity`.
- The black pills (notices) come in from the edge they are near and leave from there: from the bottom, or from the top when the conversation is open. The most recent is closest to the edge, the others make room for it. A notice that replaces another covers it. They are pushed away with a finger or the pointer toward their edge; in the opposite direction they resist.
- Lists (projects, tracks, effects, history) slide when they change: what stays glides in 280 ms, what arrives appears, what leaves fades without holding its place (`useFlow`). They come in staggered only once, when the view opens (`.enter`).
- One entrance per container: if the panel comes in, the content is already there. With the panel open only the content changes: deeper from the right, back from the left, otherwise a crossfade.
- A value changed by others (Claude, “Undo”, double click) slides the slider to the new place; under the finger the slider is the finger.
- In `Seg` choices the light background slides; two marks in the same spot (play/pause, mute, bookmark) take turns (`Glyphs`). What is pressed gives to 0.97.
- After a key nothing moves for 350 ms: `data-by="key"` in CSS, `byKey()` in code. Search, menu items and everything read while it plays also stay still.
- The shared code is in `web/src/ui/motion.ts`: reuse it, without new curves or durations.
- New waveforms grow from the center when the track arrives: it is the only moment of theater.

## Keyboard

Space play/pause · ← → bar · M mute · S solo · ⌘Z / ⇧⌘Z · L loop on the selection · N marker (held: a stretch) · 1 2 3 answer Claude when it asks · + − zoom · F fit all · ⌘K search commands · / ask Claude · ? shortcuts.

## Variants

- A variant is a path that starts from a point. The tree goes down: time runs top to bottom, the path you are on is black and thicker, the others gray. No colors: color belongs to sound.
- The arrow at the top always goes out, even from a variant: it leads to all projects. Under the name it says where you are: “Variant of New base”, or “Original song, 2 variants”. A tap opens the list of versions, each indented under the one it comes from, with “You are here” on the open one: from there you switch to another. The conversation with Claude is one per song and stays the same on all paths. Switching from one path to another, playhead, zoom, selected track and panel stay put, and if it was playing it goes on: you compare by ear.
- “This path” shows the changes of where you are and only the names of the others; “The whole tree” shows them all. In My Projects a song has a single row: it carries its name, says which is the latest version and opens that one. The versions, the original included, hang below, closed until opened, and the most recent one says so. A remix is one row too: under it hang the other attempts on the same songs and the songs it is made from. A song with variants of its own, or worked on after the remix, keeps its row, and a search always finds everything.
- Words: “variant”, “path” (in Italian «variante», «strada»). Never “branch” or “fork” on screen (the command search still finds them). <!-- it -->
