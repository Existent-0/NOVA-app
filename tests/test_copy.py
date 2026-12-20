"""Copy lint: no banned words or patterns in text a player sees (docs/WRITING.md, spec 0A).

The rules live in docs/copy-rules.txt so anyone can add a word without touching code.
Known hits that are allowed on purpose (wording the owner wrote, which stays as written)
live in tests/copy-allow.txt, one exact string per line.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
RULES = ROOT / "docs" / "copy-rules.txt"
ALLOW = Path(__file__).parent / "copy-allow.txt"
UI = ROOT / "dudecmd" / "ui"
MARKDOWN = (ROOT / "assets" / "guide.md", ROOT / "CHANGELOG.md")

LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical"}
STYLE_CALLS = {"setStyleSheet", "setObjectName", "setProperty", "findChild", "findChildren"}
BUTTON_MAKERS = re.compile(r"(Button|^button$|^primary$|^danger$|^link$|^row_link$)")


def load_rules(path: Path = RULES) -> list[tuple[re.Pattern, str]]:
    rules = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        pattern, _, why = line.partition("||")
        rules.append((re.compile(pattern.strip(), re.IGNORECASE), why.strip()))
    return rules


def load_allowed(path: Path = ALLOW) -> set[str]:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            out.add(line.rstrip("\n"))
    return out


def _call_name(call: ast.Call) -> str:
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _looks_like_words(s: str) -> bool:
    """Player text has spaces and letters, and isn't a stylesheet, path or format code."""
    if " " not in s.strip() or not re.search(r"[A-Za-z]{2}", s):
        return False
    if re.search(r"[{};]\s*$|^\s*[#.]?[A-Za-z]+\s*\{|:\s*[^ ]+;", s):  # stylesheet
        return False
    return True


def ui_strings() -> list[tuple[str, int, str, bool]]:
    """(file, line, text, is_button) for each string literal that could be shown."""
    found = []
    for path in sorted(UI.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = _docstring_nodes(tree)
        skip: set[int] = set()
        buttons: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = _call_name(node)
                if name in LOG_CALLS or name in STYLE_CALLS:
                    for arg in ast.walk(node):
                        skip.add(id(arg))
                for kw in node.keywords:  # search keywords may list British spellings
                    if kw.arg == "keywords":
                        for arg in ast.walk(kw.value):
                            skip.add(id(arg))
                if BUTTON_MAKERS.search(name) and node.args:
                    first = node.args[0]
                    if isinstance(first, ast.Constant):
                        buttons.add(id(first))
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in docs or id(node) in skip:
                continue
            text = node.value
            is_button = id(node) in buttons
            if is_button or _looks_like_words(text):
                found.append((rel, node.lineno, text, is_button))
    return found


def markdown_lines() -> list[tuple[str, int, str]]:
    out = []
    for path in MARKDOWN:
        fenced = False
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced:
                continue
            text = re.sub(r"`[^`]*`", "", line)  # code spans are names, not prose
            text = re.sub(r"\]\([^)]*\)", "]", text)  # link targets
            out.append((path.relative_to(ROOT).as_posix(), n, text))
    return out


def hits() -> list[str]:
    rules = load_rules()
    allowed = load_allowed()
    problems = []

    def check(where: str, text: str) -> None:
        if text in allowed:
            return
        for pattern, why in rules:
            for chunk in [text, *re.split(r"(?<=[.!?])\s+", text)]:
                if pattern.search(chunk):
                    problems.append(f"{where}: {why}: {text!r}")
                    return

    for rel, line, text, is_button in ui_strings():
        check(f"{rel}:{line}", text)
        if is_button and re.search(r"(…|\.\.\.)\s*$", text) and text not in allowed:
            problems.append(f"{rel}:{line}: buttons never end in …: {text!r}")
    for rel, line, text in markdown_lines():
        check(f"{rel}:{line}", text)
    return problems


def test_rules_file_parses():
    rules = load_rules()
    assert len(rules) > 20
    for pattern, why in rules:
        assert why, f"every rule says why: {pattern.pattern}"


def test_rules_catch_what_they_should():
    rules = load_rules()

    def bad(text: str) -> bool:
        return any(p.search(text) for p, _ in rules)

    assert bad("Seamlessly switch sets")
    assert bad("This page lets you pick a voice")
    assert bad("Bind your macros")
    assert bad("Done — saved")
    assert bad("Saved!")
    assert bad("We check for updates")
    assert not bad("Add a Macro Pad button")
    assert not bad("Leave this on so a misheard command never types into another window.")
    assert not bad("Light is fastest and suits most people.")
    assert not bad("Checks GitHub when NOVA starts. Nothing downloads until you click Update.")


def test_no_banned_words_in_player_text():
    problems = hits()
    assert not problems, "Off-voice text (docs/copy-rules.txt):\n" + "\n".join(problems)


def test_allow_list_has_no_stale_entries():
    """An allowed string that no longer appears anywhere is removed, so the list stays honest."""
    allowed = load_allowed()
    if not allowed:
        return
    present = {t for _r, _l, t, _b in ui_strings()} | {t for _r, _l, t in markdown_lines()}
    stale = sorted(a for a in allowed if a not in present)
    assert not stale, "Remove from tests/copy-allow.txt:\n" + "\n".join(stale)
