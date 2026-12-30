# Reading the Screen (OCR)

NOVA can read text in the game: mining scan values now, and later menu items and
buttons to click by name. The player turns it on in **Settings › Screen Reading**. This
page covers the engine, when it runs, mining scans, how to try it in the game, and what it
costs.

## When It Runs

- **Off by default.** `config["screen"]` is `{"enabled": False, "scan": False}`. Off means
  off: no thread, no models loaded, no pictures taken.
- **Something has to use it.** `VoiceService.apply_screen` starts the reader only when the
  main switch *and* a feature that needs it (`scan`) are on, and stops it, models and all,
  when either goes off.
- **Only the game, only in front.** Every pass starts with `system.grab_game_window`, which
  returns nothing unless Star Citizen is the active window, and then grabs only the game
  window's inside. Nothing else on screen is ever captured.
- **Never its own overlays.** The three overlays' windows are painted over in the picture
  before reading (`service.overlay_windows`), so Mining Signatures can't read itself back.
- **Windows only, for now.** On Linux `screen_capture_available()` is False and the page
  says so.

## The Pieces

| Piece | What it does |
|---|---|
| `dudecmd/ocr/engine.py` | `Ocr`: finds lines of text in a picture and reads them. `best_match` picks the line that reads like a phrase. |
| `dudecmd/ocr/capture.py` | Grabs the screen or part of it, opens and saves pictures (tools). Uses Qt. |
| `dudecmd/ocr/reader.py` | `ScreenReader`: the background thread that reads scan values while the game is in front. |
| `dudecmd/ocr/signatures.py` | The mining scan table: what a value means. |
| `dudecmd/system/windows_capture.py` | The game window's picture, with GDI. Safe from any thread. |
| `tools/check_signatures.py` | After a patch: is every value in the table still in the game's data? |
| `tools/fetch_models.py ocr` | Downloads the two models into `models/ocr/` (about 13 MB, never committed; releases ship them). |
| `tools/ocr_bench.py` | Accuracy and speed on made-up game text, on this PC. |
| `tools/ocr_try.py` | Reads the real screen, part of it, or saved screenshots. |
| `tests/test_ocr.py` | The pieces, and one real read when the models are there. |

## The Models

PaddleOCR's PP-OCRv5 mobile models, from PaddlePaddle's own ONNX copies on Hugging Face
(Apache-2.0):

- `PP-OCRv5_mobile_det_onnx` (4.8 MB) finds lines of text.
- `en_PP-OCRv5_mobile_rec_onnx` (7.8 MB) reads one line. Its 436 characters cover English,
  digits, punctuation, and symbols like ©, ™, and Ω.

They run on the onnxruntime the app already ships for speech, with numpy around them. There
is no OpenCV, PaddlePaddle, or RapidOCR. RapidOCR alone would add about 75 MB of libraries.

Two things in `engine.py` differ from PaddleOCR's own pipeline:

- Boxes are upright rectangles. The game's text runs left to right, so the slanted boxes
  PaddleOCR handles aren't needed, and the box finding is about 60 lines of numpy.
- `allowed` limits what the reader can answer: `NUMBERS` for scanner values. Each step
  picks the likeliest allowed character, so a smudged 5 can't come back as an S.

## Mining Scans

A scan shows one rock's signature times the number of rocks. Each ore has its own value
for one rock (Quantainium 3,170, Ice 4,300), and its rarity caps the rocks in a cluster:
Legendary 2, Epic 3, Rare 4, Uncommon 5, Common 6. Debris is 2,000 a piece.

Gems don't have values of their own. Every ROC mineable deposit shows 4,000 and every
FPS (hand) mineable deposit 3,000, whatever gem is in it. Mining Signatures calls these ROC
Mineable and FPS Mineable.

- Ship ores never share a value, so a good read has one answer.
- Round values can share one: 12,000 could be Debris × 6, ROC Mineable × 3, or FPS
  Mineable × 4. Up to 20,000, a value Debris could be is taken as Debris (`DEBRIS_UP_TO`
  in `signatures.py`): small salvage fields are far more common than that many gem
  deposits at once. Past it, every option shows, Debris first. Only 24,000, 28,000,
  and 30,000 do that.
