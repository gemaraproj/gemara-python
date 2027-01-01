#!/usr/bin/env python3
"""Vendor the Gemara v1 JSON Schema, its provenance, and its test fixtures.

The schema comes from the `gemara-v1.schema.json` asset that gemaraproj/gemara
attaches to every release (gemaraproj/gemara#546), and the attestation on that
asset (gemaraproj/gemara#805) is verified before anything is written, so a
release that was not built by Gemara's own release workflow stops the sync
instead of reaching a pull request. The conformance fixtures come from the same
commit as the asset.

Everything this writes is committed, so `tools/generate.py` and the test suite
stay hermetic: contributors and CI need neither `cue` nor network.

Maintainer-only: needs `gh` on PATH, authenticated, plus network access.

Usage: python tools/sync_release.py --ref v1.7.0
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPOSITORY = "gemaraproj/gemara"
REPOSITORY_URL = f"https://github.com/{REPOSITORY}"
ASSET_NAME = "gemara-v1.schema.json"
SIGNER_WORKFLOW = f"{REPOSITORY}/.github/workflows/release.yml"
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = PROJECT_ROOT / "schemas"
SCHEMA_PATH = SCHEMA_DIR / "gemara-v1.schema.json"
PROVENANCE_PATH = SCHEMA_DIR / "provenance.json"
FIXTURE_DIR = SCHEMA_DIR / "fixtures"

FIXTURE_GLOBS = ("good-*", "bad-*")


class SyncError(RuntimeError):
    """A release asset could not be fetched, verified, or vendored."""


def _run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, capture_output=True, encoding="utf-8", check=False, **kwargs)
    except FileNotFoundError as exc:
        raise SyncError(f"{args[0]} is not installed or not on PATH") from exc
    if result.returncode != 0:
        raise SyncError(f"{' '.join(args[:3])} failed: {result.stderr.strip() or result.returncode}")
    return result


def resolve_tag_commit(ref: str) -> str:
    """The commit a tag points at, peeling an annotated tag to the commit itself."""
    stdout = _run(["git", "ls-remote", "--tags", REPOSITORY_URL, f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}"]).stdout
    return parse_ls_remote_tag(stdout, ref)


def parse_ls_remote_tag(stdout: str, ref: str) -> str:
    """The commit from `git ls-remote --tags` output, preferring the peeled line.

    An annotated tag lists twice: the tag object, then `<ref>^{}` with the commit
    it points at. A lightweight tag lists only the first line, which is already a
    commit. `^{}` is the answer whenever it is present.
    """
    commit = ""
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        sha, name = parts
        if name == f"refs/tags/{ref}^{{}}":
            return sha
        if name == f"refs/tags/{ref}":
            commit = sha
    if not commit:
        raise SyncError(f"{REPOSITORY} has no tag {ref}")
    return commit


def attestation_verify_args(asset: Path, commit: str, ref: str) -> list[str]:
    """`gh attestation verify` for the asset, tied to the release workflow and the tag's commit."""
    return [
        "gh",
        "attestation",
        "verify",
        str(asset),
        "--repo",
        REPOSITORY,
        "--signer-workflow",
        SIGNER_WORKFLOW,
        "--source-digest",
        commit,
        "--source-ref",
        f"refs/tags/{ref}",
    ]


def release_download_args(ref: str, destination: Path) -> list[str]:
    return [
        "gh",
        "release",
        "download",
        ref,
        "--repo",
        REPOSITORY,
        "--pattern",
        ASSET_NAME,
        "--dir",
        str(destination),
    ]


def is_fragment(document: str, name: str = "") -> bool:
    """True when a `good-*` fixture is a piece of a document rather than one.

    A full Gemara document has a top-level `metadata` mapping; a fragment such as
    `good-metadata-gemara-version-prerelease.yaml` holds that mapping's own keys
    and nothing around them. Fragments cannot be loaded as documents, so they are
    not vendored.
    """
    try:
        loaded = yaml.safe_load(document)
    except yaml.YAMLError as exc:
        raise SyncError(f"{name or 'fixture'} is not valid YAML: {exc}") from exc
    return not (isinstance(loaded, dict) and isinstance(loaded.get("metadata"), dict))


