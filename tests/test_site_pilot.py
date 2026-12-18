from experiments.site_pilot import run_pilot


def test_site_pilot_receipt_covers_local_checks(tmp_path):
    result = run_pilot(
        tmp_path,
        count=64,
        dim=16,
        queries=4,
        k=3,
        offline_seconds=0,
    )

    assert result["format"] == "mycelium-site-pilot@1"
    assert result["ok"] is True, result["errors"]
    assert result["errors"] == []
    assert result["corpus"]["vectors"] == 64
    assert result["corpus"]["dim"] == 16
    assert result["checks"]["build"]["verify_ok"] is True
    assert result["checks"]["search"]["matches"] == 12
    assert result["checks"]["writer_restart"]["count_after_restart"] >= 8
    assert result["checks"]["writer_restart"]["verify_ok"] is True
    assert result["checks"]["replica"]["ok"] is True
    assert result["checks"]["replica"]["readonly"] is True
    assert result["checks"]["backup_restore"]["ok"] is True
    assert result["checks"]["backup_restore"]["count"] >= 64
    assert result["checks"]["verify"]["ok"] is True
