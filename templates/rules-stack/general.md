# Starter rules: any stack

Suggestions for setup to offer. A rule counts only once the user takes it; then it gets that decision as its source.

## Structure
- Use only the patterns in project.md; if none fits, stop and ask for a decision. Why: one way to do each thing.
- Keep each business rule in one place that every caller shares. Why: two copies will disagree.

## Errors
- Raise a named application error for every expected failure, and turn it into a reply in one place. Why: business code stays free of transport details.
- When an outside service fails, keep the existing data. Why: an outage never destroys work.

## Security
- Treat a new field that can identify a person as personal data until a decision says otherwise. Why: lists are written for today's data.
- Never put personal data in an error message that reaches a log, a reply or a page. Why: messages travel.
- Never log or return a password, its hash, a key or a sign-in link. Why: each one opens an account.

## Testing
- Test a refused case and someone else's record for every entry point. Why: most access bugs are missing checks.
- Test anything that uses a lock or a limit with two users at once. Why: that is where it breaks.
- Undo every change a test makes. Why: a leftover makes the next run lie.
