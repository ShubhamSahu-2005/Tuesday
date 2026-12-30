"""Records what the agents, the user and the factory's machines say, for the dashboard.

As a hook it never blocks: whatever goes wrong, it exits 0 and the message is only missing.
One line of JSON per message, in factory/jobs/<job>/chat.jsonl, or _drafts/ outside a job.
"""

import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

DRAFTS = "_drafts"
LONGEST = 20_000
SAY = re.compile(r"^[ \t>*_]*say[*_]*:[*_ \t]*(\S.*)$", re.I | re.M)
SECRET_NAME = r"[\w-]*(?:password|passwd|secret|token|api[_-]?key|signing[_-]?key)[\w-]*"
SECRETS = [
    (re.compile(r"(\w://[^\s:/@]+:)[^\s/]+@"), r"\1[hidden]@"),
    (re.compile(rf"(\b{SECRET_NAME}[\"']?\s*[=:]\s*[\"']?)[^\s\"',;]{{6,}}", re.I), r"\1[hidden]"),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|gsk_|tvly-|AKIA|AIza)[\w-]{12,}"), "[hidden]"),
    (re.compile(r"\beyJ[\w-]{10,}\.[\w-]+\.[\w-]+"), "[hidden]"),
]


def hide(text: str) -> str:
    """Mask passwords and keys: known shapes, and the real values in .env."""
    env = common.ROOT / ".env"
    if env.exists():
        for name, value in re.findall(r"^\s*(\w+)\s*=\s*[\"']?([^\"'\r\n]+)", common.read(env), re.M):
            inside = re.search(r"\w://[^\s:/@]+:([^\s/]+)@", value)
            secret = inside[1] if inside else value if re.fullmatch(SECRET_NAME, name, re.I) else ""
            if len(secret) >= 6:
                text = text.replace(secret, "[hidden]")
    for pattern, new in SECRETS:
        text = pattern.sub(new, text)
    return text


def split(message: str) -> tuple[str, str]:
    """The friendly line, and everything else."""
    found = SAY.search(message)
    if not found:
        return "", message.strip()
    return found[1].strip(" *_\"'"), (message[: found.start()] + message[found.end() :]).strip()


def load(place: str) -> list[dict]:
    path = common.JOBS / place / "chat.jsonl"
    out = []
    for line in common.read(path).splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:  # a line cut short by a crash
            continue
    return out


