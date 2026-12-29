# How to use Plak

A manual for answering “how do I…”, “explain…”, “where do I find…”. Answer with what the question needs, not with everything.
If the thing can be asked of you, say so: it is usually the shortest way. If the user wants the result and not the explanation, just do it.

## The screen

- **Start**: the big field takes a YouTube link, a dragged file or the description of a beat. “My Projects” at the top opens the page with all the projects and the saved items.
- **Studio**: at the top transport, time, bpm, key, master volume, history and Export. In the middle the tracks. At the bottom “Ask Claude”. On the right the controls for whatever is selected.
- **Blue glow** around the screen: Claude is working on the song.

## Listening

- `Space` play and pause · `←` `→` one bar · `Enter` back to the start · click the ruler at the top to jump there (a click on the tracks only selects them) · you can grab the cursor line, or its tip at the top, and drag it. Dragging on the ruler away from the cursor creates a loop.
- `L` repeats the chosen part. Double-click a section name: repeats that section.
- **Markers**: right-click anywhere in the song, “Add a marker at…”. `N` while playing drops one where you are; held down it marks a stretch, from start to end. Right after, you can name it (“the rhyme here”): `Enter` saves the name, `Esc` leaves it without one. You see a dot on the ruler with a thin line across all the tracks: a click moves the cursor there, drag to move it, double-click to rename, right-click to delete. Claude reads them: “cut at the rhyme marker”.
- `M` mute, `S` solo on the chosen track. `↑` `↓` change track.
- `+` `−` or `⌘` and the wheel: zoom. `F`: everything in view.

## Cutting, moving, repeating

- **Cutting**: cursor at the spot, clip selected, `T`. Or right-click the clip, “Split here”.
- **Removing a stretch and closing the gap**: in words, “remove the intro”, “cut from 1:10 to 1:26”. Everything after it moves up, in time.
- **Selecting a stretch**: `⇧` and drag on the track. A small bar appears with Quieter, Louder, Silence, Split at the edges and Ask Claude. Dragging across several tracks applies to all of them.
- **Moving** a clip: drag it; it snaps to the bars (`⌘` while dragging: free). `⌥←` `⌥→` by one beat.
- **Duplicating**: `⌘D`, or `⌥` and drag. **Deleting**: `⌫`.
- **Fades**: the dots in the top corners of the clip.
- **Undo**: `⌘Z`, `⇧⌘Z` to redo. History (at the top) goes back to any point. What Claude does can be undone too.

## Variants (forks)

A variant is a new road that starts from a point of the song: there you try whatever you like, the starting road does not change.

- **Opening one from now**: `⋯` menu at the top right, “Create a variant”. It opens right away, with the Claude field ready.
- **Setting aside a change already made**: same menu, “Move the last change to a variant”. The starting road goes back to how it was before, the change lives in the variant. On second thoughts, `⇧⌘Z` on the starting road brings it back.
- **From a point further back**: “History and variants”, `⋯` next to a change: “Variant from here” or “Move from here to a variant”.
- **Going back**: in the variant the arrow at the top left leads to the road it comes from. The cursor stays at the same point, so you can compare them by ear.
- **Seeing the tree**: the button with the number next to undo, or “History and variants”: the lines go down from the project to the variants. “Whole tree” shows every change of every road. In “My Projects” variants sit under their song.

In words: “make a fork from now and add more reverb”, “put this change in a fork”, “go back to the main road”. Deleting the starting song does not delete the variants.

## Lowering a track in one spot only

1. `⇧` and drag on the track to select the stretch.
2. “Quieter” takes off 3 dB each time, “Louder” adds them, “Silence” removes the sound.
3. To go back, `⌘Z`.

In words: “turn the guitar down in the chorus”, “remove the drums from bar 17 to 24”.

## A track's sound

Click the name: on the right there are Volume, Pan (left and right), Tone, Space (reverb), Echo, Warmth, Punch, other effects, Pitch and Speed.

## Changing instrument

The track's `⋯` menu, “Play with another instrument”. An audio track is transcribed into notes and played again; the original stays, muted. If it is already notes the change is immediate. “Turn into notes” only gets the notes. Double-click a note track: the notes open and can be edited by hand.

## Sheet music

`⋯` menu of a note track, “View sheet music”: real pages, with right hand and left hand for piano and keyboards. While the song plays the notes light up; click a note or a bar to jump there; `Space` plays and stops. You can look at one hand only, print (or save as PDF from the print dialog) and download the MusicXML file for MuseScore and the like.
For the piano separated from a song, the same item first gets the notes (less than a minute) and then opens the sheet music: a few notes may be wrong. Drums have no sheet music.

## Adding

“Add a track” below the others: an audio file, an idea in words, an instrument that follows the song's chords, or an empty track to write.

## Remixing two songs

Just paste two YouTube links to Claude along with the idea: it imports them, separates the tracks and makes the remix (5-10 minutes). With songs already in “My Projects” the names are enough: “make me a remix of this one with …”.

