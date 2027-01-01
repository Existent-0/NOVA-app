# NOVA Design Specification

The rules every screen follows. Read this before adding or changing anything you can see.
The measurable parts are checked by `tests/test_design.py`; the rest is checked by eye in a
screenshot sweep (section 10) before a change is committed.

## 1. Color

All colors come from the theme palette (`themes/nova/theme.json`) or the shades derived
from it (`derived_colors` in `dudecmd/ui/theme.py`). Never write a hex color into a widget
or the stylesheet unless it's one of the few fixed ones listed here (white selected text,
the delete button's dark reds).

Colors with their own rules, outside the palette:

- **The black hole art** (the icon, the splash, the Macro Pad pictures) has its own colors,
  in `ui/icon.py`, `ui/splash.py`, and `streamdeck/keyart.py`.
- **Colors a player picks** (Custom Message colors, the overlay text color) are theirs.
- **High Contrast and Color Vision** have their own palettes in `ui/access.py`. Every role
  in the palette needs a value in `HIGH_CONTRAST` too.

| Role | Used for |
| --- | --- |
| `background` | Window and dialog backgrounds |
| `surface` | Panels, cards, lists |
| `raised` | Buttons, text boxes, drop-downs; a hovered row |
| `border` | Edges of panels and buttons |
| `field_border` | Edges of text boxes, number boxes and drop-downs |
| `hairline` | Dividers inside a panel only, never the edge of a control |
| `accent` | Primary buttons, focus edge, ticks |
| `accent_deep` | Selected text background, pressed buttons |
| `accent_light` | Section headings, links |
| `accent_tint` | A selected row or chip (with `text` on it) |
| `text` | Body text |
| `muted` | Explanations, captions, placeholders, disabled text |
| `faint` | Decoration only (never text someone needs to read) |
| `success` / `warning` / `error` | Status: ran, didn't catch it, couldn't run |
| `danger_text` | The text on a delete or remove button |
| `info` | Information that isn't a status, like mining's Rare |
| `accent_hover` | A primary button under the mouse (derived) |
| `warning_wash` | Behind a warning card (derived) |

## 2. Contrast (WCAG 2.1 AA, and a bit more)

| What | Minimum |
| --- | --- |
| Body text, captions, placeholder and muted text on its background | 4.5:1 |
| Text on a colored button (primary, danger) | 4.5:1 |
| Selected text (white on `accent_deep`) | 7:1 |
| The edge of a text box, number box or drop-down against the page **and** its own fill | 3:1 against the page |
| Disabled text | 4.5:1 is still the aim; never gray text on a colored fill |

These hold in the normal theme **and** in High Contrast (`HIGH_CONTRAST` in
`dudecmd/ui/access.py`).

## 3. Controls and their states

Every control has a look for each state. A new kind of control needs all of them.

| Control | Normal | Hover | Focus | Pressed / checked | Disabled |
| --- | --- | --- | --- | --- | --- |
| Button | `raised`, `border` edge | `accent` edge | outline (focus setting) | `accent_deep` | `muted` text |
| Primary button (`#primary`) | `accent` fill | `accent_hover` fill | outline | `accent_deep` | **flat:** `raised` fill, `border` edge, `muted` text |
| Delete button (`#danger`) | `danger_text` on dark red | white on red | outline | darker red | flat like any disabled button |
| Text box / number / drop-down | `raised`, `field_border` edge | `muted` edge | `accent` edge | — | `surface` fill, `border` edge, `muted` text |
| Chip (`#chip`), segment (`#segment`) | quiet | `raised` | outline | `accent_tint` + `accent` edge, `text` | `muted` |
| List row | — | `raised` | — | `accent_tint`, white text (never a bar on its side) | `muted` |
| Switch (`Switch`) | `raised` track, `field_border` edge, `muted` knob | `accent` edge | `accent_light` ring (Tab only) | `accent` track, white knob | 45% opacity |
| Link (`#rowLink`) | `accent_light` text, no box | `text`, underlined | outline | — | `muted` |
| Choice card (wizard) | `surface`, `border` edge, radio, `cardTitle` name, one-line explanation | `accent` edge | outline | `accent_wash` fill, `accent` edge | `muted` text |
| Callout: tip | `surface` box with an icon, a title, and steps | — | — | — | — |
| Callout: warning (`#notice`) | `warning_wash` fill, `warning` edge | — | — | — | — |

