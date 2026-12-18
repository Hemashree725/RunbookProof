"""Build the PayDesk practice environment, with or without a change from bench/cases.yaml."""
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import yaml

ROOT = Path(__file__).parent.parent
RUNBOOKS = ROOT / "lab" / "runbooks"
ENVS = ROOT / "work" / "envs"


def cases():
    return yaml.safe_load((ROOT / "bench" / "cases.yaml").read_text(encoding="utf-8"))


def sql(env, query, script=False):
    with closing(sqlite3.connect(env / "data" / "paydesk.db")) as db:
        rows = db.executescript(query) if script else db.execute(query)
        rows = rows.fetchall()
        db.commit()
        return rows


def build(case, folder=ENVS):
    """Create a fresh environment for a case and return its folder."""
    env = folder / case["name"]
    shutil.rmtree(env, ignore_errors=True)
    shutil.copytree(ROOT / "lab" / "env", env)
    (env / "data").mkdir()
    sql(env, (env / "seed.sql").read_text(encoding="utf-8"), script=True)
    (env / "seed.sql").unlink()
    for change in case.get("changes", []):
        (kind, args), = change.items()
        if kind == "sql":
            sql(env, args)
        elif kind == "move":
            (env / args[0]).rename(env / args[1])
        elif kind == "write":
            (env / args[0]).write_text(args[1], encoding="utf-8")
        elif kind == "repeat":
            (env / args[0]).write_text(f"{args[1]}\n" * args[2], encoding="utf-8", newline="\n")
        elif kind == "replace":
            file = env / args[0]
            text = file.read_text(encoding="utf-8")
            if args[1] not in text:
                raise ValueError(f"{case['name']}: nothing to replace for {args[1]!r}")
            file.write_text(text.replace(args[1], args[2]), encoding="utf-8", newline="\n")
        else:
            raise ValueError(f"unknown change: {kind}")
    return env


def oracle_ok(case, env):
    """Hidden check: did the runbook really do its job?"""
    rule = case.get("oracle")
    if not rule:
        return True
    try:
        if "sql" in rule:
            got = sql(env, rule["sql"])[0][0]
        elif "file_size" in rule:
            got = (env / rule["file_size"]).stat().st_size
        elif "file_exists" in rule:
            got = (env / rule["file_exists"]).exists()
        else:
            file, section, key = rule["yaml"]
            got = yaml.safe_load((env / file).read_text(encoding="utf-8"))[section][key]
    except (sqlite3.Error, OSError, KeyError, IndexError):
        return False
    return str(got) == rule["expect"]
