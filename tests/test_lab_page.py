"""T43: browser lab is local-only and opt-in."""

from experiments.build_web import build_lab


def test_browser_lab_is_local_only_and_opt_in():
    page = build_lab()
    assert "Browser lab" in page
    assert "Use this device for this job" in page
    assert "no upload endpoint" in page
    assert "no background" in page
    assert "fetch(" not in page
    assert "XMLHttpRequest" not in page
    assert "<form" not in page
    assert "lane-lab-worker.mjs" in page
    assert 'id="runs"' in page
    assert 'id="highRecall"' in page
    assert "High-recall lanes (opt-in)" in page
    assert "highRecall: highRecallInput.checked" in page
    assert "rows.length === 62" in page
    assert "run-progress" in page
    assert "5,600" in page
