"""PreToolUse hook. Blocks forbidden writes and dangerous git commands during a job.

Exit 0 allows, exit 2 blocks and shows the reason to the agent. A shell command can hide
a write from this check, so the gate checks the finished diff again.
"""

import ast
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "cmd"}
WRAPPERS = {"sudo", "env", "command", "time", "timeout", "nohup", "nice", "xargs", "exec", "&"}
WRITERS = {
    "rm", "mv", "tee", "touch", "mkdir", "rmdir", "truncate", "ln", "unlink", "shred",
    "set-content", "add-content", "out-file", "new-item", "remove-item", "move-item",
    "rename-item", "clear-content", "ni", "ri", "mi", "rni", "sc", "ac", "clc", "del",
    "erase", "rd", "ren", "move",
}  # fmt: skip
COPIERS = {"cp", "copy", "copy-item", "cpi", "install", "rsync"}
CODE = {"python", "python3", "py", "node", "perl", "ruby", "deno", "bun"}
WRITE_WORDS = re.compile(
    r"write|open\([^)]*[\"'][rb]*[wax+]|unlink|remove|rename|rm(Sync|dir|tree)?\(|copy|cp(Sync)?\(|truncate|mkdir|append",
    re.I,
)
PATH_LIKE = re.compile(r"[\w@~:./\\ -]*[./\\][\w@~:./\\ -]*")
TESTERS = {"builder", "spec-writer"}  # the others read the gate's log; only one process runs the tests
MOVES_BRANCH = {"switch", "rebase", "merge", "cherry-pick", "revert", "am", "pull", "push", "worktree"}
AGENT_SCRIPT_COMMANDS = {"activate", "red", "verify", "spec-check", "findings", "diffstat", "reasons", "status"}


class Blocked(Exception):
    pass


