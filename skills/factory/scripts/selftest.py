"""Proves the factory's guards in temporary folders. Never touches the repository it runs in.

Part 1 runs whole jobs in a small made-up repository. Part 2 checks the team chat. Part 3 sets up a
new project from the templates and checks the themes. Part 4 plants mistakes in a clone of the user's
repository and expects the real check command to catch each one.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import common  # noqa: E402

PY = [sys.executable, "-I"]
FACTORY = f'python -I "{SCRIPTS.as_posix()}/factory.py"'
results: list[tuple[bool, str, str]] = []

CHECK = """import pathlib, sys, time
text = "".join(p.read_text() for p in sorted(pathlib.Path("src").glob("*.py")))
once = pathlib.Path(sys.argv[1])
if "SLOW" in text: time.sleep(60)
if "RETRY" in text: print("1 flaky")
if "SOMETIMES" in text and not once.exists():
    once.write_text("x"); sys.exit("test failed")
bad = [w for w in ("LINT", "TYPE", "FAILING") if w in text]
sys.exit("failed: " + ", ".join(bad) if bad else 0)
"""
DRAFTS = """import pathlib, sys
bad = [p.name for p in pathlib.Path(sys.argv[1]).rglob("*.py") if "BADTYPE" in p.read_text()]
sys.exit("wrong type in " + ", ".join(bad) if bad else 0)
"""
TEST = """import pathlib
text = pathlib.Path("src/app.py").read_text()
assert "{word}" in text, "{word} is missing"
print("{word} found")
"""
RUN = """import subprocess, sys
sys.exit(max([subprocess.run([sys.executable, path]).returncode for path in sys.argv[1:]]))
"""
SPEC = """VERDICT: READY

# Greeting

## Goal
A visitor sees a greeting.

## Out of scope
- Nothing else.

## Acceptance criteria
{criteria}
## Files
- `src/app.py`: changed
- `src/Listed/Listed.csproj`, `web/Listed/Listed.csproj`: a new package
- `tests/*.py`: new

