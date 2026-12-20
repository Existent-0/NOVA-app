"""Share sequences between players.

A shared file names the game actions each step presses, never the keys, because everyone
binds things differently. Imported steps press whatever the importing player has bound to
that action; steps on actions they haven't bound are kept and simply wait for a bind.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from dudecmd.matching.conflicts import check_phrases
from dudecmd.store.commands import ACTION_STEP, GENERIC, CommandSet, Sequence, SequenceStep

FORMAT = "nova-sequences"
OLD_FORMATS = {FORMAT, "void-command-sequences"}  # this, and files shared before 0.16.1
VERSION = 1


class ShareError(ValueError):
    """The file isn't a NOVA sequence file."""


def export_sequences(sequences: list[Sequence], labels: dict[str, str] | None = None) -> dict:
    """The file contents for these sequences. Keybind choices are left out on purpose;
    `labels` (action id -> name) is included so the importer can name unknown actions."""
    labels = labels or {}
    out, names = [], {}
    for seq in sequences:
        steps = []
        for st in seq.steps:
            d = st.to_json()
            if not (st.type == ACTION_STEP and st.action_id == GENERIC):
                d.pop("bind_choice", None)  # a generic step's key is the step itself
            steps.append(d)
            if st.type == ACTION_STEP and st.action_id and st.action_id != GENERIC:
                names[st.action_id] = labels.get(st.action_id, st.action_id)
        item = {"name": seq.name, "phrases": list(seq.phrases), "steps": steps}
        if seq.reply == "silent":  # a sound file path wouldn't exist on their PC
            item["reply"] = "silent"
        if seq.group:
            item["group"] = seq.group
        out.append(item)
    return {"format": FORMAT, "version": VERSION, "sequences": out, "actions": names}


@dataclass
class ImportResult:
    added: list[Sequence] = field(default_factory=list)
    dropped_phrases: list[tuple[str, str]] = field(default_factory=list)  # (sequence, phrase)
    action_names: dict[str, str] = field(default_factory=dict)  # from the file

    def action_ids(self) -> list[str]:
        seen: dict[str, None] = {}
        for seq in self.added:
            for st in seq.steps:
                if st.type == ACTION_STEP and st.action_id and st.action_id != GENERIC:
                    seen.setdefault(st.action_id)
        return list(seen)


def sequence_names(data: dict) -> list[str]:
    """The names of the sequences in a shared file, in order, to choose from."""
    if not isinstance(data, dict) or data.get("format") not in OLD_FORMATS:
        raise ShareError("This isn't a NOVA sequence file.")
    raws = [r for r in data.get("sequences") or [] if isinstance(r, dict)]
    if not raws:
        raise ShareError("The file has no sequences in it.")
    return [str(r.get("name") or "Unnamed sequence") for r in raws]


def sequence_details(data: dict) -> list[str]:
    """A short line per sequence in a shared file: its phrases and how many steps."""
    out = []
    for r in data.get("sequences") or []:
        if not isinstance(r, dict):
            continue
        phrases = ", ".join(str(p) for p in r.get("phrases") or []) or "no phrases"
        n = len(r.get("steps") or [])
        out.append(f"{phrases} · {n} step{'s' if n != 1 else ''}")
    return out


def import_sequences(
    data: dict,
    cs: CommandSet,
    fillers: tuple[str, ...] = (),
    only: set[int] | None = None,
) -> ImportResult:
    """Add the file's sequences to `cs` as new sequences (`only`: just these, by their
    position in sequence_names). A phrase that another command already uses is left off
    (and reported) rather than blocking the whole import."""
    if not isinstance(data, dict) or data.get("format") not in OLD_FORMATS:
        raise ShareError("This isn't a NOVA sequence file.")
    result = ImportResult(action_names=dict(data.get("actions") or {}))
    names = {s.name.lower() for s in cs.sequences}
    raws = [r for r in data.get("sequences") or [] if isinstance(r, dict)]
    for i, raw in enumerate(raws):
        if only is not None and i not in only:
            continue
        parsed = Sequence.from_json({**copy.deepcopy(raw), "id": "import"})
        if parsed is None:
            continue
        for st in parsed.steps:
            if not (st.type == ACTION_STEP and st.action_id == GENERIC):
                st.bind_choice = None
        name, n = parsed.name, 2
        while name.lower() in names:
            name = f"{parsed.name} ({n})"
            n += 1
        names.add(name.lower())
        seq = cs.add_sequence(name)
        seq.steps = [SequenceStep(**vars(st)) for st in parsed.steps]
        seq.enabled = parsed.enabled
        seq.reply = "silent" if parsed.reply == "silent" else None
        seq.group = cs.ensure_group(parsed.group)  # the group with that name, or a new one
        for phrase in parsed.phrases:
            others = cs.all_phrases()
            others.pop(seq.id, None)
            if any(c.blocking for c in check_phrases(seq.id, [phrase], others, fillers)):
                result.dropped_phrases.append((name, phrase))
            elif phrase not in seq.phrases:
                seq.phrases.append(phrase)
        result.added.append(seq)
    if not result.added:
        raise ShareError("The file has no sequences in it.")
    return result
