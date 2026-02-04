from terminal.solver import solve_instance


def test_backlog_can_catch_up():
    instance = {
        "periods": ["p1", "p2"],
        "resources": {
            "R1": {
                "kind": "constraint",
                "availability": [0, 10],
                "unit_cost": [0, 0],
            }
        },
        "bom": {},
        "demand": {
            "D1": {
                "selectable": False,
                "priority_weight": 1.0,
                "resource_multipliers": {},
                "units": [10, 0],
                "unit_revenue": [1.0, 1.0],
                "late_penalty": [0.0, 0.0],
            }
        },
        "options": {},
        "objective": "max_ship",
        "manifest": {"objective": "max_ship"},
    }

    results = solve_instance(instance)
    assert results["ship_by_contract"]["D1"][1] == 10.0
    assert results["backlog_by_contract"]["D1"][1] == 0.0
