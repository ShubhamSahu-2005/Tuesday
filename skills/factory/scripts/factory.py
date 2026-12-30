"""The parts of the factory that need no model. Only the orchestrator runs this,
except: activate, red, verify, spec-check, findings, diffstat, reasons and status.

Exit codes: 0 done or passed, 1 failed or refused, 3 the job now needs a human.
"""

import argparse
import calendar
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import chat  # noqa: E402
import common  # noqa: E402
from common import FactoryError, git, job_dir, read, write  # noqa: E402

LIMIT_FAILURES = 3
LIMIT_ROUNDS = 2
LIMIT_CODE_LINES = 300  # hand-written lines for one criterion, tests not counted
VERIFY_SECONDS = 540  # an agent's shell stops a command after 600
LIMIT_TEST_LINES = 30  # a larger change to an approved test is a change to the spec
RESUME_MINUTES = 5  # after this an agent's whole context is paid for again, so a new one is cheaper
REVIEWS = {"security": "review-security.md", "code": "review-code.md"}
VAGUE = (
    "appropriate appropriately clean clear clearly correct correctly easy easily efficient fast "
    "friendly good intuitive nice proper properly quick quickly reasonable relevant robust "
    "seamless simple slow smooth suitable user-friendly valid-looking well"
).split()


# Board


def enforced_checks() -> int:
    setting = common.project()["enforced_checks"]
    path = common.ROOT / setting["file"]
    found = re.search(setting["pattern"], read(path)) if path.exists() else None
    return len(found[1].split()) if found else 0


def agents() -> dict[str, dict[str, str]]:
    """Model and effort of each agent, for the dashboard, which cannot read the plugin."""
    out = {}
    for path in sorted((common.PLUGIN / "agents").glob("*.md")):
        if path.stem in common.AGENT_FILES:
            head = read(path).split("---")[1]
            out[path.stem] = dict(re.findall(r"^(model|effort): *(\S+)", head, re.M))
    return out


def save(board: dict) -> None:
    board["updated"], board["enforced_checks"] = common.now(), enforced_checks()
    board["agents"] = agents()
    for job in board["jobs"]:
        folder = job_dir(job["id"])
        job["files"] = sorted(
            p.relative_to(folder).as_posix()
            for p in folder.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".tmp"
        )
    write(common.BOARD, json.dumps(board, indent=2) + "\n")


def find(board: dict, job_id: str) -> dict:
    matches = [j for j in board["jobs"] if job_id in {j["id"], j["id"].split("-")[0]}]
    if not matches and job_id.isdigit():
        matches = [j for j in board["jobs"] if j["number"] == int(job_id)]
    if len(matches) != 1:
        raise FactoryError(f"no job {job_id}; see /factory status")
    return matches[0]


CALLS = {
    "spec-review": "{you}, the spec is ready. Read it before I let anyone build a thing.",
    "needs-human": "{you}, I need you on this one.",
    "ready": "{you}, the team has no concerns. Your call.",
    "merged": "It's merged. Good work, people.",
}


def move(job: dict, stage: str, reason: str = "") -> None:
    job["stage"], job["reason"], job["updated"] = stage, reason, common.now()
    job["history"].append({"stage": stage, "round": job["round"], "at": job["updated"]})
    count_usage(job)
    if stage in CALLS:
        chat.add(job["id"], "control", "you", CALLS[stage].format(you=common.cast().get("you", "Captain")), reason)


def expect(job: dict, *stages: str) -> None:
    if job["stage"] not in stages:
        raise FactoryError(f"{job['id']} is at {job['stage']}, not {' or '.join(stages)}")


def round_dir(job: dict) -> Path:
    return job_dir(job["id"]) / f"round-{job['round']}"


def running(board: dict, *, besides: str = "") -> dict | None:
    stages = (*common.DEFINE, *common.BUILD)
    return next((j for j in board["jobs"] if j["stage"] in stages and j["id"] != besides), None)


# Git


def base_ref() -> str:
    base = common.project()["base_branch"]
    remote = f"origin/{base}"
    return remote if git("rev-parse", "--verify", "-q", remote, check=False) else base


def fetch() -> None:
    if git("remote"):
        git("fetch", "--quiet", "origin", check=False)


def dirty() -> list[str]:
    lines = git("status", "--porcelain", "--untracked-files=all").splitlines()
    paths = [re.sub(r"^.{1,2}\s+", "", line).strip('"') for line in lines]
    return [p for p in paths if not common.glob_match(p, common.project()["job_writes"])]


def changed(job: dict) -> list[tuple[str, str]]:
    head = job["branch"]
    start = git("merge-base", base_ref(), head)
    lines = git("diff", "--name-status", "--no-renames", start, head).splitlines()
    return [(line.split("\t")[0], line.split("\t")[1]) for line in lines]


# Running project commands