class Guard:
    def __init__(self, data: dict) -> None:
        self.agent = common.agent_name(data.get("agent_type"))
        self.board = common.load_board()
        jobs = self.board["jobs"]
        self.open = [j for j in jobs if j["stage"] not in common.CLOSED]
        self.running = [j for j in self.open if j["stage"] not in common.WAITING]
        self.building = next((j for j in jobs if j["stage"] in common.BUILD), None)
        self.approved = any(j.get("approved") for j in self.open)
        self.known_agent = self.agent in common.AGENT_FILES
        self.idle = not self.open and not self.known_agent
        self.config = {} if self.idle else common.project()

    # Files

    def check_write(self, raw: str, cwd: Path) -> None:
        if not self.running and not self.known_agent:
            return
        if inside(raw, cwd, common.PLUGIN) is not None:
            raise Blocked(f"{raw}: the factory's own files do not change during a job")
        path = repo_path(raw, cwd)
        if path is None:  # outside the repository
            return
        own = common.AGENT_FILES.get(self.agent or "", [])
        in_factory = common.glob_match(path, ["factory/**", ".claude/**"])
        if self.known_agent:
            if common.glob_match(path, own):
                if self.building and re.match(r"factory/jobs/[^/]+/(spec\.md|tests/.*)$", path):
                    raise Blocked(f"{path}: the spec is approved and cannot change")
                return
            if self.agent != "builder":
                raise Blocked(f"{path}: {self.agent} may write only {', '.join(own)}")
            if path.lower().endswith((".md", ".mdx")):
                raise Blocked(f"{path}: the builder writes no markdown except its build.md")
        if self.building:
            job = self.building["id"]
            frozen = {p.lower() for p in common.spec_tests(job)}
            if path.lower() in frozen:
                raise Blocked(f"{path}: the spec sets this test. Use factory.py activate")
            if common.glob_match(path, [f"factory/jobs/{job}/spec.md", f"factory/jobs/{job}/tests/**"]):
                raise Blocked(f"{path}: the spec is approved and cannot change")
        if in_factory and self.agent is None and common.glob_match(path, self.config["job_writes"]):
            return
        if common.glob_match(path, self.config["forbidden"]):
            raise Blocked(f"{path}: forbidden path in factory/project.md; a human changes it")
        if common.glob_match(path, self.config["forbidden_unless_in_spec"]):
            listed = common.spec_files(self.building["id"]) if self.building else []
            if not common.glob_match(path, listed):
                raise Blocked(f"{path}: allowed only when the spec lists it under Files")

    # Shell commands

    def check_shell(self, text: str, cwd: Path, depth: int = 0, known: dict[str, str] | None = None) -> None:
        if depth > 5:
            raise Blocked("command nested too deeply to check")
        known = {} if known is None else known  # shell variables set earlier in the same text
        text, documents = strip_documents(text)
        commands, inner = split_commands(text)
        for part in inner:
            self.check_shell(part, cwd, depth + 1, known)
        owned = share_documents(commands, documents)
        for (words, targets), fed in zip(commands, owned, strict=True):
            learn(words, known)
            words = [expand(w, known) for w in words]
            for target in targets:
                if target.lower() not in {"/dev/null", "$null", "nul", "/dev/stdout", "/dev/stderr"}:
                    self.check_write(expand(target, known), cwd)
            words = unwrap(words)
            if not words:
                continue
            head, rest = program(words[0]), words[1:]
            if head in {"cd", "pushd", "set-location", "sl", "chdir"}:
                places = [w for w in rest if not w.startswith("-")]
                if places:
                    cwd = resolve(places[0], cwd)
            elif head in SHELLS or head == "eval":
                for body in [shell_text(head, rest), *fed]:
                    if body:
                        self.check_shell(body, cwd, depth + 1, known)
            elif head == "git":
                self.check_git(rest, cwd)
            elif head == "gh":
                self.check_gh(rest)
            elif head in {"sed", "perl"} and has_in_place(rest):
                for word in edited_files(rest):
                    self.check_write(word, cwd)
            elif head in WRITERS:
                for word in rest:
                    if not word.startswith("-"):
                        self.check_write(word, cwd)
            elif head in COPIERS and rest:
                self.check_write(rest[-1], cwd)
                for flag, value in zip(rest, rest[1:], strict=False):
                    if flag.lower() in {"-destination", "-t"}:
                        self.check_write(value, cwd)
            elif head in CODE:
                self.check_code(head, rest, fed, cwd)
            elif head == "dotnet":
                for path in dotnet_writes(rest, cwd):
                    self.check_write(str(path), cwd)
            self.check_tests(head, rest)

    def check_tests(self, head: str, rest: list[str]) -> None:
        if not self.known_agent or self.agent in TESTERS:
            return
        names = [w for w in rest if not w.startswith("-")]
        runs = head in {"pytest", "vitest", "playwright"} or (head in CODE and rest[:2] == ["-m", "pytest"]) or (head == "dotnet" and names[:1] == ["test"])
        if runs or self.is_test_command(head, names):
            raise Blocked(f"{self.agent} runs no tests; the gate's log and evidence/ are in the round folder")

    def is_test_command(self, head: str, names: list[str]) -> bool:
        """Whether this is the check, evidence or test command that project.md sets."""
        commands = self.config.get("commands", {})
        for text in [commands.get("check"), commands.get("evidence"), *(c for _, c in commands.get("test_one") or [])]:
            found = split_commands((text or "").split("{")[0])[0]
            words = [w for w in unwrap(found[-1][0]) if not w.startswith("-")][:3] if found else []
            if words and program(words[0]) == head and set(words[1:]) <= set(names) and (words[1:] or head not in CODE | SHELLS):
                return True
        return False

    def check_code(self, head: str, rest: list[str], documents: list[str], cwd: Path) -> None:
        for i, word in enumerate(rest):
            if word.replace("\\", "/").endswith("scripts/factory.py"):
                command = rest[i + 1] if i + 1 < len(rest) else ""
                if self.agent and command not in AGENT_SCRIPT_COMMANDS:
                    raise Blocked(f"factory.py {command}: only the orchestrator runs this")
                return
        flags = {"-c", "-e", "--eval", "-p"}
        code = [b for a, b in zip(rest, rest[1:], strict=False) if a in flags]
        for body in [*code, *documents]:
            for value in python_writes(body, rest) if head.startswith("py") else text_writes(body):
                self.check_write(value, cwd)

    def check_git(self, words: list[str], cwd: Path) -> None:
        words = list(words)
        while words and words[0].startswith("-"):
            option = words.pop(0)
            if option in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"} and words:
                value = words.pop(0)
                if option == "-C":
                    cwd = resolve(value, cwd)
                elif option == "-c" and value.lower().startswith("alias."):
                    raise Blocked("git aliases are not allowed during a job")
        if not words:
            return
        command, rest = words[0], words[1:]
        short = "".join(w[1:] for w in rest if re.fullmatch(r"-[A-Za-z]+", w))
        long = {w.split("=")[0] for w in rest if w.startswith("--")}
        if command in {"rm", "mv"}:
            for word in rest:
                if not word.startswith("-"):
                    self.check_write(word, cwd)
        if not self.open:
            return
        if command == "config" and any(w.lower().startswith("alias.") for w in rest):
            raise Blocked("git aliases are not allowed during a job")
        self.check_loss(command, rest, short, long, cwd)
        if self.known_agent:
            self.check_agent_git(command, rest, long)
        if command == "reset" and "--hard" in long:
            raise Blocked("git reset --hard is not allowed during a job")
        if command == "branch" and ("--delete" in long or set("dD") & set(short)):
            raise Blocked("deleting a branch is not allowed during a job")
        if command == "update-ref" and "d" in short:
            raise Blocked("deleting a branch is not allowed during a job")
        if command == "push":
            self.check_push(rest, short, long, cwd)

    def check_loss(self, command: str, rest: list[str], short: str, long: set[str], cwd: Path) -> None:
        """Commands that throw away work nobody has committed."""
        if command == "clean" and ("f" in short or "--force" in long) and not ("n" in short or "--dry-run" in long):
            raise Blocked("git clean deletes files nobody has committed; remove each file by name")
        if command == "stash" and rest[:1] in (["drop"], ["clear"]):
            raise Blocked("dropping a stash is not allowed during a job")
        if command == "checkout" and ("f" in short or "--force" in long):
            raise Blocked("git checkout --force throws away changes; it is not allowed during a job")
        for path in restored(command, rest, long, cwd):
            if re.search(r"[*?\[]|^:", path) or resolve(path, cwd).is_dir():
                raise Blocked(f"git {command} {path} throws away the changes in every file there; name each file")
            self.check_write(path, cwd)

    def check_agent_git(self, command: str, rest: list[str], long: set[str]) -> None:
        names = [w for w in rest if not w.startswith("-")]
        if command in MOVES_BRANCH or (command == "stash" and rest[:1] not in (["list"], ["show"])):
            raise Blocked(f"git {command}: only the orchestrator runs this")
        if command == "checkout" and "--" not in rest:
            raise Blocked("git checkout: agents stay on the job's branch; for one file use git restore <file>")
        if (command == "commit" and "--amend" in long) or (command == "reset" and re.search(r"[~^@]|^[0-9a-f]{7,40}$", " ".join(names[:1]))):
            raise Blocked(f"git {command}: the job's history does not change; add a new commit")
        if self.agent != "builder" and command in {"add", "commit", "rm", "mv", "apply", "reset", "restore"}:
            raise Blocked(f"git {command}: only the builder runs this")

    def check_push(self, rest: list[str], short: str, long: set[str], cwd: Path) -> None:
        if "f" in short or any(w.startswith("--force") for w in long) or "--mirror" in long:
            raise Blocked("git push --force is not allowed during a job")
        if "d" in short or long & {"--delete", "--prune"}:
            raise Blocked("deleting a branch is not allowed during a job")
        base = self.config["base_branch"]
        if long & {"--all", "--branches"}:
            raise Blocked(f"this push could include {base}")
        names, skip = [], False
        for word in rest:
            if skip:
                skip = False
            elif word in {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}:
                skip = True
            elif not word.startswith("-"):
                names.append(word)
        for spec in names[1:] or ["HEAD"]:
            if spec.startswith("+"):
                raise Blocked("git push --force is not allowed during a job")
            source, colon, target = spec.partition(":")
            if colon and not source:
                raise Blocked("deleting a branch is not allowed during a job")
            target = target or source
            if target in {"HEAD", "@"}:
                target = common.git("branch", "--show-current", cwd=cwd, check=False)
            if target.removeprefix("refs/heads/").lower() == base.lower() or "$" in target:
                raise Blocked(f"pushing to {base} is not allowed; merge through a pull request")

    def check_gh(self, words: list[str]) -> None:
        text = " ".join(words)
        merging = re.search(r"\bpr\s+merge\b", text) or re.search(r"\bapi\b.*\bmerges?\b", text)
        if self.open and merging and (self.agent or not self.approved):
            raise Blocked("merging needs /factory approve from the user")


