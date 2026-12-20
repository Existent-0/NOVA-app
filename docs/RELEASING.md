# Making a release

Releases are built by GitHub Actions (`.github/workflows/release.yml`) when a version tag is pushed.

## One-time setup

1. **Signing key.** Updates are signed with an Ed25519 key, so a tampered release can't push code to anyone.
   - The private key is a 64-character hex string. It was generated into `%USERPROFILE%\.nova-keys\update-signing-key.txt`. Keep a copy somewhere safe, such as a password manager. If it's lost, installed copies can't take updates any more and everyone has to reinstall.
   - In the GitHub repository go to **Settings → Secrets and variables → Actions → New repository secret**. Name it `UPDATE_SIGNING_KEY` and paste the hex string as the value.
   - The public half is in `dudecmd/update/__init__.py` (`PUBLIC_KEY`). The release build refuses to run if the two don't match.
2. **Repository name.** `REPO` in `dudecmd/update/__init__.py` must be the GitHub `owner/name`, because the app checks for updates there.
3. **Public or private.** The app's update check calls the GitHub API without signing in, so it only works when the repository is **public**. With a private repository, testers can still download the installer if they're collaborators, but the in-app update check will find nothing.

## Each release

1. Set the version in `dudecmd/__init__.py`, for example `__version__ = "1.1.0"`.
2. Add the version's entry to `CHANGELOG.md`. [WHATS_NEW.md](WHATS_NEW.md) covers the layout and how to write it.
3. Commit, then tag and push:

   ```powershell
   git tag v1.1.0
   git push origin main v1.1.0
   ```

4. The workflow builds Windows and Linux side by side, and publishes only once both work. The Windows build:
   - runs the tests
   - fetches the speech models
   - builds `NOVA.exe`, `NOVAUpdater.exe` and the `VoidCommand.exe` bridge (see docs/UPDATES.md)
   - stages the install folder
   - smoke-tests it
   - zips only the components that changed since the last release
   - signs `update.json`
   - builds the installer

   The Linux build runs in an AlmaLinux 9 container (the free rebuild of Red Hat Enterprise Linux 9), so the AppImage works on RHEL 9 and anything newer. It builds `NOVA` with PyInstaller, stages and smoke-tests it, and wraps it into `NOVA-<version>-x86_64.AppImage`. Installed AppImages update themselves from it.

   Then the publish step:
   - adds the AppImage's size and checksum to `update.json` and signs it again
   - uploads the new component zips to the shared **Update files** release
   - publishes the version's release with the installer and AppImage, and notes made of a Download section, the version's `CHANGELOG.md` entry and SHA-256 checksums
   - replaces `update.json` on **Update files**, which is what tells installed copies the new version is out

Once it's published, upload both downloads at [virustotal.com](https://www.virustotal.com) (no account needed) and add a line above the Windows SmartScreen note in the release notes linking each report. A report's address is `https://www.virustotal.com/gui/file/<sha256>`, using the checksums from the notes.

Each version's release page has only:

| File | For |
|---|---|
| `NOVA-Setup-<version>.exe` | Windows: new installs, and the only file people need |
| `NOVA-<version>-x86_64.AppImage` | Linux: the whole app in one file |
| Source code (zip and tar.gz) | Added by GitHub to every release |

The **Update files** release (tag `update-files`, marked as a pre-release so it's never "latest") holds `update.json` and every `pkg-<hash>.zip`. Zips are named by their contents, so a component that didn't change is uploaded once and shared by every version that has it. **Don't delete that release or its files**, because installed copies check and download from it. Old version releases can be deleted any time.

## Components

| Component | Contents |
|---|---|
| `app` | `NOVA.exe`, `NOVAUpdater.exe`, `themes/`, `assets/` (except voices), notices, and the few `_internal/` files rebuilt every time (`base_library.zip`, `*.dist-info`) |
| `runtime` | The rest of `_internal/` (Python, Qt and other libraries) |
| `voices` | `assets/voices/` |
| `model-tiny.en`, `model-base.en` | The Light and Standard speech models |

The installer ships Light and Standard. Accurate (`small.en`, ~480 MB) isn't shipped. A tier the user doesn't have is never downloaded by an update.

## Trying a build without releasing

Pushing any branch other than `main` that changes the build (`dudecmd.spec`, `tools/release.py`, `packaging/`, `dudecmd/system/` and so on) runs both builds without publishing anything. Their files are on the workflow run's page under **Artifacts**, so a Linux tester can try the AppImage first.

## Building locally

```powershell
.venv\Scripts\python tools\fetch_models.py
.venv\Scripts\python -m PyInstaller --noconfirm dudecmd.spec
.venv\Scripts\python -m PyInstaller --noconfirm updater.spec
.venv\Scripts\python tools\release.py stage
out\stage\NOVA.exe
```

The installer needs [Inno Setup 6](https://jrsoftware.org/isinfo.php): `iscc /DAppVersion=1.1.0 packaging\installer.iss`.

On Linux (Fedora/RHEL, with `portaudio` installed), after `stage`:

```sh
python tools/release.py appimage --tool /path/to/appimagetool
```