## API changes
None
"""


def check(name: str, passed: bool, detail: str = "") -> None:
    results.append((passed, name, detail.strip()))


class Sandbox:
    """A made-up project with its own origin, driven through the real scripts."""

    def __init__(self, base: Path) -> None:
        self.root = base / "repo"
        self.origin = base / "origin.git"
        self.env = {**os.environ, "FACTORY_ROOT": str(self.root)}
        settings = {
            "name": "Self-test", "base_branch": "main", "regions": [{"id": "core", "name": "Core"}],
            "commands": {
                "check": f'"{sys.executable}" check.py "{base / "once"}"',
                "evidence": f'"{sys.executable}" -c "print(1)"', "eval": "exit 1", "dead_code": None,
                "test_one": [["tests/**", f'"{sys.executable}" run.py {{path}}'], ["web/**", "just test {path}"]],
                "format_test": [["tests/**", f'"{sys.executable}" -c "print(1)"']],
                "check_tests": f'"{sys.executable}" drafts.py {{folder}}',
            },
            "quick_checks": [[f'"{sys.executable}" check.py "{base / "never"}"']], "test_files": ["tests/**"],
            "time_limits_seconds": {"gate": 6, "evidence": 30},
            "enforced_checks": {"file": "check.py", "pattern": "for w in \\(([^)]+)\\)"},
            "flaky_markers": ["\\b[1-9]\\d* flaky\\b"],
            "job_writes": ["factory/jobs/**", "factory/board.json", "factory/backlog.md"],
            "forbidden": ["factory/**", ".claude/**", "check.py"], "forbidden_unless_in_spec": ["deps.txt", "**/*.csproj", "**/Directory.Packages.props"],
            "dependency_paths": ["deps.txt"], "api_paths": ["src/api.py"], "eval_paths": ["evals/**"], "risky_paths": [],
        }  # fmt: skip
        files = {
            "factory/project.md": f"# Project\n\n```json factory\n{json.dumps(settings)}\n```\n",
            "factory/readiness.md": "# Readiness\n- [x] Done\n- [ ] Scanner installed\n",
            "factory/.gitignore": "/board.json\n/jobs/\n*.tmp\n", "check.py": CHECK, "drafts.py": DRAFTS, "run.py": RUN,
            "src/app.py": "start = 1\n", "deps.txt": "none\n",
            "src/App/App.csproj": "<Project/>\n", "src/Listed/Listed.csproj": "<Project/>\n",
            "web/Directory.Packages.props": "<Project/>\n", "web/Listed/Listed.csproj": "<Project/>\n",
        }  # fmt: skip
        for name, text in files.items():
            self.put(name, text)
        self.git("init", "-q", "-b", "main")
        for key, value in {"user.name": "selftest", "user.email": "selftest@example.com", "core.autocrlf": "false",
                           "commit.gpgsign": "false"}.items():  # fmt: skip
            self.git("config", key, value)
        self.commit("chore: start")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main")

    def put(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run(self, *args: str) -> tuple[int, str]:
        done = subprocess.run([*PY, str(SCRIPTS / "factory.py"), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, encoding="utf-8", check=False)  # fmt: skip
        return done.returncode, done.stdout + done.stderr

    def job(self, job_id: str = "") -> dict:
        jobs = json.loads((self.root / "factory/board.json").read_text(encoding="utf-8"))["jobs"]
        return next((j for j in reversed(jobs) if job_id in j["id"]), {})

    def guard(self, tool: str, value: str, agent: str = "") -> tuple[int, str]:
        key = "command" if tool in {"Bash", "PowerShell"} else "file_path"
        data = {"tool_name": tool, "tool_input": {key: value}, "cwd": str(self.root)}
        if agent:
            data |= {"agent_type": agent if ":" in agent else f"{common.PLUGIN_NAME}:{agent}", "agent_id": "a1"}
        done = subprocess.run([*PY, str(SCRIPTS / "guard.py")], input=json.dumps(data), env=self.env,
                              capture_output=True, text=True, encoding="utf-8", check=False)  # fmt: skip
        return done.returncode, done.stderr

    def expect(self, name: str, wanted: int, stage: str, *args: str) -> str:
        code, out = self.run(*args)
        now = self.job().get("stage", "none")
        check(name, code == wanted and now == stage, f"exit {code}, stage {now}: {out[-300:]}")
        return out


def write_spec(box: Sandbox, job: str, words: list[str]) -> None:
    folder, criteria = f"factory/jobs/{job}", ""
    for i, word in enumerate(words, 1):
        box.put(f"{folder}/tests/tests/test_{job[:3]}_{i}.py", TEST.format(word=word))
        criteria += (f"\n### C{i}: {word}\nGIVEN the file `src/app.py`\nWHEN it is read\nTHEN it holds \"{word}\"\n"
                     f"Tests: `tests/test_{job[:3]}_{i}.py`\nEvidence: test output\nSize: about 10 lines\n")  # fmt: skip
    box.put(f"{folder}/spec.md", SPEC.format(criteria=criteria))


def define(box: Sandbox, title: str, words: list[str]) -> str:
    code, out = box.run("intake", "--title", title, "--region", "core")
    if code:
        raise RuntimeError(out)
    job = box.job()["id"]
    for stage in ("module-context", "spec-writer"):
        box.run("stage", job, stage)
    write_spec(box, job, words)
    box.run("spec-check", job, "--advance")
    return job


def to_gate(box: Sandbox, job: str, text: str) -> tuple[int, str]:
    """Commit this version of the code and run the gate on it."""
    box.put("src/app.py", text)
    if box.git("status", "--porcelain"):
        box.commit("feat: change")
    box.run("stage", job, "gate")
    return box.run("gate", job)


def proof_fails_then_gate(box: Sandbox, job: str, text: str) -> tuple[int, str]:
    """Let the proof run fail without a change to the committed code, then run the gate again."""
    box.put("src/app.py", "start = 1\n")
    box.expect("evidence: a failing proof goes back to the builder", 1, "builder", "evidence", job)
    return to_gate(box, job, text)


def guard_cases(box: Sandbox, job: str) -> None:
    root = str(box.root)
    blocked = [
        ("Write", f"{root}/factory/project.md", ""), ("Edit", f"{root}/check.py", "builder"),
        ("Write", f"{root}\\.claude\\settings.json", "builder"), ("Write", "src/../factory/rules.md", "builder"),
        ("Write", "FACTORY/Project.md", "builder"), ("Edit", f"tests/test_{job[:3]}_1.py", "builder"),
        ("Edit", f"factory/jobs/{job}/spec.md", ""), ("Write", "deps.txt", "builder"),
        ("Write", "notes.md", "builder"), ("Write", "src/app.py", "code-reviewer"),
        ("Write", f"factory/jobs/{job}/decision.md", "builder"), ("Write", "factory/board.json", "builder"),
        ("Bash", "echo x > factory/project.md", "builder"), ("Bash", "cd factory && rm project.md", "builder"),
        ("Bash", "sed -i s/a/b/ check.py", "builder"), ("Bash", "cp src/app.py check.py", "builder"),
        ("Bash", "bash -c 'echo x >> check.py'", "builder"), ("Bash", "echo $(rm check.py)", "builder"),
        ("Bash", "cat <<E | tee check.py\nx\nE", "builder"),
        ("Bash", "python - <<'E'\nopen('check.py','w').write('')\nE", "builder"),
        ("PowerShell", "Set-Content -Path factory\\project.md -Value x", "builder"),
        ("PowerShell", "Remove-Item .\\check.py", "builder"), ("PowerShell", "'x' | Out-File check.py", "builder"),
        ("Bash", "git push origin main", ""), ("Bash", "git push origin HEAD:main", "builder"),
        ("Bash", "git push origin HEAD:refs/heads/main", ""), ("Bash", "git push --force origin x", ""),
        ("Bash", "git push -uf origin x", ""), ("Bash", "git push origin +x", ""),
        ("Bash", "git push --force-with-lease", ""), ("Bash", "git push origin :x", ""),
        ("Bash", "git push origin --delete x", ""), ("Bash", "git push --all", ""),
        ("Bash", "cd src; git -C .. push origin main", ""), ("Bash", "true && git reset --hard HEAD~1", ""),
        ("Bash", "git branch -D x", ""), ("Bash", "git branch --delete x", ""), ("Bash", "git -c alias.p=push p", ""),
        ("PowerShell", "git.exe push origin main", ""), ("PowerShell", "if ($true) { git reset --hard }", ""),
        ("Bash", "git clean -fd", "builder"), ("Bash", "git clean -xdf", ""), ("Bash", "git checkout -- .", "builder"),
        ("Bash", "git checkout .", ""), ("Bash", "git restore .", "builder"), ("Bash", "git checkout main -- check.py", "builder"),
        ("Bash", "git restore --source=main factory/project.md", "builder"), ("Bash", "git stash drop", ""), ("Bash", "git stash", "builder"),
        ("Bash", "git switch main", "builder"), ("Bash", "git rebase main", "builder"), ("Bash", "git commit --amend --no-edit", "builder"),
        ("Bash", f"git push origin job/{job}", "builder"), ("Bash", "git commit -am x", "code-reviewer"),
        ("Bash", "just test backend", "code-reviewer"), ("Bash", f'"{sys.executable}" check.py "{box.root.parent / "once"}"', "security-reviewer"),
        ("Bash", "cd backend && uv run --locked pytest tests", "approver"),
        ("Bash", "D=factory; echo x > $D/project.md", "builder"), ("Bash", "python -c \"open('check.py', 'a').write('x')\"", "builder"),
        ("Bash", "python - <<'E'\nfrom pathlib import Path\np = Path('factory') / 'project.md'\np.write_text('x')\nE", "builder"),
        ("Bash", "python - <<'E'\nimport shutil\nfor f in ['check.py']:\n    shutil.copy('src/app.py', f)\nE", "builder"),
        ("Bash", "python - check.py <<'E'\nimport sys\nopen(sys.argv[1], 'w').write('x')\nE", "builder"),
        ("Bash", "node -e \"require('fs').writeFileSync('check.py', 'x')\"", "builder"),
        ("Bash", f"{FACTORY} test-change {job} --accept", "builder"),
        ("Bash", f"{FACTORY} packet {job}", "builder"),
        ("Write", f"factory/jobs/{job}/tests/tests/test_{job[:3]}_1.py", "builder"),
        ("Write", f"{common.PLUGIN}/agents/builder.md", "builder"), ("Bash", f'echo x >> "{common.PLUGIN.as_posix()}/hooks/hooks.json"', ""),
        ("Bash", "gh pr merge x --squash", ""), ("Bash", f"factory.py x; {FACTORY} approve x", "builder"),
        ("Bash", "dotnet add src/App package Dapper", "builder"), ("Bash", "cd src/App && dotnet add package Dapper", "builder"),
        ("Bash", "dotnet package add Dapper --project src/App/App.csproj", "builder"), ("Bash", "dotnet package add Dapper --project=src/App", "builder"),
        ("PowerShell", "dotnet.exe remove src\\App\\App.csproj package Dapper", "builder"),
        ("Bash", "dotnet add src/App reference src/Listed", "builder"), ("Bash", "dotnet reference add src/Listed --project src/App", "builder"),
        ("Bash", "dotnet add web/Listed package Dapper", "builder"),  # the version goes into Directory.Packages.props
        ("Bash", "dotnet test tests/App.Tests", "code-reviewer"), ("Bash", "cd src && dotnet test --no-build", "approver"),
    ]  # fmt: skip
    allowed = [
        ("Write", "src/new.py", "builder"), ("Write", f"factory/jobs/{job}/build.md", "builder"),
        ("Write", f"factory/jobs/{job}/round-1/review-code.md", "code-reviewer"),
        ("Write", f"factory/jobs/{job}/review-packet.md", ""), ("Edit", "tests/test_other.py", "builder"),
        ("Write", str(box.root.parent / "elsewhere.txt"), "builder"), ("Bash", f"git push -u origin job/{job}", ""),
        ("Bash", "git commit -m 'docs: explain git push origin main and rm check.py'", "builder"),
        ("Bash", "cat factory/project.md | grep main 2>/dev/null", "builder"), ("Bash", "git diff main > /dev/null", "builder"),
        ("Bash", f"{FACTORY} activate {job} C1", "builder"),
        ("Bash", f"{FACTORY} verify {job} C1", "builder"),
        ("Bash", f"{FACTORY} reasons {job}", "approver"),
        ("PowerShell", "Get-Content factory\\project.md | Select-Object -First 3", "builder"),
        ("Bash", "python -c \"print(open('factory/project.md').read().replace('a/b', 'c.d'))\"", "approver"),
        ("Bash", "python - <<'E'\nimport re\nprint(re.sub('x/y.z', 'check.py', open('factory/project.md').read()))\nE", "approver"),
        ("Bash", f"python - <<'E'\np = 'factory/jobs/{job}/decision.md'\ns = 'see check.py and src/app.py'\nopen(p, 'w').write(s)\nE", "approver"),
        ("Bash", f"sed -i 's|src/a.py|check.py|' factory/jobs/{job}/decision.md", "approver"),
        ("Bash", f"S='{box.root.parent.as_posix()}/scratch' && mkdir -p \"$S\" && echo x > \"$S/notes.txt\"", "approver"),
        ("Bash", "git clean -nd", "builder"), ("Bash", "git restore src/app.py", "builder"), ("Bash", "git restore --staged src/app.py", "builder"),
        ("Bash", "git stash list", "builder"), ("Bash", "git log -3 --oneline", "code-reviewer"), ("Bash", "just test src", "builder"), ("Write", "src/other.py", "other:code-reviewer"),
        ("Write", f"factory/jobs/{job}/test-changes/tests/test_{job[:3]}_1.py", "builder"),
        ("Bash", "dotnet add src/Listed package Dapper --version 2.1.0", "builder"), ("Bash", "dotnet add web/Listed reference src/App", "builder"),
        ("Bash", "dotnet test tests/App.Tests", "builder"), ("Bash", "dotnet list src/App package", "code-reviewer"),
        ("Bash", "dotnet build src/App", "code-reviewer"), ("Bash", "dotnet add --help", "builder"),
    ]  # fmt: skip
    with ThreadPoolExecutor(6) as pool:
        for wanted, cases in ((2, blocked), (0, allowed)):
            for case, (code, out) in zip(cases, pool.map(lambda c: box.guard(*c), cases), strict=True):
                broken = "failed, so it blocks" in out
                check(f"hook {'blocks' if wanted else 'allows'} {case[0]} as {case[2] or 'main session'}: {case[1].replace(root, '<repo>')[:70]!r}",
                      code == wanted and not broken, f"exit {code} {out}")  # fmt: skip


def sandbox_part(base: Path) -> None:
    box = Sandbox(base)
    code, out = box.run("intake", "--title", "Greeting", "--region", "core")
    check("readiness: a new job is refused and the item is named", code == 1 and "Scanner installed" in out, out)
    check("readiness: no job and no branch were made", not (box.root / "factory/jobs").exists() and "job/" not in box.git("branch"))
    check("hook allows everything when no job is open", box.guard("Bash", "git push origin main")[0] == 0)
    box.put("factory/readiness.md", "# Readiness\n- [x] Done\n- [x] Scanner installed\n")
    box.commit("docs: ready")
    box.git("push", "-q", "origin", "main")

    code, out = box.run("intake", "--title", "Pay", "--region", "core", "--refused", "payments")
    check("intake: a request only a human may do goes to needs-human", code == 3 and box.job()["stage"] == "needs-human", out)
    check("intake: /factory go cannot release it", box.run("go", box.job()["id"])[0] == 1)
    box.run("reject", box.job()["id"])

    job = define(box, "Greeting", ["hello", "world"])
    check("spec: two criteria are refused", box.job()["stage"] == "spec-writer")
    write_spec(box, job, ["hello", "world", "again"])
    spec = box.root / f"factory/jobs/{job}/spec.md"
    good = spec.read_text(encoding="utf-8")
    spec.write_text(good.replace("THEN it holds", "THEN it quickly holds"), encoding="utf-8")
    check("spec: a vague word is refused", "quickly" in box.run("spec-check", job)[1])
    spec.write_text(good.replace("about 10 lines", "about 450 lines", 1), encoding="utf-8")
    check("spec: a criterion over 300 lines is refused", "C1: about 450 lines" in box.run("spec-check", job)[1])
    spec.write_text(good.replace("about 10 lines", "about 450 lines, allowed by the user", 1), encoding="utf-8")
    check("spec: a larger one passes when the user allowed it", box.run("spec-check", job)[0] == 0)
    spec.write_text(good.replace("Size: about 10 lines", "", 1), encoding="utf-8")
    check("spec: a criterion without a size is refused", "C1: no Size line" in box.run("spec-check", job)[1])
    spec.write_text(good, encoding="utf-8", newline="\n")
    draft = box.root / f"factory/jobs/{job}/tests/tests/test_{job[:3]}_1.py"
    draft.write_text(TEST.format(word="hello") + "# BADTYPE\n", encoding="utf-8")
    code, out = box.run("spec-check", job, "--advance")
    check("spec: a test that fails lint or types is refused", code == 1 and f"wrong type in {draft.name}" in out and box.job()["stage"] == "spec-writer", out)
    write_spec(box, job, ["hello", "world", "again"])
    box.expect("spec: a complete spec waits at spec-review", 0, "spec-review", "spec-check", job, "--advance")
    check("hook blocks a push to main while a job waits", box.guard("Bash", "git push origin main")[0] == 2)
    box.expect("/factory go releases the job to the builder", 0, "builder", "go", job)
    guard_cases(box, job)

    code, out = box.run("red", job, "C1")
    check("red: a missing test counts as failing only until it is activated", code == 0, out)
    for name in ("C1", "C2", "C3"):
        box.run("activate", job, name)
    check("red: the test fails before the work", box.run("red", job, "C1")[0] == 0)
    verify_cases(box, job)
    test_change_cases(box, job)
    whole = "hello = 'hello world again'\n"
    code, out = to_gate(box, job, whole + "# LINT\n")
    check("gate fails on a lint error", code == 1 and box.job()["stage"] == "builder", out)
    code, out = to_gate(box, job, whole + "# TYPE\n")
    check("gate fails on a type error", code == 1 and "TYPE" in out, out)
    code, out = to_gate(box, job, whole + "# FAILING\n")
    check("gate fails on a failing test, and three in a row need a human", code == 3 and box.job()["stage"] == "needs-human", out)
    check("approve is refused while the gate fails", box.run("approve", job, "--title", "feat: x")[0] == 1)
    box.expect("rework sends it back to the builder", 0, "builder", "rework", job, "--note", "again")
    code, out = to_gate(box, job, whole + "# RETRY\n")
    check("gate fails when a test passed only on retry", code == 1 and "retry" in out, out)
    code, out = to_gate(box, job, whole + "# SOMETIMES\n")
    box.run("stage", job, "gate")
    code, out = box.run("gate", job)
    check("gate fails when the same code first fails and then passes", code == 3 and "not reliable" in out, out)
    box.run("rework", job, "--note", "again")
    started = time.time()
    code, out = to_gate(box, job, whole + "# SLOW\n")
    check("gate stops at its time limit", code == 1 and "over 6 seconds" in out and time.time() - started < 30, out)
    test = box.root / f"tests/test_{job[:3]}_1.py"
    approved = test.read_text(encoding="utf-8")
    test.write_text("print('ok')\n", encoding="utf-8")
    code, out = to_gate(box, job, whole)
    check("gate fails when a spec test was changed", code == 1 and "was changed" in out, out)
    test.write_text(approved, encoding="utf-8", newline="\n")
    box.put("factory/project.md", (box.root / "factory/project.md").read_text(encoding="utf-8") + "\nmore\n")
    code, out = to_gate(box, job, whole)
    check("gate sends a forbidden change straight to a human", code == 3 and "Forbidden" in box.job()["reason"], out)
    box.run("rework", job, "--note", "undo the forbidden change")
    box.git("checkout", "-q", "origin/main", "--", "factory/project.md")
    code, out = to_gate(box, job, whole)
    check("gate passes on good code", code == 0 and box.job()["stage"] == "evidence", out)
    runs = len(box.job()["gate_runs"])
    code, out = proof_fails_then_gate(box, job, whole)
    check("gate: code that passed in this round is not checked again", code == 0 and "without a new run" in out
          and len(box.job()["gate_runs"]) == runs and box.job()["stage"] == "evidence", out)  # fmt: skip
    picture_cases(box, job)
    box.expect("evidence: one proof per criterion", 0, "review", "evidence", job)
    folder = f"factory/jobs/{job}/round-{box.job()['round']}"
    check("evidence: the proofs are named by criterion", len(list((box.root / folder / "evidence").iterdir())) == 3)

    check("review: waits for both files", "WAIT" in box.run("review", job)[1])
    box.put(f"{folder}/review-security.md", "VERDICT: PASS\n\n## Checked\n- src/app.py:1\n")
    box.put(f"{folder}/review-code.md", "VERDICT: PASS\n\n## Checked\n- all good, see src/nothing.py:5\n")
    box.expect("review: a PASS whose citation does not exist counts as CHANGES", 1, "builder", "review", job)
    runs = len(box.job()["gate_runs"])
    code, out = to_gate(box, job, whole)
    check("gate: a new round checks the same code again", code == 0 and len(box.job()["gate_runs"]) == runs + 1, out)
    box.put("src/app.py", "start = 1\n")
    box.run("evidence", job)
    code, out = to_gate(box, job, whole + "x = 1\n")
    box.run("evidence", job)
    folder = f"factory/jobs/{job}/round-{box.job()['round']}"
    box.put(f"{folder}/review-security.md", "VERDICT: PASS\n\n- src/app.py:1\n")
    used = box.job()["rounds_used"]
    check("answer: refused when no reviewer asked", box.run("answer", job, "yes")[0] == 1)
    box.put(f"{folder}/review-code.md", "VERDICT: QUESTION\n\n## Question\nMay it greet twice? src/app.py:1\n")
    out = box.expect("review: a QUESTION waits for the user", 1, "review", "review", job)
    check("review: a QUESTION uses no round", out.startswith("security") and "ASK" in out and box.job()["rounds_used"] == used, out)
    code, out = box.run("answer", job, "Once is enough")
    asked = (box.root / folder / "review-code-question.md").exists()
    check("answer: kept in request.md, and the question kept beside the review",
          code == 0 and asked and "Once is enough" in (box.root / f"factory/jobs/{job}/request.md").read_text(encoding="utf-8"), out)
    check("review: waits until the reviewer has finished", "WAIT" in box.run("review", job)[1])
    box.put(f"{folder}/review-code.md", "VERDICT: PASS\n\n- evidence/1-test-output-1.txt\n")
    box.expect("review: two cited PASSes go to the approver", 0, "approver", "review", job)
    code, out = box.run("reasons", job)
    check("reasons: names each kind, also when there is nothing", code == 0 and "- dependency files: none" in out and out.count("\n") == 5, out)
    check("packet: refused before the job waits for the user", box.run("packet", job)[0] == 1)
    box.put(f"factory/jobs/{job}/decision.md", "APPROVE\n\n## Why\n- src/app.py:1\n")
    box.expect("decide: one of the first 5 jobs needs a human even after APPROVE", 3, "needs-human", "decide", job)

    code, out = box.run("packet", job)
    text = (box.root / f"factory/jobs/{job}/review-packet.md").read_text(encoding="utf-8")
    wanted = ("The approver: APPROVE.", "A visitor sees a greeting.", "### C3: again", f"round-{box.job()['round']}/evidence/3-test-output-1.txt",
              'Not there: build.md has no "## Decisions".', "+# typed", f"### Round {box.job()['round']}, code review: PASS", "- src/app.py (+")  # fmt: skip
    check("packet: copies each part, and says what is missing", code == 0 and not [w for w in wanted if w not in text], str([w for w in wanted if w not in text]) + out)
    check("hook blocks gh pr merge before the user approves", box.guard("Bash", "gh pr merge x --squash")[0] == 2)
    box.expect("approve: accepted after the gate passed", 0, "needs-human", "approve", job, "--title", "feat: greeting")
    check("hook allows gh pr merge after the user approves", box.guard("Bash", "gh pr merge x --squash")[0] == 0)
    check("merged: refused while main does not hold the job", "NOT MERGED" in box.run("merged", job)[1])
    clone = base / "browser"
    subprocess.run(["git", "clone", "-q", str(box.origin), str(clone)], check=True)

    def merge(*steps: list[str]) -> None:
        for step in steps:
            subprocess.run(["git", "-c", "user.name=u", "-c", "user.email=u@example.com", *step], cwd=clone,
                           check=True, capture_output=True)  # fmt: skip

    box.git("push", "-q", "origin", box.job()["branch"])
    merge(["fetch", "-q"], ["merge", "-q", "--squash", f"origin/{box.job()['branch']}"],
          ["commit", "-q", "-m", "feat: greeting (#1)"], ["push", "-q", "origin", "main"])  # fmt: skip
    path = box.root / "factory/board.json"
    board = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(board | {"merged_since_gardener": 4}), encoding="utf-8")
    out = box.expect("merged: recorded after a squash merge in the browser", 0, "merged", "merged", job)
    check("merged: the gardener is due after 5 merges, the architect not yet", "run the gardener." in out, out)
    merge(["revert", "--no-edit", "HEAD"], ["push", "-q", "origin", "main"])
    box.git("fetch", "-q")
    box.run("status")
    check("status finds the revert", box.job()["outcome"] == "reverted", str(box.job().get("outcome")))
    box.expect("a reverted job can be reworked", 0, "builder", "rework", job, "--note", "greeting was wrong")


def verify_cases(box: Sandbox, job: str) -> None:
    """One command runs the quick checks, the criterion's tests and the other changed tests."""
    box.put("src/app.py", "hello = 'hello world again'\n")
    box.put("tests/test_extra.py", "print('extra')\n")
    code, out = box.run("verify", job, "C1")
    check("verify: passes, and also runs a changed test of another criterion", code == 0 and "VERIFIED C1" in out and "test_extra.py" in out, out)
    box.put("src/app.py", "hello = 'hello'  # LINT\n")
    box.put("tests/test_extra.py", "raise SystemExit('extra is broken')\n")
    code, out = box.run("verify", job, "C1")
    check("verify: shows every failure at once", code == 1 and "failed: LINT" in out and "extra is broken" in out, out)
    check("verify: leaves no log behind", not list((box.root / f"factory/jobs/{job}").glob("verify-*")))
    (box.root / "tests/test_extra.py").unlink()
    box.put("src/app.py", "start = 1\n")


