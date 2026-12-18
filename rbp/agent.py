"""The agent as a LangGraph graph.

    run_steps -- all passed, nothing changed --> END (healthy)
    run_steps -- all passed with fixes --------> license
    license ---- Tier 1 -----------------------> END (auto_approved)
    license ---- Tier 2 -----------------------> review -> END (approved or rejected)
    license ---- Tier 3 -----------------------> END (advice)
    run_steps -- a step failed ----------------> plan
    plan ------- no fix, but has older fixes --> drop the latest one -> run_steps
    plan ------- cannot fix it ----------------> END (escalated)
    plan ------- suggests a fix ---------------> guard
    guard ------ breaks a rule ----------------> plan
    guard ------ allowed ----------------------> run_steps (new sandbox, from step 1)
"""
import re
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import policy, runbook
from .license import MEANING, kinds_of
from .inspector import Inspector
from .sandbox import Sandbox

MAX_PLANS = 8


class State(TypedDict, total=False):
    run_id: str
    name: str
    env_dir: str
    text: str         # the runbook as it was
    steps: list       # steps, with the fixes so far
    failure: dict     # which step failed, and its output
    fixes: list       # step numbers fixed so far, oldest first
    tried: dict       # step number -> commands that did not work
    plan: dict        # latest answer from the planner
    plans: int
    fixed_text: str
    diff: str
    kinds: list       # what the fix changes: command, files, config, database
    status: str       # running, healthy, needs_review, approved, rejected, escalated, auto_approved, advice
    reason: str
    events: list      # everything the agent did, for the audit log


def event(kind, text, detail=""):
    return {"kind": kind, "text": text, "detail": detail}


