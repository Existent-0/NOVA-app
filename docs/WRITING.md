# NOVA Writing Standards

How every word in the app, the guide and the release notes should read. Read this before
writing or changing any text someone will see. It sits beside `docs/DESIGN.md`, which covers
how things look.

The app already sounds the way it should in most places. Copy that voice:

> Leave this on so a misheard command never types into another window.

> Stops a running sequence or hold straight away and lets go of any keys it's holding.

> How long a result stays on screen before it fades

## 1. The voice

- **A crewmate who knows the ship.** Plain, calm, a little warm. Never a salesperson, a
  manual or a chatbot.
- **Say what happens.** "Saves your settings and restarts NOVA." Not how it's built,
  not why it's great.
- **Short.** One sentence where one will do; two at most for a setting. If it needs a third,
  it belongs in the guide.
- **Concrete.** Use a real example from the game: "landing gear", "Reload missiles",
  "Engines Set to Max (Hold)". An example beats an explanation.
- **Second person, active.** "You can change any step later." NOVA is "NOVA"
  or "it", never "we" and never "I".

## 2. Never write

| Don't | Do |
| --- | --- |
| "Seamlessly", "effortlessly", "powerful", "robust", "elevate", "unlock", "leverage" | Say what it does |
| "Simply…", "Just…", "Easily…" | Drop the word |
| "This feature allows you to…" / "Can be used to…" | Start with the verb: "Combines…" |
| "Please note that…", "It's important to…", "Keep in mind…" | State the fact |
| "Whether you're X or Y…" | Pick the case that matters |
| Rule of three for rhythm ("fast, simple and reliable") | Only list things that are really there |
| Em-dash asides — like this — in UI text | A comma, a full stop, or brackets |
| Exclamation marks, emoji in sentences | Neither (emoji only as message icons) |
| Repeating the label in its description ("Tap length: the length of a tap") | Say what changing it does |
| Explaining the obvious ("Click OK to save") | Leave it out |
| Hedging piles ("may possibly", "might potentially") | One honest "may", once |
| Internal names: thread, queue, arbiter, hook, regex, JSON | What the player sees: "waits", "runs", "listens" |
| Numbers the player can't use ("variance", "Levenshtein score") | Leave them out |

## 3. Shapes

- **Titles, buttons, tabs, menu items:** Title Case, a verb or a noun. "Add Sequence",
  "Set All Timings". Buttons and links never end in "…". Only a right-click or drop-down
  menu item that opens a window ends in "…", and text boxes may use it in their
  placeholder ("Add a command…").
- **Section and card titles:** a noun, Title Case. "Key Presses", "Overlapping Commands".
- **Setting names:** two to four words that say what the setting controls, so the name
  works without its hint. "Allow concurrent commands", not "Run at the same time" (what
  runs? at the same time as what?). If a name only makes sense after reading its hint,
  rename it.
- **Hints under a setting:** only when the name can't say it alone. Ten words at most, one
  line. No hint is better than one that repeats the name.
- **Descriptions under a title:** sentence case, one or two sentences, ends with a full stop.
  Says what it's for, not that it exists.
- **Tooltips:** a short phrase, no full stop unless it's two sentences. Says what clicking
  does: "Read your keybinds from Star Citizen again (F5)".
- **Check boxes:** say the "on" state as a short phrase. "Only press keys while Star Citizen
  is the active window". The box itself means "yes".
- **Warnings** (`warnText`): start with ⚠, say the risk in plain words, then what to do or
  what NOVA does about it. One warning per card.
- **Errors:** what went wrong, then the fix, in words the player can act on. "Run Void
  Command as administrator to match the game." Never a code or a stack trace.
- **Status and counts:** "2 of 6 picked", "Runs in about 1.5 s". Numbers as digits.
- **Oxford comma, always.** A list of three or more has a comma before its last "and" or
  "or": "weapons, engines, and shields", "WAV, MP3, OGG, or FLAC".
- **No phrase tacked on with a comma.** Join it with "and", or make it its own sentence.
  "Their steps are copied in and added in the order selected", not "Their steps are
  copied in, added in the order selected". Same for "54 lines, picked at random" (write
  "Plays one of its 54 lines at random").

### Step-by-step guides

Guides that walk someone through setup (the Stick Setup Guide, the Keybind Builder, the
user guide) follow the owner's own style from the Zoom library's explainers and
bluepapers:

- **Open with the purpose.** One sentence on what this does, then what you will have when
  you finish, and about how long it takes.
- **Before You Begin comes first.** Anything to download, install, or restart goes in a
  callout above step 1, so nobody restarts twice or finds a missing tool halfway through.
- **Numbered steps, one action each,** in the imperative: "Click **Apply**." Not "You'll
  want to apply your changes."
- **Bold the on-screen labels exactly as the tool shows them.** Menu paths use ›:
  **Tools › Swap Devices**.
- **Say what success looks like** under its own heading (It Worked When), and the most
  common way it goes wrong (If It Doesn't Work), with the fix.
- **Plain and direct.** Few contractions in the steps, no humor, no exclamation marks.
  Hedge only where the behavior really varies ("If it asks you to restart").
- **End by naming the next step,** with a button that goes there.
- **Long steps keep the check in view.** A status or Check Again button sits in a bar
  under the page, never at the bottom of a scrolling column.

## 4. Fixed words

- "Sequences", never "macros". "Commands" are phrases you say.
- "Push-to-talk", "Open Mic", "wake phrase", "Abort", "overlay", "keybind".
- "Star Citizen" or "the game". Not "SC" in the app.
- US spelling everywhere: "color", "center", "gray", "recognize", "canceled". (Search
  keywords may also list the British spelling, so either one finds the setting.) Voice
  pack lines are what the voice actually says and stay as recorded.
- No privacy reassurance outside the Privacy section of the guide.
- Never suggest F13–F24. Push-to-talk starts on Caps Lock.
- Never mention GPU, local text-to-speech engines, or the hidden timing variance.
- Never anyone's personal details. The only personal link is the Ko-fi link.
- Wording the owner wrote stays exactly as written, even where it breaks a rule here.

Names for the December features:

- **Keybind Builder** (the guided flow), **Suggest a Keybind**, **Bind Unbound Actions**.
- **Setup** (Keyboard & Mouse, HOTAS, HOSAS, HOSAM, HOTAM, Gamepad), always with a plain
  explanation the first time it appears on a page.
- **Situation** (Ship Flight, On Foot...), **Purpose** (Hands, Voice & Macro Pad),
  **layer** (a set of modifier keys).
- **Contract Board**, **Contract Strip**, **Read Contract**, **Notes**, **Price Check**,
  **Overlay Focus**, **Hide All**, **Arrange All**, **layout** (overlays).
- **Keybind Backups**, **Restore**, **Save as Layout File**.

## 5. Before you commit text

Read it out loud as if you were telling a friend in voice chat. Then:

1. Can a word go? Take it out.
2. Does it say what happens, in the player's words?
3. Would the player know what to do next?
4. Does it match the words already on screen around it?
5. Does anything in section 2 appear? Rewrite it.
6. A button or menu item: read it cold, with nothing else on screen. Would a player know exactly what clicking it does, and to what? "Press a New One" fails; "Swap With Flight Ready" and "Use the Game Default (Stick 2: Button 1)" pass. An item that does what clicking something else already does shouldn't be there at all.
