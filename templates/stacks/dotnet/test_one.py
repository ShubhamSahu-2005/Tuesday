"""Runs the tests in the given files: python scripts/test_one.py tests/App.Tests/LoanTests.cs ...

dotnet test takes a project and a filter, not a file. So each file holds one test class with the
file's name, inside a namespace. A file whose filter finds no test fails; dotnet alone would pass it.
Written for VSTest, the default of dotnet test. Microsoft.Testing.Platform takes other options.
"""

import subprocess
import sys
from pathlib import Path


def project_of(test: Path) -> Path:
    for folder in test.resolve().parents:
        if found := sorted(folder.glob("*.csproj")):
            return found[0]
    sys.exit(f"{test}: no .csproj in any folder above it")


def dotnet(*args: str) -> int:
    return subprocess.run(["dotnet", *args], check=False).returncode


def main() -> int:
    tests = [Path(name) for name in sys.argv[1:]]
    if not tests:
        sys.exit("name at least one test file")
    if missing := [str(t) for t in tests if not t.is_file()]:
        sys.exit(f"no such file: {', '.join(missing)}")
    projects = {test: project_of(test) for test in tests}
    for project in dict.fromkeys(projects.values()):
        if dotnet("build", str(project), "--nologo", "--verbosity", "quiet"):
            return 1
    failed = []
    for test, project in projects.items():  # one run each, so that an empty file cannot hide behind the others
        name = test.name.split(".")[0]
        if dotnet("test", str(project), "--no-build", "--nologo", "--filter", f"FullyQualifiedName~.{name}.",
                  "--", "RunConfiguration.TreatNoTestsAsError=true"):  # fmt: skip
            failed.append(test.as_posix())
    if failed:
        print(f"FAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
