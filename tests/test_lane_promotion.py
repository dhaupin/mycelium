"""T41: promotion dry-run tests."""

from experiments.build_web import build_lanes
from experiments.lane_promotion import DEFAULT_LANE, CHALLENGER_LANE, build_report


def test_promotion_vote_is_advisory_and_has_a_quorum():
    report = build_report()
    assert report["simulation"] is True
    assert report["binding"] is False
    assert report["proposal"]["from"] == DEFAULT_LANE
    assert report["proposal"]["to"] == CHALLENGER_LANE
    assert report["tally"]["total"] == 24
    assert sum(report["tally"]["counts"].values()) == 24
    assert report["tally"]["quorum_met"] is True
    assert report["recommendation"] in (f"keep-{DEFAULT_LANE}", f"promote-{CHALLENGER_LANE}")
    assert report["jev"]["used"] is False


def test_leaderboard_marks_the_promotion_as_a_simulation():
    page = build_lanes()
    assert "Promotion dry run" in page
    assert "Simulated role panel, not a community vote" in page
    assert "binding</span> False" in page
