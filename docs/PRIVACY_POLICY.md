# NOVA Privacy Policy

Last updated: January 2, 2027

NOVA runs on your PC. It has no accounts, advertising, analytics, or usage
tracking, and it does not collect or send what you say, what your camera sees, what appears on your
screen, what the game reports, or your settings. This policy describes what the app accesses, where that
information is kept, and when it connects to the internet.

## Information Collected

None. NOVA has no server and does not collect, harvest, or receive any personal
information or usage data. All of the processing described below takes place on your PC.

## Microphone

NOVA uses your microphone to recognize voice commands.

- As with most applications that use a microphone, the input stream stays open while Void
  Command is running. It measures the input level for the level meter, and, so the first
  word of a command isn't clipped, holds the most recent 300 milliseconds of sound in
  memory, replacing it continuously.
- In Push-to-Talk mode, speech is recognized only while you hold the key (or between two
  presses, if you choose Toggle), plus that 300 milliseconds. Buttons such as **Hold to
  Talk** and **Try It** work the same way. Other sound is not recognized and is discarded.
- In Open Mic or Voice Activated mode, the app listens continuously for short spoken
  commands. Sound longer than 4 seconds is treated as conversation and discarded without
  being recognized.
- Speech recognition takes place on your PC. Audio is converted to text in memory and
  discarded straight after. Audio is never sent anywhere and never written to disk.
- The recognized text is shown on the Diagnostics page while NOVA is open, and is
  saved only where you put it: dictation into a note, a phrase you choose to add to a
  command, or a Phrase Coach tip you dismiss for good (saved in your settings so it stays
  hidden).

## Screen

NOVA reads text from the Star Citizen window using Optical Character Recognition
(OCR), for the Mining Signatures overlay, the Contract Board, and Sequences.

- Images are captured only while Star Citizen is the active window, and only of the game
  window's area. NOVA's own overlays are blanked out before the image is read.
  Anything another program draws on top of the game, such as a Windows notification, could
  appear in the image.
- **Mining Signatures** checks the flight mode label on your HUD about once a second, and
  while a scan is on screen reads it up to about three times a second. With Game Link, it
  captures nothing until the game reports that your ship is in scanning mode. Without Game
  Link, it checks every 2 seconds after 2 minutes without a scan, and every 5 seconds in
  armistice zones. Turn it off in **Settings › Overlays**.
- **The Contract Board** looks for an open mobiGlas contract page about every 2 seconds, and
  reads the contract's title and objectives when it finds one. Turn it off with **Read
  Contract Pages** in **Settings › Overlays › Contract Board**, or by turning off the
  Contract Board.
- **Sequences** read the game window while a **Click Text** or **Wait for Text** step runs.
  While **Record** is running, a picture is taken at each click in the game so the text
  under it can be read once you stop.
- Images are kept in memory only as long as it takes to read them (during Record, until you
  stop recording), and are never saved or sent. Text read from them is saved only where it
  is used: contract details on the Contract Board, and the text of a recorded click in that
  Sequence.
- OCR is available on Windows only.

## Camera

NOVA uses a camera only for Head Tracking, which is off until you turn it on in
**Settings › Head Tracking**.

- The camera is on while Head Tracking is on and Star Citizen is running, and while you
  have the camera picture or the setup open in Settings. At all other times it is off, and
  the part of NOVA that reads it is not running.
- Each picture is read in memory to find your face and the direction your head points, and
  is then discarded. Pictures are never saved to disk and never sent anywhere. The picture
  shown in Settings is drawn from memory and not kept.
- What leaves NOVA is three angles (turn, tilt up or down, and roll), which are placed in
  memory on your PC for Star Citizen to read, the way a TrackIR device supplies them.
- Setup measurements are saved with your settings as numbers: how far you turn each way,
  how steady the picture is, and your slider positions. Nothing that could recreate a
  picture of you is saved.
- To let the game read those angles, NOVA sets a value in the Windows registry that tells
  games where the TrackIR library is, and keeps a note of the previous value so **Remove**
  can restore it. On Linux, it does the same inside the game's Wine prefix.
- If you select **Use These** for the suggested game settings, NOVA changes those options
  in the game's options file and keeps a copy of the file as it was. It reads only the
  listed options from that file.

## Keyboard and Mouse

