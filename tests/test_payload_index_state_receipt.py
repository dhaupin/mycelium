import json

from experiments.payload_index_state import build


def test_payload_index_state_receipt(tmp_path):
    output = tmp_path / "receipt.json"
    report = build(output)
    assert report["checks"] == {
        "round_trip": True,
        "candidates_match": True,
        "binary_smaller": True,
    }
    assert report["binary_bytes"] < report["json_bytes"]
    assert report["saved_percent"] > 50
    assert json.loads(output.read_text())["schema"] == "mycelium-payload-index-state@1"
