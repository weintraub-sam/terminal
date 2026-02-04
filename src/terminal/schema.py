from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_HORIZON_QUARTERS = 8

_PERIOD_RE = re.compile(r"^(?:FY)?(?P<year>\d{2,4})?[-\s]?Q(?P<q>[1-4])$", re.IGNORECASE)
_PERIOD_RE_ALT = re.compile(r"^Q(?P<q>[1-4])[-/\s]?(?P<year>\d{2,4})$", re.IGNORECASE)
_RESOURCE_KINDS = {"component", "constraint", "budget"}


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        extra="ignore",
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


def _coerce_scalar_range(value: Any, default_units: Optional[str] = None) -> "ScalarRange":
    if isinstance(value, ScalarRange):
        if default_units and value.units == "units":
            value.units = default_units
        return value
    if isinstance(value, dict):
        if default_units and "units" not in value:
            value = {**value, "units": default_units}
        return ScalarRange(**value)
    number = _parse_number(value)
    if isinstance(number, (int, float)):
        return ScalarRange(
            low=float(number),
            base=float(number),
            high=float(number),
            units=default_units or "units",
        )
    return value


def _coerce_series(value: Any, default_units: Optional[str] = None) -> Dict[str, "ScalarRange"]:
    if value is None:
        return {}
    if isinstance(value, (list, tuple)):
        return {
            f"Q{i + 1}": _coerce_scalar_range(item, default_units)
            for i, item in enumerate(value)
        }
    if isinstance(value, dict):
        return {
            _normalize_period_key(key): _coerce_scalar_range(val, default_units)
            for key, val in value.items()
        }
    return value


def _parse_numeric_series(values: Iterable[Any]) -> List[float]:
    parsed: List[float] = []
    for raw in values:
        number = _parse_number(raw)
        if not isinstance(number, (int, float)):
            raise ValueError("Option delta series values must be numeric.")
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


class ScalarRange(BaseSchema):
    low: float = Field(..., description="Lower bound estimate")
    base: float = Field(..., description="Base/most likely estimate")
    high: float = Field(..., description="Upper bound estimate")
    units: str = Field("units", description="Units, e.g., 'units', 'USD_millions', 'fte'")
    confidence: float = Field(0.5, ge=0.0, le=1.0, description="Confidence score (0-1)")
    provenance: str = Field("unknown", description="Source, e.g., 'spreadsheet_X.csv', 'tribal_knowledge_Joe'")
    notes: Optional[str] = Field(None, description="Additional notes or assumptions")

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data: Any) -> Any:
        if isinstance(data, dict):
            alias_map = {
                "min": "low",
                "p10": "low",
                "low": "low",
                "p50": "base",
                "median": "base",
                "most_likely": "base",
                "base": "base",
                "p90": "high",
                "max": "high",
                "high": "high",
            }
            lowered = {str(key).lower(): value for key, value in data.items()}
            for alias, canonical in alias_map.items():
                if canonical not in data and alias in lowered:
                    data[canonical] = lowered[alias]
        return data

    @field_validator("low", "base", "high", mode="before")
    @classmethod
    def parse_range_numbers(cls, value: Any) -> Any:
        return _parse_number(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def parse_confidence(cls, value: Any) -> Any:
        parsed = _parse_number(value)
        if isinstance(parsed, (int, float)) and parsed > 1.0 and parsed <= 100.0:
            return float(parsed) / 100.0
        return parsed

    @model_validator(mode="after")
    def normalize_order(self) -> "ScalarRange":
        low = self.low
        base = self.base
        high = self.high
        if low > high:
            low, high = high, low
        if base < low or base > high:
            base = sorted([low, base, high])[1]
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "base", base)
        object.__setattr__(self, "high", high)
        return self


class Meta(BaseSchema):
    horizon_quarters: int = Field(DEFAULT_HORIZON_QUARTERS, description="Planning horizon")
    sku_id: str = Field("SKU1", description="SKU ID")
    currency: str = Field("USD", description="Currency code")
    created_at: Optional[str] = Field(None, description="Creation date")


