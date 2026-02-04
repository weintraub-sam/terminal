from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_PERIOD_RE = re.compile(r"^(?:FY)?(?P<year>\d{2,4})?[-\s]?Q(?P<q>[1-4])$", re.IGNORECASE)
_PERIOD_RE_ALT = re.compile(r"^Q(?P<q>[1-4])[-/\s]?(?P<year>\d{2,4})$", re.IGNORECASE)
_RESOURCE_KINDS = {"component", "constraint", "budget", "stock"}
_OBJECTIVES = {"max_ship", "min_cum_backlog", "max_revenue"}


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )


def _parse_number(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return value
        is_percent = text.endswith("%")
        if is_percent:
            text = text[:-1]
        text = text.replace(",", "")
        try:
            number = float(text)
        except ValueError:
            return value
        return number / 100.0 if is_percent else number
    return value


def _normalize_period_key(key: Any) -> str:
    if isinstance(key, int):
        return f"Q{key}"
    if isinstance(key, float) and key.is_integer():
        return f"Q{int(key)}"
    text = str(key).strip()
    if not text:
        return text
    compact = text.replace(" ", "")
    match = _PERIOD_RE.match(compact)
    if not match:
        match = _PERIOD_RE_ALT.match(compact)
    if not match:
        return text
    quarter = match.group("q")
    year = match.group("year")
    if not year:
        return f"Q{quarter}"
    prefix = "FY" if compact.upper().startswith("FY") else ""
    return f"{prefix}{year}-Q{quarter}"


def _coerce_series(value: Any) -> Dict[str, float]:
    if value is None:
        return {}
    if isinstance(value, (list, tuple)):
        return {
            f"Q{i + 1}": float(_parse_number(item))
            for i, item in enumerate(value)
        }
    if isinstance(value, dict):
        return {
            _normalize_period_key(key): float(_parse_number(val))
            for key, val in value.items()
        }
    number = _parse_number(value)
    if isinstance(number, (int, float)):
        return {"Q1": float(number)}
    return value


def _parse_numeric_series(values: Iterable[Any]) -> List[float]:
    parsed: List[float] = []
    for raw in values:
        number = _parse_number(raw)
        if not isinstance(number, (int, float)):
            raise ValueError("Series values must be numeric.")
        parsed.append(float(number))
    return parsed


def _coerce_delta_series(value: Any) -> List[float]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return _parse_numeric_series(value)
    if isinstance(value, dict):
        return _parse_numeric_series(value.values())
    number = _parse_number(value)
    if isinstance(number, (int, float)):
        return [float(number)]
    return value


class Resource(BaseSchema):
    kind: str = Field(..., description="Resource kind: component, constraint, or budget")
    availability: Dict[str, float] = Field(..., description="Availability by period")
    unit_cost: Dict[str, float] = Field(
        default_factory=dict,
        description="Cost per unit by period (optional)",
    )

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, value: str) -> str:
        if value not in _RESOURCE_KINDS:
            raise ValueError(f"Resource kind must be one of {_RESOURCE_KINDS}.")
        return value

    @field_validator("availability", mode="before")
    @classmethod
    def normalize_availability(cls, value: Any) -> Any:
        return _coerce_series(value)

    @field_validator("unit_cost", mode="before")
    @classmethod
    def normalize_unit_cost(cls, value: Any) -> Any:
        return _coerce_series(value)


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
    units: Dict[str, float] = Field(..., description="Demand by period")
    unit_revenue: Dict[str, float] = Field(
        default_factory=dict,
        description="Revenue per unit by period (optional)",
    )
    late_penalty: Dict[str, float] = Field(
        default_factory=dict,
        description="Penalty per unit of backlog by period (optional)",
    )
    downpayment: Dict[str, Dict[str, float]] = Field(
        default_factory=dict,
        description="Resource deltas applied if the contract is accepted.",
    )

    @field_validator("units", mode="before")
    @classmethod
    def normalize_units(cls, value: Any) -> Any:
        return _coerce_series(value)

    @field_validator("unit_revenue", mode="before")
    @classmethod
    def normalize_unit_revenue(cls, value: Any) -> Any:
        return _coerce_series(value)

    @field_validator("late_penalty", mode="before")
    @classmethod
    def normalize_late_penalty(cls, value: Any) -> Any:
        return _coerce_series(value)

    @field_validator("downpayment", mode="before")
    @classmethod
    def normalize_downpayment(cls, value: Any) -> Any:
        if value is None:
            return {}
        if isinstance(value, dict):
            return {key: _coerce_series(series) for key, series in value.items()}
        return value


class BOM(BaseSchema):
    components: Dict[str, float] = Field(..., description="Component resource ID -> units per SKU")

    @field_validator("components", mode="before")
    @classmethod
    def normalize_components(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: float(_parse_number(val)) for key, val in value.items()}
        return value


