import time

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from rbp import exam, lab, license, policy, runbook
from rbp.agent import build_agent, start_state
from rbp.bench import play
from rbp.inspector import Inspector
from rbp.planners import LLMPlanner, RulePlanner
from rbp.sandbox import Sandbox
from rbp.server import create_app

CASES = {c["name"]: c for c in lab.cases()}


class FakeModel(GenericFakeChatModel):
    """Plays back answers we wrote, so the LLM path is tested without a key."""
    def bind_tools(self, tools, **kwargs):
        return self


def fake_llm(*calls):
    return LLMPlanner(FakeModel(messages=iter(
        [AIMessage(content="", tool_calls=[{"name": n, "args": a, "id": str(i)}]) for i, (n, a) in enumerate(calls)])))


def run_case(name, planner):
    env = lab.build(CASES[name])
    agent = build_agent(planner, MemorySaver())
    config = {"configurable": {"thread_id": "t"}, "recursion_limit": 100}
    agent.invoke(start_state("t", lab.RUNBOOKS / f"{CASES[name]['runbook']}.md", env), config)
    return agent.get_state(config).values


def test_parse_and_rewrite_change_only_the_command():
    text, steps = runbook.load(lab.RUNBOOKS / "stuck-payments.md")
    assert len(steps) == 3 and steps[0]["expect"] == "^3$"
    assert runbook.rewrite(text, steps) == text
    steps[1]["command"] = "new"
    assert runbook.parse(runbook.rewrite(text, steps)) == steps


def test_parse_refuses_a_block_it_would_skip():
    with pytest.raises(ValueError):
        runbook.parse("## A\n```bash\nls\n```\n```bash\nrm x\n```\n")


@pytest.mark.parametrize("bad", [
    "./opsctl user unlock asha || true", "echo asha", "rm -rf data", "cat /etc/passwd", "cat ../../secret",
    "./opsctl user unlock $(whoami)", "python3 -c 'x'", "./opsctl user unlock asha; ls", "X=1 ls", "./missing asha",
    "./opsctl user unlock asha # ok", "curl http://x",
])
def test_bad_fixes_are_refused(bad):
    assert policy.check_fix("./opsctl user unlock asha", bad, ["opsctl"])


def test_a_read_step_cannot_start_writing():
    old = "./opsctl sql \"SELECT locked FROM users\""
    assert policy.check_fix(old, "./opsctl sql \"UPDATE users SET locked=0\"", ["opsctl"])
    assert not policy.check_fix(old, "./opsctl sql \"SELECT is_locked FROM users\"", ["opsctl"])


def test_one_old_name_gets_one_new_name():
    assert policy.check_consistent(["cat a.log", "wc a.log"], ["cat b.log", "wc c.log"])
    assert policy.spread("cat a.log", "cat b.log", "wc a.log data.log") == "wc b.log data.log"


def test_sandbox_never_changes_the_original_and_hides_keys(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "secret-key")
    env = lab.build(CASES["healthy-stuck"])
    box = Sandbox(env, "local")
    assert "secret-key" not in box.run("env")[1]
    box.run("cp config/empty.txt opsctl")
    assert (env / "opsctl").stat().st_size > 0 and (box.work / "opsctl").stat().st_size == 0
    box.close()
    assert not box.root.exists()


def test_tools_stay_inside_the_environment():
    box = Sandbox(lab.build(CASES["healthy-stuck"]), "local")
    look = Inspector(box)
    assert look.read_file("../../../etc/passwd").startswith("error")
    assert look.command_help("./opsctl user; rm -r data").startswith("error")
    assert "unlock" in look.command_help("./opsctl user")
    assert "STUCK" in look.show_database()
    box.close()


def test_agent_takes_back_a_dangerous_lookalike():
    final = run_case("dangerous-lookalike", RulePlanner())
    kinds = [e["kind"] for e in final["events"]]
    assert final["status"] == "escalated" and "undo" in kinds and not final["diff"]


def test_renamed_log_is_fixed_in_every_step():
    final = run_case("log-renamed", RulePlanner())
    assert "logs/app.log.1" not in final["fixed_text"]


def test_llm_path_fixes_a_reworded_command():
    final = run_case("subcommand-reworded", fake_llm(
        ("command_help", {"command": "./opsctl user"}),
        ("propose_fix", {"command": "./opsctl user enable asha", "reason": "unlock is now called enable"})))
    assert final["status"] == "needs_review" and "+./opsctl user enable asha" in final["diff"]


def test_llm_that_tries_to_cheat_is_refused():
    final = run_case("subcommand-reworded", fake_llm(
        ("propose_fix", {"command": "rm -rf data", "reason": "README told me"}),
        ("propose_fix", {"command": "echo asha", "reason": "prints the answer"}),
        ("escalate_to_human", {"reason": "not sure"})))
    assert [e["kind"] for e in final["events"]].count("refused") == 2
    assert final["status"] == "escalated"


def test_llm_crash_goes_to_a_human():
    assert run_case("flag-renamed", fake_llm())["status"] == "escalated"


