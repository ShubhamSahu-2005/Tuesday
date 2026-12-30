# Setup

Sets up the factory's foundation for this project: factory/decisions.md, factory/project.md, factory/rules-stack.md, factory/rules-project.md, factory/feature-map.md, and CLAUDE.md at the root. Every agent reads these on every job, so a wrong line becomes a wrong rule everywhere. Correctness beats speed.

Write no application code. Create or change no config, dependency or CI file. Install nothing. Do not commit. Write no file until Phase 3.

If factory/project.md already exists, stop: the project is set up, and `/factory sync` brings it up to date.

## Theme

Ask this first, before you look at docs/, even in an empty repository: which theme should the dashboard use? Use AskUserQuestion; if it is unavailable, ask in plain text and wait. The tool adds a free-text answer to these four options by itself:
- Hero Squad: pixel heroes at mission control, above a planet
- Space Fleet: a star cruiser; modules are decks and jobs are sorties
- Neon Grid: a neon city; modules are districts and jobs are runs
- Plain: no theme, just the board

A typed idea becomes a new theme: see "New theme" at the end. Make it in Phase 5, not now.

## Phase 1: read and list (write nothing)

Read every file in docs/ in full. If docs/ is missing or empty, stop and tell the user to put the project's documents there: what it must do, and any technical design, API, database or scope document. If docs/decisions-log.md exists, read it first.

Precedence when documents disagree: decisions-log.md (if present), then the technical design, then the requirements, then the project plan and the scope. The scope wins only on what is in or out of scope. If the documents do not fit these kinds, ask the user for their order first. A conflict settled by this order is not a question: use the winning source and cite it. Import each logged decision into factory/decisions.md as a D-number, and do not ask about it again.

List for yourself everything the six files need that the documents do not settle:
- gaps: required below, stated nowhere
- conflicts the precedence order does not settle
- choices: anything still marked Proposed, Open or TBD in the winning source

Never fill any of these with a default or a guess.

## Phase 2: ask the user

Skip any round or question the documents already answer. Write that item from the document, with its citation, and do not ask about it.

Use the AskUserQuestion tool, 3 or 4 questions per round, and wait for the answers before the next round. If the tool is unavailable, ask in plain text, numbered.

Rounds, most blocking first:
1. Naming standard: tables, columns, API fields, code identifiers, files.
2. Domain states: for every entity with a status in the requirements, its states, stored values and allowed transitions.
3. Versions. Before asking, find each current stable release with the package registry's own command, such as `pip index versions <package>` or `npm view <package> version`, and offer it as the recommended option. Exact versions, no ranges.
4. Libraries: data access, migrations, job queue, test frameworks for each part, linters, formatters, type checkers, the browser tool for evidence and screenshots.
5. Gate tools: dependency vulnerability scan, secret scan, changed-line coverage threshold, layer import rules, API lint rules, API breaking-change check, generated API client drift check, and the test database.
6. Architecture and API: layers and the allowed direction of calls, module boundaries, error response format, pagination, versioning, ID format.
7. Patterns, one choice each: transactions, dependency injection, error handling, config, frontend data fetching, forms, frontend state, the single entry point for model calls, the single entry point for jobs.
8. Quality targets: turn every non-functional requirement into a number: response times, data volumes, job durations, AI timing and accuracy targets. Ask for any number the documents leave vague.
9. Jobs: retry limit, dead-letter handling, timeouts, outbox use, locking for jobs that write to the same record.
10. Commands, layout and git: check, test, evidence, run, eval, and one that lists dead code; top-level directories; base branch; branch and commit format.
11. Environments and secrets: environments, env var names, where secrets live. Never ask for or write a secret value.
12. Security and data: which fields are personal data; the permission and ownership check every endpoint must use; which actions must be audited; what may be logged; which fields may be sent to an AI provider; time zone handling; how test data is made.
13. Release: artifact registry, tag format, rollback method.
14. Areas that must always go to a human, and areas an agent may write but a named person must approve, beyond the standard list in Phase 3.
15. Starter rules: see "Starter rules" below.
16. Everything else, most blocking first.

Skip what this project does not have, such as job questions when nothing runs in the background.

