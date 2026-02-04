from terminal.patches import apply_ops


def test_apply_replace_list_in_list():
    data = {"foo": [[1, 2], [3, 4]]}
    ops = [{"op": "replace", "path": "foo[0]", "value": [9, 9]}]
    result = apply_ops(data, ops)

    assert result["foo"][0] == [9, 9]
    assert result["foo"][1] == [3, 4]
    assert data["foo"][0] == [1, 2]