NOVA watches key, mouse, and controller button presses across your PC to detect your
push-to-talk key and the hotkeys you set, such as Abort and Mute. These presses are neither
stored nor logged. When you set a hotkey, only the key you choose is saved.

When you use **Record** on the Sequences page, the keys you press, the clicks you make (with
their position on screen), the text you type, and the text under the buttons you click are
saved as steps in that Sequence when you select **Add Steps**. Recording ends when you stop
it or close the window.

## Files on Your PC

| Data | Windows location | Linux location |
| --- | --- | --- |
| Command sets: your phrases, Sequences and their steps, the keybind chosen for each, and how often each command is used | `Documents\NOVA` | `~/Documents/NOVA` |
| Settings, including your game folders and overlay positions | `%APPDATA%\NOVA\config.json` | `~/.config/NOVA/config.json` |
| Logs: startup, errors, status, and crash details; never what you say | `%APPDATA%\NOVA\logs` | `~/.config/NOVA/logs` |
| From the game's files: its default keybinds and in-game text, and your keybinds and controller names | `%APPDATA%\NOVA\cache` | `~/.config/NOVA/cache` |
| Backups of your keybinds from before NOVA changed them | `%APPDATA%\NOVA\bind-backups` | `~/.config/NOVA/bind-backups` |
| Notes | `%APPDATA%\NOVA\notes` | `~/.config/NOVA/notes` |
| Voices you make from your own sound files | `%APPDATA%\NOVA\voices` | `~/.config/NOVA/voices` |
| Contracts from the game's log, mobiGlas pages, and your edits; the last 20 finished contracts; and your stop order | `%APPDATA%\NOVA\contracts.json` | `~/.config/NOVA/contracts.json` |
| UEX prices, commodity, item, vehicle, and location lists, and distances, with the time each was fetched, so they work offline | `%APPDATA%\NOVA\market.sqlite` | `~/.config/NOVA/market.sqlite` |
| Which of your voice's callout lines have played, so they take turns | `%APPDATA%\NOVA\line_rotation.json` | `~/.config/NOVA/line_rotation.json` |
| Flight Log: each session's ships, places, landings, deaths, quantum trips, top speed, contract titles, CrimeStat rises, and aUEC balance and changes | `%APPDATA%\NOVA\flight_log` | `~/.config/NOVA/flight_log` |
| Update downloads, the update log, and a single rollback backup | `%LOCALAPPDATA%\NOVA\updates` | A partial download beside the AppImage while updating |
| Macro Pad connection files | `%LOCALAPPDATA%\NOVA` | Not used |
| StarStrings: when it last checked, the copy of the game's text it replaced, and a download waiting for the game to close | `%APPDATA%\NOVA\starstrings.json` and `starstrings` | `~/.config/NOVA/starstrings.json` and `starstrings` |

The main application log is limited to six files of 1 MB each. Logs may include file paths
on your PC, which can contain your Windows username. Settings and command sets keep one
backup copy (`.bak`) beside them. These files stay on your PC unless you choose to share
them, for example when reporting an issue. If your Documents folder is synced by OneDrive or
another service, your command sets are synced with it.

The Diagnostics page lists your attempts while NOVA is open. This list is held in
memory only and is cleared when the app closes.

You may delete any of these files at any time. Uninstalling NOVA on Windows removes
the app, its update downloads, and its Start with Windows entry, but keeps your command
sets, settings, and other data, so they are available if you reinstall. To remove them as
well, delete `Documents\NOVA`, `%APPDATA%\NOVA`, and
`%LOCALAPPDATA%\NOVA`, any layout files NOVA saved in Star Citizen's
`Controls\Mappings` folder, and the NOVA plug-in from your macro pad's app.

## Internet Connections

NOVA connects to the internet to provide updates, while UEX Lookup is on to look
up prices and distances, and while StarStrings updates are on to keep StarStrings current.

- **Update checks.** When NOVA starts, and every 12 hours while it stays open, it
  asks GitHub whether a newer version is available. The request includes the app's version
  number and no information about you. As with any web request, GitHub receives your IP
  address.
- **Update downloads.** Updates are downloaded only after you select **Update**. They come
  from the project's GitHub releases and are checked against a digital signature before
  they are installed.
