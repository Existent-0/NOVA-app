# Changelog

What's new in each version of NOVA, newest first.

## 0.18.2 · January 2, 2027

Landing at a station sounds fresh for much longer.

### Highlights

- **More station landing lines.** Every character voice now has 30 lines for landing at a station or city. Most had 6.
- **Lines take turns.** Your voice goes through every line it has for a callout, in a shuffled order, before any repeats. It picks up where it left off when you restart NOVA.

### Improvements

- The privacy policy now lists the small file on your PC that keeps track of which lines have played. It never leaves your PC.

## 0.18.1 · January 1, 2027

Callouts tell time better, and they're quieter when you land in a hangar.

### Highlights

- **Closer trip times.** A quantum trip of 3:05 is now "about three minutes", not "less than four". Every character voice has 15 new lines for trips of one to five minutes.
- **Quieter hangar landings.** As you come in to a hangar, the height and "dropping too fast" callouts are silent, and "pull up" plays only when you're about to crash.
- **Helmet reminder.** Every time you take the controls of a ship with your helmet off, your voice mentions it, right after any greeting. Leaving your seat in a hangar at a station or city no longer does.
- **Armistice zones are on.** This callout started off in 0.18.0. It turns on once with this update. If you turn it off after that, it stays off.

### Improvements

- The landing gear reminder waits until you're within 50 meters of the ground. It used to play at 150.
- Tactical says "minutes" instead of "mikes", in shorter, more direct lines.

### Fixes

- Flying into your own hangar no longer announces that you've left the armistice zone. You hear that only once you've flown about 500 meters clear of it.

## 0.18.0 · January 1, 2027

Your voice now watches your flying and your ship, a sarcastic new character joins, and you can ask for a status report.

### Highlights

- **Heckle, a new voice.** A deadpan smartass who insults your flying and would never admit he likes you. He has 590 lines, more than anyone else, and makes every callout.
- **Flying callouts (Experimental).** Hear your height at 1 kilometer, 500 meters, and 100 meters as you come down, and when you enter or leave a planet or moon's gravity. Your voice also warns you when you're falling too fast, or leave your seat in gravity without landing.
- **Ship callouts (Experimental).** Hear it when you come in to land with the gear still up, or fly off with a door open. There are also callouts for ship trouble, countermeasures, and contract progress. Each has its own switch in **Settings › Sound**.
- **Status report.** Say "status report" to hear and see only what's wrong with your ship and you.
- **Flight Log.** NOVA keeps each session's ships, places, landings, and earnings on your PC. There's no page for it yet. Turn it off in **Settings › General**.

### Improvements

- **Jeeves answers new players.** Setup asks who you want to hear and says who each character is. If you already use NOVA, your voice stays the same.
- **Armistice zone callout (Experimental).** Hear when you fly into one, and when you leave. Off to start with.
- **Gravity key.** A new Live Status key for your macro pad shows whether you'd fall if you stepped out.
- **Show All Readings.** A new window in **Diagnostics › Game Link** with everything the game reports, live, from air pressure to server frame rate.

### Fixes

- NOVA no longer freezes when a headset or other sound device stops answering. You miss the sound, and everything else keeps working.
- The circles on sliders were cut off along the top. They're whole and round again.

## 0.17.2 · December 31, 2026

Lean to zoom for Head Tracking, and clearer settings.

### Improvements

- **Lean to zoom.** Head tracking can bring the view closer when you lean toward the screen. It's off unless you turn up **Lean to zoom** in **Settings › Head Tracking** and set **Use Position Offsets in Cockpits** to **Yes** in the game's options.
- **Head Tracking's sliders** have clearer names, and each one says what higher and lower do.
- **Head Tracking's game settings** show a green check and **(already set)** once they're applied. They used to turn back into empty boxes, as if nothing had been saved.

### Fixes

- **Settings › Head Tracking** no longer comes up empty when its saved settings came from a newer version of NOVA.

## 0.17.1 · December 31, 2026

Fixes for Head Tracking when you look down, and words cut off in Settings on some Windows PCs.

### Improvements

- **Microphone** and **Audio Output** in **Settings › Sound** get wider with bigger text, and a name that's still too long ends in "…".

### Fixes

- **Head Tracking:** looking far down could swing the view sideways or back up, most often with a beanie on, because NOVA read a face into the hat. Now the view holds still instead.
- **Show Camera** in **Settings › Head Tracking** sometimes tracked your head without ever showing the camera picture.
- On some Windows PCs, words in Settings were cut off on a monitor with display scaling, like 125%. It happened when another program's settings had switched off the scaling NOVA uses.
- Some drop-downs and buttons had square corners instead of round ones.
- **Restart Now** kept the old **Interface scale** if you'd already changed it once.

