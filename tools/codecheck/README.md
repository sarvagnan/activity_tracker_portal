# Python verification

Run `uv run --frozen codecheck fix` for safe Ruff lint fixes followed by formatting.
Run `uv run --frozen codecheck check-fast` for format, lint and ty verification, or
`uv run --frozen codecheck check --keep-going` for those checks plus unit and
governance tests. CI invokes the same manifest and emits JSON and JUnit reports
under the ignored `.codecheck-results/` directory.

The vendored runner executes argument arrays and checks Git-visible files, the
index and HEAD after each read-only step. A source mutation fails the pipeline
and stops further checks. Ignored caches and evidence are outside that guard.
Report destinations must be untracked, ignored and inside the repository. They
are resolved and their parent directories opened before execution. Atomic report
replacement uses retained directory descriptors without following symlinks, and
the runner verifies repository state again after report writing.

Ruff and ty policy lives in the root `pyproject.toml`. Invoke Python tools through
`tools/python_check.py` as the manifest does: it supplies the single
`tool.codecheck-python.bound-exclusions` list to linting, formatting and type
checking. Discovery comes from Git: all tracked Python files (including paths
matched by ignore patterns), plus untracked, nonignored Python files, minus fixed
non-source directories and those exact exemptions. The adapter passes explicit
paths and pins Ruff to the root configuration, so nested configs and include
settings cannot hide source. ty rule overrides may only strengthen defaults to
errors. Governance compares actual Ruff lint, Ruff format and ty coverage with
the Git inventory, using file listing and verbose tool output.

Bound acceptance bytes cannot be rewritten before their published
packs are rebound. Remove their exact path exemptions when that happens; the
list can shrink to empty. `tests/governance/test_lint_exclusions.py` reads current
Vouch pack objects to reject unbound, nonexistent and duplicate exemptions and
checks that the manifest uses the shared adapter. Neither the adapter nor its
governance test writes Vouch state.

## Threat model

The read-only guard is not an OS sandbox. codecheck guards against accidental
source mutation and silent coverage loss by ordinary development tools. It is
not a defence against a deliberately hostile local environment, including
crafted links, environment variables or races by a concurrent process. For this
repository, the binding guarantee for frozen files is Vouch's
`check.pack-files-match`, which CI runs on every push.

See [PROVENANCE.md](PROVENANCE.md) and [LICENSE](LICENSE) for the upstream source
and MIT license. The upstream pytest tests are ported to unittest under
`tests/unit/test_codecheck_*.py`.
