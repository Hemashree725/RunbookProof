"""Safety rules. Plain code, so the LLM cannot talk its way past them."""
import re
import shlex
from pathlib import Path

import yaml

RULES = yaml.safe_load((Path(__file__).parent.parent / "policy.yaml").read_text(encoding="utf-8"))
WRITE_SQL = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE)\b", re.I)


def programs(command):
    """First word of each part of the command: 'a x | b y' gives [a, b]."""
    words = shlex.shlex(command, posix=True, punctuation_chars=True)
    words.whitespace_split = True
    found, start = [], True
    for word in words:
        if set(word) <= set("|&;()"):
            start = True
        elif start:
            found.append(word)
            start = False
    return found


def first_match(patterns, command):
    return next((p for p in patterns if re.search(p, command, re.I)), None)


def check_command(command):
    """Return why a runbook command is not allowed, or '' if it is fine."""
    rule = first_match(RULES["blocked"], command)
    return f"blocked by policy: {rule}" if rule else ""


def check_fix(old, new, env_files):
    """Return why a fix is not allowed, or '' if it is fine."""
    if new == old:
        return "the command did not change"
    if reason := check_command(new):
        return reason
    if rule := first_match(RULES["fix_blocked"], new):
        return f"a fix may not use: {rule}"
    try:
        old_programs, new_programs = programs(old), programs(new)
    except ValueError as err:
        return f"the command cannot be read: {err}"
    if len(new_programs) != len(old_programs):
        return "a fix may not add or remove commands"
    for program in new_programs:
        known = program in old_programs or program in RULES["programs"]
        in_env = program.startswith("./") and program[2:] in env_files
        if not (known or in_env):
            return f"program not allowed: {program}"
    if WRITE_SQL.search(new) and not WRITE_SQL.search(old):
        return "a step that only reads data may not start changing it"
    return ""


def renames(old, new):
    """Names swapped by a fix: 'cat a.log' -> 'cat b.log' gives {('a.log', 'b.log')}."""
    a, b = (re.findall(r"[\w./-]+", text) for text in (old, new))
    return {(x, y) for x, y in zip(a, b) if x != y} if len(a) == len(b) else set()


def check_consistent(originals, commands):
    """One old name must get the same new name in every step."""
    seen = {}
    for old, new in zip(originals, commands):
        for before, after in renames(old, new):
            if seen.setdefault(before, after) != after:
                return f"'{before}' was already changed to '{seen[before]}', so it cannot become '{after}'"
    return ""


def spread(old, new, command):
    """Apply the renames of one fix to another step, so no step keeps the old name."""
    for before, after in renames(old, new):
        command = re.sub(rf"(?<![\w./-]){re.escape(before)}(?![\w./-])", lambda _: after, command)
    return command