class ResourceSource(BaseSchema):
    name: Optional[str] = Field(None, description="Human-friendly source name")
    units: Optional[str] = Field(None, description="Units for availability")
    availability: Dict[str, ScalarRange] = Field(..., description="Quarterly availability")
    unit_price: Dict[str, ScalarRange] = Field(
        default_factory=dict,
        description="Optional per-unit price by quarter.",
    )

    @field_validator("availability", mode="before")
    @classmethod
    def normalize_availability(cls, value: Any, info) -> Any:
        units = None
        if isinstance(info.data, dict):
            units = info.data.get("units")
        return _coerce_series(value, units)

    @field_validator("unit_price", mode="before")
    @classmethod
    def normalize_unit_price(cls, value: Any) -> Any:
        return _coerce_series(value, "USD_per_unit")


class Resource(BaseSchema):
    kind: str = Field(..., description="Resource kind: component, constraint, or budget")
    name: Optional[str] = Field(None, description="Human-friendly name")
    units: Optional[str] = Field(None, description="Default units for availability entries")
    availability: Dict[str, ScalarRange] = Field(..., description="Quarterly availability")
    sources: Dict[str, "ResourceSource"] = Field(
        default_factory=dict,
        description="Optional source-level availability and pricing (informational).",
    )

    @field_validator("kind")
    @classmethod
    def validate_kind(cls, value: str) -> str:
        if value not in _RESOURCE_KINDS:
            raise ValueError(f"Resource kind must be one of {_RESOURCE_KINDS}.")
        return value

    @field_validator("availability", mode="before")
    @classmethod
    def normalize_availability(cls, value: Any, info) -> Any:
        units = None
        if isinstance(info.data, dict):
            units = info.data.get("units")
        return _coerce_series(value, units)


class DemandContract(BaseSchema):
    contract_class: str = Field(..., description="Contract class name")
    enabled: bool = Field(True, description="Whether this contract is active")
    priority_weight: float = Field(1.0, ge=0.0, description="Priority for fulfillment, higher = more important")
    resource_multipliers: Dict[str, float] = Field(
        default_factory=dict,
        description="Multipliers for resource consumption, e.g., {'C1': 1.2}",
    )
    units: Dict[str, ScalarRange] = Field(..., description="Quarterly demand units")
    unit_revenue: Dict[str, ScalarRange] = Field(
        default_factory=dict,
        description="Optional per-unit revenue by quarter.",
    )

    @field_validator("units", mode="before")
    @classmethod
    def normalize_units(cls, value: Any) -> Any:
        return _coerce_series(value)

    @field_validator("unit_revenue", mode="before")
    @classmethod
    def normalize_unit_revenue(cls, value: Any) -> Any:
        return _coerce_series(value, "USD_per_unit")


class BOM(BaseSchema):
    components: Dict[str, float] = Field(..., description="Component resource ID -> units per SKU")

    @field_validator("components", mode="before")
    @classmethod
    def normalize_components(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: float(_parse_number(val)) for key, val in value.items()}
        return value