def run(command: str, log: Path, seconds: int, extra: dict[str, str] | None = None) -> tuple[int, bool]:
    """Run a command with its output in a log. Returns (exit code, timed out)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CI": "1", **(extra or {})}
    group = {} if os.name == "nt" else {"start_new_session": True}
    with log.open("wb") as out:
        out.write(f"$ {command}\n".encode())
        out.flush()
        process = subprocess.Popen(
            command, shell=True, cwd=common.ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=out, stderr=subprocess.STDOUT, **group,
        )  # fmt: skip
        try:
            return process.wait(timeout=seconds), False
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            return 1, True


def tail(log: Path, lines: int = 25) -> str:
    return "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])


# Readiness


def unchecked() -> list[str]:
    path = common.FACTORY / "readiness.md"
    if not path.exists():
        return ["factory/readiness.md is missing"]
    text = read(path)
    if not re.search(r"^\s*- \[x\]", text, re.M | re.I) and "- [ ]" not in text:
        return ["factory/readiness.md has no items"]
    return [re.sub(r"\s*<!--.*?-->", "", m) for m in re.findall(r"^\s*- \[ \]\s+(.+)$", text, re.M)]


def ready(_: argparse.Namespace) -> int:
    items = unchecked()
    if not items:
        print("READY: every item in factory/readiness.md is checked.")
        return 0
    print("REFUSED: the factory starts no job while these items in factory/readiness.md are unchecked:")
    print("\n".join(f"- {item}" for item in items))
    return 1


# Define


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")


def next_number(board: dict) -> int:
    names = git("branch", "--all", "--format=%(refname:short)").splitlines()
    used = [int(m[1]) for n in names if (m := re.search(r"job/(\d{3,})-", n))]
    used += [j["number"] for j in board["jobs"]]
    return max(used, default=0) + 1


def overlap(args: argparse.Namespace) -> int:
    ignore = {"the", "and", "for", "with", "from", "that", "this", "into", "add", "job"}
    wanted = {w for w in re.findall(r"[a-z0-9-]{3,}", args.text.lower())} - ignore
    places = [(j["id"], f"{j['title']} [{j['stage']}] {' '.join(j['features'])}") for j in common.load_board()["jobs"]]
    backlog = common.FACTORY / "backlog.md"
    if backlog.exists():
        places += [("backlog", line.strip()) for line in read(backlog).splitlines() if re.match(r"\s*- \[", line)]
    hits = []
    for source, text in places:
        shared = wanted & set(re.findall(r"[a-z0-9-]{3,}", text.lower()))
        if len(shared) >= 2 or any(re.fullmatch(r"[a-z]+-\d+", w) for w in shared):
            hits.append(f"- {source}: {text} (shares: {', '.join(sorted(shared))})")
    print("\n".join(hits) or "No overlap found in jobs or backlog.")
    return 0


def new_job(board: dict, args: argparse.Namespace, request: str) -> dict:
    slug = slugify(args.slug or args.title)
    if not slug:
        raise FactoryError("give a title or slug with letters or digits")
    regions = {r["id"] for r in common.project()["regions"]}
    if args.region not in regions:
        raise FactoryError(f"unknown region {args.region}; use one of {', '.join(sorted(regions))}")
    number = next_number(board)
    job_id = f"{number:03d}-{slug}"
    job = {
        "id": job_id, "number": number, "title": args.title, "kind": args.kind, "region": args.region,
        "features": args.features, "sensitive": args.sensitive, "branch": f"job/{job_id}",
        "stage": "intake", "reason": "", "round": 1, "rounds_used": 0, "gate": "", "gate_failures": 0,
        "evidence_failures": 0, "gate_runs": [], "builder_agent": "", "verdicts": {},
        "security_changes": False, "approved": False, "reworked": False, "counted": False,
        "outcome": "", "merge_sha": "", "pr_title": "", "cost_usd": "unknown", "tokens": 0,
        "created": common.now(), "updated": common.now(), "history": [], "files": [],
    }  # fmt: skip
    write(job_dir(job_id) / "request.md", f"# {args.title}\n\n- Kind: {args.kind}\n- Region: {args.region}\n"
          f"- Features: {', '.join(args.features) or 'none'}\n- Sensitive area: {'yes' if args.sensitive else 'no'}\n"
          f"- Received: {common.now()}\n\n## Request\n\n{request}\n")  # fmt: skip
    board["jobs"].append(job)
    return job


def intake(args: argparse.Namespace) -> int:
    if unchecked():
        return ready(args)
    board = common.load_board()
    if busy := running(board):
        raise FactoryError(f"{busy['id']} is at {busy['stage']}; one job runs at a time")
    brief = read(Path(args.brief)).strip() if args.brief else ""
    fetch()
    job = new_job(board, args, args.request or args.title)
    chat.add(job["id"], "you", "control", args.request or args.title)
    if brief:
        write(job_dir(job["id"]) / "brief.md", brief + "\n")
        goal = re.search(r"^## Goal\s+(\S.*)$", brief, re.M)
        chat.add(job["id"], "control", "you", f"Here's what I heard: {goal[1] if goal else args.title}", brief, files=["brief.md"])
    git("branch", job["branch"], base_ref())
    if args.refused:
        move(job, "needs-human", f"Always done by a human: {args.refused}")
    else:
        move(job, "intake")
    save(board)
    print(f"{job['id']} on {job['branch']}: {job['stage']}")
    return 3 if args.refused else 0


def propose(args: argparse.Namespace) -> int:
    """A check, cleanup or refactor that the factory suggests. No branch, no spec yet."""
    board = common.load_board()
    job = new_job(board, args, args.request)
    move(job, "needs-human", args.reason)
    save(board)
    print(f"{job['id']}: proposed, waiting for the user")
    return 0


def stage(args: argparse.Namespace) -> int:
    allowed = {
        "module-context": ("intake",),
        "spec-writer": ("module-context", "spec-review", "needs-human"),
        "gate": ("builder",),
        "needs-human": (*common.DEFINE, "spec-review", "builder"),
    }
    board = common.load_board()
    job = find(board, args.id)
    if args.stage not in allowed:
        raise FactoryError(f"{args.stage} is set by its own command")
    expect(job, *allowed[args.stage])
    if args.stage == "needs-human" and not args.reason:
        raise FactoryError("say why with --reason")
    move(job, args.stage, args.reason)
    save(board)
    print(f"{job['id']}: {job['stage']}")
    return 0


def criteria(job_id: str) -> dict[str, dict]:
    text = re.sub(r"<!--.*?-->", "", read(job_dir(job_id) / "spec.md"), flags=re.S)
    out = {}
    for m in re.finditer(r"^### (C\d+)[ :.]+(.*?)\n(.*?)(?=^##|\Z)", text, re.S | re.M):
        body = m[3]
        tests = re.search(r"^[ \t*-]*Tests?\**:[ \t*]*(.+)$", body, re.M | re.I)
        proof = re.search(r"^[ \t*-]*Evidence\**:[ \t*]*(.+)$", body, re.M | re.I)
        size = re.search(r"^[ \t*-]*Size\**:[ \t*]*(?:about )?(\d+)(.*)$", body, re.M | re.I)
        out[m[1]] = {
            "title": m[2].strip(),
            "body": body,
            "tests": re.findall(r"`([^`:]+)(?:::[^`]*)?`", tests[1]) if tests else [],
            "evidence": proof[1].strip() if proof else "",
            "size": size,
        }
    return out


def spec_problems(job: dict) -> list[str]:
    path = job_dir(job["id"]) / "spec.md"
    if not path.exists():
        return ["spec.md is missing"]
    text, out = read(path), []
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if first not in {"VERDICT: READY", "VERDICT: BLOCKED"}:
        out.append("the first line must be VERDICT: READY or VERDICT: BLOCKED")
    if first == "VERDICT: BLOCKED":
        return [*out, "the spec is BLOCKED"]
    for heading in ("Goal", "Out of scope", "Acceptance criteria", "Files", "API changes"):
        if not re.search(rf"^## {heading}\b", text, re.M):
            out.append(f'section "## {heading}" is missing')
    found, tests, owners = criteria(job["id"]), common.spec_tests(job["id"]), {}
    if not 3 <= len(found) <= 7:
        out.append(f"{len(found)} criteria; it needs three to seven, more means two jobs")
    for name, item in found.items():
        for word in ("GIVEN", "WHEN", "THEN"):
            if not re.search(rf"\b{word}\b", item["body"]):
                out.append(f"{name}: no {word}")
        plain = re.sub(r"`[^`]*`|\"[^\"]*\"", "", item["title"] + " " + item["body"].split("Tests")[0]).lower()
        if vague := sorted(set(re.findall(r"[a-z-]+", plain)) & set(VAGUE)):
            out.append(f"{name}: replace with a value: {', '.join(vague)}")
        if not item["tests"]:
            out.append(f"{name}: no Tests line with a path in backticks")
        if not re.match(r"(test output|response|screenshot)\b", item["evidence"], re.I):
            out.append(f"{name}: Evidence must start with test output, response or screenshot")
        if not item["size"]:
            out.append(f"{name}: no Size line, such as Size: about 120 lines")
        elif int(item["size"][1]) > LIMIT_CODE_LINES and "allowed by the user" not in item["size"][2].lower():
            out.append(f"{name}: about {item['size'][1]} lines, over {LIMIT_CODE_LINES}; split it, or ask the user to allow it")
        for test in item["tests"]:
            if test not in tests:
                out.append(f"{name}: tests/{test} is not in the job folder")
            if owners.setdefault(test, name) != name:
                out.append(f"{test}: belongs to {owners[test]} and {name}; use one file per criterion")
    out += [f"tests/{t} belongs to no criterion" for t in tests if t not in owners]
    out += [f"## Files does not list `{t}`" for t in tests if not common.glob_match(t, common.spec_files(job["id"]))]
    return out


def format_tests(job: dict, drafts: dict[str, Path]) -> str:
    """Format tests that are not in their place yet. Returns the problem, if there is one."""
    for test, draft in drafts.items():
        log = job_dir(job["id"]) / "format.log"
        if run(for_path("format_test", test, file=draft.relative_to(common.ROOT).as_posix()), log, 60)[0]:
            return f"- {draft.relative_to(job_dir(job['id'])).as_posix()} cannot be formatted:\n{tail(log, 10)}"
        log.unlink()
    return ""


def check_tests(job: dict, folder: Path) -> str:
    """What lint and types find in tests that are not in their place yet."""
    command = common.project()["commands"].get("check_tests")
    if not command or not folder.is_dir():
        return ""
    log = job_dir(job["id"]) / "check-tests.log"
    code, late = run(command.format(folder=folder.relative_to(common.ROOT).as_posix()), log, 240)
    found = "the check took over 240 seconds" if late else tail(log, 40)
    log.unlink()
    return found if code else ""


def spec_check(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    if job["stage"] in {"spec-writer", "spec-review"} and (bad := format_tests(job, common.spec_tests(job["id"]))):
        print(bad)
        return 1
    problems = spec_problems(job)
    if not problems and (found := check_tests(job, job_dir(job["id"]) / "tests")):
        problems = [f"the tests do not pass lint and types:\n{found}"]
    if args.advance:
        expect(job, "spec-writer")
        if problems == ["the spec is BLOCKED"]:
            move(job, "needs-human", "The spec is BLOCKED; see spec.md")
            save(board)
            return 3
        if not problems:
            move(job, "spec-review")
            save(board)
    print("\n".join(f"- {p}" for p in problems) or f"{job['id']}: spec.md is complete")
    return 1 if problems else 0


def go(args: argparse.Namespace) -> int:
    if unchecked():
        return ready(args)
    board = common.load_board()
    job = find(board, args.id)
    if job["stage"] in (*common.DEFINE, *common.BUILD):
        print(f"{job['id']}: resume at {job['stage']}, round {job['round']}, builder {job['builder_agent'] or 'none'}")
        return 0
    if busy := running(board, besides=job["id"]):
        raise FactoryError(f"{busy['id']} is at {busy['stage']}; one job runs at a time")
    if job["stage"] == "needs-human" and not (job_dir(job["id"]) / "spec.md").exists():
        if job["reason"].startswith("Always done by a human"):
            raise FactoryError(f"{job['id']}: {job['reason']}. The factory never does this")
        fetch()
        if not git("branch", "--list", job["branch"]):
            git("branch", job["branch"], base_ref())
        move(job, "intake")
        save(board)
        print(f"{job['id']}: intake")
        return 0
    expect(job, "spec-review")
    if problems := spec_problems(job):
        raise FactoryError("the spec is not complete:\n- " + "\n- ".join(problems))
    if left := dirty():
        raise FactoryError("commit or stash these first, or they would mix with the job:\n- " + "\n- ".join(left[:20]))
    fetch()
    ahead = git("rev-list", "--count", f"{base_ref()}..{job['branch']}")
    git("switch", "-C", job["branch"], "--no-track", base_ref()) if ahead == "0" else git("switch", job["branch"])
    folder = job_dir(job["id"])
    chat.add(job["id"], "you", "control", f"/factory go {job['id']}")
    job["frozen"] = {"spec.md": common.digest(folder / "spec.md")}
    job["frozen"] |= {f"tests/{p}": common.digest(f) for p, f in common.spec_tests(job["id"]).items()}
    job.update(rounds_used=0, gate_failures=0, evidence_failures=0, verdicts={})
    move(job, "builder")
    save(board)
    print(f"{job['id']}: released to the builder on {job['branch']}")
    return 0


# Produce


def own_tests(job: dict, name: str) -> list[str]:
    found = criteria(job["id"])
    if name not in found:
        raise FactoryError(f"{job['id']} has no criterion {name}")
    return found[name]["tests"]


def activate(args: argparse.Namespace) -> int:
    """Copy one criterion's approved tests to their real place, unchanged."""
    job = find(common.load_board(), args.id)
    expect(job, "builder")
    approved = common.spec_tests(job["id"])
    for test in own_tests(job, args.criterion):
        target = common.ROOT / test
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(approved[test].read_bytes())
        print(f"activated {test}")
    return 0


