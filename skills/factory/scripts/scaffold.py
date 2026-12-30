"""Puts the factory's templates into a project, and checks its settings and themes.

Commands: start --theme <id>, refresh, check-settings, check-theme <file>, add-theme <file>, themes.
start never replaces a file that is already there. refresh replaces only the dashboard and the
built-in themes. Exit codes: 0 done or passed, 1 failed or refused.
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402
import factory  # noqa: E402
from common import FactoryError, read, write  # noqa: E402

TEMPLATES = common.PLUGIN / "templates"
THEMES = common.FACTORY / "themes"
BUILT_IN = ("hero-squad", "space-fleet", "neon-grid", "plain")
ROLES = ("you", "control", *common.AGENT_FILES, "gate", "evidence")
STATES = (*common.STAGES, "reverted", "reworked")
SCENE = ("flare", "merged", "reverted", "active")
WORDS = (
    "project", "module", "modules", "job", "jobs", "title", "chat", "notReady", "stations", "health", "called", "waiting",
    "clear", "merged", "revertedOne", "revertedMany", "active", "between", "view", "strength", "specReady",
)  # fmt: skip
# Text colour, the backgrounds it is used on, and the lowest contrast (WCAG AA; 3 for lines and large marks).
ON_PANELS = ("space", "panel", "raised", "calling", "call", "active", "alarm", "alarm2", "deep", "feed")
PAIRS = [
    ("text", (*ON_PANELS, "hover", "ground", "region"), 4.5), ("soft", ON_PANELS, 4.5),
    ("regiontext", ("ground", "region"), 4.5), ("wait", ("panel", "calling", "call", "space"), 4.5),
    ("good", ("panel", "calling", "space"), 4.5), ("bad", ("panel", "alarm", "alarm2", "space"), 4.5), ("info", ("panel", "space"), 4.5),
    ("print", ("paper", "accent", "accent2"), 4.5), ("printsoft", ("paper",), 4.5), ("notetext", ("note",), 4.5),
    ("bartext", ("bar1", "bar2", "bar3"), 4.5), ("focus", ("space", "panel", "raised", "deep", "feed"), 3),
]  # fmt: skip
COLOURS = {
    *(p[0] for p in PAIRS), *(b for p in PAIRS for b in p[1]), "line", "gold", "silver", "bronze", "none", "groundline",
    "ink", "feeddot", "commsline",
}  # fmt: skip
OWN_PLACES = re.compile(r"\.stage\b|\.set-[\w-]+|#planet\b|\.region\b|\.land\b")
NOT_IN_CSS = re.compile(r"url\(|@import|@media|expression|<|\\|display\s*:\s*none|visibility|position\s*:\s*fixed|font-size|content\s*:\s*[\"'][^\"']", re.I)
# Not complete, and never proof of originality; it only catches the obvious.
KNOWN = re.compile(
    r"\b(avengers|marvel|spider-?man|iron ?man|captain america|black (widow|panther)|hawkeye|groot|loki|thor|hulk|nick fury|ant-?man|heimdall|jarvis|"
    r"batman|superman|wonder woman|joker|gotham|justice league|x-?men|wolverine|deadpool|star ?wars|jedi|sith|skywalker|vader|yoda|death star|lightsaber|"
    r"star ?trek|starfleet|enterprise-d|spock|picard|klingon|tardis|doctor who|dalek|mario|luigi|zelda|pok[eé]mon|pikachu|sonic the hedgehog|minecraft|"
    r"halo|master chief|mass effect|normandy|night city|netrunner|arasaka|johnny silverhand|blade ?runner|replicant|tyrell|matrix|neo and trinity|"
    r"hogwarts|harry potter|dumbledore|gandalf|frodo|mordor|hobbit|naruto|goku|gundam|transformers|optimus|ninja turtles|ghostbusters|disney|pixar|shrek)\b", re.I)  # fmt: skip


def light(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def mix(one: str, other: str, share: float) -> str:
    return "#" + "".join(f"{round(int(one[i : i + 2], 16) * share + int(other[i : i + 2], 16) * (1 - share)):02x}" for i in (1, 3, 5))


def is_colour(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value))


def drawing_problems(name: str, drawing) -> list[str]:
    try:
        width, height = drawing["size"]
        pixels = drawing["pixels"]
        if not (8 <= width <= 64 and 8 <= height <= 64 and pixels):
            return [f"{name}: the size must be 8 to 64 each way, with something drawn"]
        for x, y, w, h, colour in pixels:
            if min(w, h) <= 0 or x < -2 or y < -2 or x + w > width + 2 or y + h > height + 2:
                return [f"{name}: {[x, y, w, h]} is outside the drawing"]
            if not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", colour):
                return [f"{name}: {colour!r} is not a colour"]
        if "face" in drawing and (len(drawing["face"]) != 4 or not all(isinstance(n, int) for n in drawing["face"])):
            return [f"{name}: face must be [x, y, width, height]"]
    except (KeyError, TypeError, ValueError):
        return [f"{name}: a drawing needs a size [width, height] and pixels [[x, y, width, height, colour], ...]"]
    return []


def css_problems(name: str, css: str) -> list[str]:
    """A theme may only style its own scenery, and may not hide anything."""
    out, depth = [], 0
    if found := NOT_IN_CSS.search(css):
        out.append(f"{name}: {found[0]!r} is not allowed")
    for mark in re.findall(r"[{}]", css):
        depth += 1 if mark == "{" else -1
        if depth < 0:
            break
    if depth:
        return [*out, f"{name}: the braces do not match"]
    plain = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    plain = re.sub(r"@keyframes\s+[\w-]+\s*\{(?:[^{}]*\{[^{}]*\})*\s*\}", "", plain)
    if "@" in plain:
        out.append(f"{name}: only @keyframes is allowed")
    for chosen in re.findall(r"([^{}]+)\{", plain):
        out += [f"{name}: {one.strip()!r} is not the theme's scenery" for one in chosen.split(",") if not OWN_PLACES.match(one.strip())]
    return out


def theme_problems(theme: dict) -> list[str]:
    out = [f"{key} is missing" for key in ("id", "name", "description", "scheme", "fonts", "colours", "words", "roles", "states", "scene", "original") if not theme.get(key)]
    if out:
        return out
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(theme["id"])):
        out.append("id must be lower-case words with dashes")
    if theme["scheme"] not in {"dark", "light"}:
        out.append("scheme must be dark or light")
    colours, roles = theme["colours"], theme["roles"]
    out += [f"colour {c}: needs a value such as #1a2b3c" for c in sorted(COLOURS) if not is_colour(colours.get(c))]
    for role in ROLES:
        look = roles.get(role) or {}
        out += [f"role {role}: {key} is missing" for key in ("name", "short", "description", "colour", "sprite") if not look.get(key)]
        if look.get("sprite"):
            out += drawing_problems(f"role {role}", look["sprite"])
        if look.get("colour") and not is_colour(look["colour"]):
            out.append(f"role {role}: colour needs a value such as #1a2b3c")
    out += [f"unknown role {r}" for r in roles if r not in ROLES]
    names = [str(look.get("name")) for look in roles.values()]
    out += [f"two roles are called {n}" for n in sorted({n for n in names if names.count(n) > 1})]
    for state in STATES:
        if not all(str((theme["states"].get(state) or {}).get(key, "")).strip() for key in ("icon", "label")):
            out.append(f"state {state}: needs an icon and a label")
    labels = [str(look.get("label")) for look in theme["states"].values()]
    out += [f"two states have the label {x}" for x in sorted({x for x in labels if labels.count(x) > 1})]
    for part in SCENE:
        out += drawing_problems(f"scene {part}", theme["scene"].get(part))
    out += [f"word {w} is missing" for w in WORDS if not theme["words"].get(w)]
    fonts = theme["fonts"]
    body = str(fonts.get("body", ""))
    if not re.search(r"\bsans-serif$", body) or re.search(r"monospace|cursive|fantasy|pixel|impact", body, re.I):
        out.append("the body font must be a plain font stack that ends in sans-serif")
    out += [f"font {k}: needs a value without ; {{ }} or url" for k in ("body", "heading", "display") if not re.fullmatch(r"[\w\s,\"'-]+", str(fonts.get(k, "")))]
    if backdrop := theme.get("backdrop"):
        if NOT_IN_CSS.search(backdrop) or re.search(r"[;{}]", backdrop) or "gradient(" not in backdrop:
            out.append("backdrop may hold only gradients")
    css, motion = theme.get("css", ""), theme.get("motion", "")
    out += css_problems("css", css) + css_problems("motion", motion)
    if re.search(r"animation|transition|@keyframes", css, re.I):
        out.append("css: movement belongs in motion, so that reduced motion can switch it off")
    if re.search(r"opacity\s*:\s*0(\.0+)?\s*[;}]", css):
        out.append("css: hides something with opacity 0")
    words = " ".join([theme["name"], theme["description"], *theme["words"].values(), *(f"{r.get('name')} {r.get('short')} {r.get('description')}" for r in roles.values())])
    if found := KNOWN.search(words):
        out.append(f"{found[0]!r} is a known name; a theme must be original")
    return out or contrast_problems(colours, roles)


def contrast_problems(colours: dict, roles: dict) -> list[str]:
    out = []

    def need(name: str, front: str, place: str, back: str, least: float) -> None:
        if (found := contrast(front, back)) < least:
            out.append(f"contrast of {name} on {place} is {found:.2f}, below {least}")

    for front, backs, least in PAIRS:
        for back in backs:
            need(front, colours[front], back, colours[back], least)
    for role, look in roles.items():
        for back in ("deep", "feed"):
            need(f"role {role}", look["colour"], back, colours[back], 4.5)
        for front in ("print", "printsoft"):
            need(front, colours[front], f"the message of {role}", mix(look["colour"], colours["paper"], 0.16), 4.5)
    return out


def load_theme(path: Path) -> dict:
    try:
        theme = json.loads(read(path))
    except (OSError, ValueError) as error:
        raise FactoryError(f"{path} cannot be read: {error}") from error
    if not isinstance(theme, dict):
        raise FactoryError(f"{path} does not hold a theme")
    return theme


def write_index() -> list[dict]:
    """The dashboard cannot list a folder, so this file names the themes: the built-in ones first."""
    files = (p for p in sorted(THEMES.glob("*.json")) if p.name != "index.json")
    found = {t["id"]: t for t in map(load_theme, files)}
    order = [*(i for i in BUILT_IN if i in found), *sorted(i for i in found if i not in BUILT_IN)]
    listed = [{"id": i, "name": found[i]["name"]} for i in order]
    write(THEMES / "index.json", json.dumps(listed, indent=2) + "\n")
    return listed


def settings_problems(config: dict) -> list[str]:
    out = [f"{key} is missing" for key in (
        "name", "base_branch", "regions", "commands", "quick_checks", "test_files", "time_limits_seconds", "enforced_checks", "flaky_markers",
        "job_writes", "forbidden", "forbidden_unless_in_spec", "dependency_paths", "api_paths", "eval_paths", "risky_paths", "selftest",
    ) if key not in config]  # fmt: skip
    if out:
        return out
    commands = config["commands"]
    out += [f"commands.{key} is missing; write null if there is none" for key in ("check", "evidence", "eval", "test_one", "format_test", "check_tests", "dead_code") if key not in commands]
    if not commands.get("check"):
        out.append("commands.check needs a command")
    for key, mark in (("test_one", "{path}"), ("format_test", "{file}")):
        pairs = commands.get(key) or []
        if not pairs or not all(isinstance(p, list) and len(p) == 2 and mark in p[1] for p in pairs):
            out.append(f"commands.{key} needs pairs of a path pattern and a command with {mark}")
    if config["eval_paths"] and not commands.get("eval"):
        out.append("eval_paths are set, but commands.eval is not")
    if not config["regions"] or not all(isinstance(r, dict) and r.get("id") and r.get("name") for r in config["regions"]):
        out.append("regions needs an id and a name for each module")
    limits = config["time_limits_seconds"]
    out += [f"time_limits_seconds.{key} is missing" for key in ("gate", "evidence") if not limits.get(key)]
    out += [f"enforced_checks.{key} is missing" for key in ("file", "pattern") if not config["enforced_checks"].get(key)]
    out += [f"selftest.{key} is missing" for key in ("setup", "failed_steps", "breaks") if key not in config["selftest"]]
    if not common.glob_match("factory/project.md", config["forbidden"]):
        out.append("forbidden must cover factory/")
    if not common.glob_match("factory/jobs/x/request.md", config["job_writes"]):
        out.append("job_writes must cover factory/jobs/")
    return out


def check_settings(_: argparse.Namespace) -> int:
    try:
        problems = settings_problems(common.project())
    except ValueError as error:
        problems = [f"the block is not valid JSON: {error}"]
    print("\n".join(f"- {p}" for p in problems) or "The factory settings are complete.")
    return 1 if problems else 0


def set_theme(chosen: str) -> None:
    path = common.FACTORY / "project.md"
    text = read(path)
    if json.loads(re.search(r"```json factory\n(.*?)\n```", text, re.S)[1]).get("theme") == chosen:
        return
    head, block = text.split("```json factory\n", 1)
    inside, rest = block.split("\n```", 1)
    if re.search(r'"theme"\s*:\s*"[^"]*"', inside):
        inside = re.sub(r'"theme"\s*:\s*"[^"]*"', f'"theme": "{chosen}"', inside, count=1)
    else:
        inside = inside.replace("{", f'{{\n  "theme": "{chosen}",', 1)
    json.loads(inside)
    write(path, f"{head}```json factory\n{inside}\n```{rest}")


def copy(name: str, target: str, *, replace: bool = False) -> None:
    path = common.FACTORY / target
    if path.exists() and not replace:
        print(f"kept    factory/{target}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATES / name, path)
    print(f"written factory/{target}")


def start(args: argparse.Namespace) -> int:
    if not (common.FACTORY / "project.md").exists():
        raise FactoryError("factory/project.md does not exist yet; /factory setup writes it first")
    if check_settings(args):
        return 1
    new_board = not common.BOARD.exists()
    for name, target in (("gitignore", ".gitignore"), ("board.json", "board.json"), ("backlog.md", "backlog.md"),
                         ("readiness.md", "readiness.md"), ("dashboard.html", "dashboard.html")):  # fmt: skip
        copy(name, target)
    for theme in BUILT_IN:
        copy(f"themes/{theme}.json", f"themes/{theme}.json")
    known = [t["id"] for t in write_index()]
    if args.theme not in known:
        if new_board:
            factory.save(common.load_board())
        raise FactoryError(f"the files are in place, but there is no theme {args.theme}; use one of {', '.join(known)}, or add-theme first")
    set_theme(args.theme)
    if new_board:
        factory.save(common.load_board())  # the board also names the agents' models
    print(f"theme   {args.theme}")
    return 0


def refresh(_: argparse.Namespace) -> int:
    copy("dashboard.html", "dashboard.html", replace=True)
    for theme in BUILT_IN:
        copy(f"themes/{theme}.json", f"themes/{theme}.json", replace=True)
    write_index()
    return 0


def check_theme(args: argparse.Namespace) -> int:
    problems = theme_problems(load_theme(Path(args.file)))
    print("\n".join(f"- {p}" for p in problems) or "The theme passes. Compare its names and drawings with known characters yourself; no script can.")
    return 1 if problems else 0


def add_theme(args: argparse.Namespace) -> int:
    if check_theme(args):
        return 1
    theme = load_theme(Path(args.file))
    if theme["id"] in {*BUILT_IN, "index"}:
        raise FactoryError(f"{theme['id']} is taken by a built-in file; choose another id")
    THEMES.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.file, THEMES / f"{theme['id']}.json")
    write_index()
    set_theme(theme["id"])
    print(f"written factory/themes/{theme['id']}.json, and chosen in factory/project.md")
    return 0


def themes(_: argparse.Namespace) -> int:
    for theme in write_index():
        print(f"{theme['id']}: {theme['name']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="scaffold.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, action in (("start", start), ("refresh", refresh), ("check-settings", check_settings), ("themes", themes)):
        commands.add_parser(name).set_defaults(action=action)
    commands.choices["start"].add_argument("--theme", default="hero-squad")
    for name, action in (("check-theme", check_theme), ("add-theme", add_theme)):
        sub = commands.add_parser(name)
        sub.set_defaults(action=action)
        sub.add_argument("file")
    args = parser.parse_args()
    if args.command != "check-theme" and not common.FACTORY.is_dir():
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
