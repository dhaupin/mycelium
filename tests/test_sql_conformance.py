from experiments.sql_conformance import (
    DIALECTS,
    SHARED_CASES,
    load_unsupported,
    run,
)


def test_shared_cases_pass_on_every_dialect():
    receipt = run()
    assert receipt["format"] == "mycelium-sql-conformance@1"
    assert receipt["cases"] == len(SHARED_CASES)
    for dialect in DIALECTS:
        counts = receipt["dialects"][dialect]
        assert counts["failed"] == 0
        assert counts["passed"] == counts["cases"] == len(SHARED_CASES)


def test_shared_cases_cover_the_common_surface():
    ids = {case["id"] for case in SHARED_CASES}
    assert {
        "select-basic",
        "filter-and",
        "filter-in",
        "filter-between",
        "filter-is-null",
        "filter-like",
        "distinct",
        "aggregate",
        "join",
        "cte",
        "vector-order",
        "window",
        "case",
        "count",
        "scalar-functions",
    } <= ids


def test_explain_snapshots_agree():
    receipt = run()
    for dialect in DIALECTS:
        explain = receipt["dialects"][dialect]["explain"]
        assert explain["scan"]["strategy"] == "scan"
        assert explain["scan"]["table"] == "documents"
        if dialect == "mysql":
            # MySQL text comparison uses a case-insensitive collation, so the
            # byte-ordered payload index cannot honor the predicate.
            assert explain["scan"]["where_pushdown"] is False
            assert explain["scan"]["fallback"] == "where_not_pushable"
        else:
            assert explain["scan"]["where_pushdown"] is True
        assert explain["vector"]["strategy"] == "vector_search"
        assert explain["vector"]["k"] == 2
        assert explain["vector"]["vector_order"] == {
            "descending": False,
            "metric": "l2",
        }


def test_unsupported_manifests_are_valid_and_explicit():
    expected = {
        # T434 removes the `arrays` placeholder and records the two limits
        # that remain: ANY over a subquery, and array lower-bound metadata.
        # T444 adds `temp-table-in-transaction` as a later item; T464 adds
        # `fetch-with-ties`; T465 adds the four ordered-set limits (window,
        # DISTINCT, non-numeric percentiles, hypothetical-set aggregates).
        # T483 adds `json-populate-record`.
        "postgres": {"later": 11, "never": 11},
        # T419 records `row-values` as a deliberate later item in both lanes;
        # T442/T443 add the PostgreSQL-only grouping-set and locking variants;
        # T464 adds `standard-paging`; T465 adds `within-group`.
        "mysql": {"later": 2, "never": 18},
        "sqlite": {"later": 1, "never": 9},
    }
    for dialect in DIALECTS:
        manifest = load_unsupported(dialect)
        assert manifest["version"] == 1
        assert manifest["dialect"] == dialect
        statuses = {"later": 0, "never": 0}
        for feature in manifest["features"]:
            assert feature["reason"]
            statuses[feature["status"]] += 1
        assert statuses == expected[dialect]