def for_path(name: str, test: str, **values: str) -> str:
    """The command set for the first pattern in project.md that matches this path."""
    for pattern, command in common.project()["commands"][name]:
        if common.glob_match(test, [pattern]):
            return command.format(**values)
    raise FactoryError(f"factory/project.md has no {name} command for {test}")


def test_commands(job: dict, name: str) -> list[str]:
    return [for_path("test_one", test, path=test) for test in own_tests(job, name)]


def red(args: argparse.Namespace) -> int:
    """Prove that a criterion's tests fail before the work is done."""
    job = find(common.load_board(), args.id)
    expect(job, "builder")
    log = job_dir(job["id"]) / f"red-{args.criterion}.txt"
    limit = common.project()["time_limits_seconds"]["gate"]
    for command in test_commands(job, args.criterion):
        code, late = run(command, log, limit)
        print(tail(log))
        if code == 0 or late:
            log.unlink()
            print(f"NOT RED: {'timed out' if late else 'the test already passes'}; the criterion proves nothing yet")
            return 1
    print(f"RED: kept in {log.name}. Check that it fails for the right reason.")
    return 0


def verify(args: argparse.Namespace) -> int:
    """Everything the builder checks before a commit, in one command that waits for the end and prints only what failed."""
    job = find(common.load_board(), args.id)
    expect(job, "builder")
    config, ends = common.project(), time.time() + VERIFY_SECONDS
    tests = own_tests(job, args.criterion)
    tests += [p for p in dirty() if p not in tests and common.glob_match(p, config["test_files"]) and (common.ROOT / p).is_file()]
    groups: dict[str, list[str]] = {}
    for test in tests:
        groups.setdefault(for_path("test_one", test, path="{path}"), []).append(test)

    def lane(name: str, commands: list[str]) -> list[tuple[str, int, bool, Path, float]]:
        out = []
        for i, command in enumerate(commands, 1):
            log, started = job_dir(job["id"]) / f"verify-{name}-{i}.log", time.time()
            code, late = run(command, log, max(1, int(ends - started)))
            out.append((command, code, late, log, time.time() - started))
        return out

    with ThreadPoolExecutor() as pool:
        done = [result for results in pool.map(lane, "abcdefgh", config["quick_checks"]) for result in results]
    # Tests run alone, so that a busy machine cannot make one fail.
    done += lane("tests", [command.replace("{path}", " ".join(paths)) for command, paths in groups.items()])
    failed = 0
    for command, code, late, log, seconds in done:
        print(f"{'FAIL' if code else 'PASS'} {command} ({seconds:.0f} s{', stopped at the time limit' if late else ''})")
        if code:
            failed += 1
            print(tail(log, 80))
        log.unlink()
    print(f"VERIFY FAILED: {failed} of {len(done)}" if failed else f"VERIFIED {args.criterion}: commit it")
    return 1 if failed else 0


