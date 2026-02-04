from terminal.evidence import build_con_rows, build_obj_terms, build_var_values
from terminal.solver import solve_instance


def _instance():
    return {
        "periods": ["p1", "p2"],
        "resources": {
            "R1": {
                "kind": "constraint",
                "availability": [5, 5],
                "unit_cost": [0, 0],
            }
        },
        "bom": {},
        "demand": {
            "D1": {
                "selectable": False,
                "priority_weight": 1.0,
                "resource_multipliers": {},
                "units": [3, 3],
                "unit_revenue": [1.0, 1.0],
                "late_penalty": [0.0, 0.0],
            }
        },
        "options": {},
        "objective": "max_ship",
        "manifest": {"objective": "max_ship"},
    }


def test_evidence_row_keys_are_unique():
    instance = _instance()
    results = solve_instance(instance)

    var_values = build_var_values(instance, results)
    con_rows = build_con_rows(instance, results)
    obj_terms = build_obj_terms(instance, results)

    var_keys = {
        (row.get("var"), row.get("contract"), row.get("option"), row.get("t"), row.get("period"))
        for row in var_values
    }
    assert len(var_keys) == len(var_values)

    con_keys = {
        (row.get("family"), row.get("resource"), row.get("t"), row.get("period"))
        for row in con_rows
    }
    assert len(con_keys) == len(con_rows)

    obj_keys = {(row.get("term"), str(row.get("keys")), row.get("var")) for row in obj_terms}
    assert len(obj_keys) == len(obj_terms)
