"""A keyboard combo: a set of modifier keys plus one key, as Star Citizen writes it."""

from __future__ import annotations

from dataclasses import dataclass

from dudecmd.importer.display import key_name
from dudecmd.importer.model import KEYBOARD, MODIFIER_TOKENS, Bind
from dudecmd.input.keymap import lookup, normalize_token

# Modifiers in the order Star Citizen and the app show them.
MOD_ORDER = ("lctrl", "rctrl", "lshift", "rshift", "lalt", "ralt")
KINDS = {"lctrl": "ctrl", "rctrl": "ctrl", "lshift": "shift", "rshift": "shift"}
KINDS |= {"lalt": "alt", "ralt": "alt"}


def _key(token: str) -> str:
    t = normalize_token(token)
    info = lookup(t)
    return info.token if info is not None else t


@dataclass(frozen=True, order=True)
class Combo:
    modifiers: frozenset[str]
    key: str

    @classmethod
    def make(cls, key: str, *modifiers: str) -> Combo:
        return cls(frozenset(m.lower() for m in modifiers), _key(key))

    @classmethod
    def parse(cls, text: str) -> Combo:
        """ "rctrl+np_8" or "np_8+rctrl" -> Combo."""
        parts = [p.strip().lower() for p in text.split("+") if p.strip()]
        keys = [p for p in parts if p not in MODIFIER_TOKENS]
        mods = [p for p in parts if p in MODIFIER_TOKENS]
        if not keys:  # a modifier on its own: the last one is the key
            return cls(frozenset(mods[:-1]), mods[-1])
        return cls(frozenset(mods), _key(keys[-1]))

    @classmethod
    def from_bind(cls, b: Bind) -> Combo | None:
        """The combo of a keyboard bind, or None for any other device."""
        if b.device != KEYBOARD or not b.input:
            return None
        return cls(frozenset(m.lower() for m in b.modifiers), _key(b.input))

    @property
    def layer(self) -> frozenset[str]:
        return self.modifiers

    def ordered_mods(self) -> list[str]:
        return [m for m in MOD_ORDER if m in self.modifiers]

    def game_text(self) -> str:
        """As actionmaps.xml writes it, without the "kb1_" device prefix."""
        return "+".join([*self.ordered_mods(), self.key])

    def label(self) -> str:
        """As the app shows it: "Right Ctrl + Num 8"."""
        return " + ".join(key_name(t) for t in [*self.ordered_mods(), self.key])


def layer_label(layer: frozenset[str]) -> str:
    """ "Right Ctrl + Left Alt", or "No modifier" for bare keys."""
    if not layer:
        return "No modifier"
    return " + ".join(key_name(m) for m in MOD_ORDER if m in layer)


def is_modifier(token: str) -> bool:
    return token in MODIFIER_TOKENS
