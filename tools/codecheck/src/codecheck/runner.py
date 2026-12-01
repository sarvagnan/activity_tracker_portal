from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from codecheck import __version__
from codecheck.git_state import snapshot_repository
from codecheck.model import Pipeline, RunResult, Step, StepResult, StepStatus


def run_pipeline(
    pipeline: Pipeline,
    root: Path,
    *,
    keep_going: bool = False,
) -> RunResult:
    started_at = datetime.now(UTC).isoformat()
    started = time.monotonic()
    before = snapshot_repository(root) if pipeline.read_only else None
    latest = before
    results: list[StepResult] = []
    changed_paths: tuple[str, ...] = ()
    stopped = False

    mode = "read-only" if pipeline.read_only else "mutating"
    print(f"codecheck: {pipeline.name} ({mode})")
    for step in pipeline.steps:
        if stopped:
            results.append(
                StepResult(step.id, step.command, "skipped", None, 0.0, "Skipped after failure")
            )
            continue

        print(f"\n[{step.id}] {shlex.join(step.command)}")
        result = _run_step(step, pipeline)

        if before is not None:
            latest = snapshot_repository(root)
            step_changes = latest.changes_from(before)
            if step_changes:
                changed_paths = step_changes
                message = "Read-only violation:\n" + "\n".join(f"- {p}" for p in step_changes)
                output = result.output + (
                    "" if not result.output or result.output.endswith("\n") else "\n"
                )
                result = replace(result, status="failed", output=output + message + "\n")
                # Continuing would validate a tree different from the one the run started with.
                stopped = True

        results.append(result)
        if result.output:
            print(result.output, end="" if result.output.endswith("\n") else "\n")
        marker = "PASS" if result.status == "passed" else "FAIL"
        print(f"[{marker}] {step.id} ({result.duration_seconds:.2f}s)")
        # Mutating cleanup pipelines always reach their formatter. Verification is fail-fast
        # unless explicitly asked to collect independent failures.
        if result.status != "passed" and not (keep_going or not pipeline.read_only):
            stopped = True

    if before is not None:
        latest = snapshot_repository(root)
        changed_paths = latest.changes_from(before)
        if changed_paths:
            print("\n[FAIL] read-only guard detected repository changes:")
            for path in changed_paths:
                print(f"  - {path}")

    success = all(result.status == "passed" for result in results) and not changed_paths
    duration = time.monotonic() - started
    print(f"\ncodecheck: {'PASSED' if success else 'FAILED'} in {duration:.2f}s")
    return RunResult(
        runner_version=__version__,
        pipeline=pipeline.name,
        read_only=pipeline.read_only,
        success=success,
        started_at=started_at,
        duration_seconds=duration,
        steps=tuple(results),
        changed_paths=changed_paths,
        source_digest_before=before.digest() if before is not None else None,
        source_digest_after=latest.digest() if latest is not None else None,
    )


def _run_step(step: Step, pipeline: Pipeline) -> StepResult:
    started = time.monotonic()
    environment = os.environ.copy()
    environment.update(step.environment)
    # A console script invoked by absolute path should still find tools installed beside it.
    # This makes `.venv/bin/codecheck check` behave like an activated virtual environment.
    executable_directory = str(Path(sys.executable).parent)
    environment["PATH"] = os.pathsep.join(
        (executable_directory, environment.get("PATH", ""))
    ).rstrip(os.pathsep)
    environment.update(
        {
            "CODECHECK": "1",
            "CODECHECK_PIPELINE": pipeline.name,
            "CODECHECK_READ_ONLY": "1" if pipeline.read_only else "0",
            "CODECHECK_STEP": step.id,
        }
    )
    try:
        completed = subprocess.run(
            step.command,
            cwd=step.cwd,
            env=environment,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=step.timeout_seconds,
        )
    except subprocess.TimeoutExpired as error:
        return StepResult(
            step.id,
            step.command,
            "timed_out",
            None,
            time.monotonic() - started,
            _timeout_output(error),
        )
    except OSError as error:
        return StepResult(
            step.id,
            step.command,
            "failed",
            None,
            time.monotonic() - started,
            f"Could not execute command: {error}\n",
        )
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        raise

    status: StepStatus = "passed" if completed.returncode == 0 else "failed"
    return StepResult(
        step.id,
        step.command,
        status,
        completed.returncode,
        time.monotonic() - started,
        completed.stdout,
    )


def _timeout_output(error: subprocess.TimeoutExpired) -> str:
    output = error.stdout or ""
    if isinstance(output, bytes):
        output = output.decode(errors="replace")
    suffix = f"Command timed out after {error.timeout} seconds\n"
    return output + ("" if output.endswith("\n") or not output else "\n") + suffix