def test_change(args: argparse.Namespace) -> int:
    """Show the builder's proposed change to an approved test; the user's answer accepts or refuses it."""
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "builder")
    folder = job_dir(job["id"]) / "test-changes"
    proposed, approved = common.files_in(folder), common.spec_tests(job["id"])
    if not proposed:
        raise FactoryError(f"{job['id']} has no file in test-changes/")
    if args.refuse:
        shutil.rmtree(folder)
        job.pop("proposed", None)
        save(board)
        print(f"{job['id']}: refused; the approved tests stay as they are")
        return 0
    if other := [t for t in proposed if t not in approved]:
        raise FactoryError(f"not an approved test of this job: {', '.join(other)}")
    if args.accept:
        return accept_tests(board, job, proposed, approved)
    if bad := format_tests(job, proposed):
        print(bad)
        return 1
    diff, size = test_diff(proposed, approved)
    if not diff:
        raise FactoryError("the proposed tests are the same as the approved ones")
    if size > LIMIT_TEST_LINES:
        raise FactoryError(f"it changes {size} lines, over {LIMIT_TEST_LINES}; that is a change to the spec, so the user decides at needs-human")
    if found := check_tests(job, folder):
        print(f"- the proposed tests do not pass lint and types:\n{found}")
        return 1
    job["proposed"] = {t: common.digest(p) for t, p in proposed.items()}
    save(board)
    print(f"{diff}\nPROPOSED: {size} changed lines. Only the user may accept this.")
    return 0


def test_diff(proposed: dict[str, Path], approved: dict[str, Path]) -> tuple[str, int]:
    out, size = [], 0
    for test, path in proposed.items():
        lines = list(difflib.unified_diff(read(approved[test]).splitlines(), read(path).splitlines(),
                                          f"approved/{test}", f"proposed/{test}", lineterm=""))  # fmt: skip
        out += lines
        size += max(sum(x[:1] == mark for x in lines[2:]) for mark in "+-")
    return "\n".join(out), size


def accept_tests(board: dict, job: dict, proposed: dict[str, Path], approved: dict[str, Path]) -> int:
    if {t: common.digest(p) for t, p in proposed.items()} != job.get("proposed"):
        raise FactoryError("this is not the change that was shown; run test-change without --accept and show it again")
    record = job_dir(job["id"]) / "test-changes.diff"
    earlier = read(record) if record.exists() else ""
    write(record, f"{earlier}# Accepted by the user {common.now()}\n{test_diff(proposed, approved)[0]}\n\n")
    for test, path in proposed.items():
        approved[test].write_bytes(path.read_bytes())
        job["frozen"][f"tests/{test}"] = common.digest(path)
        if (real := common.ROOT / test).exists():
            real.write_bytes(path.read_bytes())
    shutil.rmtree(job_dir(job["id"]) / "test-changes")
    job.pop("proposed")
    save(board)
    print(f"{job['id']}: accepted {', '.join(proposed)}; kept in {record.name}")
    return 0


def builder(args: argparse.Namespace) -> int:
    """Record the builder's agent id, or say whether to resume it or start a new one."""
    board = common.load_board()
    job = find(board, args.id)
    if args.agent:
        job["builder_agent"] = args.agent
        save(board)
        return 0
    said = [e["at"] for e in chat.load(job["id"]) if e["from"] == "builder"]
    quiet = (time.time() - calendar.timegm(time.strptime(said[-1], "%Y-%m-%dT%H:%M:%SZ"))) / 60 if said else 0
    if job["builder_agent"] and said and quiet <= RESUME_MINUTES:
        print(f"RESUME {job['builder_agent']}")
    else:
        print(f"NEW: {f'the last builder has been quiet for {quiet:.0f} minutes' if said else 'no builder has reported yet'}")
    return 0


def count_tokens(path: Path) -> dict:
    """Add up what one agent's transcript says each request used."""
    answers: dict[str, dict] = {}
    model = ""
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                message = json.loads(line).get("message") or {}
            except (ValueError, AttributeError):  # a line cut short by a crash
                continue
            if not isinstance(message, dict) or not message.get("usage"):
                continue
            model = message.get("model") or model
            before = answers.get(message.get("id"), {})  # one answer is written in several lines
            if message["usage"].get("output_tokens", 0) >= before.get("output_tokens", 0):
                answers[message.get("id")] = message["usage"]
    names = {"input": "input_tokens", "cache_read": "cache_read_input_tokens",
             "cache_write": "cache_creation_input_tokens", "output": "output_tokens"}  # fmt: skip
    return {"model": model, **{k: sum(u.get(v) or 0 for u in answers.values()) for k, v in names.items()}}


def count_usage(job: dict) -> None:
    path = job_dir(job["id"]) / "agents.jsonl"
    lines = [json.loads(line) for line in read(path).splitlines()] if path.exists() else []
    for item in {line["id"]: line for line in lines}.values():
        if (transcript := Path(item["transcript"])).is_file():  # one that was cleaned up keeps its last count
            job.setdefault("usage", {})[item["id"]] = {"agent": item["agent"], **count_tokens(transcript)}
    if job.get("usage"):
        job["tokens"] = sum(u[k] for u in job["usage"].values() for k in ("input", "cache_read", "cache_write", "output"))


