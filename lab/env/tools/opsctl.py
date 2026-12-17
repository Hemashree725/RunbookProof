"""opsctl - operations tool for PayDesk, a small payments service."""
import argparse
import os
import shutil
import sqlite3
import sys

import yaml

DB = "data/paydesk.db"
CONFIG = "config/app.yaml"


def run_sql(query):
    db = sqlite3.connect(DB)
    cur = db.execute(query)
    for row in cur.fetchall():
        print("|".join(str(x) for x in row))
    db.commit()
    return cur.rowcount


def requeue(status):
    count = run_sql(f"UPDATE payments SET status='QUEUED' WHERE status='{status}'")
    print(f"requeued {count}")


def unlock(name):
    if run_sql(f"UPDATE users SET locked=0, failed_logins=0 WHERE name='{name}'") == 0:
        sys.exit(f"error: no user {name}")
    print(f"done: {name}")


def backup_create(out):
    if not os.path.isdir(os.path.dirname(out)):
        sys.exit(f"error: folder not found for {out}")
    shutil.copy(DB, out)
    print(f"backup written to {out}")


def backup_verify(path):
    if not os.path.exists(path):
        sys.exit(f"error: backup not found: {path}")
    db = sqlite3.connect(path)
    print("integrity", db.execute("PRAGMA integrity_check").fetchone()[0])
    print("payments", db.execute("SELECT COUNT(*) FROM payments").fetchone()[0])


def config_find(key):
    data = yaml.safe_load(open(CONFIG))
    section, _, name = key.partition(".")
    if name not in (data.get(section) or {}):
        sys.exit(f"error: unknown config key: {key}")
    return data, section, name


def config_get(key):
    data, section, name = config_find(key)
    print(data[section][name])


def config_set(key, value):
    data, section, name = config_find(key)
    data[section][name] = yaml.safe_load(value)
    yaml.safe_dump(data, open(CONFIG, "w"))
    print(f"{key} = {value}")


def build_parser():
    parser = argparse.ArgumentParser(prog="opsctl")
    area = parser.add_subparsers(dest="area", required=True)

    sql = area.add_parser("sql", help="run one SQL query")
    sql.add_argument("query")
    sql.set_defaults(run=lambda a: run_sql(a.query))

    queue = area.add_parser("queue", help="payment queue").add_subparsers(required=True)
    p = queue.add_parser("requeue", help="send payments back to the queue")
    p.add_argument("--status", required=True)
    p.set_defaults(run=lambda a: requeue(a.status))

    user = area.add_parser("user", help="user accounts").add_subparsers(required=True)
    p = user.add_parser("unlock", help="clear the lock on an account")
    p.add_argument("name")
    p.set_defaults(run=lambda a: unlock(a.name))

    backup = area.add_parser("backup", help="database backups").add_subparsers(required=True)
    p = backup.add_parser("create", help="write a backup file")
    p.add_argument("--out", required=True)
    p.set_defaults(run=lambda a: backup_create(a.out))
    p = backup.add_parser("verify", help="check a backup file")
    p.add_argument("path")
    p.set_defaults(run=lambda a: backup_verify(a.path))

    config = area.add_parser("config", help="service settings").add_subparsers(required=True)
    p = config.add_parser("get", help="read a setting")
    p.add_argument("key")
    p.set_defaults(run=lambda a: config_get(a.key))
    p = config.add_parser("set", help="change a setting")
    p.add_argument("key")
    p.add_argument("value")
    p.set_defaults(run=lambda a: config_set(a.key, a.value))
    return parser


if __name__ == "__main__":
    args = build_parser().parse_args()
    try:
        args.run(args)
    except sqlite3.Error as err:
        sys.exit(f"error: {err}")