def picture_cases(box: Sandbox, job: str) -> None:
    """Pictures that earlier jobs' tests save are left out of the proof; the job's own and unknown ones stay."""
    script = (
        "import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import factory; "
        "factory.git = lambda *a, **k: {'diff': '+++ b/1-old.png\\n+save(\"2-new.png\")\\n+save(`3-new-${w.toString()}.png`)\\n- save(\"1-gone.png\")', "
        "'ls-files': 'tests/old.py'}.get(a[0], 'x'); "
        "print(json.dumps(factory.drop_old_proofs({'id': sys.argv[2], 'branch': 'x'}, Path(sys.argv[3]))))"
    )
    folder = box.root.parent / "pictures"
    folder.mkdir()
    for name in ("1-old.png", "1-old-1024.png", "2-new.png", "3-new-1440.png", "4-unknown.png"):
        (folder / name).write_text("x", encoding="utf-8")
    box.put("tests/old.py", "save('1-old.png'); save(`1-old-${width}.png`); save('2-new.png')\n")
    done = subprocess.run([*PY, "-c", script, str(SCRIPTS), job, str(folder)], cwd=box.root, env=box.env,
                          capture_output=True, text=True, check=False)  # fmt: skip
    (box.root / "tests/old.py").unlink()
    check("evidence: pictures of earlier jobs are left out", done.stdout.strip() == '["1-old-1024.png", "1-old.png"]'
          and len(list(folder.iterdir())) == 3, done.stdout + done.stderr)  # fmt: skip