## 0.17.0 · December 30, 2026

Head tracking with an ordinary webcam, and commands that work with no key bound.

### Highlights

- **Head Tracking.** Turn your head and your character's head turns, with an ordinary webcam. It replaces running AITrack and opentrack together. A two-minute setup measures how far you turn each way, the view holds while a hand or a cup is over your mouth, and the camera is on only while Star Citizen is running or you're setting it up. Start in **Settings › Head Tracking**.
- **Telemetry Actions.** NOVA can ask Star Citizen to do some things itself, like gear, lights, and doors, so those commands work with no key bound. In the game, open **Options › Comms, FOIP, VR & Head Tracking** and set **Game Telemetry** and **Game Telemetry Actions** to **Yes**. Everything else still presses your keys.
- **Moved keybinds fixed in one click.** When a game update moves your keybinds, like the door locks in 5.0, NOVA shows a banner. Click **Fix Them** to put the same keys back in the game and move your commands to the new keybinds.
- **A switch for every callout.** Click **›** beside a callout in **Settings › Sound** to turn each notification on or off, hear it, and set how soon it can repeat.
- **Quantum trip length.** As a jump starts, your voice tells you how long it'll take, up to 15 minutes. It tells you again when you arrive.

### Improvements

- **Helmet callout.** Your voice tells you when you leave your seat with your helmet off, and when it's off somewhere you can't breathe. Turn it off with **Helmet off** in **Settings › Sound › Callouts**.
- **Keybind Builder** includes doors and door locks again, after 5.0 moved them. Their Macro Pad pictures are back too.
- **Undo** stays beside the message after NOVA changes your keybinds.
- **Landing and oxygen callouts** only mention your helmet when it's off.
- **Quantum travel callouts** no longer count down, and stay quiet on trips under 90 seconds. Both can be changed.
- **Landing callouts** no longer repeat within 90 seconds.
- **NOVA uses less of your processor** while it waits in the background and while it reads Game Telemetry.
- **Head Tracking on Linux is Experimental.** It hasn't been tried with the game there yet.
- This update is a bigger download than usual, because of the camera library Head Tracking needs.

## 0.16.6 · December 29, 2026

Mining Signatures no longer skips scans near other HUD numbers, and the command overlay no longer gets stuck on screen.

### Highlights

- **Mining Signatures shows more of your scans.** It used to skip a scan value close to another number on your HUD, like the compass or the pitch ladder. With the Advanced HUD on, that covered much of the middle of the screen.
- **The command overlay no longer gets stuck on screen.** It could stay up if you muted while talking, tapped push-to-talk while voice commands were paused, or a command failed.
- **See why a scan isn't showing.** The new **Mining Signatures** line in **Diagnostics › Game Link** shows the last value NOVA read, a number it doesn't know, or what's stopping it from reading the screen.

### Fixes

- Mining Signatures looks further to each side on 16:9 screens.
- On slower PCs, where reading the screen could take more than 3 seconds, a scan value never showed.
- On 4K screens, a scan value that moved was missed too easily.

## 0.16.5 · December 29, 2026

Every character voice now speaks up as you play, and a missile lock is no longer called out as a missile.

### Highlights

- **Every character makes callouts (Experimental).** Joe, Jeeves, Duchess, Officer, Tactical, Vanguard, Haze, Driftwood, and Burnout now watch your ship like C-H4L does, each with more than 240 lines written for them. They need **Game Telemetry** on in the game. **If one of them is already your reply voice, they start speaking up after this update.** Turn off any callout you don't want in **Settings › Sound › Callouts (Experimental)**.
- **A missile lock is no longer called a missile.** C-H4L said a missile was coming when someone only had a missile lock on you. Now he says so only while a missile is on its way.
- **New callouts for target lock and missile lock.** Hear when someone targets your ship, and when they get a missile lock, before they fire. Target lock, missile lock, and incoming missile each have their own switch.

### Improvements

- **Target lock** plays once, then stays quiet until you've been clear for 30 seconds. It also stays quiet when you're already being hit.
- **Say "undock" while you're docked.** Every character now has an answer. Add "undock" as a phrase on **Docking (Initiate)** to try it.
- This update is a bigger download than usual, because of the new voice lines.

## 0.16.4 · December 29, 2026

C-H4L now knows where you are, and what he says fits the place.

### Highlights

