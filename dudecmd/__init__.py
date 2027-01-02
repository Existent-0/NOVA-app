"""NOVA: push-to-talk voice commands for Star Citizen keybinds."""

__version__ = "0.18.2.1"

# The creator's Star Citizen referral code: on the splash screen, in About and the README.
REFERRAL_CODE = "STAR-KPRV-4SN6"

# The creator's Ko-fi page, which Donate (the coins in the bottom-right corner) opens.
# Version 1.0 can't be released without it (tools/release.py and tests/test_ui.py check).
DONATE_URL = "https://ko-fi.com/existent_0"
# The NOVA App Discord server, opening in #welcome. The invite never expires.
FEEDBACK_URL = "https://discord.gg/bW486EkgCq"
# For formal, direct correspondence with the developer (companies, notices). Help, bugs
# and feedback go to the Discord server above. In About, the README and the privacy policy.
CONTACT_EMAIL = "existent.developments.0@gmail.com"


def donations_ready() -> bool:
    """True once DONATE_URL is a Ko-fi page."""
    import re

    return re.fullmatch(r"https://ko-fi\.com/[A-Za-z0-9_]+/?", DONATE_URL) is not None
