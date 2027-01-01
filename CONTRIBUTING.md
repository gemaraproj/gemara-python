# Contributing

```bash
uv sync
uv run poe test        # pytest
uv run poe lint        # ruff check
uv run poe typecheck   # mypy --strict
uv run poe format      # ruff format
```

Dependencies are split into purpose-scoped groups, so a job or a contributor can
install only what it needs: `test`, `lint`, `codegen` (regenerating the models),
and `dev`, which includes all three. `uv sync` installs `dev`; `uv sync --only-group lint`
is enough to run the linters.

## How the models are produced

This consists of two steps.

1. `poe sync-release --ref vX.Y.Z`: needs `gh` on PATH, authenticated, plus
network access. It downloads the `gemara-v1.schema.json` asset from that
Gemara release, verifies the asset's attestation against Gemara's release
workflow and the tag's commit, and stops without writing anything when the
verification fails. It then records the ref, commit and digest in
`schemas/provenance.json` and re-vendors the upstream `good-*`/`bad-*` corpus
from the same commit into `schemas/fixtures/`. `good-*` files that are only a
fragment of a document (a `metadata:` block on its own) are skipped, because
they cannot be loaded as documents.

2. `poe generate`: reads the vendored schema, applies its repair passes,
calls `datamodel-code-generator` in-process, and writes `src/gemara/v1/_models.py`
and `_registry.py`.

Both generated files are committed. **Never edit them by hand**: CI regenerates
them and fails on any diff, so a hand edit is reverted on the next run.

The codegen invocation is fixed at
`--preset practical-py311-20260619 --schema-version 2020-12`, and
`datamodel-code-generator` and `ruff` are pinned exactly. Both touch generated
bytes, so an unpinned bump would churn thousands of committed lines and fail the
drift gate for no semantic reason. Do not add hand-picked generator flags.

## Bumping the schema version

```bash
uv run poe sync-release --ref vX.Y.Z
uv run poe generate
uv run poe test
```

The same three commands run in CI when Gemara publishes a release: the
`Sync schema` workflow receives the `gemara-release` dispatch, vendors the
asset, and opens a pull request from the automation app so CI runs on it. That
pull request needs a person to review the diff and, when the corpus changed, to
finish the fixture classification below.

Review the diff to `schemas/` and `src/gemara/v1/_models.py` together. A field
that got *looser* is the thing to watch for: a repair pass in `tools/generate.py`
may drop a constraint it cannot merge, and the only signal is a looser generated
type.

Update `SEMANTIC_GAPS` in `tests/test_fixtures.py` if the corpus changed. Read
the comment on that set for what it means and when to move an entry.

## Tests

The fixture corpus is vendored, so the suite runs anywhere with no `cue` and no
warm cache. CI fails the build if any test is skipped.

## Releasing

Publishing uses Trusted Publishing (OIDC); no API tokens are stored. The
`testpypi` and `pypi` GitHub environments must exist with a matching pending
publisher registered on each index.

- **Rehearse:** run the *Publish to TestPyPI* workflow manually
  (`workflow_dispatch`) against any ref or push a test tag matching `test-vX.Y.X`.
- **Release:** set `version` in `pyproject.toml`, then push a matching `vX.Y.Z`
  tag. The release workflow refuses a tag that disagrees with that version, and
  refuses `0.0.0` outright.
