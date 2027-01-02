"""Conformance against the upstream good-*/bad-* corpus.

These fixtures are vendored under schemas/fixtures/, so this suite runs on a
bare CI runner. The predecessor read them from ~/.cache/cue and silently
skipped 39 of 40 tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from test_helpers import fixture_paths

from gemara.v1 import DOCUMENT_TYPES, UnknownDocumentTypeError, load

GOOD = fixture_paths("good-")
BAD = fixture_paths("bad-")

# bad-* fixtures that the models correctly reject on structure alone.
STRUCTURALLY_REJECTED = {
    "bad-audit-log",
    "bad-audit-log-invalid-digest",
    "bad-audit-log-uri-no-scheme",
    "bad-audit-log-url-invalid-scheme",
    "bad-audit-log-url-no-scheme",
    "bad-enforcement-log",
    "bad-enforcement-missing-log",
    "bad-mapping-document",
}

# bad-* fixtures that parse anyway. Some are CUE cross-field semantics
# (uniqueness via hidden _unique* fields, referential checks via
# comprehensions) that cannot survive projection into JSON Schema -- but not
# all of these are guaranteed to be that; two of the previous fourteen
# (bad-enforcement-log, bad-enforcement-missing-log) turned out to be a
# codegen fidelity loss instead and were moved to STRUCTURALLY_REJECTED once
# `recover_array_allof_element_type` fixed it. Treat "still in this set" as
# "not yet proven recoverable", not as "provably a CUE limitation". They are
# pinned here and asserted to STILL parse: if a schema or Pydantic change
# starts catching one, this test fails and we find out rather than never
# noticing.
SEMANTIC_GAPS = {
    "bad-audit-log-evidence-neither",
    "bad-audit-log-undeclared-criteria",
    "bad-capability-invalid-group",
    "bad-control-invalid-group",
    "bad-enforcement-clear-failed",
    "bad-evaluation-log-missing-start",
    "bad-lexicon-duplicate-term-id",
    "bad-lifecycle",
    "bad-mapping-no-target",
    "bad-no-groups",
    "bad-principle-invalid-group",
    "bad-risk-catalog-duplicate-rank",
    "bad-threat-invalid-group",
}


def test_the_corpus_is_fully_accounted_for() -> None:
    """Every bad-* fixture is classified; no fixture is silently ignored."""
    assert {p.stem for p in BAD} == STRUCTURALLY_REJECTED | SEMANTIC_GAPS
    assert len(GOOD) == 20
    assert len(BAD) == 21


@pytest.mark.parametrize("path", GOOD, ids=lambda p: p.stem)
def test_good_fixture_validates(path: Path) -> None:
    document = load(path)
    assert document.metadata.type in DOCUMENT_TYPES


@pytest.mark.parametrize("path", GOOD, ids=lambda p: p.stem)
def test_good_fixture_round_trips(path: Path) -> None:
    """JSON-mode dumps must reach a fixed point on revalidation.

    Typed assessment logs may materialize inherited reference IDs
    and normalize values during initial validation. The normalized
    output must remain stable on subsequent validation."""

    first = load(path)
    dumped = first.model_dump(by_alias=True, mode="json", exclude_none=True)
    redumped = type(first).model_validate(dumped).model_dump(by_alias=True, mode="json", exclude_none=True)
    assert redumped == dumped


@pytest.mark.parametrize(
    "path",
    [p for p in BAD if p.stem in STRUCTURALLY_REJECTED],
    ids=lambda p: p.stem,
)
def test_bad_fixture_is_rejected(path: Path) -> None:
    with pytest.raises((ValidationError, UnknownDocumentTypeError)):
        load(path)


@pytest.mark.parametrize(
    "path",
    [p for p in BAD if p.stem in SEMANTIC_GAPS],
    ids=lambda p: p.stem,
)
def test_known_semantic_gap_still_parses(path: Path) -> None:
    """Pinned so that newly-gained strictness is surfaced, not absorbed."""
    load(path)
