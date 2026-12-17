"""Read-only tools the agent uses to find out what changed."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import yaml

LIMIT = 3000
SAFE_WORDS = re.compile(r"^(\./)?[\w.-]+( [a-z][\w-]*){0,3}$")


class Inspector:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.root = sandbox.work.resolve()

    def files(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())

    def list_files(self) -> str:
        """List every file in the environment."""
        return "\n".join(self.files())[:LIMIT]

    def read_file(self, path: str) -> str:
        """Read a text file from the environment, for example tools/opsctl.py."""
        full = (self.root / path).resolve()
        if not full.is_relative_to(self.root) or not full.is_file():
            return "error: no such file in the environment"
        return full.read_text(encoding="utf-8", errors="replace")[:LIMIT * 3]

    def search_text(self, word: str) -> str:
        """Find lines that contain a word, in every text file."""
        hits = []
        for name in self.files():
            if name.endswith((".db", ".gz")):
                continue
            for number, line in enumerate(self.read_file(name).splitlines(), 1):
                if word.lower() in line.lower():
                    hits.append(f"{name}:{number}: {line.strip()[:160]}")
        return "\n".join(hits[:40]) or "no matches"

    def show_database(self) -> str:
        """Show the tables, columns and common text values of each SQLite database."""
        lines = []
        for name in (f for f in self.files() if f.endswith(".db")):
            uri = (self.root / name).as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                for (table,) in tables:
                    columns = [row[1:3] for row in db.execute(f'PRAGMA table_info("{table}")')]
                    lines.append(f"{name} table {table}: " + ", ".join(f"{c} {t}" for c, t in columns))
                    for column, kind in columns:
                        values = [str(v) for (v,) in db.execute(
                            f'SELECT DISTINCT "{column}" FROM "{table}" LIMIT 9')]
                        if kind == "TEXT" and len(values) < 9:
                            lines.append(f"  {column} values: {', '.join(values)}")
        return "\n".join(lines)[:LIMIT] or "no databases"

    def command_help(self, command: str) -> str:
        """Show --help for a tool in the environment, for example './opsctl user'."""
        if not SAFE_WORDS.match(command) or command.split()[0].removeprefix("./") not in self.files():
            return "error: give a tool from the environment and its subcommands only"
        return self.sandbox.run(f"{command} --help")[1][:LIMIT]

    def tools(self):
        return [self.list_files, self.read_file, self.search_text, self.show_database, self.command_help]

    def config_keys(self):
        keys = []
        for name in self.files():
            if name.endswith((".yaml", ".yml")):
                data = yaml.safe_load(self.read_file(name)) or {}
                keys += [f"{a}.{b}" for a, part in data.items() if isinstance(part, dict) for b in part]
        return keys
