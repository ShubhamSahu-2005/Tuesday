# Starter rules: a service with a database, an API or background jobs

Suggestions for setup to offer. A rule counts only once the user takes it; then it gets that decision as its source. Replace each <number> with a target from project.md.

## Structure
- Put every business rule in a service, never in a route, a task or a data-access class. Why: the API and jobs share it.

## Data access
- Only add in a migration; plan removing or renaming as a separate later job. Why: the previous release must still run.
- Keep a request to <number> queries, never growing with the number of rows. Why: the response-time target.
- Index each foreign key that no index already leads with, and the columns each new list filters or sorts by. Why: lists stay fast as data grows.
- Keep integrity rules in the database as constraints, even when a service also checks them. Why: no code path can skip them.
- Commit once per operation, with no outside call inside the transaction. Why: a change is saved whole or not at all.

## API
- Return "not found", not "forbidden", for a record outside the user's scope. Why: do not reveal that it exists.
- Return at once with a job id for work that cannot finish within the time target. Why: screens stay fast.
- Compare the last-changed time before saving an edit. Why: another user's change must not be lost.
- Refuse a repeated create, with an idempotency key or a unique key. Why: two fast clicks arrive together.

## Jobs
- Make every job safe to run twice with the same result. Why: jobs are retried.
- Retry at most <number> times, and only for failures that may pass. Why: a real fault should surface.
- Send a job that is out of attempts to the dead-letter list and mark its record as failed. Why: failures stay visible.
- Enqueue only after the commit. Why: a job must never run for data that was rolled back.
- Set a time limit on every outside call and every job. Why: a stuck job blocks the worker.
- Lock affected rows in one fixed order, in a short transaction. Why: avoids deadlocks.
