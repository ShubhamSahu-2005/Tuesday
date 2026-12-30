# Tuesday

A software factory for Claude Code. You ask for one feature or report one bug; agents write a spec with failing tests, build it, prove it and review it. You approve the result, and it becomes a squash-merged pull request.

**Version 0.1.0, an early release.** Expect rough edges, and try it first on a repository where a mistake is cheap.

## What it does

- `/factory <feature>` or `/factory bug <text>` runs one job from request to pull request: brief, code patterns, spec and failing tests, build, check command, evidence, two reviews and a decision.
- Ten agents each do one step and may write only their own files. The agents that build do not judge their own work.
- Your own check command is the gate. A script runs it, not a model.
- Jobs wait for you at fixed points: to approve the spec, when something is unclear, and before every merge.
- `/tuesday:brief <message>` turns a rambling message into a precise request in your project's terms.
- A local dashboard shows the board, the agents and their chat, in one of four themes or your own.

## Before you start

Your project can use any stack. Python is needed only to run the factory, and the check, test and format commands are your own. For .NET and Blazor, setup also asks about the known pitfalls and adds them to job 0 and the readiness list.

| You need | Notes |
|---|---|
| Claude Code | tested with 2.1.358 |
| Python 3.12 or later, as the command `python` | no packages. Check with `python --version`. If your system only has `python3`, add a `python` alias that is on the PATH: the guard hook cannot start without it |
| git, with a remote named `origin` | |
| GitHub CLI (`gh`), logged in | optional. Without it, you open and merge the pull request in the browser |
| Documents in `docs/` | what the product must do, and any design, API or scope document. Setup reads them and asks about the rest |

Tested on Windows 11 only. macOS and Linux should work, but nobody has tried them yet.

## Install

In Claude Code:

```
/plugin marketplace add ShubhamSahu-2005/Tuesday
/plugin install tuesday@tuesday
```

To try it from a folder on your machine: `claude --plugin-dir <path to this folder>`.

If another plugin or your own project also has a `/factory` command, type `/tuesday:factory`. Always type `/tuesday:brief` in full, because Claude Code answers a plain `/brief` itself. Do not use this plugin in a repository that already has its own copy of the factory in `.claude/`; both guards would run.

Claude Code asks before an agent reads a file outside your project, and the plugin's own instructions are outside it. The skills already have that permission; for the agents, answer the prompt, or add this rule to `.claude/settings.json`:

```json
{ "permissions": { "allow": ["Read(~/.claude/plugins/cache/tuesday/**)"] } }
```

## Start a project

Do these in order.

1. **Setup:** `/factory setup` asks for a theme, reads `docs/`, asks about everything the documents leave open, and writes `factory/` and a short `CLAUDE.md`. It ends by copying the board, backlog, readiness list, dashboard and themes into `factory/`. Read the files and commit them.
2. **Design:** `/factory design` settles the visual design in `factory/design.md`. Skip it if there are no screens.
3. **Job 0:** the groundwork the factory needs and cannot do itself: the skeleton, the check command with every step switched on, the test setup, sign-in and one small example feature. Setup's report lists it. Do it yourself or with Claude Code in a normal session.
4. **Readiness:** go through `factory/readiness.md`, run each proof, and tick what is true. No job starts while an item is open. `/factory selftest` proves the guards, and plants mistakes in a clone of your repository to see your check command catch them.
5. **First job:** `/factory <a small feature>`. The first five jobs always stop for you, whatever the agents decide.

When the documents change later, `/factory sync` brings the factory files up to date.

## Commands

| Type | To |
|---|---|
| `/factory setup`, `design`, `sync` | set up, design, or update the factory files |
| `/factory <feature>`, `/factory bug <text>` | start a job |
| `/factory next`, `/factory backlog` | take the next backlog item, or split the requirements into items |
| `/factory go <id>` | approve a spec |
| `/factory approve <id>`, `rework <id> <note>`, `reject <id>` | decide on a finished job |
| `/factory status` | see what waits for you |
| `/factory selftest` | test the factory |
| `/tuesday:brief <message>` | turn a message into a brief, without starting a job |

## What it does on your machine

- **It runs commands.** The agents and scripts run your project's check, test and format commands, and git: they create branches, commit, and push job branches to `origin`. Claude Code's own permission prompts still apply.
- **It merges only after you type `/factory approve <id>`.** With `gh` logged in, it then squash-merges the pull request.
- **It blocks force-push and pushes to the base branch** (`main`, or the one you set) while a job is open. The guard hook also keeps agents out of the paths your `factory/project.md` forbids. With no job open, the guard steps aside. It is a safety net against mistakes, not a security boundary, so protect the branch on GitHub too.
- **It never deploys.**
- **Its hooks run in every project where the plugin is on.** Without a `factory/` folder they do nothing.
- **It costs tokens.** One job starts at least six agents, and more when a review asks for changes.

## Models

Each agent's file in `agents/` names a model and an effort. They are defaults. If your plan does not offer a model, change the `model:` line, in a fork of this repository, since an update replaces an installed copy.

| Agent | Model | Effort |
|---|---|---|
| builder | claude-opus-5-6 | high |
| architect | claude-opus-5-5 | xhigh |
| approver, spec-writer | claude-opus-5-5 | high |
| code-reviewer, module-context | claude-sonnet-5-6 | high |
| security-reviewer | claude-sonnet-5-5 | high |
| backlog-writer, note-writer | claude-sonnet-5-5 | medium |
| gardener | claude-haiku-5-5 | high |

## Dashboard and themes

```
python -m http.server 8765 --bind 127.0.0.1 --directory factory
```

Then open http://localhost:8765/dashboard.html. The page only reads files; it changes nothing.

| Theme | Looks like |
|---|---|
| Hero Squad | pixel heroes at mission control, above a planet that fills with buildings |
| Space Fleet | a star cruiser; modules are decks, jobs are sorties, the gate is the deflector array |
| Neon Grid | a neon city; modules are districts, jobs are runs, the gate is a firewall |
| Plain | no theme, just the board |

All characters were drawn for this plugin. Switch themes at the top of the page; your browser remembers the choice. The project's default, which also names the agents in the chat, is `"theme"` in the settings block of `factory/project.md`.

To make your own, type an idea when setup asks for the theme. A theme is one JSON file that renames and redraws. It cannot hide a job that needs you, and it is saved only after a check of its roles, states, contrast and fonts.

## Licence

MIT, see [LICENSE](LICENSE).