def program(word: str) -> str:
    return re.sub(r"\.(exe|cmd|bat)$", "", word.replace("\\", "/").rsplit("/", 1)[-1].lower())


def resolve(raw: str, cwd: Path) -> Path:
    raw = os.path.expanduser(raw.strip())
    if os.name == "nt":
        drive = re.match(r"^/(?:mnt/|cygdrive/)?([a-zA-Z])(/|$)", raw)
        if drive:
            raw = f"{drive[1]}:/{raw[drive.end():]}"
    return Path(os.path.realpath(cwd / raw))


def repo_path(raw: str, cwd: Path) -> str | None:
    """The path inside the repository, or None when it is outside."""
    return inside(raw, cwd, common.ROOT)


def inside(raw: str, cwd: Path, folder: Path) -> str | None:
    root = os.path.normcase(os.path.realpath(folder))
    full = str(resolve(raw, cwd))
    if os.path.normcase(full) == root:
        return "."
    if not os.path.normcase(full).startswith(root + os.sep):
        return None
    return full[len(root) + 1 :].replace("\\", "/")


def learn(words: list[str], known: dict[str, str]) -> None:
    """Remember NAME=value and $name = value, so that "$NAME/file" can be checked."""
    for word in words:
        found = re.match(r"([A-Za-z_]\w*)=(.*)$", word, re.S)
        if not found:
            break
        known[found[1]] = expand(found[2], known)
    if len(words) == 3 and words[1] == "=" and re.fullmatch(r"\$[A-Za-z_]\w*", words[0]):
        known[words[0][1:]] = expand(words[2], known)


