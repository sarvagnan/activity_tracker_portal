"""Check Git-visible Sender JS/TS without rewriting frozen acceptance bytes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = {".ts", ".tsx", ".js", ".cjs", ".mjs"}
GENERATED_ROOTS = {
    "sender/.cache",
    "sender/build",
    "sender/dist",
    "sender/app/android",
    "sender/app/ios",
    "sender/app/build",
    "sender/app/dist",
    "sender/app/.expo",
    "sender/protocol/build",
    "sender/protocol/dist",
}


# The whole strict family is pinned on the command line, so no inherited tsconfig can relax it.
STRICT_OPTIONS = (
    "strict",
    "noImplicitAny",
    "strictNullChecks",
    "strictFunctionTypes",
    "strictBindCallApply",
    "strictPropertyInitialization",
    "strictBuiltinIteratorReturn",
    "noImplicitThis",
    "useUnknownInCatchVariables",
    "alwaysStrict",
)


def is_generated(name: str) -> bool:
    parts = Path(name).parts
    return (
        "node_modules" in parts[1:-1]
        or any(name.startswith(directory + "/") for directory in GENERATED_ROOTS)
        or (
            parts[:3] == ("sender", "app", "modules")
            and parts[4:6] in (("android", "build"), ("ios", "build"))
        )
    )


def eligible_sender_files(root: Path, exclusions: list[str]) -> list[str]:
    """Include tracked source and untracked, nonignored source from Git."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True,
        stdout=subprocess.PIPE,
    )
    inventory = {os.fsdecode(name) for name in result.stdout.split(b"\0") if name}
    return sorted(
        name
        for name in inventory
        if Path(name).parts[0] == "sender"
        and Path(name).suffix in EXTENSIONS
        and not is_generated(name)
        and name not in exclusions
    )


def checker_sender_files(root: Path, exclusions: list[str], *, mutating: bool) -> list[str]:
    """Never reach a frozen file through an alias, including parent links."""
    inventory = set(eligible_sender_files(root, exclusions))
    paths = set()
    for name in sorted(inventory):
        candidate = root / name
        try:
            target = candidate.resolve()
        except RuntimeError as error:
            raise ValueError(f"Cannot resolve Sender target: {name!r}") from error
        if mutating and (candidate.is_symlink() or target != candidate):
            raise ValueError(f"Refusing to fix symlinked Sender path: {name!r}")
        relative = target.relative_to(root).as_posix() if target.is_relative_to(root) else None
        if relative not in inventory or not target.is_file():
            raise ValueError(f"Ineligible Sender target: {name!r}")
        if mutating and target.stat().st_nlink > 1:
            raise ValueError(f"Refusing to fix hard-linked Sender path: {name!r}")
        paths.add(relative)
    return sorted(paths)


def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    tool = arguments.pop(0)
    probe_file = None
    if arguments[:1] == ["--codecheck-file"]:
        _, probe_file = arguments[:2]
        del arguments[:2]
    mutating = (
        tool == "oxlint"
        and "--fix" in arguments
        or tool == "oxfmt"
        and not any(flag in arguments for flag in ("--check", "--list-different"))
    )
    try:
        if tool not in {"oxlint", "oxfmt", "tsc"}:
            raise ValueError(f"Unsupported Sender checker: {tool}")
        overrides = sorted(name for name in os.environ if name.startswith(("OXLINT_", "OXFMT_")))
        if overrides:
            raise ValueError(f"Competing Oxc environment overrides: {', '.join(overrides)}")
        exclusions = json.loads((ROOT / "sender/codecheck-bound-exclusions.json").read_text())
        paths = checker_sender_files(ROOT, exclusions, mutating=mutating)
        if probe_file is not None:
            if mutating or probe_file not in paths or tool == "tsc":
                raise ValueError(f"Invalid read-only coverage probe: {probe_file!r}")
            paths = [probe_file]
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    binary = str(ROOT / "sender/node_modules/.bin" / tool)
    if tool == "tsc":
        # Command-line policy wins over every inherited tsconfig (and caller flag).
        command = [
            binary,
            "--project",
            str(ROOT / "sender/tsconfig.json"),
            *arguments,
            "--noCheck",
            "false",
            "--noEmit",
            "true",
            *(flag for option in STRICT_OPTIONS for flag in (f"--{option}", "true")),
        ]
        effective = subprocess.run(
            [*command, "--showConfig"], cwd=ROOT, check=False, capture_output=True, text=True
        )
        print(effective.stdout, end="", flush=True)
        if effective.returncode:
            print(effective.stderr, end="", file=sys.stderr)
            return effective.returncode
        options = json.loads(effective.stdout)["compilerOptions"]
        weakened = [option for option in STRICT_OPTIONS if options.get(option) is not True]
        if options.get("noCheck") or options.get("noEmit") is not True or weakened:
            print(
                "Sender verification requires noCheck=false, noEmit=true and every strict "
                f"option enabled; not enabled: {weakened}",
                file=sys.stderr,
            )
            return 2
        # tsc also reads the bound tests previously covered by the app project.
        checked = subprocess.run(command, cwd=ROOT, check=False)
        if checked.returncode or "--listFilesOnly" in arguments:
            return checked.returncode
        # Expo skips dependency declarations; the companion pass checks our own.
        return subprocess.run(
            ["node", str(ROOT / "sender/scripts/check-declarations.cjs")],
            cwd=ROOT,
            check=False,
        ).returncode
    if not paths:
        return 0
    policy = str(ROOT / "sender" / (".oxlintrc.json" if tool == "oxlint" else ".oxfmtrc.json"))
    arguments.extend(["--config", policy, "--disable-nested-config"])
    if tool == "oxlint":
        arguments.extend(
            [
                "--no-ignore",
                "--deny-warnings",
                "--report-unused-disable-directives-severity",
                "error",
            ]
        )
    else:
        # Override both .gitignore and .prettierignore; explicit Git paths are authoritative.
        arguments.extend(["--ignore-path", os.devnull])
    return subprocess.run([binary, *arguments, "--", *paths], cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
