# Updates

Goal: when the app starts, see whether a newer release is on GitHub and, if the user agrees, download **only the parts that changed**, then apply them on restart. Commands, sets and settings live in the user data folder and are never touched by an update.

## What a release contains

The build is a PyInstaller one-folder install of about 300 MB. Almost all of that rarely changes:

| Component | Contents | Changes when | Rough size |
|---|---|---|---|
| `app` | `NOVA.exe` (holds all of NOVA's own Python code), `themes/`, `assets/` except voices, plus `_internal/base_library.zip` and the `*.dist-info` folders | Every release | ~25 MB |
| `runtime` | Python, Qt, CTranslate2, SDL2 and other DLLs in `_internal/` | A dependency is upgraded | ~115 MB |

PyInstaller rewrites `base_library.zip` and the `*.dist-info/RECORD` files on every build, even when no library changed. They're tiny, so they ride with `app`; otherwise every release would re-send the whole runtime.
| `model-<tier>` | One Whisper model per tier | Rarely | 75–250 MB each |
| `voices` | The starter voice packs | When a pack is added or redone | ~10 MB |

A release publishes these assets:

- `NOVA-Setup-<version>.exe`, the full installer for new users.
- The Linux AppImage.
- SHA-256 checksums of both, in the release notes.

`update.json`, the manifest (below), lives on the shared `update-files` release and is replaced with each new version.

One zip per component, named by content hash (`pkg-<first 16 hex of sha256>.zip`), goes on a single shared pre-release tagged `update-files`, so the version's own page stays simple. A component that didn't change since an earlier release is **not uploaded again**: its zip is already there under the same name, and a typical update downloads only `app` (a few MB).

### `update.json`

```json
{
  "version": "1.3.0",
  "released": "2027-01-15",
  "notes_url": "https://github.com/<owner>/<repo>/releases/tag/v1.3.0",
  "min_updatable_from": "1.0.0",
  "components": {
    "app":     {"sha256": "…", "size": 4813220, "url": "…/update-files/pkg-1a2b3c4d5e6f7a8b.zip",
                "files": {"NOVA.exe": "<sha256>", "themes/nova/style.qss": "<sha256>"}},
    "runtime": {"sha256": "…", "size": 151002331, "url": "…/update-files/pkg-…zip", "files": {…}},
    "model-standard": {…},
    "voices": {…}
  },
  "signature": "<Ed25519 signature over everything above>"
}
```

The app holds the matching Ed25519 public key. Each component entry also has `zip_sha256` (the zip itself) next to `sha256` (its content: every file's path and hash). Signing and checking use a small built-in Ed25519 implementation (`dudecmd/update/ed25519.py`, checked against the RFC 8032 test vectors), so the app needs no crypto library. A manifest with a bad signature is ignored, so a tampered release asset can't push code. Each downloaded zip is checked against its `sha256` before it is used.

## Flow

1. **Check on launch.** This runs once per start, in the background after the window is up and never during the splash. It sends one HTTPS GET to `https://api.github.com/repos/<owner>/<repo>/releases/tags/update-files` with `User-Agent: NOVA/<version>` and nothing else: no IDs, no settings, no telemetry. If there's no network or the request fails, it stays silent.
2. **Compare.** It downloads `update.json` from that release and verifies the signature. (Releases from before 1.0 kept `update.json` on the version's own page, so the app falls back to `releases/latest` if `update-files` has none.) For each component, it compares the manifest's `sha256` with the hash in the local `install.json`, which the installer and each update write. Only installed model tiers count. A model the user never installed is never downloaded.
3. **Offer.** A slim banner appears at the top of the window: "Version 1.3.0 is available, 4.8 MB. What's new · Update · Skip this version". It never shows while Star Citizen has focus, and nothing downloads without a click.
4. **Download.** Changed zips go to `%LOCALAPPDATA%\NOVA\updates\<version>\` and resume if interrupted. A progress bar shows. The app keeps working throughout.
5. **Apply on restart.** The app can't overwrite its own running files, so:
   - The app writes `pending.json` and starts `NOVAUpdater.exe`, then quits. The updater is a tiny one-file program (standard library only) installed next to the app; the app runs a copy of it from the updates folder, so the updater can replace itself.
   - The updater waits for the app process to exit.
   - For each changed file, it moves the old file to a new `updates\backup-<number>\` folder and puts the new one in place.
   - It writes the new `install.json` and starts the app again.
   - If any step fails, it puts the backup back and starts the old version with a message that offers the installer.
6. **Clean up.** After the new version starts once successfully, delete the downloaded zips and keep only the last backup (an older one that Windows won't delete is left for the next start), for a "Roll back to 1.2.0" button in Settings → General.

The user can also choose **Install when I close NOVA**. The swap then happens at exit, so a game session is never interrupted.

## Settings

Settings → General:

- [x] Check for updates when NOVA starts. The first-run wizard asks about this, and it's on by default.
- The installed version, and a **Check Now** button. When there's an update it becomes **Update**, then **Cancel** while it downloads, then **Restart Now**.
- **Roll back** to the previous version, when a backup exists.

The update check is the app's only network call, and it can be turned off.

## Linux

The AppImage is the whole app in one file, so a Linux update swaps the whole file instead of components. `update.json` carries the new AppImage's address, size and SHA-256 under `linux.appimage`, covered by the same signature.

1. The AppImage runtime sets `APPIMAGE` to the running file's path, wherever the player keeps it. Without it (run from source), Linux only checks and the banner offers **Get the new version**.
2. On **Update**, the app downloads the new AppImage into a hidden `.part` file beside the running one, so the final rename stays on one disk. A canceled download resumes next time.
3. It checks the SHA-256 against the signed manifest. A mismatch deletes the download and leaves the running AppImage untouched.
4. It makes the file runnable and renames it over the old one. Linux keeps the running copy going until it closes, so this is safe while the app is open.
5. **Restart** starts a small shell that waits for this process to exit (only one copy may run) and then starts the new AppImage, with the old bundle's library paths taken out of its environment.

If the AppImage's folder can't be written to, the banner says so and offers **Get the new version** instead. Linux has no rollback; the previous release stays on GitHub.

## Install location

The installer installs per user, to `%LOCALAPPDATA%\Programs\NOVA`, with Inno Setup `PrivilegesRequired=lowest`. That lets updates write files without a UAC prompt. If someone installs to Program Files anyway, the updater asks for elevation once, for the swap only.

Files the app downloads itself get no "downloaded from the internet" mark, so updates don't trigger SmartScreen again. Only the first installer download does.

## Build side (GitHub Actions)

On a version tag:

1. Build the one-folder app.
2. Hash every file and group the files into components.
3. Download the current `update.json` from `update-files`. For each component whose hash matches, reuse its entry; zip only the components that changed and upload them to the `update-files` release.
4. Sign the new `update.json` with the private key, which is stored as an Actions secret.
5. Add the AppImage's size and SHA-256 to `update.json` and sign it again (`release.py add-appimage`).
6. Publish the version's release with only the installer and the AppImage, with checksums in its notes.
7. Replace `update.json` on `update-files` with the new one. This comes last, so the app never offers a version whose files aren't all up yet.

## Not in scope

- Patching inside a file (binary diffs). Component zips already cut a typical update to a few MB, and binary diffs add a lot of risk for little gain.
- Updating while the game is focused, or any silent auto-install.

## The program's old name

Until 0.16.1 the program was `VoidCommand.exe`, the updater `VoidUpdater.exe`, and the folders `VoidCommand`. A copy updating from 0.16.0 runs that version's updater, which restarts the app by its old name, and its shortcuts point at the old name too. So every build also ships `VoidCommand.exe`, a tiny one-file program (`dudecmd/update/bridge.py`) that only starts `NOVA.exe`. On its first start NOVA:

- renames `%APPDATA%\VoidCommand` and `%LOCALAPPDATA%\VoidCommand` to `NOVA` (or `~/.config` and `~/.cache` on Linux), and keeps using an old folder until it can move,
- points the Start menu, desktop and pinned shortcuts and the Start with Windows entry at `NOVA.exe`,
- renames the "Before" keybind layout to `Before_NOVA`,
- and removes the bridge.

A rollback to 0.16.0 gives `%APPDATA%\NOVA` its old name back, so that version finds its settings. Installs from before 0.16.1 stay in `Programs\VoidCommand`; new ones go to `Programs\NOVA`. The installer's AppId, the taskbar ID and the Stream Deck plug-in's ID keep their old values, because changing them would split pinned shortcuts from the window and wipe everyone's Stream Deck keys. None of them is shown anywhere.
