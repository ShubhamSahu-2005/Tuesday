"""Shared by factory.py and guard.py. Standard library only; knows no project."""

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
PLUGIN_NAME = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["name"]


def find_root() -> Path:
    """The repository the user works in: the nearest folder upwards with a factory or a .git."""
    if chosen := os.environ.get("FACTORY_ROOT"):
        return Path(chosen)
    start = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
    marked = (p for p in (start, *start.parents) if (p / "factory" / "project.md").exists() or (p / ".git").exists())
    return next(marked, start)


ROOT = find_root()
FACTORY = ROOT / "factory"
BOARD = FACTORY / "board.json"
JOBS = FACTORY / "jobs"

DEFINE = ("intake", "module-context", "spec-writer")
BUILD = ("builder", "gate", "evidence", "review", "approver")
WAITING = ("spec-review", "needs-human", "ready")
CLOSED = ("merged", "rejected")
STAGES = (*DEFINE, "spec-review", *BUILD, "needs-human", "ready", *CLOSED)

# The only files each agent may write. The builder also writes code.
AGENT_FILES = {
    "module-context": ["factory/jobs/*/context.md"],
    "spec-writer": [
        "factory/jobs/*/spec.md",
        "factory/jobs/*/questions.md",
        "factory/jobs/*/tests/**",
    ],
    "builder": ["factory/jobs/*/build.md", "factory/jobs/*/test-changes/**"],
    "security-reviewer": ["factory/jobs/*/round-*/review-security.md"],
    "code-reviewer": ["factory/jobs/*/round-*/review-code.md"],
    "approver": ["factory/jobs/*/decision.md"],
    "note-writer": ["factory/jobs/*/note.md"],
    "backlog-writer": ["factory/jobs/_drafts/backlog.md"],
    "architect": ["factory/jobs/_drafts/architect.md"],
    "gardener": ["factory/jobs/_drafts/gardener.md"],
}


def agent_name(raw: str | None) -> str | None:
    """This plugin's agents without their prefix. Another agent with the same bare name is not ours."""
    if raw and raw.startswith(f"{PLUGIN_NAME}:"):
        return raw.split(":", 1)[1]
    return f"other:{raw}" if raw in AGENT_FILES else raw


class FactoryError(Exception):
    """A problem to show as it is, without a traceback."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    """Replace a file in one step, so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:  # Windows, while the dashboard reads it
            if attempt == 19:
                raise
            time.sleep(0.05)


def new_board() -> dict:
    return {
        "version": 1,
        "updated": now(),
        "human_first": {"limit": 5, "finished": 0},
        "merged_since_gardener": 0,
        "merged_since_architect": 0,
        "jobs": [],
    }


def load_board() -> dict:
    return json.loads(read(BOARD)) if BOARD.exists() else new_board()


def project() -> dict:
    """The settings block in factory/project.md: a fence that starts ```json factory."""
    path = FACTORY / "project.md"
    if not path.exists():
        raise FactoryError("factory/project.md is missing")
    found = re.search(r"```json factory\n(.*?)\n```", read(path), re.S)
    if not found:
        raise FactoryError("factory/project.md has no ```json factory block")
    return json.loads(found[1])


def cast() -> dict[str, str]:
    """What the dashboard's theme calls each role; the role's own id when there is no theme."""
    try:
        theme = json.loads(read(FACTORY / "themes" / f"{project().get('theme', 'hero-squad')}.json"))
        return {role: look["name"] for role, look in theme["roles"].items()}
    except (FactoryError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def glob_match(path: str, patterns: list[str]) -> bool:
    """Match a repository path. ** crosses folders, * does not. Ignores letter case."""
    for pattern in patterns:
        out, i = "", 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                out, i = out + "(?:.*/)?", i + 3
            elif pattern.startswith("**", i):
                out, i = out + ".*", i + 2
            elif pattern[i] == "*":
                out, i = out + "[^/]*", i + 1
            else:
                out, i = out + re.escape(pattern[i]), i + 1
        if re.fullmatch(out, path, re.I):
            return True
    return False


def job_dir(job_id: str) -> Path:
    return JOBS / job_id


def spec_tests(job_id: str) -> dict[str, Path]:
    """Repository path of each test the spec sets, and its approved copy."""
    return files_in(job_dir(job_id) / "tests")


def files_in(base: Path) -> dict[str, Path]:
    if not base.is_dir():
        return {}
    return {
        p.relative_to(base).as_posix(): p
        for p in sorted(base.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


def spec_files(job_id: str) -> list[str]:
    """Paths in backticks under "## Files" in the spec."""
    path = job_dir(job_id) / "spec.md"
    if not path.exists():
        return []
    found = re.search(r"^## Files\b.*?\n(.*?)(?=^## |\Z)", read(path), re.S | re.M)
    return re.findall(r"`([^`\n]+)`", found[1]) if found else []


def digest(path: Path) -> str:
    """Hash that is the same for LF and CRLF, because git may change them."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and done.returncode:
        raise FactoryError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()