def expand(word: str, known: dict[str, str]) -> str:
    def value(found: re.Match) -> str:
        name = found[1] or found[2] or found[3]
        return known.get(name) or os.environ.get(name) or found[0]

    return re.sub(r"\$(?:env:(\w+)|\{(\w+)\}|([A-Za-z_]\w*))", value, word)


def share_documents(commands: list, documents: list[str]) -> list[list[str]]:
    """Which heredocs each command reads: its own, or those piped into it."""
    marks = [sum(w == "HERESTRING" or bool(re.match(r"<<(?!<)", w)) for w in words) for words, _ in commands]
    if sum(marks) != len(documents):
        return [documents for _ in commands]
    out: list[list[str]] = []
    left = list(documents)
    for (words, _), count in zip(commands, marks, strict=True):
        own, left = left[:count], left[count:]
        rest = unwrap(words)[1:]
        if not own and out and all(w.startswith("-") for w in rest) and not {"-c", "-e", "-m"} & set(rest):
            own = out[-1]
        out.append(own)
    return out


def edited_files(words: list[str]) -> list[str]:
    """The files of sed -i or perl -i, without the script itself."""
    files, script, skip = [], False, False
    for word in words:
        if skip:
            skip = False
        elif re.fullmatch(r"-[a-zA-Z0-9]*[ef]|--expression|--file", word):
            script = skip = True
        elif word.startswith(("--expression=", "--file=")):
            script = True
        elif word and not word.startswith("-"):
            files.append(word)
    return files if script else files[1:]


