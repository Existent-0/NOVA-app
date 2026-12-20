# Cast 2: voice lines for Eleven v4

Eight characters, 441 lines. Every line carries an Eleven v4 audio tag that sets its delivery, like `[Deliberate] It's done.` The tags are stage directions only: the app's captions leave them out.

| Pack | Character | Affirmative | Misunderstood | Aborted | No keybind |
|---|---|---|---|---|---|
| Driftwood | Laid-back stoner, male | 30 | 20 | 5 | 5 |
| Haze | Laid-back stoner, female | 30 | 20 | 5 | 5 |
| Jeeves | Refined English gentleman | 25 | 16 | 5 | 5 |
| Officer | Female officer | 24 | 16 | 5 | 5 |
| Vanguard | Deep, heavy warrior presence | 26 | 18 | 5 | 5 |
| Joe | Average no-nonsense guy | 30 | 20 | 5 | 5 |
| Duchess | English lady | 28 | 18 | 5 | 5 |
| Tactical | Tactical comms officer | 24 | 16 | 5 | 5 |

The formal characters (Jeeves, Officer, Tactical) have fewer lines, because real officers only say "confirmed" so many ways. The app picks a random line each time and never repeats the last one.

In the app these map to the clip names `confirmed` (affirmative), `repeat` (misunderstood), `aborted` and `unavailable` (no keybind).

## What's in this folder

- `lines.csv` is every line, the one place to edit. After editing, run `.venv\Scripts\python tools\voice_lines.py scripts` to rebuild `paste/`.
- `paste/<Pack>/<clip>.txt` holds every line of one kind for one character, ready to paste: `confirmed.txt`, `repeat.txt`, `aborted.txt` and `unavailable.txt`. They're generated from `lines.csv` and not committed to git.
- `cast.json` holds each character's description in the app and its longest sensible clip length.
- `voices.json` holds voice IDs and settings, used only by the API route.
- `recordings/<Pack>/` is where your downloads go (not committed to git).

## Step 1: make the eight voices

Use **Voices → Add voice → Voice Design**, or pick a close match from the Voice Library. The prompts below describe a type, not a person: ElevenLabs won't design or clone a real actor's voice, and the lines are all original, with no film quotes.

ElevenLabs notes that Voice Design voices can be a little less expressive on v4 than Library voices. If a designed voice sounds flat with the tags, try a Library voice with the same description.

Save each voice with the pack name, e.g. `Void - Jeeves`. For the preview text, use the character's own lines, given below (Voice Design wants 100+ characters).

### Driftwood

**Prompt:** A laid-back American man in his forties with a slow, unhurried, slightly raspy drawl. Mellow, amused and good-natured, a lifelong easygoing burnout who has never once been in a hurry. Warm low-mid pitch, lazy stretched vowels, words that trail off, the occasional soft chuckle. Studio-quality, close-mic recording with no background noise.

**Preview text:** Yeah, man. Done. Easy. Done. Mm-hm. Handled. Done and done, man. Smooth. Heh, nice. Done. It's all good, man. Consider it... handled. Yeah dude, no stress. Copy that, man... I think.

**Stability:** about 35%

### Haze

**Prompt:** A dreamy American woman in her late twenties with a soft, airy, slightly husky voice. Slow, sleepy and relaxed, warm and friendly, easily amused and prone to little giggles, a laid-back stoner who drifts a little mid-sentence. Studio-quality, close-mic recording with no background noise.

**Preview text:** Mmm, okay. Done. Totally. Easy peasy. You got it, friend. Suuure. Okay, okay. Did it. Mm-hm. Took care of it. Yeah, yeah. Got you. Heh. Easy. Cosmic. Done. Wait... what?

**Stability:** about 35%

### Jeeves

**Prompt:** A refined English gentleman in his fifties with a received pronunciation accent. Smooth, polished and impeccably courteous, with a quiet, dry wit, like a supremely capable personal assistant who is never flustered. Calm mid-low pitch, precise diction, unhurried. Studio-quality, close-mic recording with no background noise.

**Preview text:** Very good, sir. Consider it done. Confirmed. Handled. A sound choice. Done. Quite so. Right you are. Complete. Already seen to. I didn't quite catch that. Could you repeat that?

**Stability:** about 60%

### Officer

**Prompt:** A composed female officer in her late thirties with a clear, neutral accent. Crisp, authoritative and efficient, like a bridge officer confirming orders: precise diction, even pacing, cool confidence, mid pitch. Studio-quality, close-mic recording with no background noise.

**Preview text:** Confirmed. Copy. Order received. Right away. Handled. Proceeding. Complete. Standing by. Taken care of. Say again. Didn't catch that. Command not recognised. One more time, Captain.

**Stability:** about 60%

### Vanguard