def document_type_names(schema: dict[str, Any]) -> list[str]:
    artifact_type = schema.get("$defs", {}).get("ArtifactType")
    if not isinstance(artifact_type, dict) or not isinstance(artifact_type.get("enum"), list):
        raise SyncError("schema has no #ArtifactType enum to derive document types from")
    return sorted(str(value) for value in artifact_type["enum"])


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def vendor_fixtures(ref: str, commit: str) -> tuple[list[str], list[str]]:
    """Copy the corpus at `commit` into `schemas/fixtures`; return (copied, skipped fragments).

    The clone is made at the tag and then checked against `commit`, so a tag that
    moved between the release and this run stops the sync rather than vendoring
    fixtures that belong to a different schema.
    """
    with tempfile.TemporaryDirectory(dir=SCHEMA_DIR) as tmp:
        clone = Path(tmp) / "gemara"
        cloned = subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", ref, REPOSITORY_URL, str(clone)],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        if cloned.returncode != 0:
            raise SyncError(f"git clone --branch {ref} failed: {cloned.stderr.strip()}")

        head = _run(["git", "rev-parse", "HEAD"], cwd=clone).stdout.strip()
        if head != commit:
            raise SyncError(f"{ref} now points at {head}, but its release asset was built from {commit}")

        source = clone / "test" / "test-data"
        if not source.is_dir():
            raise SyncError(f"{ref} has no test/test-data directory")

        staged_fixtures = Path(tmp) / "fixtures"
        staged_fixtures.mkdir()

        copied: list[str] = []
        skipped: list[str] = []
        for pattern in FIXTURE_GLOBS:
            for path in sorted(source.glob(pattern)):
                if pattern == "good-*" and is_fragment(path.read_text(encoding="utf-8"), path.name):
                    skipped.append(path.name)
                    continue
                shutil.copy2(path, staged_fixtures / path.name)
                copied.append(path.name)
        if not copied:
            raise SyncError(f"no fixtures matched {FIXTURE_GLOBS} at {ref}")

        previous_fixtures = Path(tmp) / "previous-fixtures"
        if FIXTURE_DIR.exists():
            FIXTURE_DIR.rename(previous_fixtures)
        try:
            staged_fixtures.rename(FIXTURE_DIR)
        except OSError:
            if previous_fixtures.exists():
                previous_fixtures.rename(FIXTURE_DIR)
            raise
        if previous_fixtures.exists():
            shutil.rmtree(previous_fixtures)
        return copied, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", required=True, help="Gemara release tag, e.g. v1.7.0")
    args = parser.parse_args()
    try:
        return _sync(args.ref)
    except SyncError as exc:
        print(f"sync: {exc}", file=sys.stderr)
        return 1


def _sync(ref: str) -> int:
    print(f"Syncing {REPOSITORY}@{ref}")

    print("  Resolving the tag...")
    commit = resolve_tag_commit(ref)
    print(f"  {ref} is {commit}")

    with tempfile.TemporaryDirectory() as tmp:
        asset = Path(tmp) / ASSET_NAME

        print(f"  Downloading {ASSET_NAME}...")
        try:
            _run(release_download_args(ref, Path(tmp)))
        except SyncError as exc:
            raise SyncError(f"release {ref} has no {ASSET_NAME} asset ({exc})") from exc
        if not asset.is_file():
            raise SyncError(f"release {ref} has no {ASSET_NAME} asset")

        print("  Verifying the attestation...")
        _run(attestation_verify_args(asset, commit, ref))

        print("  Reading the schema...")
        try:
            schema = json.loads(asset.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SyncError(f"{ASSET_NAME} is not valid JSON: {exc}") from exc
        if schema.get("$schema") != SCHEMA_DIALECT:
            raise SyncError(f"{ASSET_NAME} declares {schema.get('$schema')!r}, expected {SCHEMA_DIALECT!r}")
        doc_types = document_type_names(schema)
        print(f"  #ArtifactType declares {len(doc_types)} document types")

        print("  Vendoring fixtures...")
        copied, skipped = vendor_fixtures(ref, commit)
        print(f"  vendored {len(copied)} fixtures, skipped {len(skipped)} fragment(s)")
        for name in skipped:
            print(f"    skipped fragment: {name}")

        SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
        SCHEMA_PATH.write_bytes(asset.read_bytes())
        digest = hashlib.sha256(SCHEMA_PATH.read_bytes()).hexdigest()

    write_json(
        PROVENANCE_PATH,
        {
            "repository": REPOSITORY_URL,
            "ref": ref,
            "commit": commit,
            "asset": ASSET_NAME,
            "asset_verified": {
                "signer_workflow": SIGNER_WORKFLOW,
                "source_digest": commit,
                "source_ref": f"refs/tags/{ref}",
            },
            "retrieved": dt.date.today().isoformat(),
            "schema_sha256": digest,
            "definition_count": len(schema["$defs"]),
            "document_types": doc_types,
        },
    )

    print(f"  Wrote {SCHEMA_PATH.relative_to(PROJECT_ROOT)}")
    print(f"  Wrote {PROVENANCE_PATH.relative_to(PROJECT_ROOT)}")
    print("Run `uv run poe generate` next.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
