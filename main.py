"""RunbookProof: find out-of-date runbooks, fix them, and prove the fix works."""
import argparse
import uuid

from rbp import bench, exam, lab, license, settings
from rbp.agent import build_agent, start_state


def check(args):
    """Test one runbook. Exit code 1 means a human should look, so CI can use it."""
    planner = settings.get_planner(args.planner)
    state = start_state(uuid.uuid4().hex, args.runbook, args.env)
    from langgraph.checkpoint.memory import MemorySaver
    config = {"configurable": {"thread_id": state["run_id"]}, "recursion_limit": 100}
    agent = build_agent(planner, MemorySaver())
    agent.invoke(state, config)
    final = agent.get_state(config).values
    for e in final["events"]:
        print(f"[{e['kind']:8}] {e['text']}" + (f"\n           {e['detail']}" if e["detail"] else ""))
    print(f"\n{final['status'].upper()}: {final['reason']}\n{final['diff']}")
    return 0 if final["status"] == "healthy" else 1


def make_lab(args):
    for case in lab.cases():
        lab.build(case)
    print(f"practice environments are in {lab.ENVS}")


def run_bench(args):
    result = bench.run(settings.get_planner(args.planner))
    return 1 if result["wrong_fixes"] else 0


def run_exam(args):
    """Grade the agent. The dashboard shows the result and asks for a signature."""
    from rbp.store import Store
    planner = settings.get_planner(args.planner)
    grades, rows = exam.run(planner, args.repeats, lambda done, total, row: print(
        f"{done:3}/{total} {row['result']:10} {row['case']:24} {', '.join(row['kinds'])}", flush=True))
    (lab.ROOT / "work").mkdir(exist_ok=True)
    Store(lab.ROOT / "work" / "runs.db").add_license(planner.name, license.fingerprint(planner), grades, rows)
    print()
    for g in grades:
        print(f"Tier {g['tier']}  {g['kind']:9} {g['reason']}")
    print("\nTo sign it: python main.py serve, then open the Agent license tab")
    return 0


def serve(args):
    import uvicorn
    from rbp.server import create_app
    make_lab(args)
    uvicorn.run(create_app(settings.get_planner(args.planner)), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    settings.load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("check", help="test one runbook")
    p.add_argument("runbook")
    p.add_argument("--env", required=True, help="folder that holds a copy of the system")
    p.set_defaults(run=check)
    commands.add_parser("lab", help="build the practice environments").set_defaults(run=make_lab)
    commands.add_parser("bench", help="measure the agent").set_defaults(run=run_bench)
    p = commands.add_parser("exam", help="grade the agent for its license")
    p.add_argument("--repeats", type=int, help="times to run each case (LLM only, default 3)")
    p.set_defaults(run=run_exam)
    p = commands.add_parser("serve", help="open the dashboard")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(run=serve)
    for p in commands.choices.values():
        p.add_argument("--planner", choices=["rules", "llm"])
    args = parser.parse_args()
    raise SystemExit(args.run(args))