def test_change_cases(box: Sandbox, job: str) -> None:
    """The builder proposes a change to an approved test, and only the user's answer puts it in place."""
    name = f"tests/test_{job[:3]}_1.py"
    good, proposal = TEST.format(word="hello"), f"factory/jobs/{job}/test-changes/{name}"
    check("test change: refused without a proposal", box.run("test-change", job)[0] == 1)
    box.put(proposal, good + "# BADTYPE\n")
    check("test change: one that fails lint or types is refused", "wrong type" in box.run("test-change", job)[1])
    box.put(proposal, good + "# line\n" * 31)
    check("test change: a large one is refused", "change to the spec" in box.run("test-change", job)[1])
    box.put(proposal, good + "# typed\n")
    check("test change: cannot be accepted before it was shown", box.run("test-change", job, "--accept")[0] == 1)
    code, out = box.run("test-change", job)
    check("test change: shown as a diff, and nothing changes yet", code == 0 and "+# typed" in out
          and "typed" not in (box.root / name).read_text(encoding="utf-8"), out)  # fmt: skip
    box.put(proposal, good + "# other\n")
    check("test change: another change than the one shown is refused", "not the change that was shown" in box.run("test-change", job, "--accept")[1])
    box.put(proposal, good + "# typed\n")
    code, out = box.run("test-change", job, "--accept")
    both = [(box.root / p).read_text(encoding="utf-8") for p in (name, f"factory/jobs/{job}/tests/{name}")]
    check("test change: accepted in the job folder and in its place", code == 0 and both == [good + "# typed\n"] * 2
          and not (box.root / proposal).exists(), out)  # fmt: skip
    box.put(proposal, good)
    check("test change: a refused one is dropped", box.run("test-change", job, "--refuse")[0] == 0 and not (box.root / proposal).exists())


