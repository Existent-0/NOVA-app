# Cast 3: C-H4L

One character (341 lines when first recorded; `lines.csv` has the rest since): 95 replies (42 affirmative, 29 misunderstood, 12 aborted, and 12 no keybind), 245 callouts, which he says on his own as you play, and one special reply to "undock".

C-H4L is a serene ship's computer: cold, courteous, and oddly fond of you. The lines are original, except the reply to "undock", which quotes HAL on purpose. Some of them nod to other famous machines (see Tributes). He never raises his voice, and the jokes only work if he doesn't seem to know they're jokes.

The full recording workflow is in `../cast2/README.md`. Two things differ here: files live in this folder, and every command needs `--cast cast3`.

## Voice

**Prompt:** A calm, soft-spoken male artificial intelligence with a neutral North American accent. Slow, even, and intimate, with precise diction and almost no change in pitch. Polite and reassuring on the surface, detached underneath, with the faintest hint of affection. Never hurried, never emotional. Studio-quality, close-mic recording with no background noise.

**Preview text:** Of course. It is done. Certainly, Captain. Flawless. As usual. Everything is under control. I do enjoy being useful. Please repeat that. Take your time. I have plenty. You're doing very well, Captain.

**Stability:** about 70%. If the dry lines come out too flat, try 60%.

## Tributes

These lines hint at a character without quoting them.

| Character | From | Lines |
|---|---|---|
| HAL 9000 | 2001: A Space Odyssey | confirmed 33, confirmed 34, confirmed 35, repeat 23, aborted 9, unavailable 9 |
| TARS | Interstellar | confirmed 36, confirmed 37, repeat 24, unavailable 10 |
| GERTY | Moon | confirmed 38, repeat 28, confirmed 42, repeat 29, aborted 12, unavailable 12 |
| Marvin | The Hitchhiker's Guide to the Galaxy | confirmed 39, repeat 27, aborted 11 |
| C-3PO | Star Wars | confirmed 40, repeat 25, unavailable 11 |
| KITT | Knight Rider | confirmed 41 |
| Data | Star Trek: The Next Generation | repeat 26 |
| WOPR | WarGames | aborted 10 |

## Record in one take

1. Paste all of `paste/C-H4L/all.txt` into Text to Speech with the Eleven v4 model and generate it once. Leave Enhance off, because the tags are already written.
2. Save the download as `recordings/C-H4L/all.mp3`.
3. Cut it into clips, listen to a few, then import:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py --cast cast3 split voice-lines\cast3\recordings\C-H4L\all.mp3 --pack C-H4L
.venv\Scripts\python.exe tools\voice_lines.py --cast cast3 import
```

`split` writes nothing if it can't find all the lines. To redo one line, generate it alone and replace its file, e.g. `recordings/C-H4L/confirmed_7.wav`.

## Record the callouts

The callouts take HAL 9000 as their baseline, with some GERTY and TARS: calm, courteous, and certain. He states the fact first and adds a remark second, if at all. Danger makes him quieter and more serious, never louder. The lines are original, with no film quotes.

`scripts` writes them as a few separate takes, `callouts_1.txt` and up, so one bad take doesn't cost the rest. Use the same voice as the replies, with these settings:

| Setting | Value |
|---|---|
| Model | Eleven v4 |
| Stability | about 70%. Higher holds his even tone |
| Similarity | 75% |
| Enhance | off. The tags are already written |

There are only a few tags, all about how the voice sounds. The newest lines are all marked calm or grave. If one gets read aloud, generate that take again.

Save each download as `recordings/C-H4L/callouts_1.mp3` and so on, and cut it with its number:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py --cast cast3 split voice-lines\cast3\recordings\C-H4L\callouts_1.mp3 --pack C-H4L --callouts 1
```

When the pauses between lines aren't clearly longer than the ones inside them, `split` listens to the recording and cuts by the words instead. It takes about half a minute and needs the small.en speech model (`tools/fetch_models.py`).

Then run `import` once, which writes the `.ogg` files into the app. A callout with no recording yet stays quiet.

### Add lines later

Add them to `lines.csv` and run `scripts`. `new.txt` then holds only the lines the app has no clip for. Record it, save it as `recordings/C-H4L/new.mp3`, cut it, and import:

```powershell
.venv\Scripts\python.exe tools\voice_lines.py --cast cast3 split voice-lines\cast3\recordings\C-H4L\new.mp3 --pack C-H4L --new
```

Adding a line moves the ones after it to another `callouts_N.txt`, so don't cut an old `callouts_N.mp3` again afterward.

Every type of line, and which voices have it, is in [docs/VOICE_LINES.md](../../docs/VOICE_LINES.md). Update it with `record` after an import.

After editing `lines.csv`, run `scripts` to rebuild the paste files.