**Prompt:** A very deep, resonant bass male voice in his forties. Heavy, slow and deliberate, with a gravelly edge and a commanding, stern warrior's presence. Every word carries weight and gravitas; a low growl under the surface. Studio-quality, close-mic recording with no background noise.

**Preview text:** It is done. As you command. Understood. Complete. It is finished. Done. Without hesitation. Your order stands. Affirmative. Your will is done. Speak clearly. Your words were unclear.

**Stability:** about 55%

### Joe

**Prompt:** An ordinary American man in his thirties with a plain, neutral accent. Matter-of-fact, practical and no-nonsense, friendly but flat, the kind of everyday guy who says what's needed and moves on. Mid pitch, natural conversational pace. Studio-quality, close-mic recording with no background noise.

**Preview text:** Done. Okay, done. Handled. Yeah, done. All set. Did it. Okay. Next. Done deal. Okay, doing it. Right. What was that? Huh? Sorry, what? Come again? Didn't hear you.

**Stability:** about 50%

### Duchess

**Prompt:** A well-spoken English woman in her forties with an upper-class southern English accent. Warm, bright and polished, affectionate and quick, with a dry sense of humour and crisp consonants. Studio-quality, close-mic recording with no background noise.

**Preview text:** Lovely. Done. Splendid. Consider it done. Quite right. All sorted, love. As you wish. Done, dear. Child's play. It's done. Done before you'd finished asking. Once more, love?

**Stability:** about 45%

### Tactical

**Prompt:** A female military radio operator in her thirties with a neutral American accent. Clipped, terse tactical delivery, flat and calm under pressure, quick and efficient, every word short and exact. Studio-quality, close-mic recording with no background noise.

**Preview text:** Copy. Affirm. Solid copy. On it. Copy all. Moving. Done, out. Order executed. Say again. Broken. Repeat. Unreadable. Say again. Come again. Unclear, over. Not copied.

**Stability:** about 65%

## Step 2: settings in Text to Speech

| Setting | Value |
|---|---|
| Model | Eleven v4 |
| Stability | per character, above. Lower is more expressive and varied (good for Driftwood and Haze); higher keeps the delivery steady (good for Tactical and Officer). |
| Similarity | 75% |
| Enhance | off. The tags are already written; Enhance may add more. |

v4 has no `<break>` tag (that was the old model). Pauses come from tags, punctuation and line breaks, which is why the paste files put `[long pause]` on its own line between lines.

## Step 3: generate

Choose one of two routes. Both end at the same import.

### Route A: the web page, one kind of line at a time (no code)

Four generations per character, 36 in all.

1. Open `paste/<Pack>/confirmed.txt`, copy all of it, and paste it into Text to Speech with that character's voice.
2. Generate and listen. Regenerate if a tag gets read aloud (it happens now and then), a line sounds off, or the gaps between lines are short.
3. Download it and save it as `recordings/<Pack>/confirmed.mp3`. ElevenLabs gives downloads a long name, so rename it to match the text file. MP3 or WAV both work.
4. Do the same for `repeat`, `aborted` and `unavailable`.

If one line in a long take comes out wrong, you don't have to redo the whole take. Generate just that line and save it by its number: the 7th confirmed line is `confirmed_7.mp3`. The importer swaps it in for line 7 and keeps the rest of the take.

### Route B: dial in on the web, generate with one command

Best for short lines: each one is generated on its own, so nothing needs splitting and every line gets its own take.

1. Get each voice sounding right in the web page with a few test lines.
2. Copy each voice's ID (**⋯ → Copy voice ID**) into `voices.json` under its pack. The per-character stability there matches the table above; change it if you settled on something else.
3. In PowerShell, from the project folder:

   ```powershell
   $env:ELEVENLABS_API_KEY = "your key"
   .venv\Scripts\python.exe tools\voice_lines.py generate
   ```

   Add `--pack Joe` to do one character, and `--force` to redo lines that already exist. Files land in `recordings/<Pack>/confirmed_1.mp3` and so on.

The whole cast is about 13,600 characters of text, tags included. ElevenLabs may bill differently for tags; the usage page will show it.

## Step 4: import

```powershell
.venv\Scripts\python.exe tools\voice_lines.py import
```

- Each character with recordings becomes a pack in `assets/voices/<pack>/`, with captions taken from the lines minus their tags.
- Every clip is trimmed, levelled to about −16 LUFS, peak-limited and saved as 48 kHz Ogg Vorbis, about a fifth the size of WAV with no audible difference.
- It reports any take where it found a different number of lines than expected, and any clip that runs longer than that character's limit in `cast.json`.
- Add `--radio` for radio-filtered copies, e.g. "Tactical (Radio)".
- Burnout, from the first cast, ships alongside this cast. Commander, Deckhand and Ops were retired: anyone who used them is moved to Jeeves, Joe and Officer.

## Licence

Audio generated on a paid ElevenLabs plan can be shipped in the app. On the free plan it's non-commercial and needs attribution.