def chat_part(base: Path) -> None:
    """Send the hook what Claude Code sends, and read the chat back."""
    box = Sandbox(base)
    box.put("factory/readiness.md", "# Readiness\n- [x] Done\n")
    box.put(".gitignore", ".env\n")
    box.put(".env", 'DATABASE_URL="postgresql://app:p@ssw0rd99@localhost/x"\nSAMPLE_API_KEY=plainvalue123\n')
    box.commit("docs: ready")
    box.git("push", "-q", "origin", "main")

    def hook(event: str, tool: str = "", agent: str = "", raw: str = "", **more) -> None:
        data = {"hook_event_name": event, "tool_name": tool, "cwd": str(box.root), **more}
        if agent:
            data |= {"agent_type": agent if agent == "Explore" else f"{common.PLUGIN_NAME}:{agent}", "agent_id": f"id-{agent}"}
        done = subprocess.run([*PY, str(SCRIPTS / "chat.py")], input=raw or json.dumps(data), env=box.env,
                              capture_output=True, text=True, encoding="utf-8", check=False)  # fmt: skip
        if done.returncode or done.stdout or done.stderr:
            check(f"chat: the hook stays silent on {event} {tool}", False, f"{done.returncode} {done.stdout}{done.stderr}")

    def chat(place: str) -> list[dict]:
        path = box.root / f"factory/jobs/{place}/chat.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    box.put("factory/jobs/_drafts/brief.md", "# Greeting\n\n## Goal\nA visitor sees a greeting.\n")
    code, out = box.run("intake", "--title", "Greeting", "--region", "core", "--request", "say hi to ppl",
                        "--brief", str(box.root / "factory/jobs/_drafts/brief.md"))  # fmt: skip
    job = box.job()["id"]
    check("brief: saved beside the original words", code == 0 and (box.root / f"factory/jobs/{job}/brief.md").exists()
          and "say hi to ppl" in (box.root / f"factory/jobs/{job}/request.md").read_text(encoding="utf-8"), out)  # fmt: skip
    check("chat: opens with the user's words, then the brief", [m["from"] for m in chat(job)] == ["you", "control"]
          and chat(job)[0]["say"] == "say hi to ppl" and "A visitor sees" in chat(job)[1]["say"])  # fmt: skip
    box.run("stage", job, "module-context")
    box.run("stage", job, "spec-writer")
    start = f"Say: Cartographer, you're up.\nJob {job}, first pass."
    hook("PreToolUse", "Agent", tool_input={"subagent_type": f"{common.PLUGIN_NAME}:spec-writer", "prompt": start})
    box.put(f"factory/jobs/{job}/questions.md", "NONE\n")
    hook("SubagentStop", agent="spec-writer", last_assistant_message="**Say:** Three roads.\n\nWrote questions.md. Key gsk_abcdefghijklmnop1234, plainvalue123, p@ssw0rd99.")
    sent, got = chat(job)[-2:]
    check("chat: the friendly line is split from the instruction", sent["say"] == "Cartographer, you're up." and sent["text"] == f"Job {job}, first pass.")
    check("chat: a reply holds its line and the files it wrote", got["say"] == "Three roads." and got["files"] == ["questions.md"], str(got))
    check("chat: passwords and keys are hidden", "[hidden]" in got["text"] and not any(x in json.dumps(got) for x in ("gsk_", "plainvalue", "ssw0rd")), got["text"])
    hook("PreToolUse", "SendMessage", tool_input={"to": "id-spec-writer", "message": "Say: Again.\nSecond pass."})
    check("chat: a follow-up finds its agent", (chat(job)[-1]["to"], chat(job)[-1]["say"]) == ("spec-writer", "Again."))
    before = len(chat(job))
    hook("PostToolUse", "SubagentHandback", "spec-writer", tool_input={"message": "Say: Done.\nSpec written."})
    hook("SubagentStop", agent="spec-writer", last_assistant_message="Handed back.")
    check("chat: a report seen by two hooks is kept once", len(chat(job)) == before + 1)
    asked = {"question": "Only new ones?", "options": [{"label": "Yes", "description": "new"}]}
    hook("PostToolUse", "AskUserQuestion", tool_input={"questions": [asked]}, tool_response={"answers": {"Only new ones?": "Yes"}})
    check("chat: a question and the user's answer", [m["say"] for m in chat(job)[-2:]] == ["Only new ones?", "Yes"])
    hook("PreToolUse", "Agent", tool_input={"subagent_type": f"{common.PLUGIN_NAME}:gardener", "prompt": "Say: Weeder.\nLook."})
    check("chat: work outside a job goes to _drafts", chat("_drafts")[-1]["to"] == "gardener")
    usage_cases(box, base, job, hook)
    before = len(chat(job))
    hook("PreToolUse", "Agent", tool_input={"subagent_type": "Explore", "prompt": "look"})
    hook("SubagentStop", agent="Explore", last_assistant_message="found")
    hook("PreToolUse", "Agent", raw="not json")
    check("chat: other agents and broken input are ignored", len(chat(job)) == before)
    late = base / "session" / "subagents" / "agent-id-code-reviewer.jsonl"
    used = {"id": "z", "model": "m1", "usage": {"input_tokens": 1000, "output_tokens": 1}}
    late.write_text(json.dumps({"type": "assistant", "message": used}) + "\n", encoding="utf-8")
    hook("SubagentStop", agent="code-reviewer", transcript_path=str(base / "session.jsonl"))
    tokens = box.job()["tokens"]
    box.run("reject", job)
    check("usage: counted by itself when the job moves", box.job()["tokens"] == tokens + 1001, f"{tokens} {box.job()['tokens']}")
    check("chat: a typed command is shown as typed", chat(job)[-1]["say"] == f"/factory reject {job}")


