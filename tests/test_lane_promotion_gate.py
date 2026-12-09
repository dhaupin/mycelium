from experiments.lane_promotion_gate import CANDIDATE, DEFAULT, evaluate


def test_evidence_ready_but_not_binding():
    report = evaluate()
    assert report["default"] == DEFAULT
    assert report["candidate"] == CANDIDATE
    assert report["evidence_ready"] is True
    assert report["gates"]["second_corpus"] is True
    assert report["gates"]["node_conformance"] is True
    assert report["gates"]["sharded_portable"] is True
    assert report["gates"]["real_votes"] is False
    assert report["ready_for_binding"] is False
    assert report["binding"] is False
    assert report["default_changed"] is False
