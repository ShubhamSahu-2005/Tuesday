# Human review, ship and learn

## Review packet
For every job at needs-human or ready, run `factory.py packet <id>`. It writes review-packet.md in the job's folder, copied from the job's files: why it waits, the goal and criteria, the proof, the builder's choices, what is not done, accepted test changes, the findings of every round, proposed decisions, and the changed files with the risky ones first. It says what does not exist yet.

Read it once before you share it. It must hold no secrets or personal data; if it does, take them out. Change nothing else and add no opinion.

## Pull request
Only for a job whose branch has commits.
1. `git push -u origin <branch>`.
2. `gh auth status`. If it is logged in: `gh pr create` with the packet as the body and a Conventional Commit title, or `gh pr edit` if there is one already. `gh` cannot attach images; tell the user which proof files to drag in.
3. If not: tell the user the branch, the packet path and the title to use.
4. Tell the user why the job waits and the choices: `/factory approve <id>`, `/factory rework <id> <note>` or `/factory reject <id>`.

## Approve
Only when the user typed `/factory approve <id>`. An approver's APPROVE is not enough.
1. `factory.py approve <id> --title "<Conventional Commit title>"`. If it refuses, show why and stop.
2. Logged in to `gh`: `gh pr merge <branch> --squash --subject "<title>" --body "Factory-Job: <id>"`. Do not delete the branch.
   Not logged in: ask the user to choose "Squash and merge" in the browser, with that title and `Factory-Job: <id>` as the last line of the description. Then wait until they say it is done.
3. `factory.py merged <id>`. If it says NOT MERGED, tell the user; do not record it another way.
4. Tick the job's item in factory/backlog.md, if it has one.

The factory never deploys.

## After a merge
1. If `factory.py merged` said the gardener is due, start `tuesday:gardener`. If its draft lists dead code, open one job: `factory.py propose --kind cleanup --title "Remove dead code in <region>" --region <id> --request "<the list>" --reason "Found after <id>"`.
2. If `factory.py merged` said the architect is due, start `tuesday:architect`. Show its items; copy to factory/backlog.md only those the user approves.
3. Show proposed decisions to the user. Only the user adds them to the decision log.
4. When nothing is left to decide, tell the user to type `/clear` before the next job.

## After a revert or rework
Start `tuesday:note-writer` for the job. Then open the check from note.md:
`factory.py propose --kind check --title "<title>" --region <id> --request "<the check>" --reason "Would have caught <id>"`.
