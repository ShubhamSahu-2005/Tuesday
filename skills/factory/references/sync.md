# Sync

Brings the factory files in line with the updated documents in docs/.

The six factory files (factory/decisions.md, project.md, rules-stack.md, rules-project.md, feature-map.md, and CLAUDE.md) were written from an earlier version of the documents. Find every place they now disagree, and fix the factory files with as few changes as possible. Every agent reads these files on every job, so correctness beats speed.

Write no application code. Do not change docs/, config, dependency or CI files. Do not commit. Change no file until Phase 4.

If factory/project.md does not exist, tell the user to run `/factory setup` first, and stop. If `factory.py status` shows a job between intake and approver, stop too: the rules must not change under a running job.

## Phase 1: read (write nothing)

Read every file in docs/ in full, and note each document's version and date. Read all six factory files in full.

## Phase 2: list every difference

First ask the user, in one question, what they know has changed: for example a service, a tool, a way to sign in, or a new document. Search every factory file for each thing they name, also for what depends on it.

Sort each difference into one of these:
- CITATION: a factory line cites a section that moved, was renumbered or no longer exists, but the fact is unchanged. Fix the citation only.
- ALIGNED: the documents now state what a decision already says. Add the document citation next to the decision's; no question.
- DOC UPDATED: the documents changed and a factory line no longer matches. Propose the new line.
- CONFLICT: a factory line and the documents disagree, and it is not clear which is newer or intended. Ask.
- NEW: requirements, features, endpoints, states or rules in the documents that the factory files do not have yet.
- CLOSED: a DEFERRED or OPEN item the documents now settle.

If something was removed or replaced, find every line and decision that depends on it and ask what replaces each.

## Phase 3: ask the user

Use the AskUserQuestion tool, 3 or 4 questions per round, and wait for the answers. If the tool is unavailable, ask in plain text, numbered.

Ask only about CONFLICT items and choices the documents leave open. For each:
- show the factory line and the document text, with their sources and dates
- give 2 to 4 options, the recommended one first and marked (Recommended)
- say what it affects

"Not decided yet" is a valid answer; record it as deferred with what it blocks.

## Phase 4: apply the changes

- Change only the affected lines. Do not rewrite, reorder or reformat anything else.
- Never delete or renumber a decision. Mark an outdated one "SUPERSEDED by D-<n> (<date>)" and add the new decision at the end with the next free number.
- Every new or changed line cites a source: a document section or a decision number. No source, no line.
- Add NEW items to the right file: features to feature-map.md, states and invariants to rules-project.md, facts to project.md, open items to OPEN.
- When a rule in project.md changes, change "Factory settings" with it. Then run `scaffold.py check-settings`.

## Phase 5: check your own work

- Every citation points to a section that exists in the current documents.
- No line still mentions something that was removed, unless a decision says why.
- No decision was deleted or renumbered.
- No secret values anywhere.
- Lines you did not mean to change are unchanged.

Fix anything that fails, then list what you fixed.

## Phase 6: report

Show the user:
1. Every change: file, before, after, and the reason
2. Decisions added, and decisions marked SUPERSEDED
3. Items closed, and items still OPEN or DEFERRED with what they block
4. Places where the documents still disagree with each other, so the user can fix them
5. Changes to the job 0 list caused by this sync