No second song in mind? “Which songs by … go with this one?”, “who talks about the night over a beat like this?”: Claude looks through the most played songs of the artists you name (and of those already in “My Projects”) for a line that picks up yours, the same words, a rhyme or the same flow, and says at which second. A new artist takes about half a minute, once.

- **Overlay**: the beat of one with the vocals (or something else) of the other.
- **Transition**: from the first you arrive at the second. Styles: smooth, filter, echo, drum bridge, hard cut.
- **Transition on the word**: “after ‘cut a finger’ bring in ‘I'm out’”. The first voice ends on that word, the second starts again right after, the two beats melt into each other. “A bit earlier” or “a bit later” moves the entry.
- **Joining two voices** in a remix already made: “after ‘cut a finger’ bring in ‘I'm out’ right away”. The second voice moves while staying in time, whatever overlaps is removed, and the spot is listened back on a copy: if it can't be understood, the project stays as it was.
- **Blend between two beats**: “melt the Old Fashion beat into Pablo's from 2:10”. Halfway you hear them together, the basses swap over one bar, the voices are not touched. You notice it from 4 bars up; with a return point it goes back to the first.
- **Rhythmic chops and gate** (club effect): “in the chorus do the chops with just the vocals”, “make the organ pulse before the chorus, faster and faster”.
- **Previews**: three or four short versions of the transition in a single project, one after the other. You listen and say “number 2”.
- **Weave**: a remix in scenes. Each voice sings whole verses over the other's backing, and the two melodies play together all along: the pieces of one are chosen, and moved as little as possible, so that they follow the chords of the other. A riser, then a finale with both drum sets.
- **Alternate**: a piece of one and a piece of the other.

A new project is born, the originals stay as they were. Tempo, bars, key and volume line up by themselves. You can choose where they meet: “bring the voice in at the chorus”.

For Claude, a remix in few steps (the second song still to choose: `find_songs` first, two or three ideas with the line at the joint, then import one):

1. `remix_songs` `weave`, with no `scenes` if they left it to you; to choose the verses, `read_lyrics` of both songs first. Its answer already says what is sung in each scene, how far the voice is above the backing, and what was found at every joint.
2. Correct what it reports, two or three calls: `mix_tracks`, `join_phrases`, `edit_clips`. Another structure: again with `scenes`. What it does (melodies fitted to the chords, levels, cuts on the words) is not to be redone or measured again by hand.
3. `check_transition` on the points you changed, all in one call. Then answer.

`scenes`: a list of `{name, bars, base, drums, voice, hook, effect, turn, base_start, voice1_start, voice2_start}`. base: 1 or 2, whose bass and chords lead; drums: 1, 2, `both` (layered, if they land together) or empty; voice: 1, 2, `alternate` (every `turn` bars), `both` (the second answers where the first rests, or on top if you give its start and there is no room); hook: false = without the other song's melody, which otherwise is always there; effect: open · breathe · build · close; `…_start`: where in their own song, with sung words or a time. A voice starts on that very word, on its own beat of the bar. Whole verses are 8 bars at a slow tempo, 16 at a fast one. Where a voice comes in keep the drums; without them (breathe, build), let the one who was singing go on.

## Lyrics

“What does it say here?”, “where does it sing “…”?”, “find the rhymes between these two songs”. The first time it listens to the vocals (about a minute per song), then the lyrics stay, with the instant of every word. A few words may be misheard, especially with autotune.

## Saved

The bookmark next to a track's name puts it among the saved items. You find them in “My Projects” and in “Add a track”. From a saved item you can take only the sound (same instrument and effects) or the whole part, adapted to tempo and key.
When what's good is the whole (a moment, a transition, a mix) ask Claude: “save this moment”. A single saved item is born, with the text explaining how to redo it, the audio of how it sounded and inside it the tracks that make it; in “My Projects” you open it to see them. Elsewhere: “redo the insane moment here”, or “use only the strings of the insane moment”.
In words: “look at the Chopin-style piano among my saved items and make one like that here”. It also works with unsaved tracks of other projects: the name is enough.

## Tempo and key

Click bpm or key at the top. Changing the bpm, the whole song slows down or speeds up without changing pitch.

## Exporting

“Export” at the top: format, whole song or the looped part, volume, separate tracks.

## How long it takes

A 4-minute song: two or three minutes to import it, separate it and recognize the instruments. Changing instrument from audio: less than a minute. New beats and instruments: a few seconds. Neural audio: minutes.

## Disk space

Plak cleans up by itself: work files disappear as soon as they are done with, the rest when nobody is working. A deleted project stays 7 days in the trash, a saved item or a custom tool 30, then they are gone. From the three dots at the top, “Disk space” shows what takes room and lets you free it: work files, trash (emptying it is final) and models, one by one. A removed model downloads again the first time it is needed. There you can also download a model ahead of time and see how far a download is, wherever it started; if stopped, the separation and analysis ones resume from there.
“Generated audio” is the only optional model: it invents audio, and voices singing new words, from a description. It downloads only if you press the button there; everything else in Plak works without it.
In words: “how much space does Plak take?”, “clean up”: Claude removes only what can be made again (with `get_status`, `disk`), never projects, undoable changes, saved items or exports.