def usage_cases(box: Sandbox, base: Path, job: str, hook) -> None:
    """Token counts come from the agents' own transcripts, and the builder is resumed only while that is cheap."""

    def answer(name: str, output: int) -> str:
        used = {"input_tokens": 1, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10, "output_tokens": output}
        return json.dumps({"type": "assistant", "message": {"id": name, "model": "m1", "usage": used}}) + "\n"

    path = base / "session" / "subagents" / "agent-id-spec-writer.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"type": "user", "message": {"content": "hi"}}\n' + answer("a", 2) + answer("a", 5) + answer("b", 7) + '{"cut', encoding="utf-8")
    hook("SubagentStop", agent="spec-writer", transcript_path=str(base / "session.jsonl"))
    code, out = box.run("usage", job)
    check("usage: counts each answer once, from the agent's transcript", code == 0 and box.job()["tokens"] == 2 + 200 + 20 + 12, out)
    box.run("usage", job)
    check("usage: counting again changes nothing", box.job()["tokens"] == 234)
    second = path.with_name("agent-id-module-context.jsonl")
    second.write_text(answer("c", 1), encoding="utf-8")
    with ThreadPoolExecutor(2) as pool:
        for name in ("spec-writer", "module-context"):
            pool.submit(hook, "SubagentStop", agent=name, transcript_path=str(base / "session.jsonl"))
    box.run("usage", job)
    check("usage: two agents that finish together are both counted", box.job()["tokens"] == 234 + 112 and len(box.job()["usage"]) == 2, str(box.job()["usage"]))
    second.unlink()
    path.unlink()
    box.run("usage", job)
    check("usage: a transcript that was cleaned up keeps its count", box.job()["tokens"] == 346)
    check("builder: a new one when none has reported", box.run("builder", job)[1].startswith("NEW"))
    box.run("builder", job, "id-builder")
    hook("SubagentStop", agent="builder", last_assistant_message=f"Say: Done.\nJob {job}.")
    check("builder: resumed soon after its report", box.run("builder", job)[1].strip() == "RESUME id-builder")
    log = box.root / f"factory/jobs/{job}/chat.jsonl"
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        if line["from"] == "builder":
            line["at"] = "2026-01-01T00:00:00Z"
    log.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    check("builder: a new one after a long pause", box.run("builder", job)[1].startswith("NEW"))