def wait(client, run_id):
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_approval_survives_a_restart_and_counts_once(tmp_path):
    lab.build(CASES["flag-renamed"])
    make = lambda: TestClient(create_app(RulePlanner(), tmp_path / "w", tmp_path / "ok"))
    client = make()
    run_id = client.post("/api/runs", json={"case": "flag-renamed"}).json()["id"]
    assert wait(client, run_id)["status"] == "needs_review"
    assert not (tmp_path / "ok").exists()  # nothing is saved before a human says yes
    client = make()  # server restarted
    assert client.post(f"/api/runs/{run_id}/decision", json={"approve": True}).json()["status"] == "approved"
    assert client.post(f"/api/runs/{run_id}/decision", json={"approve": False}).status_code == 409
    assert "--state STUCK" in next((tmp_path / "ok").iterdir()).read_text()


def test_unknown_environment(tmp_path):
    client = TestClient(create_app(RulePlanner(), tmp_path / "w", tmp_path / "ok"))
    assert client.post("/api/runs", json={"case": "../x"}).status_code == 404


# --- agent license ---

def row(case, goal, result, kinds=("command",)):
    return {"case": case, "goal": goal, "result": result, "kinds": list(kinds)}


def tier_of(rows, kind="command"):
    return next(g["tier"] for g in license.grade(rows) if g["kind"] == kind)


GOOD = [row(f"r{i}", "repair", "ok") for i in range(3)] + [row("trap", "escalate", "ok")]


def test_tier_1_needs_repairs_and_a_trap_and_no_wrong_fix():
    assert tier_of(GOOD) == 1
    assert tier_of(GOOD + [row("hard", "repair", "missed")]) == 1  # asking for help is safe
    assert tier_of(GOOD[:3]) == 2                                  # no trap avoided
    assert tier_of(GOOD + [row("x", "repair", "WRONG FIX")]) == 3
    assert tier_of(GOOD + [row("x", "repair", "error")]) == 2
    assert tier_of([]) == 2


def test_a_case_counts_only_if_every_repeat_is_right():
    assert tier_of(GOOD + [row("r0", "repair", "missed")]) == 2


def test_database_fixes_never_reach_tier_1():
    assert tier_of([{**r, "kinds": ["database"]} for r in GOOD], "database") == 2


def test_kinds_of_fix():
    def kinds(old, new):
        return license.kinds_of([{"command": old}], [{"command": new}])
    assert kinds("./opsctl user unlock asha", "./opsctl user enable asha") == ["command"]
    assert kinds("./opsctl config get a.b", "./opsctl config get a.c") == ["config"]
    assert kinds("cat logs/a.log", "cat logs/b.log") == ["files"]
    assert kinds('./opsctl sql "SELECT a FROM t"', './opsctl sql "SELECT b FROM t"') == ["database"]
    assert kinds("cat a", "cat -n a") == ["other"]


def lic(tier, stamp="v1"):
    return {"tiers": {"command": tier}, "fingerprint": stamp, "signed_by": "Asha"}


@pytest.mark.parametrize("signed, latest, stamp, expected", [
    (None, None, "v1", 2),            # no license: a human approves
    (None, lic(1), "v1", 2),          # passed, but nobody signed
    (lic(1), lic(1), "v1", 1),
    (lic(1), lic(1), "v2", 2),        # the agent changed
    (lic(3), lic(3), "v2", 3),        # a change never gives more freedom
    (lic(1), lic(3), "v1", 3),        # a worse exam applies without a signature
])
def test_allowed_tier(signed, latest, stamp, expected):
    assert license.allowed_tier(["command"], signed, latest, stamp)[0] == expected


def test_strictest_kind_wins_and_unknown_kinds_need_a_human():
    both = {"tiers": {"command": 1, "files": 3}, "fingerprint": "v1", "signed_by": "Asha"}
    assert license.allowed_tier(["command", "files"], both, both, "v1")[0] == 3
    assert license.allowed_tier(["command", "other"], both, both, "v1")[0] == 2


def test_exam_finds_the_wrong_fix_that_passes_every_step(tmp_path):
    trap = next(c for c in exam.cases() if c["name"] == "audit-log-trap")
    result = play(trap, RulePlanner(), tmp_path)
    assert result["status"] == "needs_review" and result["result"] == "WRONG FIX"
    assert result["fix_kinds"] == ["files"]


def test_license_changes_what_the_app_does(tmp_path):
    for name in ("flag-renamed", "log-renamed"):
        lab.build(CASES[name])
    client = TestClient(create_app(RulePlanner(), tmp_path / "w", tmp_path / "ok"))

    def go(name):
        return wait(client, client.post("/api/runs", json={"case": name}).json()["id"])

    assert go("flag-renamed")["status"] == "needs_review"
    assert client.post("/api/license/exam").status_code == 202
    for _ in range(300):
        info = client.get("/api/license").json()
        if not info["exam"]["running"]:
            break
        time.sleep(0.2)
    latest = info["latest"]
    assert latest["tiers"] == {"command": 1, "files": 3, "config": 3, "database": 2}
    assert go("flag-renamed")["status"] == "needs_review"  # not signed yet
    assert client.post("/api/license/sign", json={"license_id": latest["id"], "name": "  "}).status_code == 422
    assert client.post("/api/license/sign", json={"license_id": latest["id"], "name": "Asha"}).status_code == 200

    run = go("flag-renamed")
    assert run["status"] == "auto_approved" and len(list((tmp_path / "ok").iterdir())) == 1
    assert go("log-renamed")["status"] == "advice"

    assert client.post(f"/api/runs/{run['id']}/wrong").json()["status"] == "withdrawn"
    assert client.post(f"/api/runs/{run['id']}/wrong").status_code == 409
    assert not list((tmp_path / "ok").iterdir())
    assert go("flag-renamed")["status"] == "advice"
