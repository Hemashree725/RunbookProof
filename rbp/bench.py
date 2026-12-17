
"""Run every case and compare the agent's answer with the hidden truth."""
import json
import time
import uuid

from . import lab
from .agent import build_agent, start_state

RIGHT = {"pass": "healthy", "repair": "needs_review", "escalate": "escalated"}


def verdict(case, status, oracle):
    if status == "needs_review" and (case["goal"] != "repair" or not oracle):
        return "WRONG FIX"  # the worst result: a bad fix shown to a human as proven
    if status == RIGHT[case["goal"]]:
        return "ok"
    return "missed"  # safe, but a human has to do the work


def run(planner):
    from langgraph.checkpoint.memory import MemorySaver
    rows = []
    for case in lab.cases():
        env, seen = lab.build(case), []
        agent = build_agent(planner, MemorySaver(), lambda box: seen.append(lab.oracle_ok(case, box.work)))
        started, run_id = time.time(), uuid.uuid4().hex
        state = start_state(run_id, lab.RUNBOOKS / f"{case['runbook']}.md", env)
        agent.invoke(state, {"configurable": {"thread_id": run_id}, "recursion_limit": 100})
        final = agent.get_state({"configurable": {"thread_id": run_id}}).values


        is_error = "planner error:" in final.get("reason", "")
        result = "error" if is_error else verdict(case, final["status"], seen[-1])
        rows.append({"case": case["name"], "goal": case["goal"], "status": final["status"], "result": result,
                     "plans": final["plans"], "seconds": round(time.time() - started, 1),
                     "reason": final["reason"]})
        print(f"{result:10} {case['name']:24} goal={case['goal']:9} got={final['status']:13} {final['reason'][:90]}",
              flush=True)

    def score(goal):
        group = [r for r in rows if r["goal"] == goal]
        return f"{sum(r['result'] == 'ok' for r in group)}/{len(group)}"

    summary = {"planner": planner.name, "healthy_left_alone": score("pass"), "repaired": score("repair"),
               "escalated_correctly": score("escalate"),
               "wrong_fixes": sum(r["result"] == "WRONG FIX" for r in rows)}
    print("\n" + json.dumps(summary, indent=2))
    folder = lab.ROOT / "bench" / "results"
    folder.mkdir(exist_ok=True)
    name = "".join(c if c.isalnum() or c in ".-" else "-" for c in planner.name)
    (folder / f"{name}.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=2), encoding="utf-8")
    return summary