Rules that came from real bugs:

- A disabled primary button turns flat. Gray text on the purple fill measured 1.6:1.
- Text boxes always show their edge (`field_border`). With `hairline` the edge matched the
  fill (1:1) and boxes melted into the page.
- Selected text is white on `accent_deep`, never on `accent`.
- Segments have no height of their own: give them `setMinimumHeight(30)` in a dialog.
- A dialog opened from a panel is that panel's child, so a stylesheet rule that reaches
  through a panel (`A > QWidget > QWidget`) paints the dialog's labels too. Name the exact
  widget (`QWidget#qt_scrollarea_viewport`) instead. Every label in a dialog sits straight on
  the dialog background, never in a box.
- Focus outlines add a border; tick boxes keep a transparent one so focusing never changes
  their size or clips their label.
- **A slider's circle is whole and round.** Qt leaves the handle's margins out of a slider's
  height, so a circle taller than the slider gets its edge sliced off. The style gives every
  slider a `min-height` at least 4 px more than its circle, and the circle's width equals
  the groove plus both margins. Change one and change the other, in `style.qss` and in
  `EXTRA_BIG_TARGETS` (`access.py`). Never give a slider a fixed height under 26 px.
  `test_slider_circles_are_never_cut_off` draws them and measures.
- Tables draw their rows with `TableRow` (`widgets/rows.py`). The style's own selection
  painted a solid magenta bar instead of the `accent_tint` every list uses.
- Widgets that paint themselves read colors from `PALETTE`, which includes the derived
  shades (`hairline`, `faint`, `field_border`...). Never look one up in the theme's raw
  palette: it only has the base colors, and a missing one crashed the window.
- **A row's tint stays inside the row's own shape.** Qt paints a tree row's hover color
  (`::item:hover`) across the whole row before the row draws. A row that draws something
  smaller, like a sequence inside a folder's panel, turns that off for its list in the
  stylesheet and paints its own hover and selection inside the panel's edges, never over
  them (`SequenceRow`, `panel_inside`). Check every list row by hovering it and selecting
  it: the tint must not run past a card, a panel or a rounded corner.

## 4. Type

| Style | Object name | Font |
| --- | --- | --- |
| Page or dialog title | `title` | Title font, 15 pt, semi-bold |
| Explanation under a title | `subtitle` | Body, `muted` |
| Section heading | `section` | Title font, 11 pt, `accent_light` |
| Card title | `cardTitle` | Title font, 11 pt, `text` |
| Small print | `muted` | Body, `muted` |
| Warning line | `warnText` | Body, `warning`, starts with ⚠ |
| Settings group heading | `groupTitle` | Body, 9 pt, semi-bold, `accent_light` |
| Setting name / hint | `rowName` / `rowHint` | Body `text` / 9 pt `muted` |
| Gallery and column headings | `galleryHeading`, `header_font` | 8.5 pt, semi-bold, small capitals, `muted` |
| Editor title, editable name | `editorTitle`, `titleEdit` | Title font, 14 pt, semi-bold |
| Big number | `statValue` | Title font, 15 pt, semi-bold |
| Step number | `stepNumber` | 8 pt, semi-bold, `accent_light` on `accent_tint` |

