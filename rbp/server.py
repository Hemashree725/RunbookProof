"""Dashboard: start a check, watch the agent, approve or reject the fix."""
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from . import exam, lab, license
from .agent import build_agent, start_state
from .store import Store


class NewRun(BaseModel):
    case: str


class Decision(BaseModel):
    approve: bool


class Signature(BaseModel):
    license_id: int
    name: str = Field(min_length=2, max_length=60, pattern=r"\S")


def create_app(planner, work=None, approved=None):
    work = Path(work or lab.ROOT / "work")
    approved = Path(approved or lab.ROOT / "approved")
    work.mkdir(exist_ok=True)
    store = Store(work / "runs.db")
    saver = SqliteSaver(sqlite3.connect(work / "checkpoints.db", check_same_thread=False))
    stamp = license.fingerprint(planner)  # of the code that is running now
    agent = build_agent(planner, saver, tier_for=lambda kinds: license.allowed_tier(
        kinds, store.license(signed=True), store.license(), stamp))
    pool = ThreadPoolExecutor(max_workers=2)
    cases = {case["name"]: case for case in lab.cases()}
    progress = {"running": False, "done": 0, "total": 0, "last": "", "error": ""}
    progress_lock = threading.Lock()
    app = FastAPI(title="RunbookProof")

    def config(run_id):
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}

    def work_on(run_id, state):
        try:
            for latest in agent.stream(state, config(run_id), stream_mode="values"):
                # needs_review is saved only after the graph is safely paused
                status = "running" if latest["status"] == "needs_review" else latest["status"]
                store.update(run_id, {**latest, "status": status})
            final = agent.get_state(config(run_id)).values
            if final["status"] == "auto_approved":
                save_runbook(run_id, final)
            store.update(run_id, final)
        except Exception as err:
            store.fail(run_id, f"{err!r}"[:300])

    def saved_file(run_id, state):
        return approved / f"{state['name']}.{run_id[:8]}.md"

    def save_runbook(run_id, state):
        approved.mkdir(exist_ok=True)
        saved_file(run_id, state).write_text(state["fixed_text"], encoding="utf-8")

    def take_exam():
        def show(done, total, row):
            progress.update(done=done, total=total, last=f"{row['case']}: {row['result']}")
        try:
            grades, rows = exam.run(planner, progress=show)
            store.add_license(planner.name, stamp, grades, rows)
        except Exception as err:
            progress["error"] = f"{err!r}"[:300]
        finally:
            progress["running"] = False

    @app.get("/")
    def page():
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    @app.get("/api/overview")
    def overview():
        names = [{"name": c["name"], "runbook": c["runbook"]} for c in cases.values()]
        return {"planner": planner.name, "cases": names, "runs": store.runs(), "totals": store.totals()}

    @app.post("/api/runs", status_code=201)
    def create(new: NewRun):
        if new.case not in cases:
            raise HTTPException(404, "unknown environment")
        case, run_id = cases[new.case], uuid.uuid4().hex
        state = start_state(run_id, lab.RUNBOOKS / f"{case['runbook']}.md", lab.ENVS / new.case)
        store.create(run_id, case["runbook"], new.case, planner.name)
        pool.submit(work_on, run_id, state)
        return {"id": run_id}

    @app.get("/api/runs/{run_id}")
    def get(run_id: str):
        run = store.get(run_id)
        if not run:
            raise HTTPException(404, "no such run")
        return run

    @app.post("/api/runs/{run_id}/decision")
    def decide(run_id: str, decision: Decision):
        if not store.claim(run_id):
            raise HTTPException(409, "this run is not waiting for a decision")
        try:
            agent.invoke(Command(resume=decision.approve), config(run_id))
            state = agent.get_state(config(run_id)).values
            if state["status"] == "approved":
                save_runbook(run_id, state)
            store.update(run_id, state)
        except Exception as err:
            store.fail(run_id, f"{err!r}"[:300])
            raise HTTPException(500, "could not save the decision")
        return store.get(run_id)

    @app.post("/api/runs/{run_id}/wrong")
    def report_wrong(run_id: str):
        if not store.withdraw(run_id):
            raise HTTPException(409, "only a fix the agent saved alone can be reported")
        state = agent.get_state(config(run_id)).values
        saved_file(run_id, state).unlink(missing_ok=True)
        store.drop_to_tier_3(state["kinds"], f"A human reported a wrong fix in {store.get(run_id)['env']}")
        return store.get(run_id)

    @app.get("/api/license")
    def show_license():
        return {"planner": planner.name, "fingerprint": stamp, "exam": progress, "meaning": license.MEANING,
                "latest": store.license(), "signed": store.license(signed=True),
                "in_force": {kind: dict(zip(("tier", "why"), license.allowed_tier(
                    [kind], store.license(signed=True), store.license(), stamp))) for kind in license.KINDS}}

    @app.post("/api/license/exam", status_code=202)
    def start_exam():
        with progress_lock:
            if progress["running"]:
                raise HTTPException(409, "the exam is already running")
            progress.update(running=True, done=0, total=0, last="", error="")
        threading.Thread(target=take_exam, daemon=True).start()
        return {"started": True}

    @app.post("/api/license/sign")
    def sign(signature: Signature):
        latest = store.license()
        if not latest or latest["id"] != signature.license_id:
            raise HTTPException(409, "a newer exam result exists, read that one first")
        if latest["fingerprint"] != stamp:
            raise HTTPException(409, "the agent changed after this exam, run the exam again")
        if not store.sign(latest["id"], signature.name.strip()):
            raise HTTPException(409, "this license is already signed")
        return store.license(signed=True)

    return app
