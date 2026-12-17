"""Read .env and choose the planner."""
import os
from pathlib import Path

from .planners import LLMPlanner, RulePlanner


def load_env():
    file = Path(__file__).parent.parent / ".env"
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def get_planner(kind=None):
    """kind: 'rules', 'llm' or None (LLM if a MODEL is set)."""
    model = os.getenv("MODEL", "")
    if kind == "rules" or (kind is None and not model):
        return RulePlanner()
    if not model:
        raise SystemExit("Set MODEL and the API key in .env first (see .env.example)")
    if os.getenv("SANDBOX", "local") == "local" and os.getenv("ALLOW_LOCAL_LLM") != "1":
        raise SystemExit("An LLM should run commands in Docker: set SANDBOX=docker in .env.\n"
                         "For the practice lab only, you can set ALLOW_LOCAL_LLM=1 instead.")
    return LLMPlanner(model)
