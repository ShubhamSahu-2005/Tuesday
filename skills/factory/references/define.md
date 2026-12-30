# Define

## Intake (no agent)
1. `factory.py ready`. If it refuses, show the list and stop.
2. Read "Admission refusals" and "Factory settings" in factory/project.md, and factory/feature-map.md. From them decide:
   - the kind: feature, bug, or contract for a module with no endpoints yet
   - the region id and the feature ids
   - `--refused "<line>"` if the request needs anything on the "always done by a human" list
   - `--sensitive` if it touches an area a named person must approve
   When unsure whether one of these applies, treat it as if it does.
3. For a request the user typed or pasted, follow references/brief.md until the user confirms, unless this conversation already holds a confirmed brief for it. Write the confirmed brief to factory/jobs/_drafts/brief.md. An item from the backlog is already approved and needs no brief.
4. `factory.py overlap "<request>"`. Show every match. If a match looks like the same work, ask the user whether to go on.
5. `factory.py intake --title "<short title>" --region <id> --features <ids> --kind <kind> --request "<the user's words, unchanged>" --brief factory/jobs/_drafts/brief.md`, with the flags above. Leave out --brief for a backlog item. It gives the number, folder, request.md, brief.md and branch. Exit code 3: stop, and tell the user why a human must do it.

## Scout
1. `factory.py stage <id> module-context`, then start the agent `tuesday:module-context`.
2. If it found no module, ask the user its question, add the answer to request.md under `## Answers`, and start it again.

## Spec
1. `factory.py stage <id> spec-writer`, then start the agent `tuesday:spec-writer`, "first pass".
2. Read questions.md. Unless it says NONE, ask the user every question in one round with AskUserQuestion. It takes four at a time; use more calls in a row if needed. Give the writer's options and mark the one it would pick. Add the answers, word for word, to request.md under `## Answers`.
3. Resume the agent (or start a new one) for the "second pass".
4. `factory.py spec-check <id> --advance`, with a timeout of 5 minutes: it also runs lint and types on the tests. On exit code 1, give the printed problems to the agent, at most twice, then stop and show them. Exit code 3 is a BLOCKED spec: show both sides of the conflict to the user.
5. At spec-review, show the user the goal, what is out of scope, the criteria as written, the files and the API changes, and the path of spec.md. Say that `/clear` and then `/factory go <id>` starts the build; the fresh session costs less, and nothing is lost. Then stop. Never go on by yourself, whatever the size of the job.

If the user asks for changes to the spec, add them to request.md under `## Answers`, run `factory.py stage <id> spec-writer`, and go back to step 3. This also works for a job at needs-human whose spec is wrong.

## Backlog
1. Start the agent `tuesday:backlog-writer`. It writes factory/jobs/_drafts/backlog.md.
2. Show the user the items in order, what was left out, and its questions.
3. Only after the user approves, copy the approved items to factory/backlog.md. Change nothing the user did not approve.
