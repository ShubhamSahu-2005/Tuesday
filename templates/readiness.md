# Readiness

/factory starts no job while an item here is unchecked. A human ticks an item after running its proof.
Setup adds this project's own checks. Remove an item only if the project does not have the thing it names.

## The factory itself
- [ ] The factory files are merged into the base branch, so every job branch contains them. Proof: `git ls-tree origin/<base branch> factory/project.md` prints a line.
- [ ] The self-test passes on the base branch. Proof: `/factory selftest` ends with 0 failed.
- [ ] The paths in "Factory settings" in project.md match the real code, and test_one can run one test of each kind. Proof: run each one.

## The check command
- [ ] Every tool the check command needs is installed, in the version project.md names. Proof: print each version.
- [ ] Every step of the check command is switched on. Proof: it passes, and its output names each step.
- [ ] The full check command finishes within the gate's time limit. Proof: time it.

## The application
- [ ] The test database is reachable, and tests undo their changes. Proof: run the tests twice in a row, with the same row counts before and after.
- [ ] The first migration exists and runs. Proof: run it on an empty database.
- [ ] Sign-in works. Proof: its test passes.
- [ ] Every entry point declares its access check, and a test fails if one does not. Proof: remove one and see the test fail.
- [ ] One example feature works end to end, with every kind of test the project uses. Its files are named under "Example files" in project.md. Proof: its tests and the evidence command pass.
