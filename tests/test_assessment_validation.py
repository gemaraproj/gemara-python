from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from gemara.v1 import ControlEvaluation, EvaluationLog


@pytest.fixture
def evaluation_data() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[1] / "schemas" / "fixtures" / "good-evaluation-log-unstarted.yaml"

    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    return data


def test_inherited_reference_is_valid(
    evaluation_data: dict[str, Any],
) -> None:
    control = ControlEvaluation.model_validate(evaluation_data["evaluations"][0])

    assert "reference-id" not in (control.assessment_logs[0]["requirement"])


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

    with pytest.raises(ValidationError, match=field):
        ControlEvaluation.model_validate(control)

    with pytest.raises(ValidationError, match=field):
        EvaluationLog.model_validate(evaluation_data)
