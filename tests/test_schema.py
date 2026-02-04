import pytest

from terminal.schema import Book


def _base_book(periods=None):
    periods = periods or ["2026-01", "2026-02"]
    availability = [1 for _ in periods]
    demand_units = [1 for _ in periods]
    return {
        "periods": periods,
        "assumptions": ["test"],
        "resources": {"C1": {"kind": "component", "availability": availability}},
        "bom": {"components": {"C1": 1}},
        "demand": {
            "D1": {"priority_weight": 1.0, "resource_multipliers": {}, "units": demand_units}
        },
        "options": {},
        "objective": "max_ship",
    }

def test_duplicate_periods():
    data = _base_book(["2026-01", "2026-01"])
    with pytest.raises(ValueError, match="duplicates"):
        Book.model_validate(data)

def test_resource_availability_length_mismatch():
    data = _base_book()
    data["resources"]["C1"]["availability"] = [1]
    with pytest.raises(ValueError, match="availability length"):
        Book.model_validate(data)


def test_demand_units_length_mismatch():
    data = _base_book()
    data["demand"]["D1"]["units"] = [1]
    with pytest.raises(ValueError, match="units length"):
        Book.model_validate(data)

def test_option_start_outside_periods():
    data = _base_book()
    data["options"] = {
        "opt1": {
            "earliest_start": "2026-03",
            "latest_start": "2026-03",
            "deltas": {"C1": [1.0]},
        }
    }
    with pytest.raises(ValueError, match="start outside periods"):
        Book.model_validate(data)


def test_option_start_order():
    data = _base_book()
    data["options"] = {
        "opt1": {
            "earliest_start": "2026-02",
            "latest_start": "2026-01",
            "deltas": {"C1": [1.0]},
        }
    }
    with pytest.raises(ValueError, match="earliest_start after latest_start"):
        Book.model_validate(data)


def test_option_requires_unknown():
    data = _base_book()
    data["options"] = {
        "opt1": {
            "earliest_start": "2026-01",
            "latest_start": "2026-02",
            "requires": ["opt2"],
            "deltas": {"C1": [1.0]},
        }
    }
    with pytest.raises(ValueError, match="requires unknown option"):
        Book.model_validate(data)


def test_objective_validation():
    data = _base_book()
    data["objective"] = "bogus"
    with pytest.raises(ValueError, match="objective must be one of"):
        Book.model_validate(data)