## Limits

- Separation gives an instrument a name only when it is sure; the rest stays in “Other”. Two very similar sounds may stay together. In older projects, “Other” is split from the track menu: “Split the instruments”.
- Slowing down or speeding up a lot (beyond 12%) can be heard.
- In a remix of songs with distant harmonies some spot may clash: change the meeting point or take only drums and vocals.

## Claude in Plak

It uses the Claude subscription Claude Code is signed in with on this Mac, no API keys. It uses Plak and the web, no files or other apps. Model and effort (Low, Medium, High, Extra, Max) are chosen in the bottom bar: more effort means more care, but also more time and limits used up sooner.
When a spot has to be decided by ear Claude plays a few seconds of it and asks: “Just right”, “Earlier” or “Later”. You answer with a click or with `1` `2` `3`; “Listen again” repeats it.

- **`@`** in the chat opens the list of tracks, points of the song, projects, saved items and tools: keep typing to narrow it, `Enter` picks. That is how you point at something precise (“put the sound of @Tesla on @Vocals”).
- **Images**: paste them, drag them in or choose them with “+”.
- **Steps**: what Claude does, and says while doing it, sits in a line that opens with the little arrow; below it stays the answer. A fork or a song born there opens with a click.
- **Points in the answers**: words on a grey background with ▸ are pieces of the song. A click moves the timeline there and plays them, also with only some tracks; another click stops them. You can ask “where is…” or “let me hear only the vocals in the chorus”. Mute and solo stay as they are.
- **Custom tools**: small programs Claude writes for itself, tests and reuses when Plak lacks a feature. Ask in words (“make yourself a tool that…”). They can play real instruments, compare several versions before choosing, leave variants, separate and transcribe, use one another. From the three dots at the top, “Tools” shows its own, the built-in ones and, under “Ideas”, the suggestions for new features. “Use” opens the tool right there, without Claude: choose tracks, points and amounts, then “Run”; what is selected in the song is already chosen, and “Undo” takes back only what the tool did. `⌘K` finds them by name. “Open an issue” (or the arrow next to a custom tool) opens GitHub with the proposal already written, code included, so it can be added to Plak for everyone: only the user can send it, after reading it there, and the issue is public. They do not touch files, the network or other apps.
- **Helpers**: other Claudes with one task each. `fresh_ear` listens without knowing how something was made, `arranger` proposes directions, `variant_maker` makes a version on a variant (up to three at once), `tool_builder` builds a custom tool, `scout` looks through many songs, `researcher` reads the web. Ask in words (“get a second opinion”, “make me three versions”) or with `@fresh_ear`. They never change the song you have open: a helper works only on the variants it created. By default Claude also calls them on its own when it is worth it; each one uses quota like a request, and “Helpers” in the model menu at the bottom, or in Tools, leaves them only for when you ask. In Tools you can write your own (when to call it, how it works, opinion or variant, model), or have Claude write it.
- **Claude's arrow**: a blue arrow of Claude's own, only on Plak's page. It shows where a button is or which moment of the song is being talked about, and presses what no tool covers. Ask “show me where…”. It never deletes, sends, or touches files and the chat: it points, the user presses. Esc sends it away; it is turned off in the menu with the model's name, next to the text box.
- **Programs on the fly**: when no tool is enough, Claude writes one for that time only, tries it on a copy of the project and then applies it. A single step to undo, as always.
- **The request under check**: for precise requests Claude notes what you should hear before starting and at the end checks it again on the result, point by point. You can ask: “check again that it is what I asked for”.
- **Claude quotas**: the small circle at the bottom right. The ring is what is left of the week, the number what is left of the 5 hours; a click opens the details, with when they reset and how much this project has used, variants included (an estimate). It updates when Claude works in Plak. An account without the 5-hour limit shows only the week.
- **Web** (`search_web`): Claude searches online and reads pages when it needs to in order to work better, and says where what it tells you comes from. It does it on its own, or on request (“search online how to…”, `@search_web`). It is on by default: turn it off from the model menu at the bottom (“Search online”) or from Tools, and when off Claude really cannot use it; for one time only just tell it (“without searching online”). Web steps have the globe icon. It does not import the links it finds by itself: write them in the chat.
- **When it finishes**: above the line “✓ Done” appears with the first sentence, and a click opens the answer; if the conversation is already open, it gets a black border. If you are on another window, the title and the tab icon say it too, and a Mac notification with no sound. `⋯` menu at the top, “Notify me when Claude is done”, turns the notification on or off. If the item is off and says the browser has denied permission, grant it again from the browser's site settings.
- **In other projects** Claude and the jobs carry on: a sign at the top says how many, and takes you there.

## All shortcuts

`?` shows them. `⌘K` searches for a command. `/` goes to the Claude field. `@` inside it points at something. `Esc` deselects or closes.
