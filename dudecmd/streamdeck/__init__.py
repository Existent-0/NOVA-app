"""Stream Deck: a plug-in for Elgato's Stream Deck app, and the local link it talks to.

The plug-in itself lives in assets/streamdeck/ (plain JavaScript, run by the Node.js that
comes with Stream Deck). NOVA packs it into a .streamDeckPlugin file when you
press Install, and Stream Deck installs it from there.

The link is a small web server on 127.0.0.1 that only answers requests carrying a random
token. The token and port are written to a file only this Windows user can read, which is
how the plug-in finds NOVA. See docs/STREAMDECK.md.
"""

PLUGIN_UUID = "io.github.existent-0.voidcommand"
KEYBIND_ACTION = f"{PLUGIN_UUID}.keybind"
SEQUENCE_ACTION = f"{PLUGIN_UUID}.sequence"
APP_ACTION = f"{PLUGIN_UUID}.app"
OVERLAY_ACTION = f"{PLUGIN_UUID}.overlay"