def add(place: str, sender: str, to: str, say: str, text: str = "", **more) -> None:
    """Append one message. A chat that cannot be written must never stop a job."""
    entry = {"at": common.now(), "from": sender, "to": to, "say": hide(say)[:1000], "text": hide(text)[:LONGEST], **more}
    try:
        path = common.JOBS / place / "chat.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as file:
            file.write((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError:
        pass


# Hook


def place_for(agent: str, text: str) -> str:
    if all("/_drafts/" in own for own in common.AGENT_FILES[agent]):
        return DRAFTS
    jobs = common.load_board()["jobs"]
    for job in jobs:
        if re.search(rf"(?<![\w-]){re.escape(job['id'])}(?![\w-])", text):
            return job["id"]
    return running() or DRAFTS


def running() -> str:
    stages = (*common.DEFINE, *common.BUILD)
    return next((j["id"] for j in common.load_board()["jobs"] if j["stage"] in stages), "")


def conversations() -> list[str]:
    """Places with a chat, the last used first."""
    files = sorted(common.JOBS.glob("*/chat.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.parent.name for p in files]


def addressee(target: str) -> str:
    """Which factory agent a follow-up goes to; the tool only gives its id or name."""
    if any(j.get("builder_agent") == target for j in common.load_board()["jobs"]):
        return "builder"
    for agent in common.AGENT_FILES:
        if target == agent or target.startswith(f"{agent}-"):
            return agent
    for place in conversations():
        for entry in load(place):
            if entry.get("agent_id") == target:
                return entry["from"]
    return ""


def written(agent: str, place: str, since: str) -> list[str]:
    """The agent's own files that changed after its last instruction."""
    out = []
    for pattern in common.AGENT_FILES[agent]:
        inside = pattern.split("/", 3)[3]
        for path in (common.JOBS / place).glob(inside + "/*" if inside.endswith("**") else inside):
            stamp = common.time.strftime("%Y-%m-%dT%H:%M:%SZ", common.time.gmtime(path.stat().st_mtime + 1))
            if path.is_file() and stamp >= since:
                out.append(path.relative_to(common.JOBS / place).as_posix())
    return sorted(out)


def verdict(place: str, files: list[str]) -> str:
    for name in files:
        if name.endswith(".md"):
            first = next((x.strip() for x in common.read(common.JOBS / place / name).splitlines() if x.strip()), "")
            if found := re.match(r"(?:VERDICT: )?(PASS|CHANGES|QUESTION|READY|BLOCKED|APPROVE|ESCALATE)$", first):
                return found[1]
    return ""


def remember(agent: str, data: dict) -> None:
    """Keep where the agent's transcript is, so that factory.py usage can count its tokens."""
    agent_id = data.get("agent_id", "")
    path = Path(data.get("agent_transcript_path") or
                Path(data.get("transcript_path", "")).with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl")  # fmt: skip
    place = next((n for n in conversations() if any(e["to"] == agent for e in load(n))), "") or place_for(agent, "")
    if agent_id and place != DRAFTS and path.is_file():
        # One line each time: both reviewers can finish in the same moment.
        with (common.JOBS / place / "agents.jsonl").open("ab") as file:
            file.write((json.dumps({"id": agent_id, "agent": agent, "transcript": str(path)}) + "\n").encode("utf-8"))


def reply(agent: str, agent_id: str, message: str, handback: bool) -> None:
    place, since = "", ""
    say, text = split(message)
    for name in conversations():
        entries = load(name)
        sent = [i for i, e in enumerate(entries) if e["to"] == agent]
        if sent:
            place, since = name, entries[sent[-1]]["at"]
            answers = [e for e in entries[sent[-1] :] if e.get("agent_id") == agent_id]
            if any(e.get("handback") or e["text"] == hide(text)[:LONGEST] for e in answers):
                return  # the same report, seen by a second hook
            break
    place = place or place_for(agent, message)
    files = written(agent, place, since)
    more = {"handback": True} if handback else {}
    add(place, agent, "control", say, text, files=files, verdict=verdict(place, files), agent_id=agent_id, **more)


def questions(data: dict) -> None:
    place = running()
    given, answer = data.get("tool_input", {}), data.get("tool_response")
    answers = (answer.get("answers") if isinstance(answer, dict) else None) or given.get("answers") or {}
    if not place:
        return
    for item in given.get("questions", []):
        options = "\n".join(f"- {o.get('label')}: {o.get('description', '')}" for o in item.get("options", []))
        add(place, "control", "you", item["question"], options)
        if said := answers.get(item["question"]):
            add(place, "you", "control", said if isinstance(said, str) else ", ".join(map(str, said)))


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    event, tool, given = data.get("hook_event_name"), data.get("tool_name", ""), data.get("tool_input") or {}
    me = common.agent_name(data.get("agent_type")) or ""
    if event == "PreToolUse" and tool == "Agent":
        agent = common.agent_name(given.get("subagent_type")) or ""
        if agent in common.AGENT_FILES:
            say, text = split(given.get("prompt", ""))
            add(place_for(agent, text), "control", agent, say, text)
    elif event == "PreToolUse" and tool == "SendMessage":
        message = given.get("message", "")
        message = message if isinstance(message, str) else json.dumps(message)
        if agent := addressee(str(given.get("to", ""))):
            say, text = split(message)
            add(place_for(agent, text), "control", agent, say, text)
    elif event == "PostToolUse" and tool == "AskUserQuestion":
        questions(data)
    elif me in common.AGENT_FILES and event == "PostToolUse" and tool == "SubagentHandback":
        reply(me, data.get("agent_id", ""), str(given.get("message", "")), True)
    elif me in common.AGENT_FILES and event == "SubagentStop":
        if data.get("last_assistant_message"):
            reply(me, data.get("agent_id", ""), data["last_assistant_message"], False)
        remember(me, data)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 - a missing message is better than a stopped agent
        if os.environ.get("FACTORY_CHAT_DEBUG"):
            print(f"{type(error).__name__}: {error}", file=sys.stderr)
    sys.exit(0)
