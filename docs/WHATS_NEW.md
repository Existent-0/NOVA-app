# Release Notes and "What's New"

How release notes are written, where they live, and how the app shows them after an update.

## 1. One source: CHANGELOG.md

`CHANGELOG.md` is the only place release notes are written. The GitHub release page and the app's What's New window both read from it, so the wording is written once and stays the same everywhere.

Each version follows the same layout, so the app can read it:

```markdown
## 1.1.0 · January 10, 2027

One sentence on what this release is about.

### Highlights

- **Short title.** One or two sentences on what changed and why it matters to a player.

### Improvements

- One line per change.

### Fixes

- One line per fix, saying what used to go wrong.
```

- **Highlights:** at most five. Only the things a player will notice. These are what the app shows.
- **Improvements** and **Fixes:** everything else worth knowing. Leave out internal changes (refactors, tests, build tweaks) unless they change something for the player.
- A section with nothing in it is left out.

## 2. How to write an entry

The notes should read like good product documentation: clear, specific, and friendly without trying too hard.

- Write for players, not developers. Say what changed in the app, not in the code. "Clicking a step no longer jumps the page" rather than "removed `_reveal_step`".
- Lead with what the player can now do or no longer has to put up with.
- Use the names the app uses, in Title Case: Sequences, Commands, Sequence Commands, Set All Timings, Diagnostics.
- Plain words and full sentences. No hype ("game-changing", "seamless", "powerful"), no filler ("we're excited to"), no emoji.
- Be exact. Numbers and limits beat adjectives: "up to 30 seconds" rather than "much longer holds".
- Only claim what's been checked. If something hasn't been tried on real hardware yet, don't say it's tested.
- Never mention things the app keeps quiet on purpose.

Write the entry while the work is fresh, in the same commit as the feature or at the latest before tagging. A test checks that the version in `dudecmd/__init__.py` has an entry, so a release can't go out without notes.

## 3. "See What's New" in the app

### What the player sees

- **After an update** (the first start on a new version), a small banner at the top of the window says *"Updated to 1.1.0. See What's New"*, with **See What's New** and **Dismiss** buttons. It doesn't pop up over the game or steal focus, and it goes away once dismissed.
- **See What's New** opens a short window with the release summary and its Highlights, styled like the rest of the app. A **Full Changelog** link at the bottom shows every version.
- If someone skipped versions (1.0.0 straight to 1.2.0), the window shows the Highlights of every version they missed, newest first.
- **File → What's New** opens the same window any time.
- **Settings → General:** "Show what's new after an update" (on by default).
- Brand new installs don't get the banner. The guided tour covers them instead.

### How it works

- `CHANGELOG.md` is bundled with the app, next to the user guide, so What's New works offline and on Linux too.
- A small reader (`dudecmd/changelog.py`) splits the file into versions and sections, using the layout in part 1.
- The config keeps the last version the player saw (`ui.last_seen_version`). On start, if the running version is newer, the banner appears. Dismissing it or opening the window records the new version.
- The release workflow copies the version's section of `CHANGELOG.md` to the top of the GitHub release page, under the Download section, in place of GitHub's automatic list of commits.

### Tests

- The reader handles every version already in `CHANGELOG.md`, and a missing section doesn't break it.
- The current version has an entry, with no more than five Highlights.
- The banner shows once after an update, not on a first install, and not again after it's dismissed.
- Skipped versions are all shown, newest first.

## Small updates

A version with a fourth number, like 0.18.2.1, can go out without a `CHANGELOG.md` entry. Then nothing shows in What's New, the release page has only the downloads, and nothing is posted to Discord.
