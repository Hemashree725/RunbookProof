"""Dashboard: start a check, watch the agent, approve or reject the fix."""
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel

from . import lab
from .agent import build_agent, start_state
from .store import Store


class NewRun(BaseModel):
    case: str


class Decision(BaseModel):
    approve: bool


def create_app(planner, work=None, approved=None):
    work = Path(work or lab.ROOT / "work")
    approved = Path(approved or lab.ROOT / "approved")
    work.mkdir(exist_ok=True)
    store = Store(work / "runs.db")
    saver = SqliteSaver(sqlite3.connect(work / "checkpoints.db", check_same_thread=False))
    agent = build_agent(planner, saver)
    pool = ThreadPoolExecutor(max_workers=2)
    cases = {case["name"]: case for case in lab.cases()}
    app = FastAPI(title="RunbookProof")

    def config(run_id):
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 100}

    def work_on(run_id, state):
        try:
            for latest in agent.stream(state, config(run_id), stream_mode="values"):
                # needs_review is saved only after the graph is safely paused
                status = "running" if latest["status"] == "needs_review" else latest["status"]
                store.update(run_id, {**latest, "status": status})
            store.update(run_id, agent.get_state(config(run_id)).values)
        except Exception as err:
            store.fail(run_id, f"{err!r}"[:300])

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
                approved.mkdir(exist_ok=True)
                (approved / f"{state['name']}.{run_id[:8]}.md").write_text(state["fixed_text"], encoding="utf-8")
            store.update(run_id, state)
        except Exception as err:
            store.fail(run_id, f"{err!r}"[:300])
            raise HTTPException(500, "could not save the decision")
        return store.get(run_id)

    return app
