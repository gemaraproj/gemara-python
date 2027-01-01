"""Unit tests for the pure parts of the release sync (no gh, no network)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
import sync_release

PEELED = """\
1111111111111111111111111111111111111111\trefs/tags/v1.7.0
2222222222222222222222222222222222222222\trefs/tags/v1.7.0^{}
"""

LIGHTWEIGHT = """\
3333333333333333333333333333333333333333\trefs/tags/v1.7.0
"""

FULL_DOCUMENT = """\
metadata:
  id: GOOD-THREAT-CATALOG
  type: ThreatCatalog
  gemara-version: "v1.6.0"
  version: "1.0.0"
  description: A catalog
  author:
    id: test
    name: Test
    type: Human
title: Threats
"""

FRAGMENT = """\
id: GOOD-METADATA-GEMARA-VERSION-PRERELEASE
type: ControlCatalog
gemara-version: "v1.0.0-rc.1"
version: "1.0.0"
description: Valid, gemara-version is a SemVer pre-release
author:
  id: test
  name: Test
  type: Human
"""


def test_parse_ls_remote_tag_peels_an_annotated_tag() -> None:
    """An annotated tag lists twice; the peeled line is the commit the release was built from."""
    assert sync_release.parse_ls_remote_tag(PEELED, "v1.7.0") == "2222222222222222222222222222222222222222"


def test_parse_ls_remote_tag_accepts_a_lightweight_tag() -> None:
    assert sync_release.parse_ls_remote_tag(LIGHTWEIGHT, "v1.7.0") == "3333333333333333333333333333333333333333"


def test_parse_ls_remote_tag_rejects_a_missing_tag() -> None:
    with pytest.raises(sync_release.SyncError, match="no tag v9.9.9"):
        sync_release.parse_ls_remote_tag(PEELED, "v9.9.9")


def test_attestation_verify_ties_the_asset_to_the_release_workflow_and_the_tag() -> None:
    args = sync_release.attestation_verify_args(Path("/tmp/gemara-v1.schema.json"), "abc123", "v1.7.0")

    assert args[:3] == ["gh", "attestation", "verify"]
    assert "/tmp/gemara-v1.schema.json" in args
    assert args[args.index("--repo") + 1] == "gemaraproj/gemara"
    assert args[args.index("--signer-workflow") + 1] == "gemaraproj/gemara/.github/workflows/release.yml"
    assert args[args.index("--source-digest") + 1] == "abc123"
    assert args[args.index("--source-ref") + 1] == "refs/tags/v1.7.0"


def test_release_download_asks_for_the_schema_asset_by_name() -> None:
    args = sync_release.release_download_args("v1.7.0", Path("/tmp/out"))

    assert args[:4] == ["gh", "release", "download", "v1.7.0"]
    assert args[args.index("--repo") + 1] == "gemaraproj/gemara"
    assert args[args.index("--pattern") + 1] == "gemara-v1.schema.json"


def test_a_full_document_is_not_a_fragment() -> None:
    assert sync_release.is_fragment(FULL_DOCUMENT) is False


def test_a_metadata_only_fixture_is_a_fragment() -> None:
    """good-metadata-gemara-version-prerelease.yaml is a piece of a document, not one."""
    assert sync_release.is_fragment(FRAGMENT, "good-metadata-gemara-version-prerelease.yaml") is True


def test_a_non_mapping_fixture_is_a_fragment() -> None:
    assert sync_release.is_fragment("- one\n- two\n") is True


def test_invalid_yaml_names_the_fixture() -> None:
    with pytest.raises(sync_release.SyncError, match="good-broken.yaml"):
        sync_release.is_fragment("metadata: [unclosed\n", "good-broken.yaml")


def test_document_type_names_reads_the_artifact_type_enum() -> None:
    schema = {"$defs": {"ArtifactType": {"enum": ["Lexicon", "ControlCatalog"]}}}
    assert sync_release.document_type_names(schema) == ["ControlCatalog", "Lexicon"]


def test_document_type_names_rejects_a_missing_enum() -> None:
    with pytest.raises(sync_release.SyncError, match="ArtifactType"):
        sync_release.document_type_names({"$defs": {}})


def _fake_clone(args: list[str], **kwargs: Any) -> CompletedProcess[str]:
    """A `git clone` that writes a corpus, and a `git rev-parse` that reports the release commit."""
    if args[:2] == ["git", "clone"]:
        clone = Path(args[-1])
        source = clone / "test" / "test-data"
        source.mkdir(parents=True)
        (source / "good-full.yaml").write_text(FULL_DOCUMENT, encoding="utf-8")
        (source / "good-metadata-only.yaml").write_text(FRAGMENT, encoding="utf-8")
        (source / "bad-full.yaml").write_text("metadata: {}\n", encoding="utf-8")
        return CompletedProcess(args, 0, "", "")
    return CompletedProcess(args, 0, "release-commit\n", "")


def test_vendor_fixtures_skips_fragments_and_keeps_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    schema_dir = tmp_path / "schemas"
    fixture_dir = schema_dir / "fixtures"
    fixture_dir.mkdir(parents=True)
    monkeypatch.setattr(sync_release, "SCHEMA_DIR", schema_dir)
    monkeypatch.setattr(sync_release, "FIXTURE_DIR", fixture_dir)
    monkeypatch.setattr(subprocess, "run", _fake_clone)

    copied, skipped = sync_release.vendor_fixtures("v1.7.0", "release-commit")

    assert copied == ["good-full.yaml", "bad-full.yaml"]
    assert skipped == ["good-metadata-only.yaml"]
    assert sorted(p.name for p in fixture_dir.iterdir()) == ["bad-full.yaml", "good-full.yaml"]


def test_vendor_fixtures_refuses_a_tag_that_moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixtures must come from the commit the verified asset was built from."""
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    monkeypatch.setattr(sync_release, "SCHEMA_DIR", schema_dir)
    monkeypatch.setattr(subprocess, "run", _fake_clone)

    with pytest.raises(sync_release.SyncError, match="now points at release-commit"):
        sync_release.vendor_fixtures("v1.7.0", "a-different-commit")


