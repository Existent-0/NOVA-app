# Architecture

How NOVA is put together, for anyone reading or contributing to the code.

## Overview

NOVA is a Python 3.12 desktop app with a Qt (PySide6) interface. A spoken command goes through five steps:

1. **Trigger.** Push-to-talk, Open Mic or a wake phrase starts listening.
2. **Capture.** Audio is recorded from the microphone into memory.
3. **Recognize.** faster-whisper turns the audio into text, on the CPU.
4. **Match.** The text is compared with the player's saved commands. Nothing runs unless the best match is both strong and clearly ahead of the runner-up.
5. **Execute.** The matching action's keyboard or mouse bind is pressed the way the game expects, and a voice reply or tone plays.

Recognition, input, importing and playback each run off the UI thread, so the interface never waits on them.

## Stack

| Layer | Choice |
|---|---|
| UI | PySide6 (Qt 6) |
| Speech recognition | faster-whisper (CTranslate2), English models, int8 |
| Matching | RapidFuzz |
| Audio in and out | sounddevice (PortAudio) |
| Sound files | miniaudio |
| Joystick input | SDL2 via PySDL2 |
| Reading the screen | PP-OCRv5 mobile models on onnxruntime, Windows only, off by default |
| Game files | A ZIP64 reader with zstandard, and a CryXmlB converter |
| File watching | watchdog |
| Packaging | PyInstaller (one folder), Inno Setup on Windows, AppImage on Linux |

## Repository Layout

```
dudecmd/
  app.py           entry point and startup
  service.py       ties the pieces together for the UI
  pipeline.py      trigger → capture → recognize → match → execute
  changelog.py     reads CHANGELOG.md for What's New
  importer/        reads actions, names and binds from the game
  speech/          audio capture, the Whisper engine, the speed test
  matching/        normalizing, matching, conflicts, the phrase coach, wake phrases
  input/           key names, activation modes, pressing binds
  sequences/       running and recording Sequences
  ocr/             optical character recognition: capture, reading, mining signatures
  contracts/       the Contract Board's contracts, from the game log and the screen
  market/          UEX Lookup: the UEX client, its cache, and search
  routes/          the hauling route planner: places, distances, travel time, stop order
  streamdeck/      the Macro Pad plug-ins and the helper that runs while the app is closed
  triggers/        push-to-talk on keys, mouse buttons and joysticks
  feedback/        voice packs, playback, custom voices
  store/           settings, command sets, sharing
  system/          everything that differs between Windows and Linux
  update/          update check, download, signature check, swap
  ui/              the windows, pages and widgets
assets/            user guide, icon, bundled voice packs
themes/nova/       the stylesheet, colors and fonts
tools/             release builds, model download, voice pack tools
tests/             the test suite
```

## Reading the Game's Keybinds

NOVA builds its action list from the game's own files and only ever reads them:

| Source | Where | Provides |
|---|---|---|
| `defaultProfile.xml` | inside `Data.p4k` | Every action, its category, default binds and activation mode |
| `global.ini` | inside `Data.p4k` | The names shown in game, in the game's language |
| `actionmaps.xml` | `user/client/0/Profiles/default/` | The player's own binds, including cleared ones |

`Data.p4k` is tens of gigabytes, so only its directory and the two files above are read, with shared access so the game and launcher are never blocked. The results are cached per game channel and refreshed when the game is patched. `actionmaps.xml` is watched, so a bind changed in game shows up in NOVA straight away.

Commands are stored against action IDs, never keys. That's why commands survive a rebind and command sets work for anyone.

## Recognition and Matching

- Speech runs on the CPU at below-normal priority with a capped thread count, so the game keeps its performance. Light (`tiny.en`) and Standard (`base.en`) models ship with the app.
- The player's own commands are passed to the decoder as hints, which helps with ship names and game terms.
- Transcripts and saved commands are normalized the same way (case, punctuation, spelled-out numbers, filler words) before matching.
- A command runs only when its score clears the Sensitivity threshold and beats the next-best different command by a clear margin. Otherwise the player hears "say again" and nothing is pressed.

## Pressing Keys

- **Windows:** `SendInput` with hardware scan codes, which Star Citizen reads reliably.
- **Linux:** a uinput virtual keyboard, which works with games running in Wine or Proton.
- Taps, holds and the game's other activation modes are timed so the game registers them.
- NOVA only releases keys it pressed itself, and by default only presses keys while Star Citizen is the active window.

## Windows and Linux

All platform-specific code lives in `dudecmd/system/`. `__init__.py` lists what the rest of the app can ask for, and `windows.py` and `linux.py` each provide it. Two tests keep it that way: one fails if platform-specific code turns up outside `dudecmd/system/`, and one fails if either platform is missing something the other has. CI runs the full suite on both.

## Updates

Windows installs update themselves. Each release is split into components (the app, the runtime, the speech models and the voices), and an update downloads only the components that changed. The manifest is signed with an Ed25519 key, so the app won't install anything that didn't come from this project. On Linux the AppImage is one file, so an update downloads the new one, checks it against the signed manifest and swaps it in. [UPDATES.md](UPDATES.md) has the details.

## Further Reading

- [UPDATES.md](UPDATES.md): the update system.
- [RELEASING.md](RELEASING.md): how a release is built and published.
- [WHATS_NEW.md](WHATS_NEW.md): how release notes are written and shown in the app.
