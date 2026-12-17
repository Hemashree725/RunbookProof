# RunbookProof

An AI agent that finds out-of-date IT runbooks, fixes them, and proves each fix works before a human approves it.

![Dashboard](docs/dashboard.png)

## The problem

Support teams follow runbooks (step-by-step Markdown guides) during outages. Systems change and runbooks do not: a flag is renamed, a table moves, a command disappears. People find out at 3 a.m. AI agents that follow runbooks have the same problem, only faster.

## What it does

1. Copies the system into a throw-away sandbox and runs the runbook, step by step.
2. When a step fails, the agent investigates with read-only tools: files, database, command help.
3. It suggests a new command. Plain Python rules check the suggestion before it can run.
4. The whole runbook runs again **from step 1 in a new sandbox**. Only a full pass counts as proof.
5. A human sees the diff and the proof, then approves or rejects.

If the feature is gone or the service itself is broken, the agent does not guess. It escalates.

```mermaid
flowchart LR
  A[Run all steps<br>in new sandbox] -->|all pass, no change| H[Healthy]
  A -->|step failed| P[Plan<br>LLM or rules]
  P -->|suggests fix| G[Guard<br>policy.yaml]
  G -->|refused| P
  G -->|allowed| A
  P -->|bad earlier fix| A
  P -->|cannot fix| E[Escalate]
  A -->|all pass with fixes| R[Human review]
  R --> F[Approved or rejected]
```

## Run it

Needs Python 3.11+ and bash (on Windows, install [Git for Windows](https://gitforwindows.org)).

```
pip install -r requirements.txt
python main.py serve
```

Open http://127.0.0.1:8000, pick `log-renamed` and press **Test the runbook**.
This uses the rule-based planner and needs no API key.

### Use an LLM

1. Copy `.env.example` to `.env` and add your model and key.
2. Start Docker, then run `docker build -t runbookproof-sandbox -f Dockerfile.sandbox .`
3. Run `python main.py bench --planner llm`

### Use it on your own runbook

```
python main.py check my-runbook.md --env path/to/copy-of-system
```

The exit code is 1 when a human should look, so it can run in CI. Each step is a `## ` heading, one `bash` block, and an optional ``Expect: `regex` `` line.

## Results

`## Results

`python main.py bench --planner rules` and `python main.py bench --planner llm` run 20 cases against PayDesk, a small payments service in `lab/`. Each case is checked by a hidden test the agent never sees.

| Planner | Healthy left alone | Repaired | Correctly escalated | Wrong fixes |
|---|---|---|---|---|
| Rules (baseline) | 5/5 | 10/12 | 3/3 | 0 |
| Gemini 3.5 Flash-Lite | 5/5 | 11/12 | 3/3 | 0 |

The LLM planner improved repair performance from 10/12 to 11/12 while maintaining zero wrong fixes. It successfully handled the reworded subcommand case (`unlock` became `enable`). One repair case remains unresolved: `status-value-reworded` (`STUCK` became `ON_HOLD`).

The AI planner was tested using `google_genai:gemini-3.5-flash-lite`. All results are from the actual benchmark run.

**A bug the benchmark caught:** an early version reported a "proven" fix that compressed the right log but left another step using the old file name. Every step passed, yet the hidden check failed. Now a rename is applied to the whole runbook and proven again from step 1.

## Safety

| Risk | Protection |
|---|---|
| Agent harms the real system | Works on a copy. Docker mode has no network, limited memory and dropped privileges |
| Agent cheats to pass (`\|\| true`, `echo`) | Refused by `policy.yaml`; expected outputs cannot be edited |
| Prompt injection in files | The LLM only has read-only tools, and the policy is code, not a prompt |
| Similar name, different action | Full replay plus human review |
| API keys leak | Commands run without the app's environment variables |

## Limits

- The benchmark is small and written by the project's author. The rules were improved while looking at it, so treat the numbers as a regression test, not a claim about real systems.
- `local` sandbox mode is a temp folder, not real isolation. Use it only with files you trust.
- The proof is only as good as the `Expect:` lines. A weak check can let a wrong fix through, which is why a human approves.
- Only commands that work on files can be tested. Cloud and network steps need a staging system.