The sizes in use are 8, 8.5, 9, 9.5, 10 (body), 11, 13 (the dock buttons' glyphs), 14, and
15 pt. A new style picks one of these. Text sizes are in points so Settings ›
Accessibility › Text size scales them all.

## 5. Layout

- Text wraps (`label(..., wrap=True)`); it never widens a panel or runs past its box.
- A row of more than three buttons uses `FlowLayout`, so it wraps on a narrow window.
- Lists and rows with boxes in them grow to fit those boxes at every text size.
- Panels shrink to their minimum and stop; they only dock with their own button.
- Spare height in a dialog goes at the bottom (`addStretch`), never between sections.
- Settings pages are built from `dudecmd/ui/widgets/settings_rows.py`: a `SettingsGroup`
  (heading over a `surface` box, `hairline` between rows) of `SettingRow`s. A row is the
  setting's name, an optional one-line hint under it, and its control on the right. On/off
  settings are a `Switch`, never a tick box. A list or tip goes full width under the row
  (`below=`). Anything bigger gets its own page, opened from a row with › (`opens=`).
  A group the current choice doesn't use is grayed out (`set_dim`), never hidden. A long
  group can start folded under a banner that says what's inside (`set_fold`), with a button
  or two on it (`add_action`).
- **Keep your place, always.** Any list, tree, or scrolling page that is rebuilt while
  someone is using it keeps its scroll position and selection. That covers every refresh:
  a drag and drop (a sequence into a folder), a rename, Undo, removing a row, Set All
  Timings, and a pick that changes the rows around it. Never jump back to the top. Put the
  rebuild inside `keep_scroll(view)` from `widgets/common.py`, in the view's own `refresh`
  so no caller can forget it; it works for lists and plain scroll areas. After a removal,
  the row that took the removed one's place is selected, so Remove can go again. Tested
  in `tests/test_sequences.py` (`..._keeps_your_place`).
- **Reduce motion, everywhere.** Every painted animation checks `MOTION["reduced"]`, and
  every window checks `reduce_motion(config)`. With it on, things jump to where they end up.
- **Overlays stay on a real screen.** An overlay keeps its saved box only on a screen that
  still exists, and falls back to the main screen.
- **Hotkeys live in one place:** Settings › General › Hotkeys, as lists of keys you add and
  remove. A new hotkey goes there.
- **A window opened from a Settings row** (like Arrange) closes Settings for a moment and
  reopens it with your unsaved changes.
- **Parent first, then show or hide.** A widget shown or hidden before it has a parent
  becomes a window of its own for a moment (about 30 ms each on Windows). Build every row
  and label inside its parent (`SettingRow(..., parent=)`, `SettingsGroup(title, parent)`)
  before calling `setVisible`. Tested in `tests/test_ui.py`
  (`test_building_settings_never_makes_stray_windows`).

### The main window

Everything in the main window sits on a 4 px grid. The numbers live in
`dudecmd/ui/widgets/metrics.py` so code and stylesheet use the same ones.

| Thing | Size |
| --- | --- |
| Top bar | 72 px: the 64 px logo tile, centered |
| Tabs | One 40 px tray (`background`, `border` edge, 11 px corners), centered like the buttons; the current tab is a raised box (`raised`, `field_border` edge, 8 px corners) |
| Panel heading (`dockTitle`) | 48 px tall, `hairline` below; the same height in every column so the lines meet |
| Toolbar under or beside a heading | 48 px, controls 28 px tall, centered |
| Buttons, text boxes, drop-downs, chips in a toolbar | 28 px |
| List rows | 28 px; group headings 32 px |
| Status bar | 28 px; every item centered on the same middle line, icons included |
| Padding | 16 px from a panel's edge to its content, 8 px between controls |

- **Flat panels.** Panels sit edge to edge, split by a 1 px `border` line (the splitter
  handle draws it). No box inside a box, no rounded panel corners in the main window.
- **One live status, at the top.** The pill in the middle of the top bar shows the state,
  the push-to-talk key and the last command heard. The status bar underneath only holds
  facts that change rarely (game focus, channel, command set), messages, and the referral
  code and Donate in the bottom-right corner.
- **No page titles.** The tab says where you are; each panel's own heading says what it is.
- **Folding groups.** In a list grouped under headings, each heading has a 16 px
  `[−]`/`[+]` box (`field_border` edge, `accent_light` sign). A click on the heading folds it;
  the app remembers which ones are folded.
- **Button weight.** One `#primary` button per panel, for the thing you'd most often do
  there. Everything else is a raised button, with an icon where one helps. Deleting is red
  (`#danger`). Small actions inside a row or under a list are links (`#rowLink`).
- **Drag by the grip.** A list you can reorder shows a small three-bar grip at the left of
  each row and moves only when dragged by it. The row lifts off and follows the mouse (an
  `accent_light` edge and a soft shadow, the one place black with transparency is allowed),
  the other rows slide out of its way, and a dashed `accent_light` spot shows where it will
  land. Esc puts it back. The list draws all of this itself, not Qt's drag and drop, which
  stuttered.
- **Changing pages moves a little.** Clicking a tab slides the tray's box to it (220 ms)
  and the page fades through: the old one out, then the new one in with a 14 px drift
  (200 ms). It's drawn from two pictures taken at the click, so the pages aren't redrawn
  every frame. Pages the app opens by itself just switch, and Reduce motion turns it all
  off.
- **No side bars.** A picked row, card or chip shows by its tint, never by a colored strip
  down one side. The owner's rule, firmly.
- **The logo plays once, then rests.** When the window opens, NOVA's black hole feeds,
  collapses and goes nova (`ui/nova_core.py`), then slows to a stop in its calm pose: the
  hole inside its glowing rings, nothing mid-motion. A pointer passing over only brightens
  it; kept there, the cycle fades in, and on leaving it slows back to the calm pose within a
  second. Motion only ever slows on the way to rest. It comes from the clock, never a frame
  count, at the screen's refresh rate.
- **The top bar:** the logo, NOVA in Saira with its tagline, a deep purple sweep from the
  left edge that has faded out by the divider, the page tabs in the true middle, and Mute
  and Settings on the right, all on one middle line. The live status sits in the middle of
  the bottom bar.
- **Nothing redraws at rest.** A timer that checks something (game focus, the level
  meter) changes the screen only when the answer changes, and never restyles a widget
  with the same stylesheet again. The flat lists in the main window paint their own plain
  background (`solid_ground` in `widgets/common.py`), so scrolling moves the drawn rows
  and draws only the new strip; anything a list paints on top in a fixed place (the
  pinned group heading) redraws its own strip in `scrollContentsBy`, as tall as itself
  plus how far the rows moved **in pixels** (`repaint_pinned` in `widgets/groups.py`).
  Never size that strip from `dy`: a list that scrolls a row at a time passes rows, not
  pixels, and the scroll bar has already moved by then. A strip that short left copies of
  the heading all the way down the list on every scroll up. Check it by scrolling up
  slowly on the real screen (offscreen pictures redraw everything and hide it). Tested in
  `tests/test_ui.py` (`test_nothing_redraws_while_the_window_sits_idle`,
  `test_pinned_heading_redraws_as_far_as_the_rows_moved`).
- **Headings fit.** A column is never narrower than its heading in the small-capitals
  header font (`header_font`), at every text size.
- **The tour stays on screen.** Each stop lights up one box, kept inside the window, and
  its card sits beside it without covering it.
- **Tips need a pattern.** The Phrase Coach speaks up only after something happens more
  than once (or a miss is followed by the right command), and its ✕ hides a tip in one
  click.
- **Random, not a sentence.** A choice that means "pick any of these at random" says
  `Random`.
- **Everything by hand.** Anything the app can do, you can also set up yourself, not only
  get from recording or importing. Every kind of Sequence step has a button that adds it
  and a way to change it afterwards (Key Press: a key as it is, whatever it does in the
  game). A hint never tells you to add something there's no button for.
- **Two text sizes over the game.** Every overlay has a header size and a body size,
  both in its Arrange bar (`ArrangeBar`, `Overlay.text_sizes`). One size for everything
  made the small lines unreadable or the header huge.

## 6. Dialogs

Pop-ups look like Export Sequences and Add Message:

1. A `title` label, then a `subtitle` that says what it's for in one or two sentences.
2. `section` headings over each group of choices.
3. Choices as chips or segments where there are a handful; a drop-down only for long lists.
4. A preview when the result is something you'll see (overlay messages).
5. Buttons bottom right: the primary action (`#primary`, a verb: Add, Save, Export, Apply)
   then Cancel. The primary button is disabled until there's something to do. Settings is
   the exception: it saves each change as it's made, so its only button is Close.
6. Margins 20, 18, 20, 14; spacing 10.

The wizard (and the Keybind Builder) is a run of pages, each with a step caption, a `title`,
a `subtitle`, and Back, Next, Cancel at the bottom. **Next is the only purple button on a
page.** Buttons that do something on the page (Read My Keybinds, Add, Run Speed Test) are
raised buttons.

## 7. Words

The full rules for wording are in `docs/WRITING.md`. The short version:

- Title Case for headings, buttons, tabs and menu items. Sentence case for everything else.
- US spelling: "color", never "colour".
- No "…" at the end of a button. A button says what it does ("Add Action", "Record").
  The … belongs in text boxes and placeholders ("Add a command…") and menu items that
  open a window.
- Casual and clear, like a helpful crewmate. Say what happens, not how it's built.
- "Sequences", never "macros". "Commands" are phrases you say.
- No privacy reassurance outside the Privacy section of the guide.
- Never suggest F13–F24. Push-to-talk starts on Caps Lock.
- Warnings say the risk plainly and what to do about it.

## 8. Linux

Anything that may not work on Linux, or only works on some Linux desktops (X11 but not
Wayland, GNOME but not others), says so where it's used: a `warnText` line starting with ⚠,
shown only on Linux (`not system.IS_WINDOWS`), naming what won't work and what to do
instead. Current ones: mouse steps and click recording (X11 only), the active-window check
(not on Wayland), Match My Desktop (GNOME only).

## 9. Icons

Line icons in `themes/nova/images/icons`, 24 × 24, stroke `#C9C2D9`, width 2, round caps.
Red variants end in `-red`. Buttons get an icon with `set_icon(button, name)`.

## 10. Checking a change

1. `pytest`: includes `tests/test_design.py` (contrast and state rules above).
2. A screenshot sweep of every screen touched, in the normal theme and in High Contrast with
   larger text. Look for clipped text, edges you can't see, text on a fill it doesn't belong
   on, and gaps that grew.
3. Any new rule learned from a bug goes into section 3 and, if it can be measured, into
   `tests/test_design.py`.

## 11. Multi-step flows (the Builder)

The first-run wizard and the Keybind Builder share one shell (`ui/widgets/builder.py`, built
from `ui/wizard.py`'s `_Page`).

- **Every page:** a step caption (`statCaption`, "Step 2 of 6"), a `title`, and a `subtitle`.
  One question per page.
- **Choices:** chips or segments for a handful of short answers (§6). **Choice cards** when
  each answer needs a sentence: a `cardTitle` name, one `muted` line under it, an optional
  small picture. A picked card gets `accent_tint` and an `accent` edge. Cards are a radio
  group: arrows move between them, Space picks.
- **Footer, bottom right:** Back, then the `#primary` Next (or Apply on the last page), then
  Cancel. Next stays disabled until the page has an answer. An optional step has Skip as a
  `#rowLink` on the left. One purple button per page: anything else on the page is raised.
- **Nothing is written until the review page.** Every page before it only gathers answers.
  The review page lists every change (§12) and is the only page with Apply.
- **It remembers.** Answers are kept in `config["builder"]`, so a closed builder reopens where
  it left off.
- **Esc** asks before throwing answers away, and only when there are some.
- **Confirm by input.** Wherever a player could mix things up (which stick
  is which, left or right, which axis, which way is forward, inverted or not), don't ask
  them to pick from a list. Ask them to do it ("Press any button on the stick for these
  binds", "Push the stick as if you want the nose to go down") and let the input answer,
  then say what was heard ("Your stick 2: VKB Gladiator R"). Where players expect a
  direction (pulling back pitches up), the movement settles it, so nobody has to think
  about "invert". A list stays as the fallback, and anything assumed is said out loud.
- **Keyboard:** Enter is Next when Next is enabled. Every choice is reachable with Tab and
  arrows.
- **Motion:** pages slide 14 px and fade, 200 ms, the same as a tab change. Reduce Motion
  just switches.

Tests: `test_builder_footer_order`, `test_builder_next_waits_for_an_answer`,
`test_builder_has_one_primary_per_page`.

| Control | Normal | Hover | Focus | Picked | Disabled |
| --- | --- | --- | --- | --- | --- |
| Choice card | `surface`, `border` edge | `raised` | outline | `accent_tint` fill, `accent` edge, `text` | `muted` text |

## 12. Writing to the game's files (the Bind Writer)

NOVA changes a game file only through `dudecmd/binds/writer.py`. No other code
writes to Star Citizen's folder.

- **Only `actionmaps.xml`**, and in it only `<rebind>` elements and the `<options>` children
  for inversion and curves. Never `Data.p4k`, `user.cfg`, or anything else. Save as Layout
  File writes a new file in `Controls/Mappings/` and never touches one that's there.
- **Never while the game runs.** Changes wait in a queue and the app says "Applies when Star
  Citizen closes". After the game closes and the file has been quiet for 3 s, they apply.
- **Ask every time.** Each time keybinds are applied, the player picks: change my keybinds
  directly, or save a layout file to import in the game. Nothing is remembered.
- **Back up first, every time**, to `<app data>/bind-backups/<channel>/`. Two are kept: the
  very first one ("Original") and the file from before the latest change. Restoring takes
  a backup first too.
- **Smallest change.** Only the target actions change; everything else is written back in
  the same order. Written to a temporary file in the same folder, then swapped in.
- **Checked after writing.** The file is read back with the importer. If anything other than
  the intended changes moved, the backup goes back and the player is told.
- **Shown before applying.** A review list in the player's words: the in-game action name,
  old bind → new bind, and the device. Nothing technical.
- **Undo** for 30 s in the status bar after every apply ("3 keybinds added. Undo").
- **Only the picked channel** (LIVE, PTU, EPTU, TECH-PREVIEW).

Tests: golden files in `tests/samples/writer/`, and a test that nothing outside
`dudecmd/binds/writer.py` opens a game file for writing.

## 13. Interactive overlays

Overlays are click-through and never take focus, except these two states:

- **Arrange** (exists): the mouse moves and resizes them.
- **Interactive** (new): the overlay takes the mouse (and the keyboard, for notes). It shows a
  1 px `accent` edge and a small hint saying how to leave ("Esc or Ctrl+Shift+O to return",
  with the player's real key).
- Entering interactive is always something the player did: a hotkey or a phrase. Never
  automatic.
- Leaving it (Esc, the same key again, or 20 s with no mouse or typing) puts focus back on
  the game window.
- Interactive overlays use the same look settings, arrange mode, and Overlay Preferences
  group as the others, and the same drag-by-the-grip list (§5) for reordering.
- Every overlay is hidden from OCR reads, through the overlay registry (§15).

Tests: `test_interactive_overlay_edge_contrast` (the `accent` edge against the overlay's
background passes 3:1 at every background opacity it allows),
`test_interactive_overlay_goes_passive_after_idle`.

## 14. Reading the game log

`Game.log` is read the way the binds are: only read, shared access, and forgiving.

- `dudecmd/gamelog/`: a tailer (file watching plus a 250 ms tail, never blocking the game,
  handling the file being recreated at launch) and a parser that turns known lines into
  events.
- **Patterns live in data** (`gamelog/patterns.json`, with a version), so a patch that
  changes a line is fixed by editing data.
- When a pattern the app expects hasn't matched in a session, it notes it quietly in
  Diagnostics instead of failing.
- `tools/check_gamelog.py` runs the parser over old logs after each patch.
- Nothing from the log is ever sent anywhere, and nothing is written to the log folder.

## 15. Many overlays at once (the Overlay System)

- **Each overlay is its own window**, managed together by one registry
  (`ui/overlays/manager.py`). Everything that touches every overlay goes through it,
  including the OCR mask.
- **Arrange All** shows every overlay with its handles and name. Edges snap to each other and
  to the screen (8 px). Overlapping boxes get a `warning` edge. Esc or Done saves them all.
  Each overlay's own Arrange stays.
- **Overlay Focus**: one hotkey and phrase makes every interactive overlay clickable, and puts
  them all back.
- **Hide All**: one hotkey and phrase hides every overlay, and brings back the ones that were
  showing.
- **Layouts**: a named arrangement ("Hauling", "Mining") stores which overlays show, where, and
  how big. Nothing else.
- **Stacking:** interactive above passive, and the one in use on top. An overlay whose screen
  is gone moves to the main screen.
