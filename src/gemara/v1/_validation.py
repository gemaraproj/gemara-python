"""Resolve inherited reference IDs before validating typed assessments."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, model_validator


class ControlEvaluationBase(BaseModel):
    """Supply a parent control reference before validating assessment logs."""

    @model_validator(mode="before")
    @classmethod
    def _inherit_assessment_reference_ids(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data

        control = data.get("control")

        if isinstance(control, Mapping):
            reference_id = control.get("reference-id", control.get("reference_id"))
        else:
            reference_id = getattr(control, "reference_id", None)

        if not isinstance(reference_id, str):
            return data

        key = "assessment-logs" if "assessment-logs" in data else "assessment_logs"

        logs = data.get(key)

        if not isinstance(logs, (list, tuple)):
            return data

        normalized_logs: list[Any] = []

        for log in logs:
            if isinstance(log, Mapping):
                requirement = log.get("requirement")

                if (
                    isinstance(requirement, Mapping)
                    and "reference-id" not in requirement
                    and "reference_id" not in requirement
                ):
                    log = {
                        **log,
                        "requirement": {
                            **requirement,
                            "reference-id": reference_id,
                        },
                    }

            normalized_logs.append(log)

        return {**data, key: normalized_logs}
