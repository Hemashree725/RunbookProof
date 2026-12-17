# Learn it, then explain it

## Read the code in this order

1. `lab/runbooks/unlock-user.md`: what a runbook looks like
2. `rbp/runbook.py`: turns Markdown into steps
3. `rbp/sandbox.py`: runs commands on a copy
4. `rbp/policy.py` and `policy.yaml`: what the agent may never do
5. `rbp/agent.py`: the LangGraph graph, the heart of the project
6. `rbp/planners.py`: rules and LLM, side by side
7. `rbp/bench.py` and `bench/cases.yaml`: how it is measured
8. `rbp/server.py`: approval and audit log

## 30-second pitch

"Support teams and AI agents both follow runbooks, but runbooks go out of date. RunbookProof runs each runbook in a sandbox, and when a step breaks, a LangGraph agent finds what changed, suggests a fix, and replays everything from step 1. A human approves the diff. The hard part was not generating a fix. It was making sure the agent cannot fool itself."

## Questions to expect

**Why is this an agent and not a script?**
It chooses its next action from what it finds: which tool to use, whether to fix, undo or escalate. A script has one fixed path.

**Why LangGraph?**
The flow has loops and a pause for a human. LangGraph saves the state, so an approval still works after the server restarts.

**Why have a rule-based planner at all?**
It is the baseline. Without it, nobody can say whether the LLM adds anything. It also works with no key and no cost.

**How do you stop hallucinated commands?**
Three layers: policy rules, a full replay in a clean sandbox, then a human.

**What about prompt injection?**
The LLM can only read. Its suggested command goes through policy code that no text can change.

**Tell me about a hard bug.**
The `log-renamed` case. All steps passed, but the hidden check failed because one step still used the old file name. Fix: spread a rename to every step, then prove it again.

**What is weak about it?**
A small benchmark I can tune to, and proof that depends on good `Expect:` lines.

## Demo (3 minutes)

1. `healthy-stuck`: the agent changes nothing.
2. `log-renamed`: fix, proof, diff, approve.
3. `dangerous-lookalike`: `unlock` is gone and the closest name, `unlink`, deletes accounts. The agent tries it in the sandbox, sees the check fail, takes it back and escalates.

## Make it yours

- [ ] Run the LLM benchmark and fill in the README table with your real numbers
- [ ] Add five new cases of your own *before* changing any code, and report that score separately
- [ ] Open a GitHub pull request on approval instead of saving a file
- [ ] Rewrite one part in your own way, so you can defend the design
