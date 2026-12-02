from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from codecheck.config import ConfigError, load_pipelines


def validate_standard_contract(config_path: Path) -> list[str]:
    pipelines = load_pipelines(config_path)
    errors: list[str] = []
    required = {"fix", "check-fast", "check-all", "check"}
    missing = sorted(required - pipelines.keys())
    if missing:
        errors.append(f"missing standard pipelines: {', '.join(missing)}")
    if "fix" in pipelines and pipelines["fix"].read_only:
        errors.append("fix must be declared mutating (read_only = false)")
    for name in ("check-fast", "check-all", "check"):
        if name in pipelines and not pipelines[name].read_only:
            errors.append(f"{name} must be declared read-only")

    if "check" in pipelines and "check-all" in pipelines:
        canonical_ids = [step.id for step in pipelines["check"].steps]
        full_ids = [step.id for step in pipelines["check-all"].steps]
        if not _is_ordered_subset(full_ids, canonical_ids):
            errors.append("check must contain every check-all step in the same order")
    return errors


def _is_ordered_subset(required: list[str], actual: list[str]) -> bool:
    position = 0
    for item in actual:
        if position < len(required) and item == required[position]:
            position += 1
    return position == len(required)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the standard codecheck contract")
    parser.add_argument("config", nargs="?", type=Path, default=Path(".codecheck.toml"))
    options = parser.parse_args(arguments)
    try:
        errors = validate_standard_contract(options.config.resolve())
    except ConfigError as config_error:
        print(f"policy: {config_error}")
        return 1
    if errors:
        for message in errors:
            print(f"policy: {message}")
        return 1
    print("policy: standard fix/check contract is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