- **C-H4L fits his lines to where you are (Experimental).** Land at a station or city and he'll suggest you freshen up. Land out on a planet or moon and he'll tell you to be careful. He also knows when you're back from a station stop. He now has 328 lines. **Only C-H4L does this right now**, and it needs Game Telemetry on in the game. To choose him, open **Settings › Sound › Callouts (Experimental)** and click **Use C-H4L**.
- **C-H4L reminds you to repair and refuel.** Land at a station or city with a damaged hull, or with hydrogen or quantum fuel under half, and he says so.
- **C-H4L warns you about extreme conditions.** Step out into dangerous heat, cold, or radiation and he tells you.
- **Say "undock" while you're docked.** C-H4L has his own answer. Add "undock" as a phrase on **Docking (Initiate)** to try it.

### Improvements

- **C-H4L, quantum travel:** he follows the length of the trip. As you leave, he can tell you about how long it will take, and long trips get a five-minute call. A time that comes within a minute of leaving is skipped, so a 3:30 trip goes from "less than four minutes" straight to one minute.
- **C-H4L, safe places:** stations, Area18, New Babbage, Orison, Lorville, Levski, and GrimHEX, as long as you don't have a CrimeStat there.
- **C-H4L, extreme conditions:** each warning plays at most every 15 minutes, and has its own switch in **Settings › Sound › Callouts (Experimental)**.

## 0.16.3 · December 29, 2026

C-H4L now watches your ship and speaks up as you play, and your macro pad can show live readings from the game.

### Highlights

- **C-H4L speaks up on his own (Experimental).** He has an extensive list of audio files, now covering 267 possible lines, with deep telemetry integration for further immersion. **Only C-H4L does this right now.** Every other voice answers your commands the same as before. To choose him, open **Settings › Sound › Callouts (Experimental)**, press **Play** to hear one, then **Use C-H4L**. **You need Game Telemetry on in the game:** open **Options › Comms, FOIP, VR & Head Tracking**, scroll near the bottom to **Game Telemetry**, and set it to **Yes**.
- **Live readings on your macro pad.** The new **Live Status** keys show quantum time left and where you're headed, shields, hull, hydrogen or quantum fuel, decoys, noise, oxygen, food, water, or the time left on your tracked contract. They need Game Telemetry on too, and work with any voice.
- **Update your Stream Deck or Stream Dock plug-in.** Live Status comes with the new version. After NOVA updates, open **Settings › Macro Pad** and click **Update Plug-in**. Buttons you've placed keep working.
- **Name your assistant.** The Command Overlay shows a name over each reply. It starts as NOVA; change it, or clear it for no name, in **Settings › Overlays › Command Overlay**.

### Improvements

When C-H4L speaks up. These need C-H4L as your reply voice; no other voice has them yet.

- **C-H4L, quantum travel:** three minutes left, one minute left, and when you arrive.
- **C-H4L, landing:** once you're down.
- **C-H4L, shields:** when they're first hit in a fight, and when they're down.
- **C-H4L, hull damage:** the first hit, then at 75%, 50%, and 25%.
- **C-H4L, incoming missile:** when your ship warns of one.
- **C-H4L, low fuel:** hydrogen and quantum, at 25% and 10%.
- **C-H4L, low food and water:** at 25% and 10%.
- **C-H4L, oxygen:** as it falls, repeating until it holds steady, then once more when it has.
- **C-H4L, CrimeStat:** at each level from 1 to 5, and when it's cleared.
- **C-H4L, greetings:** morning, afternoon, evening, or late night when you take the controls, and a welcome back after more than 15 minutes away.
- **C-H4L, respawning:** when you wake up after dying.
- Each of these has its own switch, and Greetings covers respawning too. When damage comes fast, C-H4L skips to the worst of it.

## 0.16.2 · December 28, 2026

NOVA shows where you are as you get there, and a new voice joins the crew.

### Highlights

- **See where you've arrived.** The new Location overlay fades in the name of a place when you arrive or load into the game, with the planet, moon, or system it's in and the stardate and time, like "Stardate 2956.12.28 · 17:30". It has no background, stays for 6 seconds, and never shows in deep space or during quantum travel. **You need Game Telemetry on in the game:** open **Options › Comms, FOIP, VR & Head Tracking**, scroll near the bottom to **Game Telemetry**, and set it to **Yes**. Move it, change how it looks, or turn it off in **Settings › Overlays**.
- C-H4L, a cybernetic companion you can trust.

## 0.16.1 · December 19, 2026

Everything is called NOVA now: the program, its folders, its downloads and its home on GitHub.

### Improvements

