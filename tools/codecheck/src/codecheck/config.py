from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from codecheck.model import Pipeline, Step


class ConfigError(ValueError):
    """Raised when the repository manifest is invalid."""


def find_config(start: Path, filename: str = ".codecheck.toml") -> Path:
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for directory in (current, *current.parents):
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    raise ConfigError(f"Could not find {filename} from {start}")


def load_pipelines(config_path: Path) -> dict[str, Pipeline]:
    try:
        with config_path.open("rb") as handle:
            document = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"Could not read {config_path}: {error}") from error

    if document.get("version") != 1:
        raise ConfigError("The manifest must set version = 1")

    raw_pipelines = document.get("pipelines")
    if not isinstance(raw_pipelines, Mapping) or not raw_pipelines:
        raise ConfigError("The manifest must define at least one [pipelines.<name>] table")

    root = config_path.resolve().parent
    expanded: dict[str, Pipeline] = {}
    active: list[str] = []

    def expand(name: str) -> Pipeline:
        if name in expanded:
            return expanded[name]
        if name in active:
            cycle = " -> ".join((*active, name))
            raise ConfigError(f"Pipeline include cycle: {cycle}")

        raw = raw_pipelines.get(name)
        if not isinstance(raw, Mapping):
            raise ConfigError(f"Pipeline {name!r} must be a table")
        read_only = raw.get("read_only")
        if not isinstance(read_only, bool):
            raise ConfigError(f"Pipeline {name!r} must set read_only to true or false")

        active.append(name)
        try:
            steps: list[Step] = []
            includes = raw.get("includes", [])
            if not _is_string_list(includes):
                raise ConfigError(f"Pipeline {name!r} includes must be an array of names")
            for included_name in includes:
                included = expand(included_name)
                if read_only and not included.read_only:
                    raise ConfigError(
                        f"Read-only pipeline {name!r} cannot include mutating pipeline "
                        f"{included_name!r}"
                    )
                steps.extend(included.steps)

            raw_steps = raw.get("steps", [])
            if not isinstance(raw_steps, list):
                raise ConfigError(f"Pipeline {name!r} steps must be an array of tables")
            for index, raw_step in enumerate(raw_steps):
                steps.append(_parse_step(raw_step, name, index, root))
        finally:
            active.pop()

        if not steps:
            raise ConfigError(f"Pipeline {name!r} has no steps")
        identifiers = [step.id for step in steps]
        duplicates = sorted({item for item in identifiers if identifiers.count(item) > 1})
        if duplicates:
            raise ConfigError(
                f"Pipeline {name!r} contains duplicate step IDs: {', '.join(duplicates)}"
            )

        description = raw.get("description", "")
        if not isinstance(description, str):
            raise ConfigError(f"Pipeline {name!r} description must be a string")
        pipeline = Pipeline(name, read_only, tuple(steps), description)
        expanded[name] = pipeline
        return pipeline

    for pipeline_name in raw_pipelines:
        if not isinstance(pipeline_name, str):
            raise ConfigError("Pipeline names must be strings")
        expand(pipeline_name)
    return expanded


def _parse_step(raw: Any, pipeline: str, index: int, root: Path) -> Step:
    label = f"pipelines.{pipeline}.steps[{index}]"
    if not isinstance(raw, Mapping):
        raise ConfigError(f"{label} must be a table")

    identifier = raw.get("id")
    if not isinstance(identifier, str) or not identifier.strip():
        raise ConfigError(f"{label}.id must be a non-empty string")

    command = raw.get("command")
    if not _is_string_list(command) or not command:
        raise ConfigError(f"{label}.command must be a non-empty array of strings")

    raw_cwd = raw.get("cwd", ".")
    if not isinstance(raw_cwd, str):
        raise ConfigError(f"{label}.cwd must be a string")
    cwd = (root / raw_cwd).resolve()
    if not cwd.is_relative_to(root):
        raise ConfigError(f"{label}.cwd must stay inside the repository")

    timeout = raw.get("timeout_seconds")
    if timeout is not None and (
        isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0
    ):
        raise ConfigError(f"{label}.timeout_seconds must be a positive number")

    environment = raw.get("environment", {})
    if not isinstance(environment, Mapping) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in environment.items()
    ):
        raise ConfigError(f"{label}.environment must contain only string keys and values")

    return Step(
        id=identifier,
        command=tuple(command),
        cwd=cwd,
        timeout_seconds=float(timeout) if timeout is not None else None,
        environment=dict(environment),
    )


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)