def build_agent(planner, checkpointer=None, on_finish=None, tier_for=None):
    """on_finish(sandbox) sees the last sandbox before it is deleted (used by the benchmark).
    tier_for(kinds) returns (tier, reason). Without it, every fix needs a human.
    """
    boxes = {}  # run_id -> sandbox of the latest attempt

    def close_box(run_id, finished=False):
        box = boxes.pop(run_id, None)
        if box:
            if finished and on_finish:
                on_finish(box)
            box.close()

    def run_steps(state):
        close_box(state["run_id"])
        box = boxes[state["run_id"]] = Sandbox(state["env_dir"])
        events = state["events"] + [event("run", "New sandbox, running from step 1")]
        for i, step in enumerate(state["steps"]):
            output, problem = "", policy.check_command(step["command"])
            if not problem:
                code, output = box.run(step["command"])
                if code != 0:
                    problem = f"exit code {code}"
                elif step["expect"] and not re.search(step["expect"], output, re.M):
                    problem = f"output does not match {step['expect']}"
            if problem:
                events.append(event("fail", f"Step {i + 1} failed: {problem}", output))
                tried = {**state["tried"]}
                tried[str(i)] = tried.get(str(i), []) + [step["command"]]
                failure = {"step": i, "problem": problem, "output": output}
                return {"events": events, "failure": failure, "tried": tried}
            events.append(event("pass", f"Step {i + 1} passed", output))

        close_box(state["run_id"], finished=True)
        fixed = runbook.rewrite(state["text"], state["steps"])
        if fixed == state["text"]:
            return {"events": events, "failure": {}, "status": "healthy", "reason": "Every step works"}
        events.append(event("proof", "The fixed runbook passed from start to end"))
        return {"events": events, "failure": {}, "status": "needs_review",
                "reason": "Fix tested, waiting for a human", "fixed_text": fixed,
                "diff": runbook.diff(state["text"], fixed, f"{state['name']}.md")}

    def plan(state):
        failure, events = state["failure"], list(state["events"])
        i = failure["step"]
        if failure["problem"].startswith("blocked"):
            answer = {"action": "escalate", "reason": failure["problem"]}
        elif state["plans"] >= MAX_PLANS:
            answer = {"action": "escalate", "reason": f"gave up after {MAX_PLANS} plans"}
        else:
            try:
                answer = planner.propose(
                    state["steps"][i], failure, Inspector(boxes[state["run_id"]]),
                    state["tried"][str(i)], lambda text: events.append(event("look", text)))
            except Exception as err:  # no network, no quota: a human takes over
                answer = {"action": "escalate", "reason": f"planner error: {err!r}"[:300]}
        result = {"plan": answer, "plans": state["plans"] + 1, "events": events}
        if answer["action"] == "escalate" and answer.get("can_undo") and state["fixes"]:
            k = state["fixes"][-1]
            bad = state["steps"][k]["command"]
            events.append(event("undo", f"No way forward ({answer['reason']}). Starting again without this fix", bad))
            return {**result, "steps": runbook.parse(state["text"]), "fixes": [],
                    "tried": {**state["tried"], str(k): state["tried"].get(str(k), []) + [bad]}}
        if answer["action"] == "escalate":
            close_box(state["run_id"], finished=True)
            events.append(event("escalate", answer["reason"]))
            result.update(status="escalated", reason=f"Step {i + 1}: {answer['reason']}")
        else:
            events.append(event("plan", answer["reason"], answer["command"]))
        return result

    def guard(state):
        i, command = state["failure"]["step"], state["plan"]["command"]
        originals = [step["command"] for step in runbook.parse(state["text"])]
        steps = [dict(step) for step in state["steps"]]
        steps[i]["command"] = command
        for step in steps[:i] + steps[i + 1:]:
            step["command"] = policy.spread(originals[i], command, step["command"])
        tried = state["tried"][str(i)]
        files = Inspector(boxes[state["run_id"]]).files()
        refused = "already tried" if command in tried else policy.check_fix(originals[i], command, files)
        for old, step in zip(originals, steps):  # a rename can also change other steps
            if not refused and step["command"] != old:
                refused = policy.check_fix(old, step["command"], files)
        refused = refused or policy.check_consistent(originals, [step["command"] for step in steps])
        if refused:
            return {"plan": {**state["plan"], "refused": refused},
                    "tried": {**state["tried"], str(i): tried + [command]},
                    "events": state["events"] + [event("refused", f"Fix refused: {refused}", command)]}
        return {"steps": steps, "fixes": state["fixes"] + [i]}

    def license(state):
        kinds = kinds_of(runbook.parse(state["text"]), state["steps"])
        if not tier_for:
            return {"kinds": kinds}
        tier, why = tier_for(kinds)
        events = state["events"] + [event("tier", f"Tier {tier}, {MEANING[tier]} ({why})")]
        if tier == 1:
            return {"kinds": kinds, "events": events, "status": "auto_approved",
                    "reason": "Fix tested and saved by the agent under its license"}
        if tier == 3:
            return {"kinds": kinds, "events": events, "status": "advice",
                    "reason": "The agent is not trusted with this kind of fix. Check it and edit the runbook yourself"}
        return {"kinds": kinds, "events": events}

    def review(state):
        approved = interrupt(state["diff"])  # the graph stops here until a human answers
        status = "approved" if approved else "rejected"
        return {"status": status, "reason": f"{status.title()} by a human",
                "events": state["events"] + [event("human", status.title())]}

    graph = StateGraph(State)
    for node in (run_steps, plan, guard, license, review):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "run_steps")
    graph.add_conditional_edges(
        "run_steps", lambda s: "plan" if s["failure"] else "license" if s["status"] == "needs_review" else END,
        ["plan", "license", END])
    graph.add_conditional_edges(
        "plan", lambda s: END if s["status"] == "escalated" else
        "guard" if s["plan"]["action"] == "fix" else "run_steps", ["guard", "run_steps", END])
    graph.add_conditional_edges(
        "guard", lambda s: "plan" if s["plan"].get("refused") else "run_steps", ["plan", "run_steps"])
    graph.add_conditional_edges(
        "license", lambda s: "review" if s["status"] == "needs_review" else END, ["review", END])
    graph.add_edge("review", END)
    return graph.compile(checkpointer=checkpointer)


def start_state(run_id, path, env_dir):
    text, steps = runbook.load(path)
    return {"run_id": run_id, "name": Path(path).stem, "env_dir": str(env_dir), "text": text, "steps": steps,
            "failure": {}, "fixes": [], "tried": {}, "plan": {}, "plans": 0, "kinds": [], "fixed_text": "", "diff": "",
            "status": "running", "reason": "", "events": []}
