# Stack starter: .NET and Blazor

For setup, when the project uses .NET. Nothing here counts until the user takes it; then it gets that decision as its source.

## Ask
Only what the documents leave open. Find current versions with `dotnet package search <package> --exact-match`.
- Blazor: Server, WebAssembly or Auto. Blocks the API design, sign-in and the browser tests.
- Test framework: xUnit, NUnit or MSTest. test_one.py needs `dotnet test` in its default mode, VSTest; with Microsoft.Testing.Platform its options must change.
- Component tests: bUnit, or browser tests only.
- Browser tests and screenshots: Playwright for .NET, or another tool.
- Razor files: `dotnet format whitespace` leaves them as they are. Keep C# in `.razor.cs` files, or name a formatter that handles Razor.
- Package versions: in each project file, or central in `Directory.Packages.props`.

## Rules to take
Ask about these in one question. Each rule taken is recorded with its reason.
- Run single tests through scripts/test_one.py. Why: `dotnet test` takes no file, and passes when its filter finds no test.
- One test class per file, with the file's name, inside a namespace. Why: test_one.py finds the tests by that name.
- Keep every project in src/ or tests/, never in the root. Why: a project in the root also compiles the draft tests in factory/jobs/.
- Put all `dotnet` commands of quick_checks in one list. Why: the lists run side by side, and two builds lock each other's files.
- Stop the running app before a build. Why: on Windows it locks the files the build writes.
- Test through an endpoint, a page or a type that exists, where the behaviour allows it. Why: one missing type stops the whole test project from compiling, so the red run shows only that.
- Agents never change scripts/. Why: the check and the tests run from there.

## Settings
An example. Use the project's own names and tools, and leave out what it does not have.

- The check prints the failed steps as `check FAILED: format test`. It runs `dotnet format <solution> --verify-no-changes`, `dotnet build <solution> -warnaserror`, `dotnet test <solution> --no-build` and the other gate tools, one after the other.
- check_tests is null: C# cannot compile a test outside its project. An error in a draft shows only at the builder, who then proposes a test change.
- A planted mistake in `breaks` must still compile. All are planted together, and one compile error would fail every later step. So the build step has no planted mistake; readiness proves it by hand.

```json
{
  "name": "Library",
  "theme": "hero-squad",
  "base_branch": "main",
  "regions": [{"id": "shared", "name": "Shared"}, {"id": "loans", "name": "Loans"}],
  "commands": {
    "check": "python scripts/check.py",
    "evidence": "python scripts/evidence.py",
    "eval": null,
    "test_one": [["tests/**", "python scripts/test_one.py {path}"]],
    "format_test": [["tests/**", "dotnet format whitespace . --folder --include {file}"]],
    "check_tests": null,
    "dead_code": null
  },
  "quick_checks": [["dotnet format Library.slnx --verify-no-changes", "dotnet build Library.slnx -warnaserror"]],
  "test_files": ["tests/**/*Tests.cs", "tests/**/*Tests.razor"],
  "time_limits_seconds": {"gate": 900, "evidence": 600},
  "enforced_checks": {"file": "scripts/check.py", "pattern": "STEPS = \"(.*)\""},
  "flaky_markers": [],
  "job_writes": ["factory/jobs/**", "factory/board.json", "factory/backlog.md"],
  "forbidden": ["factory/**", ".claude/**", "CLAUDE.md", "scripts/**", ".github/**", "**/.gitignore", "**/.editorconfig", "global.json", "**/Directory.Build.*", ".env", ".env.*"],
  "forbidden_unless_in_spec": ["**/*.csproj", "**/*.sln", "**/*.slnx", "**/Directory.Packages.props", "**/packages.lock.json", "**/Migrations/**"],
  "dependency_paths": ["**/*.csproj", "**/Directory.Packages.props", "**/packages.lock.json"],
  "api_paths": ["src/*/Endpoints/**"],
  "eval_paths": [],
  "risky_paths": ["src/Library.Shared/**"],
  "selftest": {
    "setup": ["dotnet restore Library.slnx"],
    "failed_steps": "check FAILED:(.*)",
    "breaks": {
      "format": ["src/Library.Web/SelftestFormat.cs", "namespace Library.Web;\npublic class   SelftestFormat { }\n"],
      "test": ["tests/Library.Tests/SelftestTests.cs", "namespace Library.Tests;\n\npublic class SelftestTests\n{\n    [Fact]\n    public void Fails() => Assert.Equal(1, 2);\n}\n"]
    }
  }
}
```

## Job 0
- Copy `templates/stacks/dotnet/test_one.py` of this plugin to scripts/test_one.py.
- Write scripts/check.py, and scripts/evidence.py if there are screens. evidence.py starts the app, runs the browser tests and stops the app.
- Put the projects in src/ and tests/, and a solution file in the root that lists them all.

## Readiness
- [ ] test_one fails for a file without tests. Proof: run it on a test file whose class is empty, and see it fail.
- [ ] test_one runs only the file it is given. Proof: run it on one test file and count the tests in its output.
- [ ] No project file is in the root. Proof: `git ls-files "*.csproj"` prints only paths in src/ and tests/.
- [ ] The build step fails on a warning. Proof: add an unused variable, run the check, see the build step named, and remove it.