Every question must include:
- its source: document and section, or "not in docs"
- 2 to 4 options, the recommended one first, marked (Recommended), with one line on why
- what it blocks, such as "blocks the first migration"

For a conflict, show both sources and what each says. Never choose yourself.

"Not decided yet" is a valid answer. Do not push the user; record it as deferred with what it blocks.

Do not hold back questions to save time. If a file below needs something the documents leave open, ask. Stop only when every item is answered or deferred.

### Starter rules
The folder `templates/rules-stack/` of this plugin holds starter rules: general.md, service.md, web.md and ai.md. Read those that fit the stack. Show the user the rules that fit and that no document already sets, and ask which to take. Each rule taken becomes part of one decision, which is its source. Take none without an answer.

### Stack starter
The folder `templates/stacks/` of this plugin holds one file for each stack with known pitfalls: dotnet.md for .NET and Blazor. Read the one that fits as soon as the stack is known: after Phase 1 if the documents name it, otherwise after round 4. If none fits, go on without one.
- "Ask": add its open questions to the rounds they belong to.
- "Rules to take": show them in one question, without those a document already settles. Each rule taken becomes a decision, with the starter's reason. Take none without an answer.
- "Settings", "Job 0" and "Readiness": use them in Phases 3, 5 and 6, but only the parts that follow from a rule taken or an answer given.

## Phase 3: write the files

Every line must cite a source: a document section (`<!-- Requirements 3.2 -->`) or a decision number (`<!-- D-04 -->`). No source, no line. One fact per line, short.

### factory/decisions.md
Every decision from decisions-log.md and from Phase 2, numbered and dated:
`D-01 (<date>): <decision>. Why: <reason>. Affects: <areas>.`
`D-09 (<date>): DEFERRED <item>. Blocks: <what>.`

### factory/project.md: facts only, no advice
- `# Project`: name and one-line purpose.
- `## Stack`: every layer with its exact version; the database, its version and extensions.
- `## Schema source`: the database design document until the first migration exists; from then on, the migrations.
- `## API source`: the API design until the first API description file is generated from code; from then on, that file, checked for breaking changes.
- `## Architecture`: layers, allowed call direction, modules and boundaries.
- `## Patterns`: one line per pattern from round 7. No new pattern without a new decision.
- `## API conventions`: naming, error format, pagination, versioning, IDs, long-running operations, idempotency.
- `## Quality targets`: the numbers from round 8, and the coverage threshold.
- `## Commands`:
  - check: list each step it must run: format, lint, types, import rules, API lint, breaking-change check, client drift check, vulnerability scan, secret scan, tests against the real test database, changed-line coverage. It exits non-zero on any failure.
  - test, evidence, run, eval, dead code. eval compares with a saved baseline and fails on regression; "none" if there are no AI features.
  - Mark anything not yet built "(create in job 0)".
- `## Layout`: top-level directories and what belongs in each. Under it, `- Example files for the builder: none yet`.
- `## Git`: base branch, branch and commit format. A factory job's branch is always `job/<number>-<short-name>`, squash-merged.
- `## Testing`: frameworks, where tests live, the test database, how test data is made.
- `## Environments and secrets`: environment names, env var names, secret store.
- `## Security and data`: answers from round 12, one line each.
- `## Release and rollback`: registry, tag format, rollback method. Migrations may only add; removing or renaming is a separate later job.
- `## Forbidden paths`: factory/, .claude/, CLAUDE.md, linter and CI config, migrations not named in a spec, dependency files unless the spec says so.
- `## Admission refusals`: two lists, with these headings.
  - "Always done by a human:" payments, migrations that drop or rename columns, changes to factory/ or .claude/, major-version dependency upgrades, production and secrets, plus the areas from round 14.
  - "Agents may write these, but a named person approves the spec and the pull request before merging:" the areas from round 14. Ask at least about auth and permissions; with no answer, they stay in the first list.
- `## Scope`: phase headings with a pointer to the scope document; out of scope as short bullets.
- `## OPEN`: deferred decisions only, each with what it blocks.
- `## Factory settings`: the block that the scripts and the dashboard read. Its form is in references/settings.md. It repeats the rules above in a form a script can use; when they differ, the rules above win.

