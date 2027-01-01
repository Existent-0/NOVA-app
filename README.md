<p align="center">
  <img src="docs/images/brand/cover-2400x800.png" alt="NOVA: voice commands for Star Citizen" width="100%">
</p>

<p align="center">
  <a href="../../releases/latest"><img src="https://img.shields.io/github/v/release/Existent-0/NOVA-app?label=download&color=7c4dff" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-5b3fa8" alt="Windows and Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-5b3fa8" alt="MIT License"></a>
</p>

# NOVA

Voice commands for Star Citizen. Hold your push-to-talk key, say "landing gear", let go, and NOVA presses the right key for you.

It works from the keybinds you already have. Point it at your game folder once and it reads every action and every bind straight from Star Citizen, so there's nothing to rebind and nothing to keep in sync. Your existing setup stays exactly as it is. NOVA just adds your voice on top.

NOVA is **free and open source**, with no accounts, no ads, and no paid tiers. Speech recognition runs on your own PC, so it works offline.

## Download

Get the latest version from the [Releases page](../../releases/latest).

| System | File |
|---|---|
| Windows 10 or 11 (64-bit) | `NOVA-Setup-<version>.exe` |
| Linux (64-bit) | `NOVA-<version>-x86_64.AppImage` (see [Linux Setup](#linux-setup)) |

On Windows, run the installer and a short setup takes it from there. It installs for your account only, so it doesn't need administrator rights. Because the app isn't code-signed, Windows may show **"Windows protected your PC"** the first time. Click **More info**, then **Run anyway**. Each release page lists SHA-256 checksums and links a VirusTotal scan of both downloads.

You'll need a microphone. A headset works best.

## How It Works

1. **Point it at your game.** NOVA reads every action, its in-game name, and your current binds from your Star Citizen install.
2. **Give actions a command.** Pick "Toggle Landing Gear" and add "gear", "landing gear", or whatever feels natural. Give one action as many as you like.
3. **Talk.** Hold push-to-talk, say the command, let go. NOVA presses the bind, and your ship answers back.

Change a bind in the game and NOVA picks it up on its own. Commands are tied to the action, not the key, so they keep working when you rebind something. It only changes your binds when you ask it to, with the Keybind Builder or Suggest a Keybind, and it saves a backup first.

<p align="center">
  <img src="docs/images/screenshots/01-commands.png" alt="The Commands page" width="90%">
</p>

## Features

The highlights are below. For every feature in one list, see [docs/FEATURES.md](docs/FEATURES.md).

**Built around your keybinds**
- Imports every action in the game, with your binds, in your game's language.
- Updates live when you change a bind in Star Citizen.
- Three mapping modes: only the actions you add, every action you have a bind for, or every action in the game.
- Knows taps from holds, and holds keys long enough for the game to register them.

**Make it yours**
- **Custom commands.** As many spoken commands per action as you like, with forgiving matching you can make stricter overall or per command.
- **Sequences.** Chain up to 30 actions under one command, like "combat ready" or "stealth mode". Build them step by step, or hit Record and press the keys yourself. Every hold and wait is adjustable.
- **Voice responses.** A small cast of character voices answers when a command lands, from a laid-back stoner to a refined English gentleman. Prefer something quieter? Pick a tone pack instead.
- **Your own voices.** Make a voice from your own recordings or any sound clips, and choose a different voice, or one exact line, for any single command.
- **Command sets.** Keep several setups and share them with friends. Sets refer to game actions rather than keys, so they work with everyone's own binds.

**Talk your way**
- Push-to-talk on any keyboard key, mouse button, or joystick and HOTAS button.
- **Open Mic** for hands-free play, or **Voice Activated** with a wake phrase like "computer".
- Press-to-talk, stop after a pause, and extra time for slower speech.

**See what's happening**
- An **in-game overlay** shows what was heard and whether it worked, without taking focus from the game.
- The **Diagnostics** page shows what it heard, which command it matched, how sure it was, and how long each step took.
- A **phrase coach** flags commands that are easy to mix up, with ideas for better ones.
- **Test Mode** lets you practice without sending anything to the game.
- **Game Link** reads Star Citizen 5.0's own telemetry on your PC, so Mining Signatures and UEX Lookup know when you're scanning and where you are.

**Easy to live with**
- A guided setup and tour, a full user guide on **F1**, and Quick Search (**Ctrl+K**) for any action, command, or setting.
- Undo and Redo for every change to your commands and sequences.
- Risky actions like Self Destruct can ask you to say "confirm" first.
- Accessibility options: interface scale, larger text, high contrast, reduced motion, captions, a visual-only mode, screen reader labels, and full keyboard control.
- Signed, in-app updates on Windows that only download what changed, with one-click rollback.

<p align="center">
  <img src="docs/images/screenshots/02-sequences.png" alt="Building a Sequence" width="49%">
  <img src="docs/images/screenshots/19-command-overlay.png" alt="The command overlay over the game" width="49%">
</p>
<p align="center">
  <img src="docs/images/screenshots/17-contract-stops.png" alt="Contract Board" width="32%">
  <img src="docs/images/screenshots/18-mining-ice.png" alt="Mining Signatures" width="32%">
  <img src="docs/images/screenshots/07-uex-lookup.png" alt="UEX Lookup" width="32%">
</p>

## Getting Started

The first time you open NOVA, a short setup walks you through:

1. **Game folder.** Your Star Citizen **LIVE** folder, for example `C:\Program Files\Roberts Space Industries\StarCitizen\LIVE`.
2. **Microphone**, with a level meter to check it hears you.
3. **Push-to-talk** key or button.
4. **Speech model.** A quick speed test picks the right one for your PC.
5. **Who you want to hear.** Jeeves, another character, or tones.
6. **Commands.** Start from a ready-made set or from scratch.

Then a quick tour shows you around. Press **F1** any time for the full guide.

## Good to Know

- **Voice presses keyboard and mouse binds.** Star Citizen reads joystick buttons straight from the device, so no app can press them. If an action is only on your stick, add a keyboard bind for it too. Combos you'd never press by hand, like Left Alt + Left Shift + Q, are perfect for this.
- **Running the game as administrator?** Run NOVA as administrator too, or Windows won't let it press keys in the game.
- **For the overlay**, play in Borderless or Windowed mode. Exclusive Fullscreen hides it.

## Linux Setup

NOVA runs on Linux alongside Star Citizen in Wine or Proton. It's built for Fedora, RHEL 9 or newer, Ubuntu 22.04 or newer, and most other 64-bit distros from the last few years.

Linux support is best effort. Our own testing has gone well, but with so many distros and desktops out there, we can't promise it works the same on every setup. If something's off on yours, please [open an issue](../../issues) and mention your distro and desktop.

<details>
<summary>One-time setup</summary>

Linux keeps keyboards and mice private by default, so give your account access once:

```sh
# 1. Let NOVA see your push-to-talk key
sudo usermod -aG input $USER

# 2. Let it press keys through a virtual keyboard
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/60-nova.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Log out and back in so the group change takes effect. Then put the AppImage in `~/Applications` and start it. This downloads the newest one straight from GitHub, so there's no file to find or rename:

```sh
curl -fsSL https://api.github.com/repos/Existent-0/NOVA-app/releases/latest \
  | grep -o 'https://[^"]*x86_64\.AppImage' | head -n 1 \
  | xargs curl -fL --create-dirs -o ~/Applications/NOVA.AppImage \
  && chmod +x ~/Applications/NOVA.AppImage
~/Applications/NOVA.AppImage
```

Already downloaded it from the release page? Move it there instead, using its real file name (for example `NOVA-1.0.0-x86_64.AppImage`), then make it runnable with `chmod +x`. Any folder works, but a fixed one keeps shortcuts working.

- **Game folder:** the LIVE folder inside your Wine prefix, usually `~/Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE`. Setup checks the usual spots.
- **Wayland** doesn't tell apps which window is in front, so the "only press keys while Star Citizen is focused" check is off there. Everything else works the same.
- **GNOME** hides tray icons unless you add the *AppIndicator and KStatusNotifierItem Support* extension.
- **"AppImages require FUSE":** install FUSE (`sudo dnf install fuse` on Fedora, `sudo apt install libfuse2` on Ubuntu), or start it with `--appimage-extract-and-run`.

</details>

<details>
<summary>Updating on Linux</summary>

NOVA updates itself. When a new version is out, a banner offers **Update**: it downloads the new AppImage, checks it against the release's signed checksum and swaps it in for the old one, wherever you keep it. Click **Restart** and you're on the new version.

If the banner says it can't write to the AppImage's folder, or you'd rather update by hand, close NOVA and run the download command from *One-time setup* again. It replaces `~/Applications/NOVA.AppImage` with the newest version.

Your commands and settings live in `~/.config/NOVA` and `~/Documents/NOVA`, so they carry over untouched.

</details>

## Privacy

Speech recognition runs entirely on your PC. Nothing you say is recorded, saved, or sent anywhere. NOVA goes online to check GitHub for updates, which you can turn off in Settings, and, if you use UEX Lookup, to ask UEX for prices. A price request names only the commodity or item. With Star Citizen 5.0's **Game Telemetry** on, Game Link reads what the game reports on your PC, such as when you're scanning and which system you're in, and keeps it in memory only. Every update is signed, so the app won't install anything that didn't come from this project.

## Where Your Files Live

| What | Windows | Linux |
|---|---|---|
| Command sets | `Documents\NOVA` | `~/Documents/NOVA` |
| Settings and logs | `%APPDATA%\NOVA` | `~/.config/NOVA` |
| The app | `%LOCALAPPDATA%\Programs\NOVA` | wherever you keep the AppImage |

Uninstalling keeps your commands and settings, so you can pick up where you left off.

## Help and Feedback

Something not working? The Diagnostics page is the best place to start, and the user guide (**F1**) has a troubleshooting section. Found a bug or have an idea? Come to the [NOVA Discord](https://discord.gg/bW486EkgCq) (**Bugs & Feedback** in the menu under the logo opens it). It's the quickest way to reach me.

For professional inquiries or formal correspondence with the developer, email [existent.developments.0@gmail.com](mailto:existent.developments.0@gmail.com).

## Support the Project

NOVA is free and always will be. If it's earned a spot in your setup and you'd like to say thanks, you can [leave a tip on Ko-fi](https://ko-fi.com/existent_0). Tips are appreciated, never expected. They go to Existent_0, the developer of NOVA. Roberts Space Industries and Cloud Imperium Games don't collect or endorse them, and tips don't come with any perks.

New to Star Citizen? Using referral code **`STAR-KPRV-4SN6`** when you sign up helps too.

## Building From Source

NOVA is written in Python 3.12 with Qt (PySide6) and runs speech recognition with faster-whisper.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python tools\fetch_models.py
.venv\Scripts\dudecmd
```

On Linux, use `python3.12 -m venv .venv` and `.venv/bin/...`, and install PortAudio (`sudo dnf install portaudio`). Run the tests with `python -m pytest` and lint with `ruff check .`. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together.

## License

NOVA is released under the [MIT License](LICENSE). Third-party components keep their own licenses, listed in `THIRD_PARTY_NOTICES.txt` in the install folder.

NOVA is an unofficial fan-made tool. It isn't affiliated with, endorsed by, or supported by Cloud Imperium Games or Roberts Space Industries. Star Citizen® is a trademark of Cloud Imperium Rights LLC. Some Macro Pad keys use Star Citizen icons that Cloud Imperium Games licenses for community tools, from its [StarDeck plug-in](https://github.com/cig-oss/sc-stardeck-plugin). They belong to Cloud Imperium Games and are used under its licence, included in `assets/keyart/cig/LICENSE.md`. All other key art is NOVA's own.