- **Turning off update checks.** Turn off **Automatic updates** in **Settings › General**.
  NOVA will then check for updates only when you select **Check Now** or **Check for
  Updates…** from the menu.
- **UEX.** UEX Lookup is on by default and can be turned off in **Settings › Overlays › UEX
  Lookup**. While it's on, NOVA asks UEX (api.uexcorp.uk; its website is
  uexcorp.space), a community price site:
  - for prices, while UEX Lookup is open or when you ask for a price. A request identifies
    the commodity, item, or vehicle.
  - for places and the distances between them, when the Contract Board plans your run. A
    request identifies the star systems and stops your contracts go to.

  Requests include the app's version number and no information about you; no UEX account
  or key is used. As with any web request, UEX receives your IP address. Answers are kept on
  your PC so they can be shown again without asking. Settings shows how many requests were
  made in the last hour and day.

- **StarStrings.** Off until you turn on **Keep StarStrings up to date** in **Settings ›
  General**. While it's on, NOVA asks GitHub for the newest release of MrKraken's
  StarStrings (github.com/MrKraken/StarStrings) when the game patches, then every 30
  minutes until a new one is out, and otherwise every 6 hours. It downloads it only when it
  has changed. The request
  includes the app's version number and no information about you. As with any web request,
  GitHub receives your IP address.

- **Head Tracking models.** When you select **Download** during Head Tracking setup, NOVA
  downloads two model files, once: one from Google (storage.googleapis.com) and one from
  GitHub (github.com). The requests include no information about you. As with any web
  request, each service receives your IP address. Each file is checked against a known
  fingerprint before it is used.

Some buttons and links open a page in your web browser, such as release notes, the project's
GitHub page, Ko-fi, UEX pages, links in the User Guide, and the download pages of the
joystick tools in the Stick Setup Guide. This happens only when you select them.

## Star Citizen

NOVA reads your keybinds and the game's text from Star Citizen's files on your PC.

**Changing your keybinds.** NOVA changes the game's files only when you ask it to,
with the Keybind Builder, Suggest a Keybind, Fix Them, or Keybind Backups. It then changes only the
keybinds you chose, in `actionmaps.xml`, never while the game is running, and saves a backup
first. Before its first change, it also saves your keybinds as they were as a layout named
"Before_Void_Command" in the game's `Controls\Mappings` folder. When you save a layout file,
it adds a new file there and never replaces an existing one.

**StarStrings.** While **Keep StarStrings up to date** is on, NOVA puts StarStrings'
`global.ini` in your LIVE folder's `data\Localization\english` folder, only while the game is
closed, and keeps the copy it replaced. If `user.cfg` sets no game language, it adds
`g_language = english`. It leaves both alone if another `global.ini` is there or another
language is set. It never changes any other game file.

**The game's log.** NOVA reads the game's log file as you play: the Contract Board
finds the contracts you accept, UEX Lookup learns which star system you are in so prices
start there, Mining Signatures learns when you enter and leave armistice zones, and Callouts
learn whether your helmet is on and when you're given a hangar. It only reads the log; it never
changes it or writes to its folder. What it finds stays on your PC, except the stops the Contract Board asks UEX about, as
described above.

Game Link, described below, reads what the game reports through its own telemetry service.
If a future version sends other information to the game, or changes what information is
exchanged or with whom, this policy will be updated before that version is released.

## Game Link

Game Link is on by default, but it reads nothing until you set **Game Telemetry** to
**Yes** in the game (**Options › Comms, FOIP, VR & Head Tracking**, near the bottom of that
menu), which is off in Star Citizen unless you turn it on. It works with Star Citizen 5.0
and later. You can turn Game Link off in **Settings › General › Use Telemetry**.

- **What it reads.** Star Citizen runs a telemetry service on your PC. Game Link reads the
  reports it sends, about 20 times a second: the game's state (menu, loading, in the game),
  your location in the star map, your seat and role in a ship, your ship's name and systems
  (such as lights, landing gear, power, shields, and quantum drive), weapon settings, your
  character's vital signs, and the contract you are tracking. The game's reports also
  include your CrimeStat rating, your player handle, your aUEC balance, and performance
  statistics. **Diagnostics › Game Link › Show All Readings** shows all of this on your
  screen, with your handle and balance hidden until you turn them on. The Flight Log keeps
  your balance and how it changes. NOVA never saves your handle.