- A value that isn't up yet shows on its second read, within `CONFIRM_S` and within
  `CONFIRM_PX` of the first. The first read locks on, so the second comes about a third
  of a second later. HUD numbers that change from pass to pass (distances, speeds,
  timers) never get past this.
- A line with %, +, or - is never a scan.
- The value stands alone. A line with more than one number doesn't count. A candidate
  with another number within `NEIGHBOR_GAP` of its own height, and lined up with it in a
  row or column (`LINE_UP`), is part of a panel (ammo counts) and doesn't count. The
  Advanced HUD's compass, pitch ladder, and altitude pass close by a scan value, so signed
  numbers, decimals, percentages, and numbers that aren't yellow beside a yellow value
  are ignored here. The few candidates left are read again with
  letters allowed: a number inside a name ("AX-4000-RT" reads as 4000 with digits only)
  has letters or a dash, and doesn't count.
- The game shows one scan at a time, so the reader passes one value a pass. If more than
  one number is a real scan value, yellow text wins, then the tallest. Color never rules
  a number out: the readout is yellow in some ships and other colors in others.
  `_yellow` judges the letters' own pixels (`YELLOW_SHARE`), so a bright sky behind
  them doesn't hide the yellow.
- It only looks where the game shows scans: the middle third across, the top half down
  (`SEARCH_AREA`), and wider on a 16:9 window, so it reaches as far to each side
  (`SEARCH_REACH`). Once it finds a value it locks on to a small box around it and reads
  that. A locked pass that finds nothing makes the next pass search the whole area
  again, and after 30 seconds with no scan it lets go of the lock. On a 3440×1440 window
  a search pass takes about 390 ms and a locked pass about 22 ms. Both read the game at
  full size, where reading the whole screen meant shrinking it to fit first.
- One pass a second, start to start, either way. Every pass that sees the value sends it
  on, and the first pass that doesn't says it's gone. Mining Signatures stays up for as
  long as the value is on screen, with no time limit, and fades 2 seconds after it's
  gone. A missed read that comes back within those 2 seconds doesn't take it down. A
  different value replaces it straight away.
- Only 139 values below 30,000 are real scans, so a misread digit almost never lands on
  one. The reader ignores anything that isn't in the table.

Mining Signatures is a single strip: what the value means on top (ore, count, and a
rarity tag), and the signature itself small underneath, so a misread is easy to spot.
The colored edge takes the rarity's color, or gray for gems and salvage. It fits itself
to what it shows: the width set in Arrange is the most it takes, and a short result
keeps to the side of the screen the box is on.

The table is typed in (`signatures.py`, from game version 4.10.3). The values rarely
change, and reading them out of the game's data properly means a reader for its whole
format. Instead, `tools/check_signatures.py` looks for each value as a number in
`Game2.dcb` inside `Data.p4k`. In 4.10.3 every ore's value appears exactly twice. Run it
after a patch; a missing value means the table needs updating.

Each pass of the reader: grab the game window, find the lines of text, keep the short ones
(no wider than 6 times their height: values, not sentences), read those as numbers only,
keep reads the reader is at least 60% sure of, and look each number up. Results go to the
Mining Signatures overlay on every pass that sees them, so it stays up while they're on
screen.
A pass runs about once a second while the game is in front.

## Trying It in the Game

```
python tools/ocr_try.py --delay 10 --shots 6 --every 10
```

That reads the whole screen six times, 10 seconds apart, starting 10 seconds from now.
Each read goes to `out/ocr/<time>/`: the picture, `-marked.png` with every line boxed and
labeled with what was read and its screen position, and a `.json` of the same.

- `--find "request landing"` says where that text is: what a click-by-name command needs.
- `--region x,y,w,h` reads only part of the screen. Take the numbers from a marked picture.
- `--region … --line --numbers --every 0.5 --shots 0` keeps reading one value until Ctrl+C,
  like a scanner reading.
