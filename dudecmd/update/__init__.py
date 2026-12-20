"""Updates from GitHub Releases: check, download only changed components, swap on restart.

See docs/UPDATES.md. The GitHub repository and the public half of the release signing key
live here; the private half is a GitHub Actions secret (UPDATE_SIGNING_KEY) and is never
in the repository.
"""

REPO = "Existent-0/NOVA-app"
PUBLIC_KEY = bytes.fromhex("db6bd521ba0d82dfa22a122489500c08ef63291879dd559959656d2123d8d3fe")
UPDATER_EXE = "NOVAUpdater.exe"
UPDATES_TAG = "update-files"  # the shared release holding update.json and component zips
APP_EXE = "NOVA.exe"
# The program's name until 0.16.1. A copy updating from 0.16.0 restarts it by that name,
# so a tiny program by that name (bridge.py) starts NOVA.exe; NOVA then removes it.
OLD_APP_EXE = "VoidCommand.exe"
OLD_UPDATER_EXE = "VoidUpdater.exe"