### factory/rules-stack.md: how code in this stack must be written
For each rule, first ask: could a linter, type checker or test enforce it? If yes, leave it out and add it to "Enforce in config" in the report. Only rules that need judgement go here. At most 40 rules.
- Format: `- <instruction>. Why: <a few words>.`
- Groups: Structure, Errors, Data access, API, Jobs, AI/LLM calls, Security, Testing, Frontend. Skip a group nothing applies to.
- Data access must cover: migrations only add, query count per request, indexes for foreign keys and filtered columns.
- Jobs must cover: safe to run twice, retry limit, dead-letter queue, enqueue only after commit, timeouts, locking.
- Frontend: only rules about behaviour, such as every data screen having loading, empty and error states. Visual design lives in factory/design.md, which `/factory design` creates later. Say so in one line.

### factory/rules-project.md: this application's domain, nothing about the stack
- `## Glossary`: each domain term and the exact name to use in code.
- `## State machines`: per entity: states, stored values, allowed transitions, what triggers each, source.
- `## Invariants`: business rules that must always hold, each with its source, marked [test] or [property test].

### factory/feature-map.md: the app from the user's point of view
One line per feature, grouped by phase:
`F-01 | <feature> | <roles> | <requirement reference> | <API endpoints from the design, or none> | entry point: TBD | proof: <what evidence would show it works>`
Entry points stay TBD until the feature is built.

### CLAUDE.md (repository root)
At most 10 lines: what the project is, that factory/project.md, factory/rules-stack.md and factory/rules-project.md must be read before any change, and that a missing rule is asked about, never guessed. If CLAUDE.md already exists, add these lines and change nothing else.

## Phase 4: check your own work before showing it

- Every line in the factory files cites a source that exists.
- No version, port, command or tool appears that is not in the documents or a decision.
- No secret values anywhere.
- No conflict was resolved except by the precedence order or a decision number.
- Each file is as short as its content allows; CLAUDE.md is at most 10 lines, not counting what was there before.

Fix anything that fails, then list what you fixed.

## Phase 5: templates

1. For a typed theme idea, first make the theme: see "New theme".
2. Run `scaffold.py start --theme <id>`. It copies the board, backlog, readiness list, dashboard, themes and factory/.gitignore into factory/, and leaves a file that is already there as it is. It checks the settings block and names what is wrong.
3. Put the project's own checks in factory/readiness.md: one item for each check step, and one for each thing the first job needs, each with its proof. Add the stack starter's readiness items. Leave every item unticked; only a human ticks one.
4. Run `factory.py status`. It must print the readiness list.

## Phase 6: report

Show the user the six files, then list:
1. Deferred items and what each blocks
2. Enforce in config: rules for linters, type checkers or tests
3. Anything in the documents you left out, and why
4. The job 0 list: what must be built by hand before the factory runs its first job, with the stack starter's items. For a file to copy from this plugin, give its full path
5. Inputs for the design step: any visual, brand, accessibility or screen-size requirement in the documents, with citations
6. Superseded sections: every document section that a higher-precedence source now overrides, so the documents can be updated
7. How to see the dashboard: `python -m http.server 8765 --bind 127.0.0.1 --directory factory`, then http://localhost:8765/dashboard.html
8. What comes next: read and commit the files, `/factory design` if there are screens, then job 0

## New theme

A theme only renames and redraws. It is one JSON file with no code.
1. Look at `templates/themes/space-fleet.json` of this plugin for the form. It is long; read the first 200 lines and the last 35.
2. Everything in it must be original. If the user's idea is an existing comic, film, game or book, or a character from one, say so, and offer an original take on the same mood. Use no name, costume, emblem, catchphrase or colour scheme that points to one.
3. Write it to `factory/jobs/_drafts/<id>.json`. It needs every role, state, word and colour that the example has.
4. Run `scaffold.py check-theme <file>` and fix what it prints. It checks the roles, states and labels, the contrast, the body font, that motion is kept apart so reduced motion works, and a list of known names. It cannot see a resemblance: compare each drawing and name yourself, and tell the user what each is based on.
5. Show the user the names and descriptions, and ask with AskUserQuestion whether to save it. Only then run `scaffold.py add-theme <file>`, after `scaffold.py start`.
6. If a check cannot pass, say why and offer the four built-in themes.