- The program is **NOVA.exe**, and NOVA's settings live in **%APPDATA%\NOVA**. Everything moves over the first time NOVA starts: your settings, your command sets (now in **Documents\NOVA**), your Start menu, desktop and pinned shortcuts, and Start with Windows. Nothing is copied or lost, and if something holds a folder open, NOVA keeps using it and moves it next time. Before it moves anything, NOVA saves a copy of your settings and command sets as they were, in **Documents\NOVA\Backups\Before NOVA 0.16.1.zip**.
- The keybind layout NOVA saves before it first changes your binds is called **Before_NOVA** in Star Citizen's list.
- The Stream Deck and Stream Dock plug-in is called NOVA, in your macro pad's app and on its buttons. Press **Install** in **Settings › Macro Pad** to update it. Buttons you've placed keep working.
- Downloads are **NOVA-Setup** for Windows and the **NOVA** AppImage for Linux, and new installs go in **Programs\NOVA**.
- NOVA's home on GitHub is github.com/Existent-0/NOVA-app. Old links still lead there.

## 0.16.0 · December 19, 2026

NOVA gets its name and a new look. It also starts reading Star Citizen 5.0's own telemetry, the Contract Board plans the order of your stops, and UEX Lookup points out better prices in other systems.

### Highlights

- **Meet NOVA.** Neural Onboard Voice Assistant, with a new look. The black hole in the corner feeds, collapses and goes nova once when NOVA opens, then rests until you point at it. Tabs sit in the middle of the top bar, and what NOVA is doing now, with the last command it heard, moves to the middle of the bottom bar. Your commands, Sequences and settings carry over untouched, and your Start menu and desktop shortcuts are renamed for you.
- **Game Link: NOVA reads the game.** Star Citizen 5.0 can tell apps on your PC what's happening in the game, and NOVA now listens. Mining Signatures knows the moment you switch to scanning mode and finds scans faster, and UEX Lookup knows which system you're in. **You need to turn it on in the game:** open **Options › Comms, FOIP, VR & Head Tracking**, scroll near the bottom to **Game Telemetry**, and set it to **Yes**. NOVA connects on its own. It only reads, nothing leaves your PC, and the **Game Link** section of the guide (**F1**) has the details.
- **Plan your hauling run.** The Contract Board's new Plan view puts every stop from every contract on the board in one order, with the time and distance for the whole run. It picks up cargo before it drops it off and keeps the load within your hold. Start From takes a city, a station, or somewhere in space like Crusader or CRU-L1, and plans the run again from there.
- **Better prices in other systems.** UEX Lookup still shows the best place in your system first. When another system pays more for what you're selling, or sells it for less, a line under the prices names the place: "Sells for more in Stanton: 12,000 at ARC-L4 Faint Glen Station, ArcCorp."
- **Keep StarStrings up to date.** Turn it on in **Settings › General** and NOVA installs the newest version of MrKraken's StarStrings, with its clearer names for items, missions, and places, after each patch. It only changes the file while Star Citizen is closed, keeps the copy it replaced, and leaves a translation or another language alone. It's off until you turn it on, and only for LIVE.

### Improvements

- Pick **Voice Activated** in **Settings › Voice** and NOVA answers to its name: "NOVA, landing gear." "Hey NOVA" works too. Wake phrases you've already set stay as they are.
- **Bugs & Feedback** in the menu under the logo opens the NOVA Discord, the quickest way to get help or report a bug. About lists an email for professional inquiries.
- The Refresh Binds button is gone from the top bar. NOVA notices when you change a keybind in Star Citizen; press **F5**, or pick **Tools › Refresh Binds** in the menu, to read them right away.
- The bottom bar no longer shows the channel and command set name.
- Planned times use UEX's measured distances between planets. Taking off, leaving the atmosphere and docking are estimates for now, so a run can take a little more or less time than planned.
- The installer explains what NOVA does, what it can't do, and how it uses your data before you install.
- The privacy policy is in the menu under the logo, **Privacy Policy**. It's been checked line by line against what the app does, and now also covers keybind changes, StarStrings, the Contract Board's distance lookups, notes, and the Macro Pad helper.
- Mining Signatures stays centred where you placed it when a short result shows.

### Fixes

- The Contract Board fills in cargo and SCU from mobiGlas pages again. Star Citizen 5.0 changed how contract titles show there, so reads weren't landing on their contracts.
- A place the game names two ways, like Sunset Mesa and Sunset Mesa on Pyro II, is one stop on the Contract Board instead of two.
- A shared Sequence keeps the keys of its plain key steps, like Enter or a number key, instead of arriving with them blank.
- The Macro Pad helper no longer connects to the game's telemetry. Nothing it does used it.
