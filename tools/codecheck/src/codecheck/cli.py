from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path

from codecheck import __version__
from codecheck.config import ConfigError, find_config, load_pipelines
from codecheck.git_state import GitStateError, snapshot_repository
from codecheck.report import prepare_report, write_json_report, write_junit_report
from codecheck.runner import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codecheck",
        description="Run repository fix and verification pipelines from .codecheck.toml.",
    )
    parser.add_argument("pipeline", nargs="?", default="check", help="pipeline to run")
    parser.add_argument("--config", type=Path, help="manifest path (default: search upward)")
    parser.add_argument("--keep-going", action="store_true", help="run later steps after a failure")
    parser.add_argument("--list", action="store_true", help="list configured pipelines")
    parser.add_argument("--json-report", type=Path, help="write a JSON result report")
    parser.add_argument("--junit-report", type=Path, help="write a JUnit XML result report")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(arguments)
    try:
        config_path = options.config.resolve() if options.config else find_config(Path.cwd())
        pipelines = load_pipelines(config_path)
        if options.list:
            for name, pipeline in pipelines.items():
                mode = "read-only" if pipeline.read_only else "mutating"
                description = f" — {pipeline.description}" if pipeline.description else ""
                print(f"{name:16} {mode}{description}")
            return 0
        if options.pipeline not in pipelines:
            choices = ", ".join(sorted(pipelines))
            raise ConfigError(f"Unknown pipeline {options.pipeline!r}; choose one of: {choices}")

        root = config_path.parent
        with ExitStack() as destinations:
            json_path = (
                destinations.enter_context(
                    prepare_report(root, _report_path(options.json_report, root))
                )
                if options.json_report
                else None
            )
            junit_path = (
                destinations.enter_context(
                    prepare_report(root, _report_path(options.junit_report, root))
                )
                if options.junit_report
                else None
            )
            if json_path and junit_path:
                json_file, junit_file = json_path.path, junit_path.path
                if json_file == junit_file or (
                    json_file.exists() and junit_file.exists() and json_file.samefile(junit_file)
                ):
                    raise GitStateError(
                        "JSON and JUnit report destinations must be different files"
                    )
            result = run_pipeline(
                pipelines[options.pipeline],
                root,
                keep_going=options.keep_going,
            )
            before_reports = snapshot_repository(root) if json_path or junit_path else None
            try:
                if json_path:
                    write_json_report(result, json_path)
                if junit_path:
                    write_junit_report(result, junit_path)
            finally:
                if before_reports is not None:
                    after_reports = snapshot_repository(root)
                    changes = after_reports.changes_from(before_reports)
                    stale_pipeline_snapshot = (
                        result.read_only and after_reports.digest() != result.source_digest_after
                    )
                    if changes or stale_pipeline_snapshot:
                        detail = ", ".join(changes) or "state differs from final pipeline snapshot"
                        raise GitStateError("Report write modified repository: " + detail)
        return 0 if result.success else 1
    except (ConfigError, GitStateError, OSError) as error:
        print(f"codecheck: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _report_path(path: Path, root: Path) -> Path:
    return path.absolute() if path.is_absolute() else (root / path).absolute()


if __name__ == "__main__":
    raise SystemExit(main())
