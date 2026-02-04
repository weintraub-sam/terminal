from terminal.catalog import build_catalog
from terminal.schema import Book
from terminal.validation import validate_book_payload


def _base_book():
    periods = ["2026-01", "2026-02"]
    return {
        "periods": periods,
        "assumptions": ["test"],
        "resources": {"C1": {"kind": "component", "availability": [1, 1]}},
        "bom": {"components": {"C1": 1}},
        "demand": {"D1": {"units": [1, 1]}},
        "options": {
            "O1": {
                "earliest_start": "2026-01",
                "latest_start": "2026-02",
                "deltas": {"C1": [0.0, 0.0]},
            }
        },
        "objective": "max_ship",
    }


def test_validate_rejects_unwhitelisted_path():
    book = _base_book()
    scenario = {
        "scenario_id": "bad-path",
        "ops": [{"op": "replace", "path": "demand[D1].units[0]", "value": 5}],
    }
    errors = validate_book_payload(book, scenario)
    assert any("patchable_paths" in err.get("msg", "") for err in errors)


def test_catalog_patchable_paths_contains_expected_ids():
    book = Book.model_validate(_base_book())
    catalog = build_catalog(book)
    paths = set(catalog["patchable_paths"])
    assert "resources[C1].availability" in paths
    assert "demand[D1].units" in paths
    assert "options[O1].deltas[C1]" in paths
