from terminal.patches import apply_ops


def test_apply_replace_list_in_list():
    data = {"foo": [[1, 2], [3, 4]]}
    ops = [{"op": "replace", "path": "foo[0]", "value": [9, 9]}]
    result = apply_ops(data, ops)

    assert result["foo"][0] == [9, 9]
    assert result["foo"][1] == [3, 4]
    assert data["foo"][0] == [1, 2]


def test_shift_preserves_length():
    data = {"foo": [1, 2, 3, 4]}
    result = apply_ops(data, [{"op": "shift", "path": "foo", "value": 2}])
    assert result["foo"] == [0.0, 0.0, 1, 2]

    result_left = apply_ops(data, [{"op": "shift", "path": "foo", "value": -2}])
    assert result_left["foo"] == [3, 4, 0.0, 0.0]
