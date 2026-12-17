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
"""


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
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.lock, self.db:
            self.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,'running','','')",
                            (run_id, runbook, env, planner, now))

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