def restored(command: str, rest: list[str], long: set[str], cwd: Path) -> list[str]:
    """The paths that git checkout or git restore would overwrite."""
    if command == "restore" and ({"--staged"} & long or "-S" in rest) and "--worktree" not in long:
        return []
    if command not in {"checkout", "restore"}:
        return []
    if "--" in rest:
        return rest[rest.index("--") + 1 :]
    names, skip = [], False
    for word in rest:
        if skip:
            skip = False
        elif word in {"-s", "--source", "-b", "-B", "--orphan"}:
            skip = True
        elif not word.startswith("-"):
            names.append(word)
    if command == "restore":
        return names
    first = [n for n in names[:1] if n.startswith((".", ":")) or (cwd / n).exists()]
    return [*first, *names[1:]]


def path_like(value: str) -> bool:
    return 2 <= len(value) <= 300 and bool(PATH_LIKE.fullmatch(value))


def text_writes(body: str) -> list[str]:
    """Every path-like string in code that seems to write; for languages this file cannot read."""
    if not WRITE_WORDS.search(body):
        return []
    return [v for v in re.findall(r"[\"']([^\"'\n]{2,300})[\"']", body) if path_like(v)]


class PythonWrites(ast.NodeVisitor):
    """The paths that Python code writes, as far as they can be read from the code."""

    ON_PATH = {"write_text", "write_bytes", "touch", "mkdir", "unlink", "rmdir", "rename", "replace", "symlink_to", "hardlink_to"}
    FIRST = {"remove", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "truncate", "rmtree"}
    BOTH = {"rename", "renames", "replace", "move"}
    LAST = {"copy", "copy2", "copyfile", "copytree", "copymode", "link", "symlink"}

    def __init__(self, tree: ast.AST, arguments: list[str]) -> None:
        self.arguments, self.names, self.modules, self.imported = arguments, {}, {"os", "shutil"}, set()
        self.found: list[str] = []
        self.unsure = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign | ast.AnnAssign) and node.value:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        self.names.setdefault(target.id, []).append(node.value)
            elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                items = node.iter.elts if isinstance(node.iter, ast.List | ast.Tuple) else [node.iter]
                self.names.setdefault(node.target.id, []).extend(items)
            elif isinstance(node, ast.Import):
                self.modules |= {a.asname for a in node.names if a.name in {"os", "shutil"} and a.asname}
            elif isinstance(node, ast.ImportFrom) and node.module in {"os", "shutil"}:
                self.imported |= {a.asname or a.name for a in node.names}
        self.visit(tree)

    def values(self, node: ast.AST | None, depth: int = 0) -> list[str] | None:
        """What this expression can be, or None when the code does not say."""
        if depth > 6 or node is None:
            return None
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            each = [self.values(n, depth + 1) for n in self.names.get(node.id, [])]
            return [v for vs in each for v in vs] if each and None not in each else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div | ast.Add):
            left, right = self.values(node.left, depth + 1), self.values(node.right, depth + 1)
            mark = "/" if isinstance(node.op, ast.Div) else ""
            return [f"{a}{mark}{b}" for a in left for b in right] if left and right else None
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in {"Path", "PurePath", "join", "str", "abspath", "resolve", "expanduser"}:
                parts = node.args or ([node.func.value] if isinstance(node.func, ast.Attribute) else [])
                each = [self.values(a, depth + 1) for a in parts]
                if each and all(v and len(v) == 1 for v in each):
                    return ["/".join(v[0] for v in each)]
        if isinstance(node, ast.Subscript) and ast.unparse(node.value) in {"sys.argv", "argv"}:
            return [a for a in self.arguments if path_like(a)] or None
        return None

    def add(self, node: ast.AST | None) -> None:
        values = self.values(node)
        if values is None:
            self.unsure = True
        else:
            self.found += values

    def visit_Call(self, node: ast.Call) -> None:
        self.generic_visit(node)
        func, args = node.func, node.args
        name = getattr(func, "attr", getattr(func, "id", ""))
        owner = func.value if isinstance(func, ast.Attribute) else None
        module = isinstance(owner, ast.Name) and owner.id in self.modules
        if name == "open":
            plain = owner is None or (isinstance(owner, ast.Name) and owner.id in {"io", "codecs", "builtins"})
            place = 1 if plain else 0
            mode = next((k.value for k in node.keywords if k.arg == "mode"), args[place] if len(args) > place else None)
            if module or (mode and not (isinstance(mode, ast.Constant) and not set(str(mode.value)) & set("wax+"))):
                self.add(args[0] if (plain or module) and args else owner)
        elif module or (owner is None and name in self.imported):
            if name in self.FIRST | self.BOTH and args:
                self.add(args[0])
            if name in self.BOTH | self.LAST and len(args) > 1:
                self.add(args[1])
        elif owner is not None and name in self.ON_PATH and not (name == "replace" and len(args) != 1):
            self.add(owner)
            if name in {"rename", "replace"} and args:
                self.add(args[0])