def usage(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    count_usage(job)
    if args.cost is not None:
        known = job["cost_usd"] if isinstance(job["cost_usd"], int | float) else 0
        job["cost_usd"] = round(known + args.cost, 4)
    save(board)
    for item in job.get("usage", {}).values():
        print(f"{item['agent']}: {item['input'] + item['cache_write']:,} new, {item['cache_read']:,} read again, {item['output']:,} written ({item['model']})")
    print(f"{job['id']}: {job['tokens']:,} tokens")
    return 0


# Prove


def tampered(job: dict) -> list[str]:
    folder, out = job_dir(job["id"]), []
    for name, expected in job.get("frozen", {}).items():
        path = folder / name
        if not path.exists() or common.digest(path) != expected:
            out.append(f"{name} in the job folder changed after approval")
    for test, approved in common.spec_tests(job["id"]).items():
        real = common.ROOT / test
        if not real.exists():
            out.append(f"{test}: the spec's test is missing")
        elif common.digest(real) != common.digest(approved):
            out.append(f"{test}: the spec's test was changed")
    return out


def forbidden(job: dict, files: list[tuple[str, str]]) -> list[str]:
    config, listed = common.project(), common.spec_files(job["id"])
    out = []
    for _, path in files:
        if common.glob_match(path, config["forbidden"]):
            out.append(f"{path}: forbidden path")
        elif common.glob_match(path, config["forbidden_unless_in_spec"]) and not common.glob_match(path, listed):
            out.append(f"{path}: not listed in the spec")
    return out


def fail(board: dict, job: dict, counter: str, why: str) -> int:
    job[counter] += 1
    if counter == "gate_failures":
        job["gate"] = "fail"
        chat.add(job["id"], "gate", "control", "This one has a flaw. It does not pass.", why, verdict="FAIL")
    else:
        chat.add(job["id"], "evidence", "control", "The proof is incomplete.", why, verdict="FAIL")
    if job[counter] >= LIMIT_FAILURES:
        move(job, "needs-human", f"{LIMIT_FAILURES} {counter.replace('_', ' ')} in a row; the last: {why}")
        save(board)
        print(f"FAIL ({job[counter]} in a row, needs-human): {why}")
        return 3
    move(job, "builder", why)
    save(board)
    print(f"FAIL ({job[counter]} in a row, back to the builder): {why}")
    return 1


def gate(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "gate")
    config = common.project()
    if git("branch", "--show-current") != job["branch"]:
        raise FactoryError(f"switch to {job['branch']} first")
    files = changed(job)
    if bad := forbidden(job, files):
        job["gate"] = "fail"
        chat.add(job["id"], "gate", "control", "Someone touched what is forbidden. I have closed the gate.", "; ".join(bad), verdict="FAIL")
        move(job, "needs-human", "Forbidden change: " + "; ".join(bad))
        save(board)
        print("FAIL (needs-human): " + "; ".join(bad))
        return 3
    if left := dirty():
        return fail(board, job, "gate_failures", "not committed: " + ", ".join(left[:10]))
    if not files:
        return fail(board, job, "gate_failures", "the branch changes nothing")
    if bad := tampered(job):
        return fail(board, job, "gate_failures", "; ".join(bad))
    if job["kind"] == "bug" and not (job_dir(job["id"]) / "red-C1.txt").exists():
        return fail(board, job, "gate_failures", "no proof that C1 failed before the fix (factory.py red)")
    log = round_dir(job) / f"gate-{len(job['gate_runs']) + 1}.log"
    tree, started, spec = git("rev-parse", "HEAD^{tree}"), time.time(), job.get("frozen", {}).get("spec.md", "")
    earlier = [(f"gate-{i}.log", r) for i, r in enumerate(job["gate_runs"], 1) if r["tree"] == tree]
    failed_before = any(r["result"] == "fail" for _, r in earlier)
    # The same code under the same spec already passed in this round, so another run proves nothing new.
    proven = [n for n, r in earlier if r["result"] == "pass" and r.get("spec") == spec and (round_dir(job) / n).exists()]
    if proven and not failed_before:
        job["gate"], job["gate_failures"], job["gate_sha"] = "pass", 0, git("rev-parse", "HEAD")
        chat.add(job["id"], "gate", "control", "I have already seen this one. It may pass.",
                 "The same code passed earlier in this round.", files=[f"round-{job['round']}/{proven[-1]}"], verdict="PASS")  # fmt: skip
        move(job, "evidence")
        save(board)
        print(f"PASS without a new run: the same code passed in round-{job['round']}/{proven[-1]}")
        return 0
    limit = config["time_limits_seconds"]["gate"]
    code, late = run(config["commands"]["check"], log, limit)
    why = ""
    if late:
        why = f"the check took over {limit} seconds"
    elif code:
        why = f"the check failed with exit code {code}"
    else:
        text = log.read_text(encoding="utf-8", errors="replace")
        flaky = next((m[0] for p in config["flaky_markers"] if (m := re.search(p, text, re.I))), "")
        if flaky:
            why = f"a test passed only on retry: {flaky}"
        elif failed_before:
            why = "the same code failed before and passes now, so a test is not reliable"
    if not why and any(common.glob_match(p, config["eval_paths"]) for _, p in files):
        code, late = run(config["commands"]["eval"], log.with_name("eval.log"), config["time_limits_seconds"]["evidence"])
        if code:
            why, log = f"the eval {'timed out' if late else 'failed'}", log.with_name("eval.log")
    job["gate_runs"].append({"tree": tree, "spec": spec, "result": "fail" if why else "pass", "at": common.now(),
                             "seconds": round(time.time() - started)})  # fmt: skip
    if why:
        print(tail(log))
        return fail(board, job, "gate_failures", f"{why}; see round-{job['round']}/{log.name}")
    job["gate"], job["gate_failures"], job["gate_sha"] = "pass", 0, git("rev-parse", "HEAD")
    chat.add(job["id"], "gate", "control", "I have seen every line. The gate is open.",
             f"The check passed in {job['gate_runs'][-1]['seconds']} seconds.", files=[f"round-{job['round']}/{log.name}"], verdict="PASS")  # fmt: skip
    move(job, "evidence")
    save(board)
    print(f"PASS in {job['gate_runs'][-1]['seconds']} seconds")
    return 0


def proof_names(text: str) -> list[str]:
    """Patterns for the proof files that a test names, such as "6-held.png" or `7-row-${width}.png`."""
    names = re.findall(r"[\"'`](?:[^\"'`\s]*/)?(\d+-[^\"'`\s/]+)[\"'`]", text)
    return [".+".join(re.escape(part) for part in re.split(r"\$\{[^}]*\}", name)) for name in names]


def drop_old_proofs(job: dict, folder: Path) -> list[str]:
    """The browser run also saves the proofs of earlier jobs' tests. Those prove nothing about this job."""

    def named(path: Path, patterns: list[str]) -> bool:
        return any(re.fullmatch(p, name) for p in patterns for name in (path.name, path.stem))

    diff = git("diff", "--unified=0", "--no-renames", git("merge-base", base_ref(), job["branch"]), job["branch"])
    added = "\n".join(line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
    own = proof_names("\n".join([added, *(read(p) for p in common.spec_tests(job["id"]).values())]))
    tests = [p for p in git("ls-files").splitlines() if common.glob_match(p, common.project().get("test_files", []))]
    known = proof_names("\n".join(read(common.ROOT / p) for p in tests))
    old = [p for p in folder.iterdir() if p.is_file() and named(p, known) and not named(p, own)]
    for path in old:
        path.unlink()
    return sorted(p.name for p in old)


def evidence(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "evidence")
    config, folder = common.project(), round_dir(job) / "evidence"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():  # a proof from an earlier attempt proves nothing now
        if old.is_file():
            old.unlink()
    extra = {"FACTORY_EVIDENCE_DIR": str(folder)}
    limit = config["time_limits_seconds"]["evidence"]
    ends, found = time.time() + limit, criteria(job["id"])
    if any(c["evidence"].lower().startswith("screenshot") for c in found.values()):
        code, late = run(config["commands"]["evidence"], round_dir(job) / "evidence.log", limit, extra)
        if code:
            print(tail(round_dir(job) / "evidence.log"))
            why = f"the evidence command took over {limit} seconds" if late else "the evidence command failed"
            return fail(board, job, "evidence_failures", why)
        if old := drop_old_proofs(job, folder):
            print(f"Left out {len(old)} proofs of earlier jobs: {', '.join(old)}")
    for name, item in found.items():
        kind = item["evidence"].lower()
        if not kind.startswith("screenshot"):
            for i, command in enumerate(test_commands(job, name), 1):
                place = folder if kind.startswith("test output") else round_dir(job)
                log = place / f"{name[1:]}-test-output-{i}.txt"
                code, late = run(command, log, max(1, int(ends - time.time())), extra)
                if code:
                    return fail(board, job, "evidence_failures", f"{name}: its test {'timed out' if late else 'failed'}")
    names = [p.name for p in folder.iterdir() if p.is_file() and p.stat().st_size]
    missing = [c for c in found if not any(re.match(rf"0*{c[1:]}(\D|$)", n) for n in names)]
    if missing:
        return fail(board, job, "evidence_failures", f"no proof in evidence/ for {', '.join(missing)}")
    chat.add(job["id"], "evidence", "control", "Proof recorded and filed.", f"{len(names)} proofs for {len(found)} criteria.",
             files=[f"round-{job['round']}/evidence/{n}" for n in sorted(names)], verdict="PASS")  # fmt: skip
    job["evidence_failures"], job["verdicts"] = 0, {}
    move(job, "review")
    save(board)
    print(f"PASS: {len(names)} proofs for {len(found)} criteria")
    return 0


# Judge


def citation(text: str, job: dict) -> str:
    """The first citation that points at something real."""
    folder = round_dir(job)
    for m in re.finditer(r"([\w@()\[\]./\\-]+\.\w+):(\d+)", text):
        for base in (common.ROOT, job_dir(job["id"]), folder):
            path = base / m[1]
            if path.is_file() and 1 <= int(m[2]) <= len(path.read_bytes().splitlines()):
                return m[0]
    for m in re.finditer(r"evidence/[\w./-]+\w", text):
        if (folder / m[0]).is_file():
            return m[0]
    command = re.search(r"^\$ (.+)\n+(?!\$)(\S.*)$", text, re.M)
    return f"$ {command[1]}" if command else ""


def review(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "review")
    folder = round_dir(job)
    if missing := [n for n in REVIEWS.values() if not (folder / n).exists()]:
        print(f"WAIT: still missing {', '.join(missing)}")
        return 1
    for name, file in REVIEWS.items():
        text = read(folder / file)
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        cited = citation(text, job)
        note = "" if cited else "no citation that exists, so it counts as CHANGES"
        result = first.removeprefix("VERDICT: ") if cited and first in {"VERDICT: PASS", "VERDICT: QUESTION"} else "CHANGES"
        if result == "QUESTION" and job.get("answered", {}).get(name) == job["round"]:
            result, note = "CHANGES", "a second question in one round counts as CHANGES"
        job["verdicts"][name] = {"verdict": result, "citation": cited or note, "round": job["round"]}
        print(f"{name}: {job['verdicts'][name]['verdict']} ({cited or note})")
        if first == "VERDICT: PASS" and not cited:
            chat.add(job["id"], "control", f"{name}-reviewer", "A pass with no proof isn't a pass. I'm counting it as changes.", note, verdict="CHANGES")
    if asking := [REVIEWS[n] for n, v in job["verdicts"].items() if v["verdict"] == "QUESTION"]:
        save(board)
        print(f"ASK: the user must settle a rule first; see ## Question in {', '.join(asking)}. This uses no review round.")
        return 1
    if job["verdicts"]["security"]["verdict"] == "CHANGES":
        job["security_changes"] = True
    job["rounds_used"] += 1
    if all(v["verdict"] == "PASS" for v in job["verdicts"].values()):
        move(job, "approver")
        save(board)
        return 0
    if job["rounds_used"] >= LIMIT_ROUNDS:
        move(job, "needs-human", f"Still CHANGES after {LIMIT_ROUNDS} review rounds")
        save(board)
        return 3
    job["round"] += 1
    move(job, "builder", "Reviewers asked for changes")
    save(board)
    print(f"Back to the builder for round {job['round']}")
    return 1


def answer(args: argparse.Namespace) -> int:
    """Record what the user decided about a reviewer's question; that reviewer then finishes."""
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "review")
    asked = [n for n, v in job["verdicts"].items() if v["verdict"] == "QUESTION"]
    if not asked:
        raise FactoryError(f"{job['id']}: no reviewer asked a question")
    path = job_dir(job["id"]) / "request.md"
    write(path, f"{read(path).rstrip()}\n\n## Answer to the reviewers {common.now()}\n\n{args.text}\n")
    for name in asked:
        old = round_dir(job) / REVIEWS[name]
        old.replace(old.with_name(old.stem + "-question.md"))
        job.setdefault("answered", {})[name] = job["round"]
        del job["verdicts"][name]
    save(board)
    print(f"{job['id']}: recorded in request.md. Resume {' and '.join(f'{n}-reviewer' for n in asked)}, then run review again.")
    return 0


def facts(job: dict) -> list[tuple[str, str]]:
    """What the script itself knows about each reason to escalate; empty when there is nothing."""
    config, files = common.project(), [p for _, p in changed(job)]
    out = [
        (label, ", ".join(p for p in files if common.glob_match(p, config[key])))
        for label, key in (("dependency files", "dependency_paths"), ("public API", "api_paths"), ("AI prompts or scoring", "eval_paths"))
    ]
    out.append(("sensitive area in factory/project.md", "yes" if job["sensitive"] else ""))
    out.append(("the security reviewer asked for changes in some round", "yes" if job["security_changes"] else ""))
    return out


def must_escalate(job: dict) -> list[str]:
    return [label if found == "yes" else f"{label}: {found}" for label, found in facts(job) if found]


def reasons(args: argparse.Namespace) -> int:
    """The reasons to escalate that need no judgement, so that the approver need not work them out."""
    for label, found in facts(find(common.load_board(), args.id)):
        print(f"- {label}: {found or 'none'}")
    return 0


def decide(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "approver")
    text = read(job_dir(job["id"]) / "decision.md")
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if not re.match(r"(APPROVE|ESCALATE)\b", first):
        raise FactoryError("decision.md must start with APPROVE or ESCALATE")
    reasons = must_escalate(job)
    if first.startswith("ESCALATE"):
        reasons.insert(0, "the approver escalated")
    counter = board["human_first"]
    if not job["counted"]:
        job["counted"] = True
        counter["finished"] += 1
    if counter["finished"] <= counter["limit"]:
        reasons.append(f"job {counter['finished']} of the first {counter['limit']}")
    if reasons:
        move(job, "needs-human", "; ".join(reasons))
    else:
        move(job, "ready", "Approved with no concerns; waiting for /factory approve")
    save(board)
    print(f"{job['id']}: {job['stage']} ({job['reason']})")
    return 3 if reasons else 0


def findings(_: argparse.Namespace) -> int:
    """Tags that reviewers used in more than one job."""
    seen: dict[str, set[str]] = {}
    for path in common.JOBS.glob("*/round-*/review-*.md"):
        for tag in re.findall(r"^\W*Tag\W*:\W*([a-z0-9-]+)", read(path), re.M | re.I):
            seen.setdefault(tag.lower(), set()).add(path.parts[-3])
    for tag, jobs in sorted(seen.items(), key=lambda x: -len(x[1])):
        if len(jobs) > 1:
            print(f"- {tag}: {len(jobs)} jobs ({', '.join(sorted(jobs))}): {'refactor job' if len(jobs) > 2 else 'propose a check'}")
    return 0


def diffstat(args: argparse.Namespace) -> int:
    print("\n".join(changes(find(common.load_board(), args.id))))
    return 0


def changes(job: dict) -> list[str]:
    """Changed files, risky ones first."""
    config, out = common.project(), []
    risky = [*config["risky_paths"], *config["forbidden_unless_in_spec"], *config["api_paths"], *config["eval_paths"]]
    rows = git("diff", "--numstat", "--no-renames", git("merge-base", base_ref(), job["branch"]), job["branch"]).splitlines()
    marked = [(not common.glob_match(r.split("\t")[2], risky), r) for r in rows]
    for plain, row in sorted(marked):
        added, removed, path = row.split("\t")
        out.append(f"- {'' if plain else 'RISKY '}{path} (+{added} -{removed})")
    return out


# Ship


def part(text: str, heading: str) -> str:
    """The body of a "## " section, or nothing. A heading inside a code block is text."""
    out, inside, fenced = [], False, False
    for line in text.replace("\r\n", "\n").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and re.match(r"## ", line):
            inside = line[3:].strip().lower() == heading.lower()
        elif inside:
            out.append(line)
    return "\n".join(out).strip()


def packet(args: argparse.Namespace) -> int:
    """Write review-packet.md: what the user needs to judge the job, copied from the job's files."""
    job = find(common.load_board(), args.id)
    expect(job, "needs-human", "ready")
    folder = job_dir(job["id"])

    def text(name: str) -> str:
        return read(folder / name) if (folder / name).exists() else ""

    def copy(name: str, heading: str) -> str:
        return part(text(name), heading) or f'Not there: {name} has no "## {heading}".'

    first = next((line.strip() for line in text("decision.md").splitlines() if line.strip()), "no decision.md yet")
    out = [f"## Why this is here\n\nThe board: {job['reason'] or 'no reason given'}.\n\nThe approver: {first}."]
    if text("decision.md"):
        out.append(copy("decision.md", "Why"))
    out += ["## Goal and criteria", copy("spec.md", "Goal"), copy("spec.md", "Acceptance criteria")]
    proofs = sorted(p.relative_to(folder).as_posix() for p in (round_dir(job) / "evidence").glob("*") if p.is_file())
    out += ["## Proof", copy("decision.md", "Criteria"), "\n".join(f"- `{p}`" for p in proofs) or "No proof files in the last round."]
    if stopped := part(text("build.md"), "Stopped"):
        out += ["## Stopped", stopped]
    out += ["## Builder's choices", copy("build.md", "Decisions"), "## Not done", copy("build.md", "Not done")]
    if text("test-changes.diff"):
        out += ["## Test changes", f"```diff\n{text('test-changes.diff').strip()}\n```"]
    out.append("## Findings")
    rounds = sorted((int(p.name[6:]) for p in folder.glob("round-*") if p.name[6:].isdigit()))
    reviews = [(n, kind, text(f"round-{n}/{file}")) for n in rounds for kind, file in REVIEWS.items()]
    for number, kind, review_text in reviews:
        if review_text:
            out.append(f"### Round {number}, {kind} review: {review_text.strip().splitlines()[0].removeprefix('VERDICT: ')}")
            for heading in ("Old findings", "Findings", "Notes"):
                if found := part(review_text, heading):
                    out.append(f"#### {heading}\n\n" + re.sub(r"^### ", "##### ", found, flags=re.M))
    if not any(t for _, _, t in reviews):
        out.append("No review yet.")
    if terms := part(text("decision.md"), "Terms"):
        out += ["## Proposed decisions", terms]
    out += ["## Changes", "\n".join(changes(job)) or "None."]
    write(folder / "review-packet.md", "\n\n".join(out) + "\n")
    print(f"{(folder / 'review-packet.md').relative_to(common.ROOT).as_posix()}: written")
    return 0


def approve(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    expect(job, "needs-human", "ready")
    head = git("rev-parse", job["branch"], check=False)
    if not head or job.get("gate_sha") != head or job["gate"] != "pass":
        raise FactoryError(f"{job['id']}: its last commit has not passed the gate; use /factory rework, or merge it by hand")
    if bad := forbidden(job, changed(job)):
        raise FactoryError("forbidden change: " + "; ".join(bad))
    chat.add(job["id"], "you", "control", f"/factory approve {job['id']}")
    job["approved"], job["pr_title"] = True, args.title
    save(board)
    print(f"{job['id']}: approved. Push {job['branch']}, squash-merge it, then run: factory.py merged {job['id']}")
    return 0


def merged(args: argparse.Namespace) -> int:
    """Record a merge, once the base branch really holds the job's changes."""
    board = common.load_board()
    job = find(board, args.id)
    if not job["approved"]:
        raise FactoryError(f"{job['id']} is not approved")
    fetch()
    base = base_ref()
    since = f"{job['merge_sha']}..{base}" if job["merge_sha"] else base
    commit = git("log", since, "-1", "--format=%H", f"--grep=Factory-Job: {job['id']}$")
    if not commit:
        same = all(
            git("rev-parse", "-q", "--verify", f"{base}:{p}", check=False)
            == git("rev-parse", "-q", "--verify", f"{job['branch']}:{p}", check=False)
            for _, p in changed(job)
        )
        commit = git("rev-parse", base) if same and changed(job) else ""
    if not commit:
        print(f"NOT MERGED: {base} does not hold {job['id']} yet")
        return 1
    job["merge_sha"], job["approved"] = commit, False
    job["outcome"] = "reworked" if job["reworked"] else "merged"
    move(job, "merged")
    due = []
    for agent, every in (("gardener", 5), ("architect", 10)):
        key = f"merged_since_{agent}"
        board[key] = board.get(key, 0) + 1
        if board[key] >= every:
            board[key] = 0
            due.append(f"the {agent}")
    save(board)
    then = f"Now run {' and '.join(due)}." if due else "No agent is due."
    print(f"{job['id']}: {job['outcome']} as {commit[:9]}. {then}")
    return 0


def rework(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    if job["outcome"] != "reverted":
        expect(job, "needs-human", "ready")
    if not job.get("frozen"):
        raise FactoryError(f"{job['id']} was never released to a builder; use /factory go")
    if busy := running(board):
        raise FactoryError(f"{busy['id']} is at {busy['stage']}; one job runs at a time")
    if left := dirty():
        raise FactoryError("commit or stash these first:\n- " + "\n- ".join(left[:20]))
    git("switch", job["branch"])
    chat.add(job["id"], "you", "control", args.note, f"/factory rework {job['id']}")
    path = job_dir(job["id"]) / "request.md"
    write(path, f"{read(path).rstrip()}\n\n## Rework {common.now()}\n\n{args.note}\n")
    job.update(reworked=True, approved=False, outcome="", gate="", rounds_used=0, gate_failures=0, evidence_failures=0, verdicts={})
    job["round"] += 1
    move(job, "builder", f"Rework: {args.note}")
    save(board)
    print(f"{job['id']}: back to the builder for round {job['round']}")
    return 0


def reject(args: argparse.Namespace) -> int:
    board = common.load_board()
    job = find(board, args.id)
    if job["stage"] in common.CLOSED:
        raise FactoryError(f"{job['id']} is already {job['stage']}")
    chat.add(job["id"], "you", "control", f"/factory reject {job['id']}", args.reason)
    job["approved"] = False
    move(job, "rejected", args.reason)
    save(board)
    print(f"{job['id']}: closed. Its branch {job['branch']} stays.")
    return 0


def find_reverts(board: dict) -> list[str]:
    out = []
    for job in board["jobs"]:
        if job["stage"] == "merged" and job["outcome"] != "reverted" and job["merge_sha"]:
            wanted = [f"This reverts commit {job['merge_sha']}"]
            if job["pr_title"]:
                wanted.append(f'Revert "{job["pr_title"]}')
            log = git("log", base_ref(), f"{job['merge_sha']}..{base_ref()}", "--format=%B", check=False)
            if any(w in log for w in wanted):
                job["outcome"] = "reverted"
                out.append(job["id"])
    return out


def status(args: argparse.Namespace) -> int:
    board = common.load_board()
    if not common.BOARD.exists():
        save(board)
    if not args.quiet and (reverted := find_reverts(board)):
        save(board)
        print(f"Reverted since the last look, needs note-writer: {', '.join(reverted)}\n")
    items = unchecked()
    print(f"Readiness: {'every item is checked' if not items else f'{len(items)} unchecked, no job can start'}")
    print("\n".join(f"- {i}" for i in items))
    counter = board["human_first"]
    print(f"\nJobs that always need you: {min(counter['finished'], counter['limit'])} of the first {counter['limit']} done")
    if not board["jobs"]:
        print("No jobs yet.")
    for job in sorted(board["jobs"], key=lambda j: (j["stage"] not in common.WAITING, j["number"])):
        extra = f" - {job['reason']}" if job["reason"] else ""
        outcome = f", {job['outcome']}" if job["outcome"] else ""
        used = f"{job['tokens']:,} tokens" if job.get("usage") else "tokens not counted"
        print(f"{job['id']}: {job['stage']}{outcome}, round {job['round']}, {used}, cost {job['cost_usd']}{extra}")
    return 0


def cast(_: argparse.Namespace) -> int:
    """What the dashboard's theme calls each agent, for the chat."""
    names = common.cast()
    for role in ("you", "control", *common.AGENT_FILES):
        print(f"{role}: {names.get(role, role)}")
    return 0


def upcoming(_: argparse.Namespace) -> int:
    path = common.FACTORY / "backlog.md"
    found = re.search(r"^\s*- \[ \]\s+(.+)$", read(path), re.M) if path.exists() else None
    print(found[1] if found else "The backlog has no unchecked item. Use /factory backlog.")
    return 0 if found else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="factory.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, action, *options, job: bool = True) -> None:
        sub = commands.add_parser(name)
        sub.set_defaults(action=action)
        if job:
            sub.add_argument("id")
        for flags, settings in options:
            sub.add_argument(*flags, **settings)

    describe = [
        (["--title"], {"required": True}),
        (["--slug"], {"default": ""}),
        (["--region"], {"required": True}),
        (["--features"], {"nargs": "*", "default": []}),
        (["--sensitive"], {"action": "store_true"}),
    ]
    kinds = ["feature", "bug", "contract", "check", "cleanup", "refactor"]
    add("ready", ready, job=False)
    add("status", status, (["--quiet"], {"action": "store_true"}), job=False)
    add("next", upcoming, job=False)
    add("cast", cast, job=False)
    add("overlap", overlap, (["text"], {}), job=False)
    add("intake", intake, *describe, (["--kind"], {"choices": kinds, "default": "feature"}),
        (["--request"], {"default": ""}), (["--brief"], {"default": ""}), (["--refused"], {"default": ""}), job=False)  # fmt: skip
    add("propose", propose, *describe, (["--kind"], {"choices": kinds[3:], "required": True}),
        (["--request"], {"required": True}), (["--reason"], {"required": True}), job=False)  # fmt: skip
    add("stage", stage, (["stage"], {"choices": common.STAGES}), (["--reason"], {"default": ""}))
    add("spec-check", spec_check, (["--advance"], {"action": "store_true"}))
    add("go", go)
    add("activate", activate, (["criterion"], {}))
    add("red", red, (["criterion"], {}))
    add("verify", verify, (["criterion"], {}))
    add("builder", builder, (["agent"], {"nargs": "?", "default": ""}))
    add("test-change", test_change, (["--accept"], {"action": "store_true"}), (["--refuse"], {"action": "store_true"}))
    add("usage", usage, (["--cost"], {"type": float}))
    add("gate", gate)
    add("evidence", evidence)
    add("review", review)
    add("answer", answer, (["text"], {}))
    add("decide", decide)
    add("findings", findings, job=False)
    add("diffstat", diffstat)
    add("reasons", reasons)
    add("packet", packet)
    add("approve", approve, (["--title"], {"required": True}))
    add("merged", merged)
    add("rework", rework, (["--note"], {"required": True}))
    add("reject", reject, (["--reason"], {"default": "Closed by the user"}))
    args = parser.parse_args()
    if not common.FACTORY.is_dir():
        raise FactoryError(f"{common.ROOT} has no factory/ folder yet; type /factory setup")
    return args.action(args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except FactoryError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        sys.exit(1)
