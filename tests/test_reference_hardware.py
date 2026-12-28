"""Hardware class comparison shared by the regression gates."""

from experiments import reference_hardware as rh

RUNNER = {"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6}


def test_the_same_shape_passes_whatever_the_cpu_model():
    # GitHub's hosted pool rotates CPU models between runs; a legitimate pair
    # must not flake because of that.
    other = {"cpu": "Intel(R) Xeon(R) Platinum 8370C", "cores": 4, "ram_gb": 16.0}
    assert rh.mismatch(RUNNER, other) is None


def test_a_different_core_count_is_a_mismatch():
    assert "cores differ" in rh.mismatch(RUNNER, {**RUNNER, "cores": 8})


def test_ram_beyond_tolerance_is_a_mismatch():
    laptop = {**RUNNER, "ram_gb": 7.8}
    assert "ram_gb differs" in rh.mismatch(RUNNER, laptop)


def test_ram_within_tolerance_passes():
    assert rh.mismatch(RUNNER, {**RUNNER, "ram_gb": 17.0}) is None


def test_unrecorded_hardware_is_not_comparable_but_not_a_mismatch():
    summary = rh.summary({}, RUNNER)
    assert summary["comparable"] is False
    assert summary["mismatch"] is None
    assert summary["baseline"] == "unrecorded"


def test_describe_names_the_shape():
    assert rh.describe(RUNNER) == "4 cores, 15.6 GB, AMD EPYC 9B14"