def python_writes(body: str, arguments: list[str]) -> list[str]:
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError):
        return text_writes(body)
    code = PythonWrites(tree, arguments)
    if code.unsure:  # it writes somewhere the code does not say, so every path it names counts
        code.found += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and path_like(n.value)]
    return code.found


def dotnet_writes(words: list[str], cwd: Path) -> list[Path]:
    """The files that adding or removing a package or reference changes, in the old word order and the new one."""
    names = [w for w in words if not w.startswith("-")]
    if names[:1] in (["add"], ["remove"]):  # dotnet add [project] package <name>
        kind = next((w for w in names[1:3] if w in {"package", "reference"}), "")
        if not kind:
            return []
        place = "." if names[1] == kind else names[1]
    elif names[:1] in (["package"], ["reference"]) and names[1:2] and names[1] in {"add", "remove", "update"}:
        kind, place = names[0], "."
    else:
        return []
    for word, following in zip(words, [*words[1:], ""], strict=True):
        if word == "--project":
            place = following
        elif word.startswith("--project="):
            place = word.partition("=")[2]
    project = resolve(place, cwd)
    out = sorted(project.glob("*.*proj")) if project.is_dir() else [project]
    if kind == "package":  # with central versions, the version goes into the nearest of these files
        central = (folder / "Directory.Packages.props" for folder in [project, *project.parents])
        out += [path for path in central if path.is_file()][:1]
    return out


def has_in_place(words: list[str]) -> bool:
    return any(re.match(r"^(-[a-zA-Z]*i|--in-place)", w) for w in words)


def shell_text(head: str, words: list[str]) -> str:
    if head == "eval":
        return " ".join(words)
    for i, word in enumerate(words):
        if re.fullmatch(r"-[a-z]*c|-command|/c|/k", word.lower()):
            following = words[i + 1 :]
            return " ".join(following if head in {"cmd", "pwsh", "powershell"} else following[:1])
    return ""


def unwrap(words: list[str]) -> list[str]:
    words, wrapped = list(words), False
    while words:
        name = program(words[0])
        if re.match(r"^[A-Za-z_]\w*=", words[0]):
            words.pop(0)
        elif name in WRAPPERS:
            words.pop(0)
            wrapped = True
        elif name in {"uv", "pnpm", "npx"} and (inside := launched(name, words[1:])):
            words = inside
        elif wrapped and re.match(r"^(-|\d)", words[0]):
            words.pop(0)
        else:
            return words
    return words


def launched(name: str, words: list[str]) -> list[str]:
    """The command inside uv run, pnpm exec or npx; empty when there is none."""
    started, skip = name == "npx", False
    for i, word in enumerate(words):
        if skip:
            skip = False
        elif word in {"--project", "--directory", "--dir", "-C", "--with", "--python", "--group", "--extra", "--package", "--env-file"}:
            skip = True
        elif word.startswith("-"):
            continue
        elif started:
            return words[i:]
        elif word in {"run", "exec"}:
            started = True
        else:
            return []
    return []


