"""Run commands on a throw-away copy of the environment, never on the original."""
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

TIMEOUT = 30
IMAGE = "runbookproof-sandbox"


def find_bash():
    git_bash = Path("C:/Program Files/Git/bin/bash.exe")  # Windows
    return str(git_bash) if git_bash.exists() else shutil.which("bash")


class Sandbox:
    def __init__(self, env_dir, kind=None):
        self.kind = kind or os.getenv("SANDBOX", "local")
        if self.kind not in ("local", "docker"):
            raise ValueError("SANDBOX must be local or docker")
        self.root = Path(tempfile.mkdtemp(prefix="rbp-"))
        self.work = self.root / "work"
        shutil.copytree(env_dir, self.work)

    def run(self, command):
        """Return (exit code, output)."""
        name = f"rbp-{uuid.uuid4().hex[:12]}"
        if self.kind == "docker":
            call = ["docker", "run", "--rm", "--name", name, "--network", "none",
                    "--memory", "256m", "--pids-limit", "64", "--cap-drop", "ALL",
                    "--security-opt", "no-new-privileges"]
            if hasattr(os, "getuid"):
                call += ["--user", f"{os.getuid()}:{os.getgid()}"]
            call += ["-v", f"{self.work}:/work", "-w", "/work", IMAGE, "bash", "-c", command]
            env = None
        else:
            call = [find_bash(), "-c", command]
            env = self.local_env()
        try:
            done = subprocess.run(call, cwd=self.work, env=env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=TIMEOUT,
                                  stdin=subprocess.DEVNULL)
            return done.returncode, (done.stdout + done.stderr).strip()[-4000:]
        except subprocess.TimeoutExpired:
            if self.kind == "docker":
                subprocess.run(["docker", "kill", name], capture_output=True)
            return 124, f"stopped: took longer than {TIMEOUT} seconds"

    def local_env(self):
        """A small environment, so API keys are never visible to commands."""
        bin_dir = self.root / "bin"
        if not bin_dir.exists():
            bin_dir.mkdir()
            python = bin_dir / "python3"
            python.write_text(f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n',
                              encoding="utf-8", newline="\n")
            python.chmod(0o755)
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", HOME=str(self.work),
                   PYTHONDONTWRITEBYTECODE="1")
        return env

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)
