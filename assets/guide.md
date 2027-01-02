# NOVA User Guide

NOVA lets you control Star Citizen with your voice. You hold a push-to-talk key, say a short phrase, and it presses the matching keybind in the game for you. Everything runs on your own PC, so it works offline.

This guide walks through each part of the app. Press **F1** any time to open it again, or choose **Feature Tours** from the menu under the logo. Getting Started covers the basics in about a minute; the others show overlays, keybinds and sticks, Sequences and the macro pad, and how to make the app yours.

## Getting Started

The first time you open NOVA, a short setup walks you through the essentials:

1. **Game folder.** Point it at the LIVE folder of your Star Citizen install, the one that contains Data.p4k. NOVA reads your keybinds from there.
2. **Push-to-talk.** Pick the key or button you'll hold while speaking. Keyboard keys, mouse buttons, and joystick or HOTAS buttons all work.
3. **Microphone.** Choose your mic and say "landing gear" to check it can hear you.
4. **Speech model.** A quick speed test picks the model that keeps commands snappy on your PC.
5. **Who do you want to hear?** Choose a character, or tones. Jeeves is picked to start with. Characters also make [callouts](#callouts) as you play.
6. **Your commands.** Choose how you'd like to set up your voice commands (see *Mapping Modes* below).

You can change any of these later in **Settings**.

## Saying a Command

1. Hold your push-to-talk key.
2. Say the phrase, for example "landing gear".
3. Let go.

NOVA works out which command you meant and presses its key in the game, usually within half a second. If you have a voice selected, you'll hear a short reply straight away so you know it was understood.

If it isn't sure what you said, it asks you to say it again rather than guessing. That's deliberate: a wrong command in the middle of a fight is worse than a repeated one.

## The Commands Page

This is where you turn game actions into voice commands.

- **Categories** on the left come in two views. **Categorized View** (the default) groups actions by what they're for, such as Flight, Targeting, or Mining and Salvage, in alphabetical order. **In-Game View** lists the same categories in the same order as the in-game keybind menu. The numbers show how many actions in each one already have commands.
- **Search** finds actions by name, and also finds commands you've already saved.
- **Filters** under the search bar narrow the list: everything you have a keybind for, actions with or without commands, toggles, or unbound actions. Drag the filters to reorder them.
- **Status** tells you whether an action can be pressed by voice:
  - **Ready** means it has a keyboard or mouse bind in the game, so voice can press it.
  - **Needs Key** means it's only bound to a joystick, gamepad, or axis. Voice can't press those, so give it a keyboard bind as well (see below).
  - **Unbound** means it doesn't have a keybind yet. You can still give it commands, and they'll start working as soon as you bind a key in Star Citizen and press **Refresh Binds**.

Voice commands press **keyboard and mouse** binds. An action that's only bound to a joystick button shows as Needs Key until it has a keyboard or mouse bind as well.

### Getting More Keybinds: Use Combos

Joystick buttons are out of reach because of how Star Citizen takes input. The game reads them straight from your stick, or from a virtual stick that a tool like Joystick Gremlin already controls, so no other program can press them. Keyboard binds don't have that problem, and there are far more of them than it looks.

Star Citizen lets you add modifier keys to a bind, and each extra layer is a whole new set of keys:

- **Left Alt + Q**
- **Left Alt + Left Shift + Q**
- **Right Alt + Right Shift + Q**
- **Left Ctrl + Right Alt + Q**

Left and right modifiers count as different keys, so a single letter can carry a dozen binds or more. Combos you'd never press by hand are ideal for voice, because NOVA does the pressing and you never have to remember them. Keep your stick binds as they are, add a combo keybind to the same action in Star Citizen, and press **Refresh Binds**.

### Keybind Builder (Beta)

It's new and still being tested, so it's marked Beta. Open it from the menu: **Tools › Keybind Builder (Beta)**. It asks one question per page, and nothing changes until the last page, where you see every change first.

The first page asks how you want to start. Whichever you pick, the builder goes through every keybind the game has by default, part by part, and wherever the game offers a toggle you pick a toggle, separate on and off keys, or both. The only difference is the keys you start with:

- **The Game's Defaults**: every keybind the game ships with. Keep them, or change any you like. This also puts back anything you changed by accident.
- **A Blank Slate**: nothing bound. Every row still offers the game's default, a suggestion, and Toggle, On & Off, or Both; press or pick whatever you want, and the rest stay empty. Only the parts of the game you pick start empty, and mouse buttons stay as they are.
- **Your Keybinds**: the keybinds you use now, or a layout file, and you add to them. The layout file can be one you exported, a friend's, or a copy the builder saved after an earlier run. Pick it from the game's **Controls › Mappings** folder (newest first) or with **Choose a File**. Apply writes the file's keybinds and everything you added. Sticks are matched by name; if the names differ, you press a button on the stick each set of binds should go to. Stick axes in a file aren't brought in yet.

Next you say whether it's for your keyboard and mouse or your sticks. The two are kept apart: a keyboard run only changes keys (and mouse buttons where the game moves them), and a stick run only changes stick buttons, hats, and axes. Making a new stick layout never touches your keyboard, and the other way round. A layout file brings in only the kind you picked. Run the builder once for each.

Pick the parts of the game you want (Ship Flight, On Foot, and so on); all of them are ticked to start. Each part starts with movement, then everything else, with the key it has now. **Change** uses the game's default, a suggested free key, or a key you press. Where the game lets something switch with one key or turn on and off with two, you choose right on its row: **Toggle**, **On & Off**, or **Both**. The rows for the keys you picked appear under it, and go away when you pick something else. Both keeps the one key for your hands and adds on and off, so "gear down" never raises the gear. Operator modes work the same way: one key that cycles through them, a key for each mode, or both. **Change › Reset** puts a row back the way it was. **Everything Else** can give the rest of each part a free combo too.

Two actions can share a key, like firing missiles and firing guns. You see a warning ("Shared with 2 other actions") that opens to list them, but nothing stops you. Only keys the game or NOVA keeps for itself are refused.

On the review page, **Apply** asks how to add them, as with Suggest a Keybind: change your keybinds (with a backup) or save a layout file. While Star Citizen is running, **Change My Keybinds** is off: NOVA cannot write to the game's active keybinds while the game is running. Close the game before proceeding, and the option turns back on by itself. The first time NOVA changes your keybinds, it also saves them as they were, as a layout the game lists: **Before_Void_Command**. Load it from Star Citizen's keybinding options whenever you want to go back. It's never replaced. **Settings › General › Keybind backups** keeps your original file and the one from before the latest change, with **Restore**. Every time it finishes, it also saves a copy of your keybinds as a layout file in the game's **Controls › Mappings** folder, named with the date (**Void_Command_Builder_2026-12-12**), so a game that overwrites your keybinds can't lose the work. The message at the end says where, with **Open Folder**. Then it offers a voice command for each new keybind, named after it ("wave", "salute"); once bound, they're on the Macro Pad's list too. Your answers are kept, so closing the builder and opening it again picks up where you were. Run it again any time for a deeper pass, such as keyboard keys for more voice commands.

With sticks (HOTAS, HOSAS, HOSAM or HOTAM), the builder first asks you to press a button on each one ("Squeeze the trigger on your left stick"), so it knows which is which. If a press doesn't show, or a bind does something you didn't expect, use Joystick Gremlin's Input Viewer to identify your inputs. Click **Tools › Input Viewer** (or the Viewer icon). On the left, each device has its own box, titled with its name. In your stick's box, tick **Buttons + Hats**: each button is a numbered circle that lights up while you hold it, and that number is the button number the game uses. Tick **Axes - Current** too: each axis gets a bar, labeled Axis 1, Axis 2, and so on, with its current position as a percentage, and the bar that follows your hand is that axis. Keep the Input Viewer in front, since it only updates while active. Tick the same two boxes for your vJoy devices to see which vJoy input each one turns into. If Gremlin sees a press and NOVA doesn't, pick the stick from the list. Ship Flight, Combat and the other seat parts are ticked to start; tick On Foot, EVA, or any other part if you want it on a stick too. Each row shows its key. Click the key, and it says **Listening**: press the button or hat you want. When a page opens, the first row with nothing bound is already listening, and each press moves on to the next. Rows with nothing say **Unbound**. Toggle, On & Off, and Both are the switch on a group's card, as on the keyboard pages. The **⋯** beside each key has the rest: **Use the Game Default**, wherever the game has its own stick button, hat, or axis (while a row is unbound, the line under its name says what that is); **Reset**, back to where the row started; and **Unbind**. The game ships one stick's defaults, so they go on your main stick (the right one with two). **The Game's Defaults** starts every row on them. If something else in the same part already has the button, you see it at once, and **Unbind** beside the warning takes the button away from the other action, so only this one has it. When several share it, **Unbind** lets you pick one or all of them. Or keep both. Buttons the game shares across different modes, like mining and emotes, stay as they are. Double binding is supported but may cause issues if improperly configured. Instances of double binding are noted and are not necessary to resolve unless it interferes with gameplay.

Axes work the same way: for Pitch, move the axis you want the way that should raise the nose. Pull back or push forward, whichever feels right; NOVA sees which way you went and tells the game whether to read that axis the other way round. A bar shows the axis it hears, and **⋯ › Invert** flips it if it came out the wrong way. Pitch, yaw, roll, and the strafe directions (including up and down) can go on an axis, on two buttons, or both. For the speed and acceleration limits, pick **Throttle Lever** or **Spring-Back Stick**. With a lever, the limit sits wherever you leave it. With a stick that springs back to the middle, pushing raises or lowers the limit, and letting go keeps it there. Gamepads come in a later update.

### When a Game Update Moves Your Keybinds

A Star Citizen update can move a keybind to another group. The game then forgets your key for it, and commands made for it can't run. Update 5.0 did this to every door, door lock, and port lock keybind.

NOVA shows a banner when this happens. Click **Fix Them**, and it puts your keys back in the game, sticks included, and moves your commands and Sequence steps to the new keybinds. **Details** lists every change first. A command whose old key can't be found gets a free one. NOVA never replaces a key you've set since, and never takes one that something else uses. It saves a backup first, and **Undo** puts everything back. If Star Citizen is running, your keys go back when you close it. Macro Pad buttons keep working on their own.

### Stick Setup Guide (Beta)

Star Citizen can't use a stick button as a modifier, so a stick only does as much as it has buttons. Three free Windows tools fix that: **Joystick Gremlin** reads your real sticks and, while you hold one button, gives every other button a second job; **vJoy** makes the virtual sticks Gremlin sends to; **HidHide** hides your real sticks from the game, so it never gets the same press twice.

It's new and still being tested, so it's marked Beta. Open it from the menu (**Tools › Stick Setup Guide (Beta)**), or with **Show Me How** when you pick sticks in the Keybind Builder. The first page lists the three tools to download, so you can install vJoy and HidHide together and restart your PC once. If your sticks are new, calibrate them in your stick maker's app first (VKBDevCfg for VKB sticks). The guide keeps your place: close it or restart, and it opens on the same step, with **Start from the Beginning** if you want it. One step per page: the steps, how to tell it worked, and what to do if it doesn't. The check for each step sits in a bar at the bottom, so you never scroll to find it. The vJoy, HidHide, and Gremlin steps show pictures of the real windows, with numbers that match the lines beside them. Each vJoy device needs its own number of buttons: 128 on the first, 127 on the second. The first page says what it takes and that you can stop at any step; a macro pad like a Stream Deck is another way to get more binds. Run Gremlin the same way you run Star Citizen: if the game runs as administrator, Gremlin needs to as well, or the keys it sends never reach the game. Where NOVA can see the result (vJoy devices with axes, Gremlin running, your sticks hidden, a press coming through vJoy) it checks before you go on. Windows only.

**Make a Starter Profile** writes a Gremlin profile for your own sticks: press a button on each stick, then the one you want as your Modifier, then that same button again to confirm it. Every button and axis goes to vJoy, and holding Modifier adds 30 to a button's number (button 11 becomes 41), so binds stay easy to read in game. Pedals go on the free vJoy axes.

**Match the Profile to Your Sticks** is for a Gremlin profile made somewhere else: downloaded, a friend's, or yours from another PC. A profile remembers each stick by the ID Windows gave it, so on your PC its binds sit on sticks it can't find, and pressing does nothing. NOVA reads the profile Gremlin opened last and says whether it matches, and if not, exactly what to pick in Gremlin's **Tools › Swap Devices**: From your left stick in the profile, To your left stick plugged in, then **Swap Bindings**, one device at a time, then Save. The starter profile already matches.

**Which Button Is Which** shows each press as it happens, before you hide your sticks: the button on your real stick, and the vJoy button Gremlin sent for it. Come back to it whenever a bind doesn't do what you expect. Gremlin's own **Tools › Input Viewer** shows the same for every device, while its window is in front.

**HidHide** comes after vJoy and Gremlin are working. Only the apps on its Applications list (Gremlin, and your stick maker's software if you use it) can see the real sticks. With VKB sticks, add **VKBDevCfg.exe**, or the VKB Configuration App can't see them once they're hidden; Star Citizen and everything else see only vJoy. Never add Star Citizen to that list. The steps follow the setup docs of Subliminal's Subs Curated Bindings.

**Start From a Blank Slate** makes a layout file with every stick bind cleared, the game's and your own, and puts it in the game's layouts folder. Load it in Star Citizen from Options › Keybindings › Control Profiles before you bind anything. Your keyboard and mouse binds stay.

The last page hands you to the Keybind Builder (or back to it, if that's where you came from) to bind your sticks.

With Gremlin running, the Keybind Builder asks you to show it your Modifier (press a button, then the same one with Modifier held), and names binds that use it: "Button 41 (11 + Modifier)".

The Diagnostics page checks the setup too, and says what's wrong in plain words: real sticks and vJoy both visible, vJoy without Gremlin running, a vJoy device with no axes, or a game started before Gremlin.

### The Command Editor

Select an action and the editor on the right shows everything about it.

- **Commands** are what you say. Type one and press Enter. You can add several for the same action, such as "landing gear" and "gear down". Or click the mic beside the box and say it at least three times: NOVA suggests the spelling it hears most, which you can change before adding. Double-click a command to edit it.
- **Suggestions** offer ready-made commands based on the action's name. Click one to add it.
- **Hold to Test** lets you say a command and see whether it's understood, without sending anything to the game.
- **Key to press** appears when an action has more than one keybind, so you can choose which one voice uses.
- **Hold for** appears on actions you hold down in the game. The time can be longer than the game needs, but never shorter (see *Hold Times* below).
- **Keep holding until I say "release"** appears on actions you hold down. The key stays down after the command until you say "release" or "let go", press Abort, or start another held command.
- **Right-click a command** to make it match **strictly** (only when heard almost exactly, good for risky commands) or **loosely** (a rougher match is enough, good for words that often get misheard). A small tag shows which ones are set. This works on Sequence Commands too.
- **Reply** sets what you hear when this command runs: your current main voice (its name is shown in brackets), a different voice just for this command (including voices you made yourself), no reply at all, or a single sound file. For a voice, the list underneath picks the line: **Random** (a different one each time) or one line in particular, so "landing gear" can always get the same answer. The play button next to it plays your choice.

The arrow at the top of the editor tucks it away to the right edge when you need more room, and the Categories panel tucks away to the left the same way. You can also drag the gap beside a panel to resize it, down to the narrowest it can go. The action list grows to fill the space. Click a strip, or drag the gap beside it, to bring its panel back.

### Mapping Modes

Each command set uses one of three modes. You can switch between them at any time from the box at the top right of the Commands page, and your commands are always kept.

- **Specific Mapping** starts with an empty list. Use **Add Command** to add only the actions you want. Best if you only need a handful of voice commands.
- **Standard Mapping** lists every action you already have a keybind for. This is the one most people want.
- **Total Mapping** lists every action in the game, bound or not.

### Good Phrases

- Two or three words work best, like "landing gear" or "request landing".
- Short single words such as "gear" or "fire" are easy to mishear. NOVA will warn you when you add one.
- Phrases that start differently are easier to tell apart. "Shields up" and "shields down" share their first word, so "raise shields" and "drop shields" may work better.
- You can't give the same phrase to two commands. NOVA tells you if a new phrase is too close to an existing one.

### Toggles

Some game controls are toggles: the same key turns something on and then off again. NOVA can't see the game, so it can't know whether your gear is already down. Saying "deploy landing gear" while it's down will raise it. Where the game has separate actions (such as Deploy and Retract), use those instead.

## Sequences

A sequence presses several actions in order from one command. For example, "attack mode" could set weapons, engines, and shields to maximum in one go.

- Click **New Sequence**, give it a name and a command, then use **Action** in the toolbar above the steps to add them, or **Record** to press the keys yourself. New steps go in under the step you have picked.
- **Sequence** combines several sequences into this one. Tick the ones you want and their steps are copied in and added in the order selected. Each ticked row shows where it goes ("added 1st"). It's a copy: changing the original later doesn't change this one.
- **Wait** adds a pause between steps.
- **Message** shows a line on the overlay when the sequence reaches it, like "Reload missiles". A window opens to write it and pick an icon and a color, with a preview, and choose whether it shows on the **Command Overlay** or on **Custom Messages**, a box of its own (see **Overlay** below). A message presses nothing and takes no time. To change one later, double-click it, click **Edit Message**, or change it right under the step list.
- **Text** adds a step that reads the game window (see **Reading the Screen**). **Click Text** finds the text you type, like "Accept Contract", and clicks the middle of it, wherever it is on screen. **Wait for Text** waits until the text shows up, like a menu that takes a moment to open, then carries on. Both look for as long as you set under **Look for** (5 seconds to start with). If the text doesn't show up in time, the sequence stops there, since the steps after it were made for that screen. Capital letters, spacing, and punctuation don't matter, but it has to be the whole text, not just a word of it. Pick a step from the **Text** menu and a small window asks for its text. Where the screen can't be read (outside Windows, for now), Click Text and Wait for Text steps show in red with **Requires optical character recognition** beside them, and the sequence's list entry shows **Requires OCR**.
- **Text › Type Text** types a line into whatever has the keyboard, usually a box you clicked just before with Click Text or Click At. Capital letters and symbols are typed with Shift, just like you would. It doesn't press Enter for you: add a **Key Press** step for Enter after it if the box needs sending. A character your keyboard can't type with one key (like one that needs AltGr) is flagged in the editor. Type Text doesn't read the screen.
- **Record** also keeps your left clicks and drags at the spot on screen where you made them, for menus and sliders in the game. A click becomes a **Click At** step and a drag becomes a **Slide**, which holds the left button, moves along X first, then along Y, never both at once, and lets go. Hold a key while you click or press others, like F to interact, and it records as a **Hold Down** step and a **Let Go** step, so it stays held for everything in between. Select a mouse step to fine-tune its X and Y, or give it a **Caption**, like "Restock", so the list reads "Click At 812, 440 (Restock)". The caption is only a name; it doesn't change where it clicks. A mouse step goes to the same spot every time, so keep the game's window, resolution, and monitor layout the same, or use **Click Text** below. Turn off **Record left clicks and drags at their spot on screen** to record a left click as the game action on your left mouse button instead, like firing. Each mouse step has at least 150 ms before the next step. On Linux, mouse steps only work on an X11 desktop.
- Click a step to see its settings under the list. The small buttons at the right of the toolbar move it up or down, duplicate it, or remove it. Right-clicking a step gives you the same. You can also drag steps to reorder them.
- **Set All Timings** changes every step at once: how long each key is held, the wait after each one, and how long Wait steps last. Only what you tick changes.
- Select a step to change how long its key is held and how long NOVA waits before the next step. Any step can hold its key for up to 30 seconds, even one that's normally a quick tap, so you can hold forward to fly for a while. New steps start with the times from **Settings › Commands › Timings**.
- **Record** turns the keys you press into steps. Click **Record**, press your keys the way you would in the game, then come back and click **Stop**. You can switch to Star Citizen while it records: switching windows (Alt+Tab, the taskbar, the click on Stop) isn't recorded, and once you've pressed anything in the game, only what you pressed there is kept. A quick press is a tap. Hold a key for 350 ms or longer and it's held. Left clicks and drags keep their spot on screen and become **Click At** and **Slide** steps. Each key becomes a step for the action it's bound to, held as long as you held it, with the pause you left before the next key. Where one key does several things in the game, pick the one you meant. Keys show up in the list as you press them. Pick **Generic Key** for a key that isn't a keybind, like Enter in a menu or a number key: it's pressed as it is. Keys that aren't bound to anything start as **Leave Out**. Once you stop, you can change how long each key is held and the wait after it right there, one at a time or all at once with **Set All Timings**.
- **Record** names your clicks for you. NOVA takes a picture of the game as you click and reads it once you click **Stop**, which takes about half a second per click. A click on a button's text stays a **Click At** step, captioned with that text, so you can tell your clicks apart. Turn on **Record clicks on text as Click Text steps** to make them **Click Text** steps instead, which find the button by its text even if it moves; you can switch each one between the two in the list. Keys you type right after a click become one **Type Text** step, until you press a key that isn't a character. An Enter right after it is kept as a **Generic Key**, so it sends what you typed. Turn this off with **Record typing after a click as one Type Text step**.
- Right-click a sequence in the list to enable, disable, duplicate, export, or delete it. Select several with Ctrl or Shift to do the same to all of them at once.

### Folders

As your list grows, sort sequences into folders like "Combat" or "Mining". Folders are optional, and they can sit anywhere in the list, between sequences that aren't in one. Each folder is a box: its name on top, its sequences inside, and a bottom edge.

- Click the folder button under the list to create a folder at the bottom, then type its name.
- Drag a sequence by its grip into a folder. Let go above a folder's bottom edge and it goes in; below it, it stays out. On a closed folder, let go between its name and its bottom edge to add it to the end, or hold it over the folder's name for a moment to open it.
- Or right-click a sequence and pick **Move to Folder**, or use the **Folder** box in the editor.
- Click a folder's name to close it. Closed folders stay closed the next time you open NOVA.
- Drag a folder by its grip to move it with everything in it, anywhere that isn't inside another folder.
- Double-click a folder's name to rename it. Right-click it to turn every sequence in it on or off, or to delete the folder. Deleting a folder keeps its sequences, right where the folder was.
- A new sequence goes at the bottom of the list, in no folder.
- Export keeps each sequence's folder, and Import adds it to the folder with the same name or makes one.

To try a sequence out, say its command in the game, or on the Diagnostics page with Test Mode on.

The Sequence Commands and Steps boxes (and the Commands box in the Command Editor) have a small handle underneath. Drag it to make the box taller or shorter, and double-click it to go back to the usual size.

A sequence runs once each time you say it. It can hold up to 50 steps and take up to 15 minutes, waits included. Press your **Abort** key, or say "abort", to stop one part way through. Sequences and commands can run at the same time (see **Allow concurrent commands** in **Settings › Commands**).

### Sharing Sequences

On the Sequences page, **Export** lets you tick which sequences to save to a file: just one, a few, or all of them. **Import** adds sequences from a file someone shared with you. If the file has more than one, you tick the ones you want. Anything you don't end up needing can be deleted afterwards.

Shared files list the game *actions* each step presses, not anyone's keys, so they work with your own keybinds. If an imported step uses an action you haven't bound yet, NOVA lists it so you can bind it in Star Citizen, and **Show in Commands** takes you straight to it.

## Hold Times

Star Citizen only counts a key as *held* once it's been down for a moment. For most hold actions that's a quarter of a second (250 ms). If a key is let go any sooner, the game treats it as a tap.

NOVA always holds those keys a little longer than the game needs, and it won't let you set a hold time below that minimum. You can make a hold longer if an action needs it, such as holding a button to charge something up. To make every hold longer by default, set **Hold time** in **Settings › Commands › Timings**.

## The Diagnostics Page

This is the place to practice and fine-tune.

- **Hold to Talk** works just like your push-to-talk key.
- **Test Mode** runs everything with real timing but doesn't send any keys to the game, so you can experiment safely. While it's on, a large TEST MODE sign sits over the window as a reminder, the same way MUTED does.
- Every attempt appears in the table, showing what was heard, which command it matched, and how long each step took. Select an attempt to see its full timeline below.

### What the Numbers Mean

- **Attempts:** how many commands you've spoken since opening NOVA.
- **Recognized:** how often your speech matched a command. This is about recognition only: a match still counts even if the game didn't respond, for example because the action has no keybind.
- **Typical Delay:** the usual time from letting go of push-to-talk to the first key press reaching the game. This is the delay you actually feel.
- **Slow End:** nine out of ten commands reached the game at least this fast.
- **Slowest:** the longest any command took.
- **Match %:** how closely the words that were heard match your nearest phrase. A command only runs when the match reaches your sensitivity setting and is clearly ahead of the next-closest command.

### Phrase Coach

The coach watches your attempts and only speaks up when it sees a pattern, never after one bad try:

- A command that missed twice, or that missed and then ran when you said it again. One click adds what you said first as another phrase.
- Two commands that keep sounding alike, so one of them can be reworded.
- Several attempts where no words were picked up, which usually means the mic level is low or push-to-talk was released too early.
- Commands that are taking a while, and how to speed them up.
- A one-word phrase, if that command has been missing.

If a tip doesn't apply to you, click the **✕** in its corner to hide it. Hidden tips can be brought back with the link at the bottom of the coach.

## Notes

Notes sit over the game, for routes, prices, checklists, anything you want to see while you play. Make one with **New Note** in the tray menu's **Notes**, or in **Settings › Overlays › Notes**.

A note has two states. **Closed**, clicks go straight through it to the game and it never takes focus. **Open**, it has your keyboard, ready to type in, and you can move it by its top bar and resize it by its edges. Open notes with an **Overlay Focus** key (set one in **Settings › Hotkeys**) or by saying "edit notes". While a note is open, the game is in the background, so it doesn't turn your ship when you move the mouse to the note. Press Esc or the key again to close it, and the game gets your keys back. It never closes by itself. Click anywhere that isn't the note, like the game, and the note goes back to view: clicks pass through it again, and a pinned note stays on screen. Push-to-talk still works while you type.

If Windows keeps your keyboard with the game, which it sometimes does when a note opens by voice or a macro pad button, there's no cursor in the note: click in the text before you type.

- The top bar picks which note you're looking at: choose another from the list and it opens in this one's place. **+ New** makes a new note.
- **Pin** (the thumbtack) keeps a note on screen while you play, and notes start pinned. Unpin it and it goes away when you press Esc. A note with nothing in it goes away when you're done with it, pinned or not. **✕** closes a note, pinned or not. Both say what they did over the game. "show notes", a macro pad button, or Settings brings a closed note back.
- Notes show over Star Citizen only: switch to another window and your notes, the pinned Contract Board and UEX Lookup's pin go, and come back with the game. In **Arrange All**, drag a note by any part of it.
- The bar has **Heading**, **Bold**, **Italic**, **Bullets**, **Numbers** and **Check boxes**, with the shortcuts in their tooltips. Typing Markdown, like `- ` or `[ ] `, works too.
- **Aa** sets the text size and font, opens **Note Look** (background color, how solid it is, and the font, with a warning when the text would be hard to read), and has **Copy Note**. The bin button beside the emoji button deletes the note, after you confirm. The slider at the right of the bar sets how solid the note is. **Background opacity** in **Settings › Overlays › Notes** sets every note at once.
- The emoji button opens the Windows emoji panel.
- Copy and paste work both ways with other apps. Copied text keeps its formatting where the other app can use it, and is plain Markdown otherwise.

**Write in a note by voice.** Say "take a note" or "note", then what to write: "note buy fuel at Lorville". While a note is open, the words go where the cursor is. Closed, they're a new line at the end of the note you used last, and the note shows for a moment so you can see them land. A push-to-talk clip can be up to 8 seconds long, so say long notes in parts. Change the phrases in **Settings › Overlays › Notes**.

"show notes" and "hide notes" show or hide every note, and "toggle notes" does whichever they need. **Settings › Overlays › Notes** also renames, exports, imports, and deletes notes. Notes are saved as you type, in NOVA's notes folder.

## Contract Board

The Contract Board lists the contracts you've accepted, so you can see where to go and what to load without opening your mobiGlas. Contracts with nothing to haul, like bounties, are listed under **Other Contracts** at the bottom of every view. Contracts you no longer hold leave the board once you're back in game, even when you hold none at all. NOVA reads them from the game's log file as you play: accept a contract and it's on the board, finish it and it leaves. Nothing is sent anywhere.

Open it with a **Contract Board** key (set one in **Settings › Hotkeys**), by saying "show contracts", from the tray menu, or with an **Overlay Focus** key. Esc, the key again, or "hide contracts" closes it.

- **Stops** lists each place, with a **PICK UP** and a **DROP OFF** section under it. Each line says where the cargo goes to or comes from, and which contract it's for; two contracts with the same title show when each was accepted. Drag a stop by its grip to change the order, or click the grip for **Move to Top**, **Move Up** and **Move Down**. Your order is kept.
- **Routes** lists each trip as *From → To*, with the same cargo on the same route on one line, however many contracts carry it. Ticking it crosses off all of them.
- **Contracts** lists each contract with its legs. **Hide** takes a contract off the board for now; **Remove** takes it off for good. Neither changes anything in the game.
- **Cargo** adds up each cargo across your contracts, with where it goes.
- Tick a leg's box to cross it off. Finished stops move to the bottom.
- **◐** in the title bar opens an opacity slider for the board's background. UEX Lookup has one too; notes have theirs in the note's toolbar.

When the log doesn't say something for sure, the board shows it as a guess, like *~Stims*, or says **not logged**. The cargo guess comes from the game's own name for the contract, which usually names the cargo; the log replaces it when it says more.

**Open a contract in mobiGlas to get its exact amounts.** The game doesn't always write a contract's cargo and SCU to its log, but its mobiGlas page always shows them. While a contract page is open, NOVA reads its **Primary Objectives** list: every cargo, SCU amount, pickup and drop-off. Read before you accept, they land on the board the moment you click **Accept Offer**. For a contract you already hold, open it in the **Accepted** tab. A long list scrolls; scroll through it once and every objective is read. A contract still missing its SCU says **open in mobiGlas for SCU**, and one just read shows in green for a few seconds. Only that list and the contract's title are read, only while the game is in front, and nothing leaves your computer. Turn it off in **Settings › Overlays › Contract Board › Read Contract Pages**.

Tracking a contract also gets the game to log its cargo and SCU, most of the time.

When you're away from the game for over an hour, the server drops your contracts, so the board clears too. Contracts the game still names when you're back return. **Clear Board**, at the bottom of the board, clears it whenever you like.

On Red Wind hauling in Pyro, the game sometimes shows the pickup's station again as the destination, or a placeholder. Those runs really go to Nyx Gateway, so the board shows *~Nyx Gateway* instead.

Contracts held from an earlier session come back when you log in, because the game names them again. One you dropped while NOVA wasn't running leaves the board about a minute after you log in.

**Next stop.** Say "next stop" to see your next stop on the Command Overlay, like *Next: Brookfield: pick up 12 SCU Waste*. **Pin** the board (the pin by its close button, or **Pinned** in **Settings › Overlays › Contract Board**) to keep it on screen while you play, with every stop. A pinned board can't be clicked until you open it, so it never takes you out of the game, and it shows only while Star Citizen is in front. **Arrange All** has a **Pin** button in its corner too. Unpinned, it hides when you close it.


## UEX Lookup

UEX Lookup shows what commodities, items and ships sell for, and where, from UEX (uexcorp.space). UEX is a community site: players report the prices by hand, so a price can be days old or wrong. Check the terminal before a big trade. Turn it on in **Settings › Overlays › UEX Lookup**.

Open it with a **UEX Lookup** key (set one in **Settings › Hotkeys**), by saying "UEX lookup" or "price check", from the tray menu, or with a macro pad button. Type a name and press Enter, or pick it from the list. Esc, the key again, or the close button closes it. With nothing typed, it lists what you looked up last. Opened by voice, a hotkey or a macro pad button, Windows sometimes keeps your keyboard with the game. The search box then says **Click here to type**: click it before you type, or your keys go to the game. **Clear**, beside the search box, starts again: it empties the search, closes the result, and sets the amount back to any amount.

Or ask for a price out loud: "price check quantainium", "price of a P8-SC", "going rate for laranite". UEX Lookup opens small: the best place to sell, the cheapest place to buy, and what players ask, then it hides after 15 seconds. You can't click the small size, so it never takes you out of the game. Press your UEX Lookup key and it opens full size on the same item, in the same spot; close it and the small size comes back until its 15 seconds are up. Both sizes are one box in **Arrange All**. When the name could be more than one thing, the small size names the choices. Turn off **Small size first** to have "price check" open the full size instead. Change the phrases on the same Settings page.

Three tiles at the top sum up what you picked. Click one to see its whole list below:

- **Commodities:** **Best sell** and **Best buy**, per SCU, with how much each shop wants or has.
- **Items:** **Cheapest** to buy and what it **Sells for**.
- **Ships and ground vehicles:** the **Cheapest** place to buy, and where to **Rent** one. **Open on UEX** opens UEX's vehicle list.
- **Players ask:** what players asked for it on UEX over the last 7 and 30 days. With only a few listings, it says it's a rough guide. **Show Listings** shows the listings up right now.
- Pick a star system to see only its shops. UEX Lookup starts on the system you're in, which it learns from the game's log when you open an inventory or terminal. The small size does the same, and says where when the best price is in another system.
- **Open on UEX** opens its page on uexcorp.space.

**Pin** keeps the result on screen in the small size while you trade, marked Pinned. A spoken lookup shows over it for a moment, then the pin comes back. **Unpin** takes it away. The pin stays across restarts, showing the prices NOVA already has; opening UEX Lookup brings them up to date.

Every price says how old it is, because players report them by hand: green for the last day, amber for over a week. When UEX can't be reached, UEX Lookup shows the prices it got last time and says how old they are.

UEX Lookup asks UEX only while it's open or when you ask for a price, and the request names only the commodity or item. Settings shows how many requests it made in the last hour and day.

## Game Link

Star Citizen 5.0 and later can tell apps on your PC what's happening in the game: where you are, what mode your seat is in, and what your ship is doing. NOVA reads this through **Game Link**, so it doesn't have to work it out from the screen or the game's log.

**Turn it on in the game. You have to do this yourself.** Star Citizen keeps it off until you change it, and NOVA can't read anything until you do. In the game, open **Options › Comms, FOIP, VR & Head Tracking**, scroll near the bottom of that menu to **Game Telemetry**, and set it to **Yes**. That's all: NOVA is already set up, finds the game's passphrase in your profile, and connects on its own. The **Game Link** panel on the **Diagnostics** page says **Connected**, and shows where you are and what you're flying. If you regenerate the passphrase in the game, NOVA picks up the new one by itself.

**Show All Readings**, in the same panel, opens a window with everything the game reports, as it changes: gravity, air pressure, temperature, radiation, speed, height, fuel, power, weapons, and more. Search it at the top, and move it to another screen if you have one. A dash means the game isn't saying right now. Your name and balance stay hidden until you turn on **Show My Name and Balance**. Two readings are easy to misread: your seat always has the ship's own 1 G, and the air pressure around you is the ship's own air while you're inside. **Gravity Outside the Ship** is the one to check before you step out.

What it changes:

- **Mining Signatures** knows the moment you switch to scanning mode, without reading the HUD label, and looks for the scan a few times a second while you scan.
- **UEX Lookup** knows which star system you're in, so prices start there.
- **Location** shows the name of a place as you get there.
- **Callouts** (experimental) speak up as you play when your reply voice is one of NOVA's characters: arrivals, damage, low fuel, falling oxygen, and more. See [Sound](#sound).
- **Live Status** keys on a macro pad show readings like quantum time left. See [Macro Pad](#macro-pad).

What it reads stays in memory on your PC, and never makes NOVA press anything. Without it, or if a game patch changes what the game reports, NOVA goes back to reading the screen and the log. Turn it off in **Settings › General › Use Telemetry**.

### Game Actions

Star Citizen can also do some actions itself when NOVA asks: landing gear, lights, doors, power, flight assists, and more. Set **Game Telemetry Actions** to **Yes**, next to **Game Telemetry** in the game. Your commands, Macro Pad buttons, and Sequences then use it wherever they can.

- **No key needed.** Commands for these actions work even with nothing bound, or bound only to your stick. The Commands page says so on each one.
- **Everything else presses its key**, as before. So do keys that stay down until you let go, and commands where you've set your own hold time.
- **You start every action.** NOVA asks the game only when you give a command, press a button, or run a Sequence.
- **The game can say no**, in a menu for example, or from the wrong seat. **Diagnostics** shows why.

The **Game actions** line in **Diagnostics › Game Link** shows whether it's working, and each command's line there says **game action** when the game did it. To always press keys, turn off **Use game actions** in **Settings › General**.

## Settings

Settings has eight pages. Each setting has its name on the left and its switch or box on the right, and rows with **›** open a page of their own. Type in **Search settings** at the top left to find any setting by name. **Reset This Page** at the bottom puts the page you're on back to how NOVA starts out. Every change saves as you make it, so there's no Save button: **Close** (or Esc) just closes. If something needs fixing first, like the same key set for two hotkeys, Settings shows it, and that one change isn't saved until it's fixed.

### General

- **Keep running in system tray when closed** keeps NOVA listening in the tray when you close the window. **Start with Windows** starts it when you log in.
- **Automatic updates** looks for a new version when NOVA starts; **Check Now** looks straight away, and turns into **Update** when there is one. **Show what's new** shows the changes after an update.
- **Star Citizen:** **Game folders** is where you add your LIVE folder (the one with Data.p4k), plus PTU if you play it. **Active install** is the one your keybinds are read from. They refresh on their own when you change them in the game, or click **Refresh Binds**. **Use Telemetry** lets NOVA receive telemetry from the game, which improves features like Mining Signatures and UEX Lookup (see **Game Link**).
- **Hotkeys:** an **Abort Hotkey** stops a running sequence or long hold straight away and lets go of its keys. If the key is also push-to-talk, a Mute key, or bound to something in Star Citizen, a warning says so as soon as you add it. **Mute keys** switch voice commands off until you press one again; add as many as you like.
- **Open folder** opens your command sets, settings, or logs.

### Voice

Here you choose how you talk to NOVA and how closely it listens. Under **How You Talk**, pick one of three ways. You can switch whenever you like, and your commands work the same way in all three. A group the way you picked doesn't use folds down to a one-line box saying so; click it to open it and look.

- **Push-to-Talk:** hold your push-to-talk key while you say a command, and let go when you're done. NOVA only listens while the key is down, so nothing else you say can set off a command.
- **Open Mic:** NOVA listens the whole time and runs a command the moment it hears one. There's no key to press and nothing to say first. Because it's always listening, it only acts on very close matches.
- **Voice Activated:** start each command with a wake phrase like “NOVA”. NOVA ignores everything that doesn't start with it, so you can chat freely. Your push-to-talk key still works too, for commands on demand.

**Push-to-Talk** (with Push-to-Talk and Voice Activated):

- **Push-to-talk keys:** the keys or buttons you hold while speaking. You can add more than one.
- **Push-to-talk style:** hold the key while you talk, or press once to start and again to stop.
- **Stop on silence:** ends listening on its own once you've been quiet for the time you pick.
- **Discord:** if you play with friends on Discord, give Discord's **Push to Mute** the same key so your voice commands don't go out to everyone in your channel. In Discord, open **User Settings** and go to **System › Custom Keybinds**, choose **Push to Mute** and press your push-to-talk key. This only matters when Discord is set to Voice Activity.

**Open Mic** (with Open Mic and Voice Activated): NOVA listens whenever it's running, and your Mute key pauses it. It stays quiet unless a command actually runs.

- **Wake phrases** (Voice Activated): the words that come before a command, like “NOVA”. You can add several, and any of them works. Say “NOVA, landing gear” in one go, or say “NOVA”, wait for the tone, then say the command.
- **Listen after wake phrase:** if it doesn't catch the command, say it again within this time (6 seconds to start with) without the wake phrase. You get three tries before it goes back to waiting for the wake phrase.
- **Push-to-talk skips wake phrase:** hold your push-to-talk key while you say a command and it runs when you let go, no wake phrase needed. Or tap it once, wait for the tone, and the next thing you say is taken as a command. **Skip key** is your push-to-talk key to start with. Click **Change** to pick another; NOVA asks whether it should be a separate key just for Voice Activated or your new push-to-talk key everywhere.
- **Record open mic inputs in Diagnostics** lists everything it picks up on the Diagnostics page, not only the commands it runs. Under **Keep recording**, **This Session Only** turns it off the next time NOVA starts; **Always** leaves it on. The list itself is never saved: it empties when you close NOVA.

**Recognition:**

- **Speech model:** **Light** is the fastest and accurate enough for short phrases. **Standard** is a little more accurate and a little slower. **Accurate** is the slowest and works best on a strong CPU. **Speed Test** shows how quickly your PC handles it.
- **Match strictness:** how close a match needs to be. **Strict** asks you to repeat yourself more often but almost never runs the wrong command. **Loose**, the default, forgives small slips, with a slightly higher chance of picking the wrong command.
- **Filler words** are skipped, so "uh, landing gear please" still works.

**Abort:** the **Abort Hotkey** is set on the Hotkeys page; the link takes you there. As a backup, **Voice abort** lets you say “cancel”, “abort”, or “abort sequence” to do the same. Under **Abort phrases** you can swap these for your own, like “belay that” or “scrub”. It works with all three ways of talking and is on to start with. If one of your own commands or sequences uses the same phrase, yours runs instead.

### Sound

- **Microphone:** the one NOVA listens to. The meter under it shows the level while you talk.
- **Audio Output:** where NOVA's voice and sounds play.
- **Reply voice:** the voice that answers you. **Play** plays a random line from it. Hover over a voice in the list to read what it sounds like.
- **Volume**, and **Miss volume** for the "didn't catch that" and "no keybind" lines, so a miss can stand out. Miss volume follows Volume until you move it.
- **When to Speak:** one switch per moment: when a command is recognized, when a sequence or hold is aborted, when a command isn't understood, and when a command has no keybind.

#### Callouts

Every character voice watches your ship and speaks up as you play, each in their own way. Callouts are experimental. Choose a character under **Reply voice**, then open **Callouts (Experimental)** on the Sound page to hear one. With the beeps, or a voice you made yourself, nothing speaks up. Callouts also need **Game Telemetry** on in the game (see [Game Link](#game-link)). Each one has its own switch. Click **›** beside a callout for a switch for every notification in it, a **Play** button to hear each one, and its timing:

| Callout | When it speaks |
| --- | --- |
| Quantum travel | As you leave, how long the trip is, up to 15 minutes. Then when you arrive. Trips under 90 seconds are silent. Calls at 5, 3, and 1 minutes left are off to start with |
| Landing | Once you've been down for about three seconds, and not again within 90 seconds of the last one. The line fits the place: a station or city, or out on a planet or moon. At a station or city you also hear if the hull is damaged or either fuel is under half, unless you have a CrimeStat there |
| Shields | The first hit of a fight, and when they're down |
| Hull damage | The first hit, then at 75%, 50%, and 25% |
| Target lock | When someone targets your ship. Once, until you've been clear for 30 seconds, and not when you're already being hit |
| Missile lock | When someone has a missile lock on you, before they fire |
| Incoming missile | When a missile is on its way to you, and again until it's gone |
| Falling | When you leave your seat in gravity without landing, when you're dropping too fast to slow down comfortably, and when you're about to hit the ground. NOVA watches how hard your ship brakes, so a heavy ship is warned earlier. Coming in to a hangar, it only speaks up when you're about to crash |
| Altitude | As you come down through 1 kilometer, 500 meters, and 100 meters. A call at 300 meters is off to start with. The game only sees the real ground from about 350 to 500 meters up. Higher than that it goes by sea level, so over high ground the 1 kilometer call comes late or not at all. Silent as you come in to a hangar |
| Gravity | When you enter a planet or moon's gravity, and when you fly out of it. Leaving by quantum travel is silent |
| Armistice zones | When you fly into one, and when you've flown well clear of it. Flying into your hangar doesn't count |
| Landing gear | When you come within 50 meters of the ground, slowly, with the gear up. Once, after at least a minute well clear of the ground, so flying low doesn't set it off |
| Doors | When you fly off with a door open, and when you leave a landed ship without locking it, away from stations and cities |
| Ship trouble | When the warning light for power, cooling, or the thrusters turns red and stays on |
| Countermeasures | When a quarter of your decoys or noise is left, and when they're gone |
| Contract progress | When an objective of the contract you're tracking is done. Calls at 10 and 2 minutes left are off to start with, because contracts don't run out in the game |
| Low fuel | Hydrogen and quantum fuel, at 25% and 10% |
| Low food and water | At 25% and 10% |
| Oxygen dropping | As soon as it falls, then every few seconds until it holds steady |
| Helmet off | Every time you take the controls of a ship with your helmet off, right after any greeting. Each time you leave your seat with it off, except in a hangar at a station or city. And anywhere you can't breathe without it. NOVA finds your helmet in the game's log, and stays quiet if it isn't sure |
| Extreme conditions | When you've stepped out into dangerous heat, cold, or radiation, at most every 15 minutes for each |
| CrimeStat | When it goes up, and when it's cleared |
| Greetings | When you take the controls of a ship, by the time of day on your PC, and after you die. It leaves you alone if you were in a ship within the last 15 minutes |

When you've just used a voice command for your landing gear or doors, the callouts about them keep quiet, so you only hear one reply. Warnings of danger always speak.

**Minimum time before repeating** sets how long a callout waits before it says the same thing again. The line under it says what the wait is counted from: for **Shields**, for example, it's how long you go without a hit. **Minimum travel time**, under **Quantum travel**, sets the shortest trip it speaks about. The times in the table are the ones NOVA starts with. **Reset This Page** puts back only the callout you have open.

**Stepping out in space:** 0.000 atmosphere on your HUD doesn't mean zero gravity. Gravity near the edge is too weak to notice at first, and it still pulls you down. **Falling** warns you there too. It doesn't watch for mountains ahead of you, only for how fast you're dropping.

Say **"status report"** to hear what needs attention, like "Shields: Down. Hydrogen: Low.", and see it on the overlay with the numbers. Parts that are fine aren't mentioned. It works with any reply voice, though only characters say it out loud. **Status Report** is also a button for the NOVA action on a macro pad.

Each character also has an answer of their own when you say "undock" while docked. The command still runs.

Danger cuts in on anything else that's playing. The rest wait until you've finished talking. When damage comes fast, you hear the worst of it: losing your shields skips "shields are holding", and hull at 25% cuts off anything milder.

#### Custom Voices

You can make a voice from your own recordings, or any sound clips you like. On the Sound page, click **Make a Voice** next to **Custom Voices**. Give it a name, then add sounds to any of the moments it can speak:

| Moment | When it plays | Left empty |
| --- | --- | --- |
| Command Recognized | NOVA understood you and ran the command, like "Copy that" | Silent |
| Didn't Catch That | It couldn't make out what you said, like "Say again?" | Silent |
| No Keybind | It understood you, but the action has no key or button bound in Star Citizen | Didn't Catch That plays instead |
| Sequence Aborted | You pressed your Abort key or said "abort" to stop a sequence | Silent |

Every moment is optional, so a voice can be as small as one sound. **Add Sounds** takes as many files as you like at once, or drop files straight onto a moment. Add several to one moment and a different one plays each time.

Each sound gets a line with what it says. NOVA fills it in from the file name ("copy_that.mp3" says "Copy that"). Change it to whatever the clip really says. Those words show in captions and in the Command Editor's **Reply** list. Press ▷ to hear a line, or the trash can to remove it.

WAV, MP3, OGG, and FLAC files all work. (Recorded on a phone as M4A? Save it as MP3 first.) Short clips of a second or two are best, and anything over eight seconds is cut short. When you save, your voice becomes the **Reply voice**, and it's in the Command Editor's **Reply** list too, so one command can answer in a different voice from the rest. To change one later, pick it under **Reply voice** and click **Edit Voice**: you can add, rename, or remove lines there, or delete the voice.

Your voices live in the `voices` folder next to your settings, in the same layout as the voices that come with the app.

### Commands

How keys are pressed when a command or sequence runs.

- **Only execute commands while game is in focus** keeps keys from being pressed unless Star Citizen is the active window. Leave it on so a misheard command never types into another window.
- **Tap length** is how long a quick key press lasts. Raise it a little if the game sometimes misses a tap.
- **Allow concurrent commands:** on to start with. Start a command while a sequence is still running, or start a second sequence, and they run side by side, up to three at once. The same command or sequence never runs twice at once. When two of them need the same key at the same moment, like tapping a key the other is holding, or pressing a key while the other holds Alt, the game may not do what you meant. NOVA waits up to three seconds for the key to be free, then presses it anyway. Turn this off to have each one wait for the last to finish. **Abort** stops all of them.
- **Chain commands:** off to start with. Turn it on to say two or three commands in one go with a joining word between them, like "gear down and lights on", and each one runs in turn. The joining word is "and" to start with; type your own in the box. Use it with care: a misheard word can fire a command you didn't mean. If a whole phrase matches one of your commands better, like "decoys and flares", that command runs instead, and risky commands never run this way.
- **Confirm risky commands:** the commands on the list (Self Destruct and Eject to start with) only run when you say the **Confirmation phrase** right after them, in the same breath: "Eject, confirm". Said on its own, the command doesn't run: you hear the miss sound and the overlay shows **Confirmation phrase required**. "Confirm" is the phrase to start with; type your own. Click **Edit** to change the list.

**Timings** are the starting times for anything you haven't set by hand:

- **Hold time:** how long held keys stay down. It starts at the game's own time, which is 350 ms for most holds. Holds never go shorter than the game needs, whatever you pick here. Left at the default, keep-holding actions such as throttle hold for one second.
- **Wait step length:** the length of a new **Wait** step in a sequence.
- **Pause after a tap** and **Pause after a hold:** the pause after each action in a sequence before the next step starts.

Shorter pauses run faster, but can fail when the game is busy.

When an action has both a keyboard and a mouse bind, NOVA uses the keyboard one. You can pick a different bind for any single command in the Command Editor.

### Overlay

The **Command Overlay** is a small box over the game showing what you said and whether it worked. Turn it on in **Settings › Overlays**.

- It appears the moment you hold push-to-talk, with a live microphone level so you can see it hearing you. The words show up as you talk, updated about twice a second. Turn that off with **Show words as you talk**. The command itself always comes from everything you said once you let go.
- Then it shows the result like a notification: a headline, with what was heard underneath. **✓** in green means the command ran, and the headline is the command. **?** in amber means it didn't catch what you said; underneath, it shows the closest command and how close it got. **!** in red means it heard you but couldn't run it, for example because the action has no keybind.
- Your assistant's name sits above each reply. Call it whatever you like in **Assistant name**, or leave that empty for no name.
- **Header size** and **Body size** set the two text sizes.
- It stays up for as long as you choose (four seconds to start with), then fades out in under a second.
- Clicks go straight through it to the game, and it never takes focus, so your keys keep reaching Star Citizen.

To move it, open **Command Overlay** in **Settings › Overlays** and click **Arrange** next to **Where it sits**. Drag the box to move it, and drag any edge or corner to resize it. The toolbar underneath sets the header and body text sizes, text color, background strength, and how long it stays up. Press **Done** or Esc to save.

**Large and Clear** sets big text, a solid background, and a longer stay in one click.

**Custom Messages** are the lines your sequences show with **Message** steps. They show on the Command Overlay, even with it turned off, or pick **Custom Messages** for a step to use a second box with its own place, size, header and body text sizes, background, and stay time. Open **Custom Messages** in **Settings › Overlays** and click **Arrange** to set it up. Settings opens again when you press **Done**. On the main overlay, a message stays up its full time, even when the sequence finishes first.

**Mining Signatures** is the third box: what a mining scan means (see **Reading the Screen**, below). Its switch is in the list on **Settings › Overlays**; open it for **Arrange**.

**Location** shows where you are in the bottom left, with no background: the place, the planet, moon, or system it's in, and the stardate with the time on your PC, like *Stardate 2956.12.28 · 17:30*. It sits the same distance from the corner on every screen size. It fades in when you arrive somewhere with a name, when you load into the game, and when you wake up after dying, then fades away. Nothing shows in deep space or during quantum travel. It needs **Game Telemetry** set to **Yes** in the game (see **Game Link**). In **Settings › Overlays**, click **Arrange** to move it and set its text sizes, color, strength, and how long it stays, or open **Location** to turn off the stardate.

Star Citizen needs to be in Borderless or Windowed mode for the overlay to show on top. In exclusive Fullscreen the game hides it.

### Reading the Screen

NOVA reads Star Citizen's text on screen (optical character recognition, or OCR). It tells you what a mining scan found, and lets a sequence click a button by its text with **Click Text** or wait for text with **Wait for Text**, which **Record** can make from your clicks (see **Sequences**). There's nothing to turn on: it's ready whenever something needs it. It only reads while Star Citizen is the active window, and the game needs to be in Borderless or Windowed mode.

- **Mining Signatures** (on to start with, in **Settings › Overlays**) reads the signature value a scan shows, like 6,340, and shows what it means on a third overlay, **Mining Signatures**: *Quantainium × 2*, which is two Quantainium rocks. It only reads scans while your ship is in scanning mode. With **Game Link**, the game says when you are. Without it, NOVA watches for **SCN** under **SCM** or **NAV** on the HUD, left of the crosshair. On foot or in another mode, it ignores numbers on screen. If the label can't be read for a while, like against a bright sky, the scan angle under the fan-shaped icon (90°, 45°, 22°, 11°, 5°, or 2°) keeps scanning mode on while it stays in the same spot, even when you change the angle. The angle alone never turns scanning mode on. It stays up while the scan is on screen and fades 2 seconds after. Open **Mining Signatures** and click **Arrange** to place it and set its header and body text sizes and background.

Gem deposits show as **ROC Mineable** or **FPS Mineable**, since every gem of a kind gives the same signature. A few round values, like 12,000, fit more than one thing, so each one is listed with **or** between them.

### Macro Pad

Put your keybinds, Sequences, and NOVA's own controls on macro pad buttons. NOVA has plug-ins for two: **Elgato Stream Deck** and **VSD Stream Dock**. Use either one, or both. This works with NOVA on Windows.

1. Open **Settings › Macro Pad** (or **Macro Pad…** in the menu) and click **Install Plug-in** under your macro pad. Its app installs it; Stream Deck asks first, so click **Install**. This also turns on **Allow Macro Pad buttons**.
2. In the macro pad's app (Stream Deck, or VSD Craft for Stream Dock), find **NOVA** in the actions list. Drag **Keybinds**, **Sequences**, **Overlays**, **Live Status**, or **NOVA** onto a key.
3. Pick what the key does in the panel under it:
   - **Search**: type part of a name, like "gear" or "shields", and pick it from the list with the mouse, or with the arrow keys and Enter.
   - **Keybinds**: or choose **Categorized** or **In-Game** (the same two views as the Commands page), then a category and a keybind. The line under it shows the key it presses.
   - **Sequences**: or choose a Sequence. They're listed under the same folders as the Sequences page.
   - **Overlays**: choose what the button does to your overlays: open or close the Contract Board, show or hide it, next stop, open or close UEX Lookup, show or hide notes with one button, edit, show or hide notes, Overlay Focus, hide or show all overlays, or switch to one of your saved overlay layouts.
   - **Live Status**: choose a reading, and the key shows it as it changes: quantum time left and where you're headed, shields, hull, hydrogen or quantum fuel, decoys, noise, gravity, oxygen, food, water, or the time left on your tracked contract. **Gravity** shows whether you'd fall if you stepped out, and **Unsure** when the game doesn't say enough. These need NOVA open and **Game Telemetry** on in the game, and show a dash when there's nothing to read. Pressing one does nothing.
   - **NOVA**: mute or unmute, show NOVA, open Settings, or open a page.
   - A button does the same as saying it. Overlays and NOVA buttons need NOVA open.
   - Button presses don't show on the Command Overlay. To see them there, turn on **Show presses on the Command Overlay** in Settings › Macro Pad.
   - **Name on key** puts the name on the button. Turn it off for a bigger symbol with no name, or to use your own title.
   - **Name** puts your own words on the button in place of its usual name, in the same style, up to 40 characters. Leave it empty for the usual name.
   - **Text size** makes the names bigger or smaller on every key, from 75% to 200%. The symbol shrinks to make room. Turn on **Only this key** to give one key its own size.

Keybind buttons show a symbol for what they do (most are the game's own) with a short name under it, like *Gear* or *Boost*, and a small badge for how: toggle, hold, up or down, next or previous. On and off keybinds have a light in the corner: lit for on, empty for off. Sequence buttons show the Sequence's name.

A button presses a keybind the same way its voice command does, with the same key and hold time, and a Sequence runs just as if you'd said it, without the spoken reply. **Only execute commands while game is in focus** still applies, and Abort stops a Sequence started from a button. The Diagnostics page lists button presses as *(Macro Pad)*.

The buttons work even while NOVA is closed. The plug-in starts a quiet copy of it in the background, with no window, voice, or tray icon, that only presses keys and runs Sequences. It reads the same command set and keybinds, takes a few seconds to start the first time, and closes on its own when you open NOVA or close the macro pad's app. The panel says **Connected, app closed** while it's in use. Voice commands and the overlays still need NOVA open.

While a Sequence is turned off, or Macro Pad buttons are turned off in Settings, the button's symbol turns gray, and pressing it shows a warning. The panel says why. Renaming a Sequence or changing a keybind in the game updates the button on its own.

If **Install Plug-in** doesn't work, click **Show Plug-in Files** under **Install It Yourself**. The **Macro Pad Plug-ins** folder beside NOVA has one file for each: **NOVA for Elgato Stream Deck** and **NOVA for VSD Stream Dock**. Double-click yours. If NOVA still doesn't appear, quit the macro pad's app from the system tray and open it again. When NOVA updates, the page offers **Update Plug-in**.

### Head Tracking

Turn your head and your character's head turns. NOVA does this with an ordinary webcam: it finds your face in the camera's picture, works out which way your head points, and tells Star Citizen the way a TrackIR would. It replaces running AITrack and opentrack together.

**Setting it up.** Open **Settings › Head Tracking** and click **Set Up**. It takes about two minutes:

1. **Your Camera.** You should see yourself with a mask drawn over your face. The first time, click **Download** to fetch two model files (20 MB).
2. **Find Your Center.** Sit the way you play, look at the middle of the screen and click **Measure**.
3. **Look Around.** Turn your head as far as is comfortable each way while you can still read the screen. Each side is measured by itself, so a camera off to one side still gives an even view.
4. **Your Habits** (optional). Say a command, then lift a cup to your mouth. NOVA learns to tell the two apart on your camera, and holds the view while your mouth is covered.
5. **In Star Citizen.** A list of the game's own head tracking options with a suggested value for each, beside what you have now. Untick any you'd like to keep, then click **Apply Settings**. Each one the game has shows a green check and **(already set)**. NOVA only changes them while the game is closed, keeps a copy of your options first, and **Restore My Settings** brings it back. Two are needed for head tracking to work at all: the source set to **TrackIR**, and **FOIP** off.
6. **Try It.** A head on the right turns the way your view will. Move the sliders until it feels right, then click **Turn On Head Tracking**.

Then restart Star Citizen. The game looks for head tracking only when it starts.

**While you play.** The camera is on only while Star Citizen is running. Recenter with the game's own recenter key or button: NOVA watches for it and recenters too. The game also has its own keys to switch head tracking on and off and to hold it; add a voice command for each with **Suggest a Keybind** if you like.

- **A hand or a cup over your mouth** holds the view where it is until it's gone. Turning your head ends the hold straight away.
- **Looking away for a moment** holds the view. After three seconds with no face, the view eases back to center and the Command Overlay says so.
- **Sitting still** rests the tracker, so it uses very little of your PC until you move.
- **As you play**, NOVA adjusts steadiness to the light and widens a range you keep turning past. **Keep my settings as they are** stops that.

**The sliders.** **Look left and right**, **Look up** and **Look down** set how far the view moves for the same head movement. **Head tilt (roll)** tips the view when you tilt your head. All the way left, the horizon stays level. **Lean to zoom** brings the view closer when you lean toward the screen. It's off all the way left, and best left off unless you want that effect. To use it, turn it up, then set **Use Position Offsets in Cockpits** to **Yes** in the game's **Options › Comms, FOIP, VR & Head Tracking**. **Smoothing** trades a little speed for a steadier view. **Deadzone** is how far your head can move before the view does.

**Getting the best from your camera.** Light on your face matters more than the camera: a lamp behind the monitor helps, and a bright window behind you hurts. A camera centered above or below the screen tracks best. Many webcams slow to 15 pictures a second in a dim room, which makes the view feel late. **Low-light boost** lifts a dark picture, but it can't add detail the camera never captured. A webcam trails a fast head turn slightly; infrared trackers don't.

**opentrack and AITrack.** Close them while NOVA's head tracking is on. They use the same connection to the game, and the page warns you when opentrack is running. **Remove** on the page puts the game's TrackIR setting back to what it was before NOVA.

**On Linux** head tracking is Experimental and hasn't been tried with the game yet. Start Star Citizen first, then turn head tracking on, then restart the game once. NOVA runs a small helper inside the game's Wine prefix while the game is running.

### Accessibility

Ways to make NOVA easier to see, hear, speak to, and use. None of it changes how commands reach the game. The page is in the order below, starting with **Seeing**.

**Speaking**

- **Push-to-talk style** (press once to talk) and **Stop on silence** are on the **Voice** page.
- **Patient listening** waits longer for you to finish, keeps listening a moment after you let go, and accepts a looser match. That makes a wrong command a little more likely, so it pairs well with **Confirm risky commands** in **Settings › Commands**.
- **Ignore repeats and false starts.** "Gear, gear down" or "la- landing gear" still count.
- **Voice control** lets you work NOVA itself by voice, such as switching between pages or bringing the window back up. The phrases are: "repeat that" or "do that again", "mute voice commands", "open commands", "open sequences", "open diagnostics", "open settings", and "show void command".
- "Release" and "let go" always work while a command is set to keep holding.

**Seeing**

- **Interface scale** makes everything bigger. It takes effect after a restart, and **Restart Now** does that for you.
- **Text size** makes just the text bigger, straight away.
- **High contrast** uses black, white, and bright colors. **Match Windows** follows your Windows contrast theme.
- **Reduce motion** keeps the splash still and stops the overlay from pulsing and fading. **Match Windows** follows Windows' animation setting.
- **Bigger buttons**, a **bold focus outline** for keyboard use, and **status symbols** (✓ ⚠ ✕) so you never have to tell green from red.
- **Color vision** swaps the colors for ran, missed, and couldn't run: **Red–green** uses blue, amber, and magenta, and **Blue–yellow** uses teal, pink, and red. They change everywhere, the overlays included.

**Hearing**

- **Visual only** turns every sound off and turns the overlay and captions on.
- **Captions** write out what the voice says, under the result on the overlay.

**Reading**

- **Simple mode** hides the mapping picker, key choice, and hold and wait times. Everything keeps working with your defaults.
- **Tooltips** can appear sooner or later, and can stay open until the mouse moves away.
- Screen readers like Narrator and NVDA can read every button, including the small symbol-only ones.

## Command Sets

Your commands are saved in a command set, a small file in your Documents folder under *NOVA*. You can keep several, such as one for mining and one for combat, and switch between them from the menu under the logo.

- **New Command Set** starts a fresh one.
- **Open Command Set** switches to another set, including one a friend sent you.
- **Save As** saves your current set under a new name and keeps working in the copy.
- **Export a Copy** saves a copy somewhere else, such as your desktop, without switching to it.

Changes are saved as you go, so there's no need to press Save unless you want to be sure. Made a mistake? **Undo** and **Redo** in the menu under the logo step back and forward through your changes to commands and sequences, even a deleted sequence. Opening another set starts the history over.

## Keyboard Shortcuts

| Shortcut | What it does |
| --- | --- |
| Ctrl+K | Quick Search: jump to any action, phrase, sequence, or setting |
| F1 | Open this guide |
| F5 | Refresh your keybinds from Star Citizen |
| Ctrl+N | New command set |
| Ctrl+O | Open a command set |
| Ctrl+Z | Undo |
| Ctrl+Y or Ctrl+Shift+Z | Redo |
| Ctrl+S | Save |
| Ctrl+Shift+S | Save As |
| Ctrl+1 / Ctrl+2 / Ctrl+3 | Commands / Sequences / Diagnostics |
| Ctrl+4 or Ctrl+, | Settings |
| Alt+Up / Alt+Down | Move the selected sequence step |
| Ctrl+D / Delete | Duplicate or remove the selected sequence step |
| Alt+Left / Alt+Right | Move the selected filter chip |
| Up / Down on the dots under a list | Make the list taller or shorter |
| Ctrl+Q | Quit |

## Troubleshooting

**Nothing happens when I speak.** Check the microphone level on the Diagnostics page while you talk. If the bar barely moves, pick a different microphone in Settings › Sound. Keep holding push-to-talk until you've finished the phrase.

**It hears me but picks the wrong command.** Look at the Phrase Coach on the Diagnostics page. Usually two phrases sound too alike, and rewording one of them fixes it.

**A command is recognized but nothing happens in the game.** Check the action has a keyboard or mouse bind in Star Citizen, then press **Refresh Binds**. If its line on the Diagnostics page says **game action**, turn off **Use game actions** in Settings › General to press the key instead. If it's only bound to your stick, add a keyboard combo such as Left Alt + Left Shift + a letter. If **Only execute commands while game is in focus** is on, the game needs to be in front.

**Hold actions act like a tap.** The hold time may be too short for that action. Raise it in the command editor or the sequence step.

**On Linux, it says it can't read or press keys.** Do the steps in *Linux Setup* below, then log out and back in.

**A macro pad button shows a warning.** Click the button in the macro pad's app to see why in the panel under it. Usually NOVA isn't running, **Allow Macro Pad buttons** is off in Settings › Macro Pad, or the Sequence is turned off.

**Mining Signatures never shows up.** Check that **Mining Signatures** is on in Settings › Overlays and that the game is in Borderless or Windowed mode. It only reads while Star Citizen is the active window and your ship is in scanning mode, with **SCN** showing under **SCM** or **NAV** left of the crosshair. It only shows values that match a real scan. A new value shows once it's been read twice in the same place, about a third of a second apart, and only a number on its own counts: not one inside a name like AX-4000-RT, or one in a column of numbers, like ammo counts. Still nothing? Go into scanning mode, scan a rock, then open **Diagnostics › Game Link**. The **Mining Signatures** line says what went wrong, or the last value it read and when.

**Head tracking does nothing in the game.** Restart Star Citizen after turning it on: the game only looks at startup. In the game's options, set the head tracking source to **TrackIR** and turn **FOIP** off. Close opentrack if it's running. The Status line in **Settings › Head Tracking** says whether the game is reading it.

**The view shakes or drifts.** Add light on your face first. Then raise **Smoothing** or **Deadzone** in Settings › Head Tracking, and press your recenter key while looking at the middle of the screen.

**Head tracking says the camera is in use.** Another app has the camera: a video call, OBS, or the game's own FOIP. Close it, then click **Show Camera** to try again.

**Commands feel slow.** Try the Light speech model in Settings › Voice, and run the Speed Test to compare.

## Linux Setup

On Linux, NOVA needs permission to see your push-to-talk key and to press keys for you. Do this once, in a terminal:

1. `sudo usermod -aG input $USER`
2. `echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/60-nova.rules`
3. `sudo udevadm control --reload-rules && sudo udevadm trigger`
4. Log out and back in.

Your game folder is the LIVE folder inside your Wine prefix, usually `~/Games/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE`.

On Wayland desktops, NOVA can't tell which window is in front, so **Only execute commands while game is in focus** is turned off. On GNOME, the tray icon needs the *AppIndicator and KStatusNotifierItem Support* extension; without it, closing the window quits the app.

## Privacy

The full privacy policy is in the menu under the logo: **Privacy Policy**.

Game Link reads what Star Citizen reports about your character and ship through the game's own telemetry service, only on your PC. It keeps only the latest report, in memory, and never sends it anywhere. The **Flight Log** is the exception: it keeps a short record of each session in `%APPDATA%\NOVA\flight_log`, on your PC only, with your ships, places, landings, deaths, quantum trips, contracts, and aUEC balance, but never your name. Turn it off with **Flight Log** in **Settings › General**, and delete that folder to clear it. With **Use game actions** on, it also asks the game to do what you tell NOVA to do. Turning off **Game Telemetry** in the game stops it.

NOVA listens only while you hold push-to-talk, or all the time if you pick Open Mic or Voice Activated. Audio is checked in memory and thrown away straight after. Nothing you say is recorded or sent anywhere, and the text it hears is only saved where you put it, like a note you dictate. NOVA goes online to check for updates, which you can turn off in Settings › General, and, while UEX Lookup is on, to ask UEX for prices while UEX Lookup is open or when you ask for one, and for the distances between your Contract Board stops. A request names only the commodity, item, or vehicle, or the places your contracts go to.

With **Head Tracking** on, NOVA uses your camera while Star Citizen is running, and while you have the camera picture open in Settings. Pictures are read in memory to find which way your head points, then thrown away. They are never saved or sent. Only three angles reach the game.

With **Allow Macro Pad buttons** on, NOVA listens for the macro pad plug-ins on this PC only. Other computers can't reach it, and the plug-in proves who it is with a code that changes every time NOVA starts and is kept in your Windows profile, where other accounts on the PC can't read it. Websites open in your browser can't use it.

While **Mining Signatures** is on, NOVA looks at the Star Citizen window while it's the active window. With Game Link, it looks only while the game says you're in scanning mode, a few times a second. Without it, it looks about once a second. Until your HUD shows scanning mode, it only reads the flight mode label left of the crosshair. It looks less often after a couple of minutes without a scan, and every 5 seconds in an armistice zone, where nothing can be mined; the game's log says when you enter and leave one. The Contract Board looks for an open contract page about every 2 seconds; turn that off with **Read Contract Pages**. Sequences' text steps look only while they run. Each picture is read in memory and thrown away straight after. Pictures are never saved or sent anywhere, and it never looks at other windows or while the game isn't in front.
