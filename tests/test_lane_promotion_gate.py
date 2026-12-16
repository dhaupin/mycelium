from experiments.lane_promotion_gate import CANDIDATE, DEFAULT, evaluate


def test_evidence_ready_with_maintainer_decision():
    report = evaluate()
    assert report["default"] == DEFAULT
    assert report["candidate"] == CANDIDATE
    assert report["evidence_ready"] is True
    assert report["gates"]["second_corpus"] is True
    assert report["gates"]["node_conformance"] is True
    assert report["gates"]["sharded_portable"] is True
    assert report["gates"]["real_votes"] is False
    assert report["gates"]["maintainer_decision"] is True
    assert report["gates"]["maintainer_signoff"] is True
    assert report["ready_for_binding"] is True
    assert report["binding"] is True
    assert report["default_changed"] is False
    assert report["decision"]["result"] == f"keep-{DEFAULT}"
