# Factory settings

The last section of factory/project.md is `## Factory settings`. It holds one block that starts with ```` ```json factory ````. The scripts, the guard and the dashboard read it. `scaffold.py check-settings` checks its form.

In paths, `**` crosses folders and `*` does not; letter case is ignored. In test_one and format_test the first pattern that matches wins.

| Key | Holds |
|---|---|
| name | the project's name, for the dashboard |
| theme | the dashboard's theme: the name of a file in factory/themes/ without `.json` |
| base_branch | the branch that jobs start from and merge into |
| regions | the modules: an id and a name for each |
| commands.check | runs every check; exits non-zero on any failure |
| commands.evidence | runs the browser tests that save screenshots; needed only for screenshot evidence |
| commands.eval | compares AI results with the baseline; runs only when eval_paths match |
| commands.test_one | runs one test file: pairs of a path pattern and a command with `{path}`. verify puts several paths in it, with spaces between them |
| commands.format_test | formats one test file: pairs of a path pattern and a command with `{file}` |
| commands.check_tests | lints and type-checks tests that are not in their place yet; `{folder}` holds them. null if there is none |
| commands.dead_code | lists unused code, for the gardener. null if there is none |
| quick_checks | lists of commands the builder runs before each commit; the lists run side by side |
| test_files | patterns of every test file |
| time_limits_seconds | gate and evidence |
| enforced_checks | the file that lists the check's steps, and a pattern whose first group holds their names with spaces between them |
| flaky_markers | patterns in the check's output that show a test passed only on retry |
| job_writes | what the main session may write in factory/ during a job |
| forbidden | paths nobody writes during a job |
| forbidden_unless_in_spec | paths written only when the spec lists them: dependency files, migrations |
| dependency_paths, api_paths, eval_paths | a change here always needs the user |
| risky_paths | shown first in the review packet |
| selftest | used by the self-test on a clone of the repository: `setup` commands; `failed_steps`, a pattern whose first group names the failed steps; `breaks`, a planted mistake for each step as path and text; `env`, extra variables, where `{secrets}` is the path of .env |

Commands run from the repository root, in the system's own shell. The check command must print the names of the steps that failed, so that failed_steps can find them.

An example for a made-up project; every value must come from this project's own rules:

```json
{
  "name": "Library",
  "theme": "hero-squad",
  "base_branch": "main",
  "regions": [{"id": "shared", "name": "Shared"}, {"id": "loans", "name": "Loans"}],
  "commands": {
    "check": "make check",
    "evidence": "make evidence",
    "eval": null,
    "test_one": [["tests/**", "npm test -- {path}"]],
    "format_test": [["tests/**", "npx prettier --write {file}"]],
    "check_tests": null,
    "dead_code": null
  },
  "quick_checks": [["make format-check lint types"]],
  "test_files": ["tests/**/test_*.py"],
  "time_limits_seconds": {"gate": 900, "evidence": 600},
  "enforced_checks": {"file": "Makefile", "pattern": "STEPS = (.*)"},
  "flaky_markers": ["\\b[1-9]\\d* flaky\\b", "\\b[1-9]\\d* rerun\\b"],
  "job_writes": ["factory/jobs/**", "factory/board.json", "factory/backlog.md"],
  "forbidden": ["factory/**", ".claude/**", "CLAUDE.md", "Makefile", ".github/**", "**/.gitignore", ".env", ".env.*"],
  "forbidden_unless_in_spec": ["pyproject.toml", "**/migrations/**"],
  "dependency_paths": ["pyproject.toml"],
  "api_paths": ["src/*/routes.py"],
  "eval_paths": [],
  "risky_paths": ["src/shared/**"],
  "selftest": {
    "setup": [],
    "failed_steps": "check FAILED:(.*)",
    "breaks": {"lint": ["src/selftest_lint.py", "import os\n"], "test": ["tests/test_selftest.py", "def test_selftest():\n    assert 1 == 2\n"]}
  }
}
```

Before job 0 the commands do not exist yet. Write the names decided in setup all the same; readiness.md keeps jobs from starting until they work.