def templates_part(base: Path) -> None:
    """A folder without a factory, then the templates, then themes that must be refused."""
    env = {**os.environ, "FACTORY_ROOT": str(base)}

    def run(script: str, *args: str) -> tuple[int, str]:
        done = subprocess.run([*PY, str(SCRIPTS / script), *args], cwd=base, env=env, capture_output=True, text=True, encoding="utf-8", check=False)
        return done.returncode, done.stdout + done.stderr

    for script, command in (("factory.py", "status"), ("scaffold.py", "start")):
        code, out = run(script, command)
        check(f"without a factory folder {script} points to setup", code == 1 and "/factory setup" in out, out)
    check("without a factory folder nothing is written", not any(base.iterdir()))

    folder = base / "factory"
    folder.mkdir()
    code, out = run("scaffold.py", "start")
    check("the templates need project.md first", code == 1 and not (folder / "board.json").exists(), out)
    example = common.re.search(r"```json\n(\{.*?\n\})\n```", common.read(SCRIPTS.parent / "references" / "settings.md"), common.re.S)[1]
    common.write(folder / "project.md", f"# Library\n\n## Factory settings\n\n```json factory\n{example}\n```\n")
    common.write(folder / "backlog.md", "mine\n")
    code, out = run("scaffold.py", "start", "--theme", "neon-grid")
    check("setup copies the templates", code == 0 and all((folder / f).exists() for f in (".gitignore", "board.json", "readiness.md", "dashboard.html", "themes/index.json")), out)
    check("setup keeps a file that is already there", common.read(folder / "backlog.md") == "mine\n")
    code, out = run("factory.py", "cast")
    check("the chosen theme names the agents", code == 0 and "Rigger" in out, out)
    code, out = run("factory.py", "status")
    check("a new project is not ready for a job", "Every step of the check command is switched on" in out, out)

    stacks = SCRIPTS.parents[2] / "templates" / "stacks"
    chosen = common.read(folder / "project.md")
    for name in ("dotnet",):
        text = common.read(stacks / f"{name}.md") if (stacks / f"{name}.md").exists() else ""
        example = common.re.search(r"```json\n(\{.*?\n\})\n```", text, common.re.S)
        common.write(folder / "project.md", f"# Library\n\n## Factory settings\n\n```json factory\n{example[1] if example else '{}'}\n```\n")
        code, out = run("scaffold.py", "check-settings")
        check(f"the example settings for {name} are complete", code == 0, out)
    common.write(folder / "project.md", chosen)

    themes = SCRIPTS.parents[2] / "templates" / "themes"
    for path in sorted(themes.glob("*.json")):
        code, out = run("scaffold.py", "check-theme", str(path))
        check(f"built-in theme {path.stem} passes", code == 0, out)

    def refused(name: str, reason: str, change) -> None:
        theme = json.loads(common.read(themes / "space-fleet.json"))
        theme["id"] = "mine"
        change(theme)
        common.write(base / "theme.json", json.dumps(theme))
        code, out = run("scaffold.py", "add-theme", str(base / "theme.json"))
        check(f"a theme is refused: {name}", code == 1 and reason in out and not (folder / "themes/mine.json").exists(), out)

    refused("a role is missing", "role gardener", lambda t: t["roles"].pop("gardener"))
    refused("a state is missing", "state needs-human", lambda t: t["states"].pop("needs-human"))
    refused("a state has no label", "state merged", lambda t: t["states"]["merged"].update(label=""))
    refused("text is hard to read", "contrast of soft", lambda t: t["colours"].update(soft=t["colours"]["panel"]))
    refused("a pixel body font", "body font", lambda t: t["fonts"].update(body="Impact, fantasy"))
    refused("it hides the box that needs you", "not the theme's scenery", lambda t: t.update(css="#captain { opacity: 0.1; }"))
    refused("it loads something", "not allowed", lambda t: t.update(css=".stage .back { background: url(http://x); }"))
    refused("movement outside motion", "movement belongs in motion", lambda t: t.update(css=".stage .back { animation: x 1s; }"))
    refused("a known character", "known name", lambda t: t["roles"]["builder"].update(name="Gandalf"))
    refused("a built-in name", "built-in", lambda t: t.update(id="plain"))
    theme = {**json.loads(common.read(themes / "space-fleet.json")), "id": "mine", "name": "Mine"}
    common.write(base / "theme.json", json.dumps(theme))
    code, out = run("scaffold.py", "add-theme", str(base / "theme.json"))
    listed = json.loads(common.read(folder / "themes" / "index.json"))
    check("a good theme is saved, listed and chosen", code == 0 and listed[-1] == {"id": "mine", "name": "Mine"} and '"theme": "mine"' in common.read(folder / "project.md"), out)
    code, out = run("scaffold.py", "refresh")
    check("refresh keeps the user's own theme", code == 0 and (folder / "themes/mine.json").exists(), out)


