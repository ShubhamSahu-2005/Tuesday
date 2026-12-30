# Build, prove and judge

Repeat until the job is at needs-human or ready.

## Builder
1. First time: start the agent `tuesday:builder` with the description `builder-<id>`; if the Agent tool has a name field, set it to `builder-<id>`. Then `factory.py builder <id> <agent id from the result>`.
2. After that, run `factory.py builder <id>` each time, just before you send the message:
   - `RESUME <agent id>`: send it to that agent with SendMessage. If it cannot be reached, treat it as NEW.
   - `NEW`: start a new agent as in step 1, and record it. After a long pause that costs less than resuming.

   The message is the same for both: which stage failed or what was decided, and which files to read, such as the round folder with its reviews, or the gate log.
3. If `test-changes/` in the job folder holds a file, go to "Test change" before step 4.
4. If build.md has `## Stopped`, run `factory.py stage <id> needs-human --reason "<its reason>"` and go to ship.md.
5. `factory.py stage <id> gate`.

## Test change
The builder may not edit an approved test. It proposes a small change, and the user decides.
1. `factory.py test-change <id>`. It checks the proposal and prints the diff. On exit code 1, send the builder what it printed, once. If it fails again, or says the change is one to the spec, run `factory.py test-change <id> --refuse`, then step 4 above with that reason.
2. Show the user the diff as printed and the reason under `## Test change` in build.md. Ask with AskUserQuestion: accept, or refuse. Add no opinion.
3. Run `factory.py test-change <id> --accept` or `--refuse`, only as the user answered. Then go to step 2 above and tell the builder the answer.

## Gate (no agent)
`factory.py gate <id>`. Give the Bash tool a timeout longer than the gate's own limit in factory/project.md.
- 0: go on to Evidence.
- 1: back to the builder with the log it names. This uses no review round.
- 3: a forbidden change, or three failures in a row. Go to ship.md.

Never run the gate again on the same commit in the hope that it passes. The script counts that as a failure.

After failed evidence with no change to the code, the gate prints "PASS without a new run": the same code already passed in this round. Go on to Evidence.

## Evidence (no agent)
`factory.py evidence <id>`, again with a longer timeout. The exit codes mean the same as for the gate.

## Review
1. Start `tuesday:security-reviewer` and `tuesday:code-reviewer` in one message, so that they run at the same time. Name the round folder.
2. Wait for both. Then `factory.py review <id>`. It reads the verdicts and checks that each citation exists.
   - 0: go on to the approver.
   - 1: read what it prints. WAIT: a file is missing, so start that reviewer again. ASK: see step 3. Otherwise back to the builder with the new round folder and the review files.
   - 3: still CHANGES after two rounds. Go to ship.md.
3. On ASK, a reviewer cannot judge because a rule is unclear. Show the user its `## Question` as written and ask with AskUserQuestion, with the options it gives. Then `factory.py answer <id> "<the user's answer, word for word>"`, and resume the reviewers it names: "The answer is at the end of request.md. Your question is in <file>. Finish the review." Then step 2 again. If the answer should hold for every job, tell the user to have it recorded in factory/decisions.md; never do it yourself.

## Approver
1. Start the agent `tuesday:approver`.
2. `factory.py decide <id>`. The script adds its own reasons, so a job can need the user even when the approver wrote APPROVE.
3. For each proposal under `## Repeated findings` in decision.md, unless the board already has it:
   `factory.py propose --title "<title>" --region <id> --kind check --request "<what it checks and would have caught>" --reason "Seen in <jobs>"`. Use `--kind refactor` for three or more jobs.
4. Go to ship.md.
