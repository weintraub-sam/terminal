from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_RESOURCE_KINDS = {"component", "constraint", "budget", "stock"}
_OBJECTIVES = {"max_ship", "min_cum_backlog", "max_revenue"}


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class Resource(BaseSchema):
    kind: str = Field(..., description="Resource kind: component, constraint, budget, or stock")
    availability: List[float] = Field(..., description="Availability by period")
    unit_cost: List[float] = Field(
        default_factory=list, description="Cost per unit by period (optional)"
    )

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, value: str) -> str:
        if value not in _RESOURCE_KINDS:
            raise ValueError(f"Resource kind must be one of {_RESOURCE_KINDS}.")
        return value

    @field_validator("availability", mode="before")
    @classmethod
    def ensure_availability_list(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError("Resource availability must be a list aligned to periods.")

    @field_validator("unit_cost", mode="before")
    @classmethod
    def ensure_unit_cost_list(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError("Resource unit_cost must be a list aligned to periods.")

class DemandContract(BaseSchema):
    selectable: bool = Field(
        False,
        description="If true, the solver can accept or reject this contract.",
    )
    priority_weight: float = Field(1.0, ge=0.0, description="Priority weight in objectives")
    resource_multipliers: Dict[str, float] = Field(
        default_factory=dict,
        description="Multipliers for resource usage, e.g., {'C1': 1.2}",
    )
    units: List[float] = Field(..., description="Demand by period")
    unit_revenue: List[float] = Field(
        default_factory=list, description="Revenue per unit by period (optional)"
    )
    late_penalty: List[float] = Field(
        default_factory=list, description="Penalty per unit of backlog by period (optional)"
    )

    @field_validator("units", mode="before")
    @classmethod
    def ensure_units_list(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError("Demand units must be a list aligned to periods.")

    @field_validator("unit_revenue", mode="before")
    @classmethod
    def ensure_revenue_list(cls, value: Any) -> Any:
        if value in (None, []):
            return []
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError("Demand unit_revenue must be a list aligned to periods.")

    @field_validator("late_penalty", mode="before")
    @classmethod
    def ensure_penalty_list(cls, value: Any) -> Any:
        if value in (None, []):
            return []
        if isinstance(value, (list, tuple)):
            return list(value)
        raise ValueError("Demand late_penalty must be a list aligned to periods.")


class BOM(BaseSchema):
    components: Dict[str, float] = Field(..., description="Component resource ID -> units per SKU")

    @field_validator("components", mode="before")
    @classmethod
    def normalize_components(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: float(val) for key, val in value.items()}
        return value


class Option(BaseSchema):
    enabled: bool = Field(True, description="If false, the option cannot be selected")
    must_select: bool = Field(False, description="If true, the option must be selected")
    earliest_start: str = Field(..., description="Earliest start period")
    latest_start: str = Field(..., description="Latest start period")
    exclusive_group: Optional[str] = Field(None, description="Mutually exclusive group ID")
    requires: List[str] = Field(
        default_factory=list,
        description="Option IDs that must be selected before this option can start",
    )
    deltas: Dict[str, List[float]] = Field(
        ..., description="Resource deltas relative to the option start period"
    )

    @field_validator("deltas", mode="before")
    @classmethod
    def ensure_deltas_lists(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized: Dict[str, List[float]] = {}
        for resource_id, series in value.items():
            if isinstance(series, (list, tuple)):
                normalized[resource_id] = list(series)
            else:
                raise ValueError(
                    f"Option deltas for {resource_id} must be a list aligned to periods."
                )
        return normalized


class PatchOp(BaseSchema):
    op: str = Field(..., description="Patch op: replace | shift")
    path: str = Field(..., description="Patch path, e.g., demand[base].units[0]")
    value: Any = Field(..., description="Patch value")


class Scenario(BaseSchema):
    scenario_id: str = Field(..., description="Scenario ID")
    objective: Optional[str] = Field(None, description="Objective override")
    ops: List[PatchOp] = Field(default_factory=list, description="Patch operations")

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        value = value.strip().lower()
        if value not in _OBJECTIVES:
            raise ValueError(f"objective must be one of {_OBJECTIVES}.")
        return value


class Book(BaseSchema):
    periods: List[str] = Field(..., description="Ordered list of periods")
    assumptions: List[str] = Field(default_factory=list, description="Business assumptions")
    resources: Dict[str, Resource] = Field(..., description="Resource registry")
    bom: BOM = Field(..., description="Bill of materials for the base SKU")
    demand: Dict[str, DemandContract] = Field(..., description="Demand contracts")
    options: Dict[str, Option] = Field(default_factory=dict, description="Options ledger")
    objective: str = Field("max_ship", description="Default objective")

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in _OBJECTIVES:
            raise ValueError(f"objective must be one of {_OBJECTIVES}.")
        return value

    @model_validator(mode="after")
    def validate_book(self) -> "Book":
        period_counts = Counter(self.periods)
        duplicates = [period for period, count in period_counts.items() if count > 1]
        if duplicates:
            raise ValueError(
                f"periods must be unique; duplicates: {duplicates}"
            )
        horizon = len(self.periods)
        period_set = set(self.periods)
        p_index = {period: idx for idx, period in enumerate(self.periods)}
        missing_components = [
            component_id
            for component_id in self.bom.components
            if component_id not in self.resources
        ]
        if missing_components:
            raise ValueError(f"BOM references unknown resources: {missing_components}")
        for resource_id, resource in self.resources.items():
            if len(resource.availability) != horizon:
                raise ValueError(
                    f"Resource {resource_id} availability length {len(resource.availability)} "
                    f"does not match periods length {horizon}."
                )
            if resource.unit_cost and len(resource.unit_cost) != horizon:
                raise ValueError(
                    f"Resource {resource_id} unit_cost length {len(resource.unit_cost)} "
                    f"does not match periods length {horizon}."
                )
        for contract_id, contract in self.demand.items():
            if len(contract.units) != horizon:
                raise ValueError(
                    f"Demand {contract_id} units length {len(contract.units)} "
                    f"does not match periods length {horizon}."
                )
            if contract.unit_revenue and len(contract.unit_revenue) != horizon:
                raise ValueError(
                    f"Demand {contract_id} unit_revenue length {len(contract.unit_revenue)} "
                    f"does not match periods length {horizon}."
                )
            if contract.late_penalty and len(contract.late_penalty) != horizon:
                raise ValueError(
                    f"Demand {contract_id} late_penalty length {len(contract.late_penalty)} "
                    f"does not match periods length {horizon}."
                )
        for option_id, option in self.options.items():
            for resource_id in option.deltas:
                if resource_id not in self.resources:
                    raise ValueError(
                        f"Option {option_id} references unknown resource {resource_id}."
                    )
            for required_id in option.requires or []:
                if required_id == option_id:
                    raise ValueError(f"Option {option_id} cannot require itself.")
                if required_id not in self.options:
                    raise ValueError(
                        f"Option {option_id} requires unknown option {required_id}."
                    )
            if option.earliest_start not in period_set or option.latest_start not in period_set:
                raise ValueError(
                    f"Option {option_id} has start outside periods."
                )
            if p_index[option.earliest_start] > p_index[option.latest_start]:
                raise ValueError(
                    f"Option {option_id} has earliest_start after latest_start."
                )
        return self
