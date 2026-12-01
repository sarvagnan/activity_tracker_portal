from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Step:
    id: str
    command: tuple[str, ...]
    cwd: Path
    timeout_seconds: float | None = None
    environment: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Pipeline:
    name: str
    read_only: bool
    steps: tuple[Step, ...]
    description: str = ""


StepStatus = Literal["passed", "failed", "timed_out", "skipped"]


@dataclass(frozen=True)
class StepResult:
    id: str
    command: tuple[str, ...]
    status: StepStatus
    exit_code: int | None
    duration_seconds: float
    output: str


@dataclass(frozen=True)
class RunResult:
    runner_version: str
    pipeline: str
    read_only: bool
    success: bool
    started_at: str
    duration_seconds: float
    steps: tuple[StepResult, ...]
    changed_paths: tuple[str, ...] = ()
    source_digest_before: str | None = None
    source_digest_after: str | None = None
