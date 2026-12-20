# Macro Pad Plug-ins

NOVA ships one plug-in, with four actions, **Keybinds**, **Sequences**, **Overlays**
(the Contract Board, UEX Lookup, notes, Overlay Focus, Hide All, saved layouts) and **NOVA**
(mute, show the app, open a page), for two
macro pads: **Elgato Stream Deck** and **VSD Stream Dock** (MiraBox's, run by the VSD Craft
app). Players install them from **Settings › Macro Pad** (the page and the config key are
still `streamdeck` in the code). This page is for working on them.

## One folder, two packages

Both apps load the same `.sdPlugin` folder and start `bin/plugin.js` with the same
arguments (`-port -pluginUUID -registerEvent -info`). `dudecmd/streamdeck/plugin.py` packs
it twice, into the **Macro Pad Plug-ins** folder beside the app:

| | Elgato Stream Deck | VSD Stream Dock |
| --- | --- | --- |
| File | `NOVA for Elgato Stream Deck.streamDeckPlugin` | `NOVA for VSD Stream Dock.sdPlugin` |
| Manifest | as in the folder: SDK 2, Node.js 24 | made by `dock_manifest()`: SDK 1, `CodePathWin`, Node.js 20, VSD Craft 3.10+ |
| Pictures | SVG, plus the PNG plug-in icon | PNG copies of every SVG, drawn by Qt when packing |
| Installed in | `%APPDATA%\Elgato\StreamDeck\Plugins` | `%APPDATA%\HotSpot\StreamDock\plugins` |
| Log | `%APPDATA%\Elgato\StreamDeck\logs` | `%APPDATA%\HotSpot\StreamDock\logs` |

Double-clicking either file hands it to its app, which installs it. VSD Craft's Node.js
20.8 has no built-in WebSocket, so `plugin.js` carries a small one (`LiteSocket`: connect,
text frames, fragments, ping and close) and uses it when `globalThis.WebSocket` is missing.
The key pictures it sends at run time are SVG data URLs, which both apps show.

## Pieces

