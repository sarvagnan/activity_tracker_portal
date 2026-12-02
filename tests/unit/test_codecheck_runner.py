from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from codecheck.model import Pipeline, Step
from codecheck.runner import run_pipeline
from codecheck_test_support import make_git_repository


def _python_step(root: Path, identifier: str, program: str, timeout: float | None = None) -> Step:
    return Step(identifier, (sys.executable, "-c", program), root, timeout_seconds=timeout)


class CodecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name).resolve()

    def test_read_only_pipeline_passes_without_changes(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        pipeline = Pipeline("check", True, (_python_step(root, "pass", "print('ok')"),))

        result = run_pipeline(pipeline, root)

        assert result.success
        assert result.steps[0].status == "passed"
        assert result.source_digest_before == result.source_digest_after

    def test_read_only_pipeline_fails_when_step_writes_source(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        first = _python_step(
            root, "writer", "from pathlib import Path; Path('source.txt').write_text('x')"
        )
        second = _python_step(root, "later", "raise SystemExit(0)")

        result = run_pipeline(Pipeline("check", True, (first, second)), root, keep_going=True)

        assert not result.success
        assert result.steps[0].status == "failed"
        assert result.steps[1].status == "skipped"
        assert result.changed_paths == ("modified: source.txt",)
        assert "Read-only violation" in result.steps[0].output

    def test_read_only_pipeline_allows_ignored_outputs(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        writer = _python_step(
            root,
            "report",
            "from pathlib import Path; Path('.results').mkdir(); Path('.results/out').write_text('ok')",
        )

        result = run_pipeline(Pipeline("check", True, (writer,)), root)

        assert result.success
        assert (root / ".results" / "out").read_text(encoding="utf-8") == "ok"

    def test_preexisting_dirty_source_is_a_valid_baseline(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        (root / "source.txt").write_text("already dirty\n", encoding="utf-8")
        pipeline = Pipeline("check", True, (_python_step(root, "pass", "raise SystemExit(0)"),))

        result = run_pipeline(pipeline, root)

        assert result.success

    def test_read_only_pipeline_detects_head_change(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo", commit=True)
        commit = Step(
            "commit",
            (
                "git",
                "-c",
                "user.name=Codecheck Tests",
                "-c",
                "user.email=codecheck@example.invalid",
                "commit",
                "--allow-empty",
                "-m",
                "unexpected",
            ),
            root,
        )

        result = run_pipeline(Pipeline("check", True, (commit,)), root)

        assert not result.success
        assert "modified: Git HEAD" in result.changed_paths

    def test_mutating_pipeline_reaches_formatter_after_failure(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        failing = _python_step(root, "lint-fix", "raise SystemExit(4)")
        formatter = _python_step(
            root, "format", "from pathlib import Path; Path('formatted').write_text('yes')"
        )

        result = run_pipeline(Pipeline("fix", False, (failing, formatter)), root)

        assert not result.success
        assert [step.status for step in result.steps] == ["failed", "passed"]
        assert (root / "formatted").is_file()

    def test_verification_is_fail_fast_by_default(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        failing = _python_step(root, "failure", "raise SystemExit(3)")
        later = _python_step(root, "later", "raise SystemExit(0)")

        result = run_pipeline(Pipeline("check", True, (failing, later)), root)

        assert [step.status for step in result.steps] == ["failed", "skipped"]

    def test_keep_going_collects_independent_failures(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        failing = _python_step(root, "failure", "raise SystemExit(3)")
        later = _python_step(root, "later", "raise SystemExit(4)")

        result = run_pipeline(Pipeline("check", True, (failing, later)), root, keep_going=True)

        assert [step.status for step in result.steps] == ["failed", "failed"]

    def test_timeout_is_reported_as_failure(self) -> None:
        tmp_path = self.tmp_path
        root = make_git_repository(tmp_path / "repo")
        slow = _python_step(root, "slow", "import time; time.sleep(1)", timeout=0.01)

        result = run_pipeline(Pipeline("check", True, (slow,)), root)

        assert not result.success
        assert result.steps[0].status == "timed_out"
        assert "timed out" in result.steps[0].output
