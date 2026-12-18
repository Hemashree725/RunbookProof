"""Save every run and every event in SQLite, so there is an audit log."""
import json
import sqlite3
import threading
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, runbook TEXT, env TEXT, planner TEXT, created TEXT,
  status TEXT, reason TEXT, diff TEXT);
CREATE TABLE IF NOT EXISTS events (
  run_id TEXT REFERENCES runs(id), n INTEGER, kind TEXT, text TEXT, detail TEXT,
  PRIMARY KEY (run_id, n));
CREATE TABLE IF NOT EXISTS licenses (
  id INTEGER PRIMARY KEY, planner TEXT, fingerprint TEXT, created TEXT, evidence TEXT,
  signed_by TEXT, signed_at TEXT);
CREATE TABLE IF NOT EXISTS license_kinds (
  license_id INTEGER REFERENCES licenses(id), kind TEXT, tier INTEGER, was INTEGER, reason TEXT,
  "right" INTEGER, missed INTEGER, wrong INTEGER, errors INTEGER, PRIMARY KEY (license_id, kind));
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.executescript(SCHEMA)
            # a run that was cut off by a restart cannot continue, because its sandbox is gone
            self.db.execute("UPDATE runs SET status='failed', reason='server restarted' WHERE status='running'")

    def create(self, run_id, runbook, env, planner):
        with self.lock, self.db:
            self.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,'running','','')",
                            (run_id, runbook, env, planner, now()))

    def update(self, run_id, state):
        with self.lock, self.db:
            self.db.execute("UPDATE runs SET status=?, reason=?, diff=? WHERE id=?",
                            (state["status"], state["reason"], state["diff"], run_id))
            self.db.executemany("INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)", [
                (run_id, n, e["kind"], e["text"], e["detail"]) for n, e in enumerate(state["events"])])

    def fail(self, run_id, reason):
        with self.lock, self.db:
            self.db.execute("UPDATE runs SET status='failed', reason=? WHERE id=?", (reason, run_id))

    def claim(self, run_id):
        """Only the first decision counts, even if two people click at once."""
        with self.lock, self.db:
            return self.db.execute("UPDATE runs SET status='deciding' WHERE id=? AND status='needs_review'",
                                   (run_id,)).rowcount == 1

    def rows(self, query, args=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(query, args)]

    def runs(self):
        return self.rows("SELECT * FROM runs ORDER BY created DESC, rowid DESC LIMIT 50")

    def get(self, run_id):
        found = self.rows("SELECT * FROM runs WHERE id=?", (run_id,))
        if not found:
            return None
        return {**found[0], "events": self.rows("SELECT * FROM events WHERE run_id=? ORDER BY n", (run_id,))}

    def totals(self):
        return {r["status"]: r["n"] for r in self.rows("SELECT status, COUNT(*) n FROM runs GROUP BY status")}

    def withdraw(self, run_id):
        """Only a fix the agent saved alone can be withdrawn, and only once."""
        with self.lock, self.db:
            return self.db.execute(
                "UPDATE runs SET status='withdrawn', reason='Reported as wrong by a human' "
                "WHERE id=? AND status='auto_approved'", (run_id,)).rowcount == 1

    # --- licenses ---

    def add_license(self, planner, fingerprint, grades, evidence):
        signed = self.license(signed=True)
        was = signed["tiers"] if signed else {}
        with self.lock, self.db:
            license_id = self.db.execute(
                "INSERT INTO licenses (planner, fingerprint, created, evidence) VALUES (?,?,?,?)",
                (planner, fingerprint, now(), json.dumps(evidence))).lastrowid
            self.db.executemany("INSERT INTO license_kinds VALUES (?,?,?,?,?,?,?,?,?)", [
                (license_id, g["kind"], g["tier"], was.get(g["kind"]), g["reason"],
                 g["right"], g["missed"], g["wrong"], g["errors"]) for g in grades])
        return license_id

    def license(self, signed=False):
        """The newest license, or the newest signed one."""
        found = self.rows("SELECT * FROM licenses" + (" WHERE signed_by IS NOT NULL" if signed else "")
                          + " ORDER BY id DESC LIMIT 1")
        if not found:
            return None
        kinds = self.rows("SELECT * FROM license_kinds WHERE license_id=?", (found[0]["id"],))
        return {**found[0], "evidence": json.loads(found[0]["evidence"]), "kinds": kinds,
                "tiers": {k["kind"]: k["tier"] for k in kinds}}

    def sign(self, license_id, name):
        with self.lock, self.db:
            return self.db.execute("UPDATE licenses SET signed_by=?, signed_at=? WHERE id=? AND signed_by IS NULL",
                                   (name, now(), license_id)).rowcount == 1

    def drop_to_tier_3(self, kinds, reason):
        """A wrong fix in real use counts the same as a wrong fix in the exam."""
        ids = {lic["id"] for lic in (self.license(), self.license(signed=True)) if lic}
        with self.lock, self.db:
            self.db.executemany("UPDATE license_kinds SET tier=3, reason=? WHERE license_id=? AND kind=?",
                                [(reason, i, kind) for i in ids for kind in kinds])