def strip_documents(text: str) -> tuple[str, list[str]]:
    """Take out heredocs and PowerShell here-strings, which are data, not commands."""
    documents: list[str] = []

    def keep(found: re.Match) -> str:
        documents.append(found[2])
        return " HERESTRING "

    text = re.sub(r"@(['\"])\r?\n(.*?)\r?\n\1@", keep, text, flags=re.S)
    out, lines = [], text.split("\n")
    while lines:
        line = lines.pop(0)
        out.append(line)
        for tag in re.findall(r"(?<!<)<<-?\s*['\"\\]?(\w+)", line):
            body = []
            while lines and lines[0].strip() != tag:
                body.append(lines.pop(0))
            if lines:
                lines.pop(0)
            documents.append("\n".join(body))
    return "\n".join(out), documents


def split_commands(text: str) -> tuple[list[tuple[list[str], list[str]]], list[str]]:
    """Split shell text into (words, redirect targets), plus commands inside $( )."""
    commands: list[tuple[list[str], list[str]]] = []
    inner: list[str] = []
    words: list[str] = []
    targets: list[str] = []
    word: str | None = None
    redirect = False
    quote = ""
    i = 0

    def end_word() -> None:
        nonlocal word, redirect
        if word is not None:
            (targets if redirect else words).append(word)
            redirect = False
        word = None

    def end_command() -> None:
        nonlocal words, targets, redirect
        end_word()
        if words or targets:
            commands.append((words, targets))
        words, targets, redirect = [], [], False

    while i < len(text):
        c = text[i]
        if quote != "'" and (text.startswith("$(", i) or c == "`"):
            if c == "`":
                end = text.find("`", i + 1)
                if end < 0:
                    i += 1
                    continue
                inner.append(text[i + 1 : end])
            else:
                depth, end = 1, i + 2
                while end < len(text) and depth:
                    depth += {"(": 1, ")": -1}.get(text[end], 0)
                    end += 1
                end -= 1
                inner.append(text[i + 2 : end])
            word = (word or "") + "$()"
            i = end + 1
            continue
        if quote:
            if c == quote:
                quote = ""
            elif c == "\\" and quote == '"' and text[i + 1 : i + 2] in {'"', "\\", "$", "`"}:
                word = (word or "") + text[i + 1]
                i += 1
            else:
                word = (word or "") + c
        elif c in "'\"":
            quote = c
            word = word or ""
        elif c == "\\":
            if text[i + 1 : i + 2] == "\n":
                pass
            elif text[i + 1 : i + 2]:
                word = (word or "") + text[i + 1]
            i += 1
        elif c == "#" and word is None:
            while i + 1 < len(text) and text[i + 1] != "\n":
                i += 1
        elif c == ">":
            if word is not None and re.fullmatch(r"\d|\*", word):
                word = None
            end_word()
            while text[i + 1 : i + 2] in {">", "|"}:
                i += 1
            if text[i + 1 : i + 2] == "&":
                i += 2
                while i < len(text) and text[i] in "0123456789-":
                    i += 1
                continue
            redirect = True
        elif c in ";\n|(){}" or c == "&":
            if c == "&" and text[i + 1 : i + 2] == ">":
                i += 1
                continue
            if c in "{}" and word is not None:
                word += c
            else:
                end_command()
        elif c in " \t\r":
            end_word()
        else:
            word = (word or "") + c
        i += 1
    end_command()
    return commands, inner


def main() -> int:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    guard = Guard(data)
    if guard.idle:
        return 0
    cwd = Path(data.get("cwd") or common.ROOT)
    tool, values = data.get("tool_name", ""), data.get("tool_input", {})
    for key in ("file_path", "notebook_path"):
        if values.get(key):
            guard.check_write(values[key], cwd)
    if tool in {"Bash", "PowerShell"} and values.get("command"):
        text = values["command"]
        if tool == "PowerShell":
            text = re.sub(r"`\r?\n", " ", text).replace("\\", "/")
        guard.check_shell(text, cwd)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Blocked as reason:
        print(f"Factory guard: {reason}.", file=sys.stderr)
        sys.exit(2)
    except Exception as error:  # noqa: BLE001 - a broken guard must not let a write through
        print(f"Factory guard failed, so it blocks: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(2)
