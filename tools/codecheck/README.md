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

## Sender verification

The same manifest runs syntactic Oxlint fixes followed by Oxfmt in `fix`, and
Oxfmt verification, zero-warning Oxlint and TypeScript 5.9.3 in `check-fast`.
Install the pinned Node from `.node-version` and run `npm ci --prefix sender`
first. The Python CI job installs those dependencies before running the complete
manifest, keeping Python and Sender coverage governance together.

`tools/sender_check.py` passes explicit Git-derived `.ts`, `.tsx`, `.js`, `.cjs`
and `.mjs` paths to both Oxc tools. Dependencies under `node_modules` and the
anchored generated roots in `sender/tsconfig.json` are outside the source set:
Expo's `app/android`, `app/ios` and `app/.expo`, Sender's `.cache`, workspace
`build`/`dist` outputs, and native module `android/build` and `ios/build` outputs.
Authored platform directories such as `app/src/android` remain checked.
The permanent exact-path list `sender/codecheck-bound-exclusions.json` protects
published Sender acceptance bytes; Sender packs will not be rebound for this
lint migration. Governance derives that list from the Vouch object store and
compares actual lint listings, formatter file counts and compiler coverage with
the Git inventory. Mutating runs reject symlinks, linked parents and hard links.
Explicit root policies and disabled nested configuration prevent local tool
configs and ignore files from silently narrowing the gate. The threat model
above also applies to this adapter.

Oxlint enables correctness and suspicious errors across the TypeScript,
Unicorn, import, React and Oxc plugins. Additional checks reject type-import
side effects, unnecessary generic constraints, non-`node:` built-in imports,
duplicate or self imports, and missing or duplicated JSX keys/props. Type-aware
lint and tsgolint are not used. The one global rule exception is
`react/react-in-jsx-scope`: Expo uses the automatic `react-jsx` transform, so a
React binding is unnecessary. Local exceptions explain why existing allocation
scopes, in-place sorting, task registration, opaque storage errors, sparse test
input and mount-only subscriptions must remain unchanged.

Oxfmt keeps double quotes, two-space indentation, semicolons, trailing commas and
a 100-column target. Import sorting and embedded-language formatting are off;
only JS/TS paths are ever passed to it. The Sender compiler project adds strict
`checkJs` for Expo plugins, protocol sources and scripts while retaining the
previous app and bound app-test coverage. Governance fails if a new unbound
Git-visible Sender source is missing from that project.

Both codecheck and `npm run typecheck --prefix sender` use the same adapter.
It prints `tsc --showConfig` with the verification command's exact arguments and
compares every effective compiler option with the canonical
`sender/tsconfig.effective.json` snapshot. Any difference fails with a unified
diff; intentional compiler policy changes must update the snapshot in the same
review. The effective root files must also match the Git-derived inventory plus
the previously covered bound app tests. Command-line pins for `noCheck: false`,
`noEmit: true` and the entire strict family remain as defence in depth.
Expo's `skipLibCheck` remains enabled for dependency declarations: disabling it
exposes conflicting React Native/DOM/Node globals and missing upstream `xcode`
types with the pinned dependencies. `sender/scripts/check-declarations.cjs`
therefore consumes the adapter's verified effective options and exact root-file
list, changing only `skipLibCheck` to `false`. It explicitly requests syntactic
and semantic diagnostics for every project-owned declaration file, including
imported declarations. Dependency declaration diagnostics are outside this
companion pass; it never reparses inherited configuration.