class Option(BaseSchema):
    enabled: bool = Field(True, description="If false, the option cannot be selected")
    must_select: bool = Field(False, description="If true, the option must be selected")
    option_cost: float = Field(0.0, description="Objective penalty applied if the option is selected")
    earliest_start: str = Field(..., description="Earliest start period")
    latest_start: str = Field(..., description="Latest start period")
    exclusive_group: Optional[str] = Field(None, description="Mutually exclusive group ID")
    requires: List[str] = Field(
        default_factory=list,
        description="Option IDs that must be selected before this option can start",
    )
    requires_selected: List[str] = Field(
        default_factory=list,
        description="Option IDs that must be selected at some time if this option is selected",
    )
    deltas: Dict[str, List[float]] = Field(
        ..., description="Resource deltas relative to the option start period"
    )

    @field_validator("earliest_start", "latest_start", mode="before")
    @classmethod
    def normalize_start_quarters(cls, value: Any) -> Any:
        return _normalize_period_key(value)

    @field_validator("deltas", mode="before")
    @classmethod
    def normalize_deltas(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: _coerce_delta_series(series) for key, series in value.items()}
        return value


class PatchOp(BaseSchema):
    op: str = Field(..., description="Patch op: replace | multiply | shift")
    path: str = Field(..., description="Patch path, e.g., demand[base].units.Q3")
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
    quarters: List[str] = Field(..., description="Ordered list of periods")
    assumptions: List[str] = Field(default_factory=list, description="Business assumptions")
    resources: Dict[str, Resource] = Field(..., description="Resource registry")
    bom: BOM = Field(..., description="Bill of materials for the base SKU")
    demand: Dict[str, DemandContract] = Field(..., description="Demand contracts")
    options: Dict[str, Option] = Field(default_factory=dict, description="Options ledger")
    objective: str = Field("max_ship", description="Default objective")

    @field_validator("quarters", mode="before")
    @classmethod
    def normalize_quarters(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return [_normalize_period_key(item) for item in value]
        return value

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in _OBJECTIVES:
            raise ValueError(f"objective must be one of {_OBJECTIVES}.")
        return value

    @model_validator(mode="after")
    def validate_book(self) -> "Book":
        quarter_counts = Counter(self.quarters)
        duplicates = [quarter for quarter, count in quarter_counts.items() if count > 1]
        if duplicates:
            raise ValueError(
                f"quarters must be unique after normalization; duplicates: {duplicates}"
            )
        quarter_set = set(self.quarters)
        q_index = {quarter: idx for idx, quarter in enumerate(self.quarters)}
        missing_components = [
            component_id
            for component_id in self.bom.components
            if component_id not in self.resources
        ]
        if missing_components:
            raise ValueError(f"BOM references unknown resources: {missing_components}")
        missing_availability: Dict[str, List[str]] = {}
        missing_cost: Dict[str, List[str]] = {}
        for resource_id, resource in self.resources.items():
            missing = quarter_set.difference(resource.availability)
            if missing:
                missing_availability[resource_id] = sorted(missing)
            if resource.unit_cost:
                missing_unit_cost = quarter_set.difference(resource.unit_cost)
                if missing_unit_cost:
                    missing_cost[resource_id] = sorted(missing_unit_cost)
        if missing_availability:
            raise ValueError(
                "Resources missing availability entries for quarters: "
                f"{missing_availability}"
            )
        if missing_cost:
            raise ValueError(
                "Resources missing unit_cost entries for quarters: "
                f"{missing_cost}"
            )
        missing_demand: Dict[str, List[str]] = {}
        missing_revenue: Dict[str, List[str]] = {}
        missing_penalty: Dict[str, List[str]] = {}
        missing_downpayment: Dict[str, Dict[str, List[str]]] = {}
        for contract_id, contract in self.demand.items():
            missing = quarter_set.difference(contract.units)
            if missing:
                missing_demand[contract_id] = sorted(missing)
            if contract.unit_revenue:
                missing_price = quarter_set.difference(contract.unit_revenue)
                if missing_price:
                    missing_revenue[contract_id] = sorted(missing_price)
            if contract.late_penalty:
                missing_late = quarter_set.difference(contract.late_penalty)
                if missing_late:
                    missing_penalty[contract_id] = sorted(missing_late)
            if contract.downpayment:
                for resource_id, series in contract.downpayment.items():
                    if resource_id not in self.resources:
                        raise ValueError(
                            f"Contract {contract_id} references unknown resource {resource_id}."
                        )
                    missing_dp = quarter_set.difference(series)
                    if missing_dp:
                        missing_downpayment.setdefault(contract_id, {})[resource_id] = sorted(
                            missing_dp
                        )
        if missing_demand:
            raise ValueError(
                "Demand contracts missing unit entries for quarters: "
                f"{missing_demand}"
            )
        if missing_revenue:
            raise ValueError(
                "Demand contracts missing unit_revenue entries for quarters: "
                f"{missing_revenue}"
            )
        if missing_penalty:
            raise ValueError(
                "Demand contracts missing late_penalty entries for quarters: "
                f"{missing_penalty}"
            )
        if missing_downpayment:
            raise ValueError(
                "Demand contracts missing downpayment entries for quarters: "
                f"{missing_downpayment}"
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
            for required_id in option.requires_selected or []:
                if required_id == option_id:
                    raise ValueError(
                        f"Option {option_id} cannot require itself (requires_selected)."
                    )
                if required_id not in self.options:
                    raise ValueError(
                        f"Option {option_id} requires unknown option {required_id} (requires_selected)."
                    )
            if option.earliest_start not in quarter_set or option.latest_start not in quarter_set:
                raise ValueError(
                    f"Option {option_id} has start outside quarters."
                )
            if q_index[option.earliest_start] > q_index[option.latest_start]:
                raise ValueError(
                    f"Option {option_id} has earliest_start after latest_start."
                )
        return self