- `--image <file or folder>` reads screenshots instead of the screen, for example the ones
  the game saves in its `ScreenShots` folder.
- `--max-side 1280` makes the finder quicker, at some risk of missing small text.

The game must be in Borderless or Windowed mode. A full-screen game can come back as a black
picture, and the tool says so.

## What It Costs

Measured on the development PC with 2 threads (`tools/ocr_bench.py`):

| | |
|---|---|
| Loading both models | about 0.2 s once, then about 55 MB |
| Reading one known spot | 8 ms typical, 13 ms at worst |
| Finding everything on a 1080p screen | 0.14 s (finder at 960 px) to 0.58 s (1920 px) |
| Reading what was found (about 34 lines) | about 0.25 s |
| Whole 3440 x 1440 screen, about 40 lines | about 1.1 s |
| Grabbing the screen | about 50 ms for 3440 x 1440 |
| Memory after full-screen reads | about 170 MB in all, with the models |

With 4 threads, reads are about a third quicker. Two leave the game more of the CPU.

onnxruntime keeps a scratch pool for speed. Left alone, it stays as big as the largest
picture it has seen, about 700 MB after a 3440 x 1440 screen. The engine asks it to hand
the spare back after each run. Turning the pool off instead keeps memory low, but makes the
first read at each new line width several times slower.

## How Well It Reads

On 680 made-up labels and values (22 game-style labels and 12 numbers, 4 fonts including
two condensed ones, 11 to 28 px, glow, dark noisy backgrounds):

- 97% read exactly right. Numbers were 238 of 240.
- 99% are right if capitals and spaces don't count, which is how a button name is matched.
- The rest mostly drop or change one letter ("TRAVEI"). `best_match` still finds those.
- On made-up 1080p screens, 99% of the labels were found and read.

Real screenshots will tell us more. Things worth checking in the game: small HUD text,
text over bright scenes, and the mining scanner's values.

What didn't help: a margin round each line before reading. It made accuracy much worse,
because the reader scales every line to 48 pixels tall.

## Text Steps in Sequences

**Click Text** and **Wait for Text** (`find.py`) look for a piece of text in the whole
game window: grab it, read every line (`Ocr.read`), and pick the line that reads most like
the text wanted. Case, spacing, and punctuation are ignored; a misread letter or two still
matches, but the whole text has to be there, not just a word of it (`match_score`, 85 out
of 100). A look takes about half a second, and the runner looks again every quarter
second until the step's time is up. Click Text clicks the middle of the line through the
same code as Click At. If the text never shows, or OCR is off, the sequence stops there.

**Type Text** (`sequences/type_text.py`) doesn't read anything. It types its line one key
at a time, as scan codes like every other step, with Shift held where the character needs
it. Which key makes which character comes from the keyboard layout in use
(`system.char_key`: `VkKeyScanW` on Windows, a US layout on Linux).

## Recording Text Steps

With OCR on, the Record Steps dialog grabs the game window on a worker thread each time
the left button goes down in the game, before the click can change the screen. After
Stop, a background thread reads each grab and picks the line under the click
(`find.text_at`): the smallest box the click lands in, give or take a few pixels. It is
left as Click At when the click wasn't on text, the text is under 2 or over 60 characters,
or another line on screen reads like it, since Click Text might pick that one instead.
Each click row then offers Click Text or Click At. Click At is the default (Click Text only
when "Record clicks on text as Click Text steps" is on), and a Click At made on text keeps
that text as its `caption`: a label shown in the editor, never used to find the spot.

Typing needs no OCR: quick character keys (Shift at most) straight after a left click are
merged into one Type Text row (`recorder.merge_typing`), up to the first key that isn't a
character. A single character is left as a key, since it's more likely a game key.

The service keeps one OCR engine while OCR is on (`VoiceService.ocr_engine`), shared by
the mining scan reader and text steps.