- **Purpose.** To make NOVA's own features more accurate: Mining Signatures uses it
  to know when your ship is in scanning mode and when you are in an armistice zone, UEX
  Lookup to know which star system you are in, and the Location overlay to show the name of the
  place you are in when you arrive, load in, or wake up after dying. Callouts use it to speak
  up about your ship, vital signs, and CrimeStat, and Live Status keys on a macro pad show
  those and the time left on your tracked contract. The Diagnostics page shows what the game reports.
- **What it sends.** NOVA asks the game for its reports and for the list of actions the
  game supports. When you say a command, press a button, or run a sequence, NOVA can also ask
  the game to perform that action instead of pressing its key. It sends the game the action's
  name and, for some actions, how long to hold it. It never asks for an action on its own or
  because of what a report says. The game performs actions only if you set **Game Telemetry
  Actions** to **Yes** in the game. You can turn this off in **Settings › General › Use game
  actions**.
- **The passphrase.** The game protects its telemetry service with a passphrase it saves in
  your Star Citizen profile. NOVA reads the passphrase from that file on your PC and
  sends it only to the game, on your PC. It does not save, log, or display it.
- **Where it goes.** The connection is made only to the game on your PC (address
  127.0.0.1). NOVA does not accept connections from other devices for it.
- **Recipients.** None. Nothing Game Link reads is sent to the developer, to Cloud Imperium
  Games, or to anyone else. NOVA does not combine it with other players'
  information.
- **Retention.** NOVA keeps the most recent report, the details of the contract you
  are tracking, and the game's list of actions, in memory only. They are not written to
  disk.
- **Deletion.** Turning off Game Link, or closing NOVA, discards what it read. To
  stop the game from reporting, set **Game Telemetry** to **No** in the game; to replace the
  passphrase, select **Regenerate** there.

Cloud Imperium Games' handling of game data is described in the
[RSI Privacy Policy](https://robertsspaceindustries.com/en/privacy).

## Macro Pad

The Macro Pad connection is off by default. When **Allow Macro Pad buttons** is on
(**Settings › Macro Pad**), NOVA accepts connections from the NOVA plug-in
for Elgato Stream Deck or VSD Stream Dock on your PC only; other computers cannot reach it.
The plug-in proves who it is with a code that is made anew each time NOVA starts and
is kept in your Windows user profile, where other standard accounts on the PC can't read it.
Websites open in your browser cannot use it.

While NOVA is closed, the plug-in can start a small NOVA helper, with no
window, so your buttons keep working. The helper presses keys for your buttons; it does not
use the microphone, read the screen, use Game Link, or go online. It closes when Void
Command opens, or after two minutes without a button press, and writes its own log in the
logs folder.

**Install Plug-in** creates the plug-in file and hands it to your macro pad's app, which asks
you before installing it. The plug-in talks only to NOVA and your macro pad's app on
your PC.

## Sharing Sequences

An exported Sequence file contains the Sequences you selected: their names, phrases, and
steps, including any text, messages, and screen positions in them. It names the game actions
each step performs rather than your keys, and contains nothing else about you. It is shared
only with whoever you send it to.

## Third Parties

NOVA does not sell, share, or disclose any data, as it does not collect any.

The only external services the app contacts are GitHub, for updates, and, while UEX Lookup
is on, UEX, for prices and distances. Setting up Head Tracking downloads model files from
Google and GitHub, once. Game Link connects only to the game on your PC. Each
service's privacy statement governs the requests it receives. Donations made through Ko-fi
are subject to Ko-fi's privacy policy.

## Children

NOVA does not collect personal information from any user, including children.

## Changes to This Policy

If NOVA's handling of your data changes, this policy will be updated and the change
noted in the release notes for that version. The date at the top of this page reflects the
most recent revision. You can read this policy in NOVA from the menu under the logo,
**Privacy Policy**.

## Contact

For support or privacy questions, the quickest way to reach me is the
[NOVA Discord](https://discord.gg/bW486EkgCq), or open an issue on the project's
[GitHub Issues](https://github.com/Existent-0/NOVA-app/issues) page.

For professional inquiries or formal correspondence with the developer, email
[existent.developments.0@gmail.com](mailto:existent.developments.0@gmail.com).