| Where | What |
| --- | --- |
| `assets/streamdeck/io.github.existent-0.voidcommand.sdPlugin/` | The plug-in folder, as Stream Deck loads it |
| `  manifest.json` | Elgato manifest: SDK 2, Stream Deck 7.1+, Node.js 24, Windows only (Stream Dock's is made from it) |
| `  bin/plugin.js` | The background part. Plain Node.js (Stream Deck brings Node 24, which has `WebSocket` and `fetch`), so there are no packages and no build step |
| `  ui/keybind.html`, `ui/sequence.html`, `ui/app.html`, `ui/panel.js`, `ui/panel.css` | The settings panel under a key, in NOVA's colors |
| `  imgs/` | Made by `tools/make_streamdeck_images.py`; run it again after changing the theme or icons |
| `dudecmd/streamdeck/plugin.py` | Packs the folder into each app's file (a zip of the folder, with an entry for every folder), stamps the app's version into the manifest, and adds the theme's fonts |
| `dudecmd/streamdeck/link.py` | The local link the plug-in talks to |
| `dudecmd/ui/settings.py` (`_streamdeck`) | Settings › Macro Pad: Install for each app, Show Plug-in Files, and the on/off switch |

The plug-in's version is always the app's (`0.13.0` becomes `0.13.0.0`), so a NOVA
update brings a plug-in update, and the Settings page offers **Update Plug-in** while the
installed one is older.

## The link

While **Allow Macro Pad buttons** is on, NOVA runs a small JSON web server on
`127.0.0.1` (a random free port) and writes `%LOCALAPPDATA%\NOVA\streamdeck.json`:

```json
{"api": 1, "port": 53254, "token": "<random, new every start>", "pid": 1234, "version": "0.13.0"}
```

The plug-in reads that file and sends `Authorization: Bearer <token>` with every request.
When a request fails it reads the file again, so a restarted NOVA is found on its
own. The file is removed when the link stops (only if it still holds this run's token).

| Request | Answer |
| --- | --- |
| `GET /v1/catalog` | `{keybinds: {items: {id: {name, keys}}, views: {categorized: [{name, ids}], in_game: [...]}}, sequences: {items: {id: {name, on}}, groups: [{name, ids}]}, controls: {items: {id: {name}}, groups: [{name, ids}]}, overlays: {same}, view, ready, note, rev, app, version, api}` |
| `GET /v1/catalog?rev=R` | `{rev, same: true, ready, note}` when nothing changed |
| `POST /v1/run` `{kind: "keybind" \| "sequence" \| "app", id}` | `{ok, reason}` |

Turned away with 403: no or wrong token, any `Origin` header (a web page), or a `Host` other
than `127.0.0.1` / `localhost` (DNS rebinding).

Keybinds lists every action with a keyboard or mouse bind, under the same headings as the
Commands page. A button press goes through the same executor as voice
(`VoicePipeline.queue_action` / `queue_sequence`), so the focus check, Abort, overlapping
commands, and the Diagnostics log all apply. Its "heard" text is `(Macro Pad)`. If the
action has a voice command, that command's key choice, hold time, and sticky hold are used.

## While NOVA is closed

`NOVA.exe --macro-pad` (`dudecmd/streamdeck/helper.py`) is the same program with
no window, tray icon, speech model, microphone, triggers, or screen reading: only the
pipeline's executor and this link. Its link file says `"helper": true`.

- While Macro Pad buttons are on, the app writes `streamdeck-helper.json` next to the link
  file: `{command, cwd}`. It's removed when they're turned off, and before an in-place
  update (so the program files aren't held open).
- The plug-in finds no link, runs that command (only `NOVA.exe` or a Python
  program), at most every 30 s, and a press waits up to 20 s for it.
- When the app opens, it sends the helper `POST /v1/quit` and waits for its link file to
  go before starting its own. The helper also checks every second for the app's
  single-instance lock, and stops after 2 minutes with no request (Stream Deck closed).
- Its log is `logs\macro-pad.log`.

## The plug-in

- Polls `/v1/catalog?rev=` every 4 s while any key is on screen, and when a panel opens.
- Key title: the item's name, wrapped to about 10 letters by 3 lines, unless **Name on
  key** is off (then the player's own title shows).
- Key picture: `key` (big symbol) without a name, `key-named` (small symbol at the top)
  with one, and the `-off` version of either while NOVA isn't there, isn't ready,
  or the Sequence is turned off. Sent with `setImage` as SVG data URLs.
- A press that can't run shows Stream Deck's alert triangle, and the panel says why.
- Settings saved per key: `{id, name, view, category, showName}`. `name` keeps the key
  labeled while NOVA isn't running.

## Trying it out

1. `python -m pytest tests/test_streamdeck.py`
2. Run NOVA from source, turn on Stream Deck in Settings, and click **Install
   Plug-in**. Stream Deck asks to install it.
3. The plug-in's log is `%APPDATA%\Elgato\StreamDeck\logs\io.github.existent-0.voidcommand0.log`;
   Stream Deck's own is `StreamDeck.log` in the same folder.

If double-clicking the file does nothing (the log shows `openFile` but no `installLocal`),
Stream Deck was started with administrator rights. Quit it from the tray and open it again.

`panel.js` has `window.novaPreview(state, settings)` for looking at the panel in a
plain browser without Stream Deck.

## Overlays and NOVA's own controls

The **Overlays** action (kind `overlay`, catalog list `overlays`) runs the overlay controls
in `link.OVERLAY_BUTTONS`, plus one button per saved overlay layout (`layout:<name>`, under
Layouts). It has an action of its own so players see in the Stream Deck list that overlays
have buttons. The **NOVA** action runs the app's own controls, listed in
`link.APP_BUTTONS`; buttons placed with an overlay id before the split still run from it. Each id is a spoken app command (`MainWindow.app_command`), so a button
does exactly what saying it does, and a new control only needs a line there. The catalog
calls the list `controls` (its `app` key is the app's name). While NOVA is closed
the Macro Pad helper has no windows to open, so these buttons say "Open NOVA to use
this button."