class Option(BaseSchema):
    description: Optional[str] = Field(None, description="Human-friendly description")
    type: Optional[str] = Field(None, description="Option type (build/buy/partner/finance)")
    earliest_start: str = Field(..., description="Earliest start quarter")
    latest_start: str = Field(..., description="Latest start quarter")
    exclusive_group: Optional[str] = Field(None, description="Mutually exclusive group ID")
    exclusive_window: Optional["ExclusiveWindow"] = Field(
        None, description="Optional time window for exclusivity within the group"
    )
    requires: List[str] = Field(
        default_factory=list,
        description="Option IDs that must be selected before this option can start",
    )
    deltas: Dict[str, List[float]] = Field(
        ...,
        description="Resource deltas as series relative to the option start quarter",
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


class ExclusiveWindow(BaseSchema):
    start: str = Field(..., description="Start quarter for exclusivity window")
    end: str = Field(..., description="End quarter for exclusivity window")

    @field_validator("start", "end", mode="before")
    @classmethod
    def normalize_quarters(cls, value: Any) -> Any:
        return _normalize_period_key(value)


class PatchOp(BaseSchema):
    op: str = Field(..., description="Patch op: replace | multiply | shift")
    path: str = Field(..., description="Patch path, e.g., demand[base].units.Q3.base")
    value: Any = Field(..., description="Patch value")


class Scenario(BaseSchema):
    scenario_id: str = Field(..., description="Scenario ID")
    description: Optional[str] = Field(None, description="Scenario description")
    risk_mode: Optional[str] = Field(None, description="Risk mode override")
    objective: Optional[str] = Field(None, description="Objective override")
    ops: List[PatchOp] = Field(default_factory=list, description="Patch operations")

    @field_validator("risk_mode")
    @classmethod
    def validate_risk_mode(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        value = value.strip().lower()
        if value not in {"optimistic", "base", "conservative"}:
            raise ValueError("risk_mode must be optimistic, base, or conservative.")
        return value

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        value = value.strip().lower()
        if value not in {"max_ship", "min_cum_backlog", "max_revenue"}:
            raise ValueError("objective must be max_ship, min_cum_backlog, or max_revenue.")
        return value


class PackScenario(BaseSchema):
    scenario: str = Field(..., description="Scenario ID")
    risk: str = Field("base", description="Risk mode")


class Pack(BaseSchema):
    pack_id: str = Field(..., description="Pack ID")
    scenarios: List[PackScenario] = Field(default_factory=list, description="Scenarios in order")


class Book(BaseSchema):
    meta: Meta = Field(..., description="Book metadata")
    quarters: List[str] = Field(..., description="Ordered list of quarters")
    resources: Dict[str, Resource] = Field(..., description="Resource registry")
    bom: BOM = Field(..., description="Bill of materials for the SKU")
    demand: Dict[str, DemandContract] = Field(..., description="Demand contracts")
    options: Dict[str, Option] = Field(default_factory=dict, description="Options ledger")

    @field_validator("quarters", mode="before")
    @classmethod
    def normalize_quarters(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return [_normalize_period_key(item) for item in value]
        return value

    @model_validator(mode="after")
    def validate_book(self) -> "Book":
        if self.meta.horizon_quarters != len(self.quarters):
            raise ValueError("meta.horizon_quarters must match the length of quarters.")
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
        for resource_id, resource in self.resources.items():
            missing = quarter_set.difference(resource.availability)
            if missing:
                missing_availability[resource_id] = sorted(missing)
        if missing_availability:
            raise ValueError(
                "Resources missing availability entries for quarters: "
                f"{missing_availability}"
            )
        missing_demand: Dict[str, List[str]] = {}
        missing_revenue: Dict[str, List[str]] = {}
        for contract_id, contract in self.demand.items():
            missing = quarter_set.difference(contract.units)
            if missing:
                missing_demand[contract_id] = sorted(missing)
            if contract.unit_revenue:
                missing_price = quarter_set.difference(contract.unit_revenue)
                if missing_price:
                    missing_revenue[contract_id] = sorted(missing_price)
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
            if option.earliest_start not in quarter_set or option.latest_start not in quarter_set:
                raise ValueError(
                    f"Option {option_id} has start outside quarters."
                )
            if q_index[option.earliest_start] > q_index[option.latest_start]:
                raise ValueError(
                    f"Option {option_id} has earliest_start after latest_start."
                )
            if option.exclusive_window:
                start = option.exclusive_window.start
                end = option.exclusive_window.end
                if start not in quarter_set or end not in quarter_set:
                    raise ValueError(
                        f"Option {option_id} has exclusive_window outside quarters."
                    )
                if q_index[start] > q_index[end]:
                    raise ValueError(
                        f"Option {option_id} has exclusive_window with start after end."
                    )
        return self
