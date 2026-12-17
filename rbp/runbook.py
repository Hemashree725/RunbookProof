"""Read a Markdown runbook into steps, and write a fixed copy."""
import difflib
import re
from pathlib import Path

STEP = re.compile(
    r"^## (?P<title>[^\n]+)\n"              # ## Step 1: ...
    r"(?P<text>(?:(?!^## )[^\n]*\n)*?)"      # any text
    r"```bash\n(?P<command>.*?)\n```"        # the command
    r"(?:\s*\nExpect: `(?P<expect>[^\n]+)`)?",  # optional expected output (regex)
    re.M | re.S,
)


def parse(text):
    steps = [
        {"title": m["title"], "command": m["command"], "expect": m["expect"] or ""}
        for m in STEP.finditer(text)
    ]
    if len(steps) != len(re.findall(r"^```bash", text, re.M)) or not steps:
        raise ValueError("every ```bash block needs its own '## ' heading above it")
    return steps


def load(path):
    text = Path(path).read_text(encoding="utf-8")
    return text, parse(text)


def rewrite(text, steps):
    """Put the new commands into the original text. Nothing else changes."""
    parts, end = [], 0
    for match, step in zip(STEP.finditer(text), steps):
        parts += [text[end:match.start("command")], step["command"]]
        end = match.end("command")
    return "".join(parts) + text[end:]


def diff(old, new, name):
    lines = difflib.unified_diff(
        old.splitlines(True), new.splitlines(True), f"a/{name}", f"b/{name}"
    )
    return "".join(lines)