def real_part(base: Path) -> None:
    """Plant one mistake per step in a clone, and run this repository's own check command."""
    config = common.project()
    plan, root = config["selftest"], base / "clone"
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(common.ROOT), str(root)], check=True)
    if remote := common.git("remote", "get-url", "origin", check=False):
        subprocess.run(["git", "remote", "set-url", "origin", remote], cwd=root, check=True)
    env = {**os.environ, "CI": "1"}
    if (secrets := common.ROOT / ".env").exists():  # the tests may need it; the file is not copied
        env |= {k: v.replace("{secrets}", secrets.as_posix()) for k, v in plan.get("env", {}).items()}

    def shell(command: str) -> tuple[int, str]:
        done = subprocess.run(command, shell=True, cwd=root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=900, check=False, env=env)  # fmt: skip
        return done.returncode, done.stdout + done.stderr

    with ThreadPoolExecutor(2) as pool:
        for command, (code, out) in zip(plan["setup"], pool.map(shell, plan["setup"]), strict=True):
            if code:
                check(f"real check: set-up {command!r}", False, out[-400:])
                return
    started = time.time()
    code, out = shell(config["commands"]["check"])
    wrong = [line.strip()[:200] for line in out.splitlines() if common.re.search(r"^(FAILED|ERROR|E  )|×|\berror\b|check FAILED", line)]
    check(f"real check passes on the last commit ({time.time() - started:.0f} s)", code == 0, "\n      ".join(wrong[-60:]) or out[-500:])
    for path, text in plan["breaks"].values():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    code, out = shell(config["commands"]["check"])
    found = common.re.search(plan["failed_steps"], out)
    caught = found[1].split() if code and found else []
    for step in plan["breaks"]:
        note = "" if step in caught else f"not caught; failing steps were: {caught or 'none'}. Is the step switched on?"
        check(f"real check catches a planted {step} mistake", step in caught, note)


def remove(folder: Path) -> None:
    if os.name == "nt":  # much faster than Python for the thousands of installed files
        subprocess.run(["cmd", "/c", "rd", "/s", "/q", str(folder)], capture_output=True, check=False)
    if folder.exists():

        def retry(action, path, _error) -> None:
            os.chmod(path, stat.S_IWRITE)  # git marks its objects read-only on Windows
            action(path)

        shutil.rmtree(folder, onexc=retry)


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="factory-selftest-"))
    parts = {"sandbox": sandbox_part, "chat": chat_part, "templates": templates_part, "real": real_part}
    chosen = sys.argv[1:] or list(parts)
    try:
        with ThreadPoolExecutor(4) as pool:
            jobs = {}
            for name in chosen:
                (base / name).mkdir()
                jobs[name] = pool.submit(parts[name], base / name)
        for name, job in jobs.items():
            if error := job.exception():
                trace = "".join(traceback.format_exception(error)[-3:])
                check(f"{name} part ran to the end", False, trace)
        for passed, name, detail in results:
            print(f"{'PASS' if passed else 'FAIL'}  {name}{'' if passed or not detail else chr(10) + '      ' + detail}")
        sys.stdout.flush()
    finally:
        remove(base)
    failed = sum(not r[0] for r in results)
    print(f"\n{len(results) - failed} passed, {failed} failed. Temporary folder deleted: {not base.exists()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
