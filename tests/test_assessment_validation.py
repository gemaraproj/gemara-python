from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from gemara.v1 import AssessmentLog, ControlEvaluation, EvaluationLog


@pytest.fixture
def evaluation_data() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[1] / "schemas" / "fixtures" / "good-evaluation-log-unstarted.yaml"

    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    return data


def test_inherited_reference_is_valid(
    evaluation_data: dict[str, Any],
) -> None:

    raw = evaluation_data["evaluations"][0]
    original = deepcopy(raw)

    control = ControlEvaluation.model_validate(raw)

    assessment = control.assessment_logs[0]

    assert isinstance(assessment, AssessmentLog)
    assert assessment.requirement.reference_id == (control.control.reference_id)

    assert raw == original


@pytest.mark.parametrize("field", ["result", "description"])
def test_invalid_nested_assessment(
    evaluation_data: dict[str, Any],
    field: str,
) -> None:

    control = evaluation_data["evaluations"][0]
    assessment = control["assessment-logs"][1]

    if field == "result":
        assessment["result"] = "InvalidStatus"
    else:
        del assessment["description"]

    with pytest.raises(ValidationError) as exc:
        ControlEvaluation.model_validate(control)

    assert exc.value.errors()[0]["loc"] == (
        "assessment-logs",
        1,
        field,
    )

    with pytest.raises(ValidationError) as exc:
        EvaluationLog.model_validate(evaluation_data)

    assert exc.value.errors()[0]["loc"] == (
        "evaluations",
        0,
        "assessment-logs",
        1,
        field,
    )