def test_vendor_fixtures_preserves_existing_corpus_when_copy_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema_dir = tmp_path / "schemas"
    fixture_dir = schema_dir / "fixtures"
    fixture_dir.mkdir(parents=True)
    existing = fixture_dir / "good-existing.yaml"
    existing.write_text("existing", encoding="utf-8")

    monkeypatch.setattr(sync_release, "SCHEMA_DIR", schema_dir)
    monkeypatch.setattr(sync_release, "FIXTURE_DIR", fixture_dir)
    monkeypatch.setattr(subprocess, "run", _fake_clone)
    monkeypatch.setattr(shutil, "copy2", lambda *_: (_ for _ in ()).throw(OSError("disk full")))

    with pytest.raises(OSError, match="disk full"):
        sync_release.vendor_fixtures("v1.7.0", "release-commit")

    assert existing.read_text(encoding="utf-8") == "existing"


def test_a_failed_verification_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The asset is verified before the schema, the fixtures, or the provenance are touched."""
    schema_dir = tmp_path / "schemas"
    schema_dir.mkdir()
    schema_path = schema_dir / "gemara-v1.schema.json"
    schema_path.write_text('{"$defs": {}}', encoding="utf-8")
    provenance_path = schema_dir / "provenance.json"
    provenance_path.write_text(json.dumps({"ref": "v1.5.0"}), encoding="utf-8")

    monkeypatch.setattr(sync_release, "SCHEMA_DIR", schema_dir)
    monkeypatch.setattr(sync_release, "SCHEMA_PATH", schema_path)
    monkeypatch.setattr(sync_release, "PROVENANCE_PATH", provenance_path)
    monkeypatch.setattr(sync_release, "resolve_tag_commit", lambda ref: "release-commit")

    def refuse(args: list[str], **kwargs: Any) -> CompletedProcess[str]:
        if args[:2] == ["gh", "release"]:
            destination = Path(args[args.index("--dir") + 1])
            (destination / sync_release.ASSET_NAME).write_text('{"$defs": {}}', encoding="utf-8")
            return CompletedProcess(args, 0, "", "")
        if args[:2] == ["gh", "attestation"]:
            raise sync_release.SyncError("attestation verify failed: no attestation found")
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(sync_release, "_run", refuse)

    with pytest.raises(sync_release.SyncError, match="no attestation found"):
        sync_release._sync("v1.7.0")

    assert json.loads(provenance_path.read_text(encoding="utf-8")) == {"ref": "v1.5.0"}
    assert schema_path.read_text(encoding="utf-8") == '{"$defs": {}}'


def test_a_missing_program_is_reported_as_a_sync_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """`gh` not installed must read as a sync error, not a traceback."""

    def missing(args: list[str], **kwargs: Any) -> CompletedProcess[str]:
        raise FileNotFoundError(args[0])

    monkeypatch.setattr(subprocess, "run", missing)

    with pytest.raises(sync_release.SyncError, match="gh is not installed"):
        sync_release._run(["gh", "release", "download", "v1.7.0"])
