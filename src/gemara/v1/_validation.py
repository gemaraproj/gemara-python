"""Structural validation for nested assessment logs."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any, Self

from pydantic import BaseModel, model_validator

if TYPE_CHECKING:
    from gemara.v1._models import EntryMapping


class ControlEvaluationBase(BaseModel):
    """Validate nested assessments without changing their representation."""

    if TYPE_CHECKING:
        assessment_logs: list[dict[str, Any]]
        control: EntryMapping

    @model_validator(mode="after")
    def _validate_assessment_logs(self) -> Self:

        from gemara.v1._models import AssessmentLog

        if not self.assessment_logs:
            raise ValueError("assessment-logs must not be empty")

        for log in self.assessment_logs:
            candidate = deepcopy(log)
            requirement = candidate.get("requirement")

            if (
                isinstance(requirement, dict)
                and "reference-id" not in requirement
                and "reference_id" not in requirement
            ):
                requirement["reference-id"] = self.control.reference_id

            AssessmentLog.model_validate(candidate)

        return self
