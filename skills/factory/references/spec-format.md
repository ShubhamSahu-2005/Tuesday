# Form of spec.md

`factory.py spec-check` reads this form, so keep the headings and labels as they are.

```markdown
VERDICT: READY

# <title>

## Goal
Who can do what after this job, in one or two sentences.

## Out of scope
- What someone might expect here but will not get.

## Acceptance criteria

### C1: <short name>
GIVEN <a state with concrete values>
WHEN <one action>
THEN <a result with concrete values>
Tests: `<path in the repository>`
Evidence: response
Size: about 120 lines

### C2: <short name>
...

## States
Only if the job changes the status of an entity: a mermaid state diagram, and the transitions that are refused.

## Files
- `<path>`: new or changed, and why

## API changes
For each: method, path, request, response, error codes. Or "None".
For each call whose change breaks its callers, also a line of its own: `- Breaking: <METHOD> <path>`. Without it the gate fails.

## New terms
Only if there are any: the term, its name in code, its meaning.
```

- The first line is `VERDICT: READY` or `VERDICT: BLOCKED`. After BLOCKED, `## Why` gives the reason, with both sides of a conflict.
- Three to seven criteria, numbered C1, C2 and so on.
- `Tests:` lists the criterion's own files, in backticks. A file belongs to one criterion. Each is saved in the job folder as `tests/<path in the repository>`, and is listed under Files.
- `Evidence:` starts with one of these:
  - `test output`: the script keeps the output of the criterion's test.
  - `response`: the test saves the API response in the FACTORY_EVIDENCE_DIR folder as `<number>-<name>.json`.
  - `screenshot`: the browser test saves it there as `<number>-<name>.png`.
- `Size:` is your estimate of the changed lines of code for this criterion, not counting tests or files that a command writes. Over 300, split the criterion or ask the user. If the user allows it, write `Size: about 450 lines, allowed by the user`.
- Paths under Files may use `*` and `**`, but a dependency file or a migration is named in full.
