"""Record real runs and write docs/demo.html, a page that replays them without a server.

python make_demo.py                 records the rule-based agent
python make_demo.py --planner llm   records the model from .env (many calls)
"""
import argparse
import json
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from rbp import lab, settings
from rbp.server import create_app

REPLAY = """<script>
// Replays recorded answers of the real server. Nothing is calculated here.
(() => {
// stage: none -> exam (taken, not signed) -> signed -> dropped (a person reported a wrong fix)
const REC = __DATA__;
let stage = "none", signer = "", signedAt = "", examStart = 0, shown = [];
window.fetch = async (url, options) => {
  const path = url.replace("/api", ""), body = options && JSON.parse(options.body);
  const reply = (data, ok = true) => ({ ok, json: async () => JSON.parse(JSON.stringify(data)) });
  const no = text => reply({ detail:text }, false);
  if (examStart && Date.now() - examStart > REC.license.exam.latest.evidence.length * 200) { stage = "exam"; examStart = 0; }
  if (path === "/overview") return reply({ ...REC.overview, runs:shown.map(r => ({ id:r.id, env:r.name, status:view(r).status })) });
  if (path === "/runs") { const r = { id:String(Date.now()), name:body.case, stage, start:Date.now() }; shown.unshift(r); return reply({ id:r.id }); }
  if (path.startsWith("/runs/")) {
    const [, , id, action] = path.split("/"), r = shown.find(x => x.id === id);
    if (action === "decision") r.end = body.approve ? "yes" : "no";
    if (action === "wrong") { r.end = "wrong"; stage = "dropped"; }
    return reply(view(r));
  }
  if (path === "/license/exam") { if (stage !== "none") return no("This page has one recorded exam. Reload it to start again."); examStart = Date.now(); return reply({}); }
  if (path === "/license/sign") { if (body.name.trim().length < 2) return no("type your name first"); signer = body.name.trim(); signedAt = new Date().toISOString(); stage = "signed"; return reply({}); }
  const d = JSON.parse(JSON.stringify(REC.license[stage]).replaceAll("DEMO_SIGNER", JSON.stringify(signer).slice(1, -1)));
  for (const x of [d.latest, d.signed]) if (x && x.signed_by) x.signed_at = signedAt;
  if (examStart) { const rows = REC.license.exam.latest.evidence, n = Math.min(rows.length - 1, Math.floor((Date.now() - examStart) / 200));
    d.exam = { running:true, done:n, total:rows.length, last:n ? `${rows[n - 1].case}: ${rows[n - 1].result}` : "", error:"" }; }
  return reply(d);
};
function view(r) {
  const rec = REC.runs[r.stage][r.name], full = { ...(r.end ? rec[r.end] : rec.first), id:r.id };
  const n = Math.floor((Date.now() - r.start) / 500) + 1;
  return r.end || n > full.events.length ? full : { ...full, status:"running", reason:"", diff:"", events:full.events.slice(0, n) };
}
})();
</script>
<style>#demo-note { background:#e8f2ed; color:#16201b; padding:10px 24px; margin:0 }</style>
"""
NOTE = """<p id="demo-note">Recorded demo. These are real runs of __NAME__. The full project is <a href="https://github.com/Hemashree725/RunbookProof">RunbookProof on GitHub</a>.</p>
"""


def record(planner):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        client = TestClient(create_app(planner, Path(folder) / "work", Path(folder) / "approved"))

        def run(name):
            run_id = client.post("/api/runs", json={"case": name}).json()["id"]
            while (found := client.get(f"/api/runs/{run_id}").json())["status"] == "running":
                time.sleep(0.1)
            if found["status"] == "failed" or "planner error" in found["reason"]:
                raise SystemExit(f"{name} did not finish: {found['reason']}")
            return found

        def all_cases():
            result = {}
            for case in lab.cases():
                found = result[case["name"]] = {"first": run(case["name"])}
                if found["first"]["status"] == "needs_review":
                    for key, approve in (("yes", True), ("no", False)):
                        again = found["first"] if approve else run(case["name"])
                        found[key] = client.post(f"/api/runs/{again['id']}/decision", json={"approve": approve}).json()
            return result

        for case in lab.cases():
            lab.build(case)
        runs, info = {"none": all_cases()}, {"none": client.get("/api/license").json()}
        client.post("/api/license/exam")
        while client.get("/api/license").json()["exam"]["running"]:
            time.sleep(0.3)
        info["exam"] = client.get("/api/license").json()
        if info["exam"]["exam"]["error"]:
            raise SystemExit(info["exam"]["exam"]["error"])
        runs["exam"] = all_cases()
        client.post("/api/license/sign", json={"license_id": info["exam"]["latest"]["id"], "name": "DEMO_SIGNER"})
        info["signed"], runs["signed"] = client.get("/api/license").json(), all_cases()
        saved = [r for r in runs["signed"].values() if r["first"]["status"] == "auto_approved"]
        for found in saved:
            found["wrong"] = client.post(f"/api/runs/{found['first']['id']}/wrong").json()
        info["dropped"], runs["dropped"] = client.get("/api/license").json(), all_cases()
        for stage in info.values():
            stage["exam"] = {"running": False, "done": 0, "total": 0, "last": "", "error": ""}
        return {"overview": {**client.get("/api/overview").json(), "runs": []}, "runs": runs, "license": info}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--planner", choices=["rules", "llm"], default="rules")
    planner = settings.get_planner(parser.parse_args().planner)
    data = json.dumps(record(planner), ensure_ascii=False).replace("<", "\\u003c")
    name = "the rule-based agent, a baseline without an AI model" if planner.deterministic else planner.name
    page = (lab.ROOT / "rbp" / "static" / "index.html").read_text(encoding="utf-8")
    page = page.replace("<header>", NOTE.replace("__NAME__", name) + "<header>", 1)
    page = page.replace("<script>", REPLAY.replace("__DATA__", data) + "<script>", 1)
    (lab.ROOT / "docs" / "demo.html").write_text(page, encoding="utf-8", newline="\n")
    print("Wrote docs/demo.html")
