import json

import pytest

from experiments.sql_corpus import (
    CORPUS_PATH,
    CORPUS_PATHS,
    load_corpus,
    run_corpus,
)


def test_corpus_is_valid_and_covers_the_gate():
    corpus = load_corpus()
    ids = {case["id"] for case in corpus["cases"]}
    assert len(ids) == len(corpus["cases"])
    assert {
        "select-projection",
        "vector-l2-order",
        "aggregate-summary",
        "transaction-rollback",
        "savepoint-recover",
        "transaction-abort",
        "explain-vector",
        "join-inner",
        "join-left",
        "join-right",
        "join-full",
        "join-using",
        "cte-basic",
        "cte-join",
        "subquery-scalar",
        "subquery-in",
        "subquery-exists",
        "explain-join",
        "catalog-pg-class",
        "catalog-pg-attribute",
        "catalog-join",
        "catalog-functions",
        "catalog-pg-index",
        "catalog-pg-constraint",
        "catalog-pg-indexes",
        "catalog-index-join",
        "insert-returning",
        "update-returning",
        "delete-returning",
        "returning-empty",
        "error-returning-unknown-column",
        "error-ambiguous-column",
    } <= ids


def test_corpus_passes_against_the_engine():
    receipt = run_corpus(write=False)
    assert receipt["format"] == "mycelium-sql-corpus@1"
    assert receipt["dialect"] == "postgres"
    assert receipt["cases"]["failed"] == 0
    assert receipt["cases"]["passed"] == receipt["cases"]["total"]
    assert receipt["cases"]["total"] >= 30
    assert len(receipt["corpus_sha256"]) == 64


def test_mysql_corpus_is_valid_and_covers_the_gate():
    corpus = load_corpus(CORPUS_PATHS["mysql"])
    ids = {case["id"] for case in corpus["cases"]}
    assert {
        "select-backticks",
        "select-limit-offset-comma",
        "select-limit-question-params",
        "select-hash-comment",
        "select-question-params",
        "select-concat-ifnull",
        "select-backslash-string",
        "show-tables",
        "insert-backticks",
        "insert-question-params",
        "update-question-params",
        "delete-backticks",
        "join-backticks",
        "group-by-backticks",
        "error-unknown-column",
        "json-table-basic",
        "json-table-nested",
        "group-concat",
    } <= ids


def test_mysql_corpus_passes_against_the_engine():
    receipt = run_corpus(CORPUS_PATHS["mysql"], write=False)
    assert receipt["dialect"] == "mysql"
    assert receipt["cases"]["failed"] == 0
    assert receipt["cases"]["passed"] == receipt["cases"]["total"] == 106
    assert len(receipt["corpus_sha256"]) == 64


def test_corpus_rejects_dialect_mismatch():
    with pytest.raises(ValueError, match="SQL corpus dialect is 'mysql'"):
        load_corpus(CORPUS_PATHS["mysql"], dialect="postgres")


def test_corpus_rejects_duplicate_case_ids(tmp_path):
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    corpus["cases"].append(corpus["cases"][0])
    path = tmp_path / "duplicate.json"
    path.write_text(json.dumps(corpus), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate corpus case id"):
        load_corpus(path)


def test_a_corpus_case_is_semantics_unless_it_says_otherwise():
    corpus = load_corpus(CORPUS_PATHS["postgres"], "postgres")
    lanes = [case.get("lane", "semantics") for case in corpus["cases"]]
    assert lanes.count("semantics") == 115
    assert lanes.count("execution") == 5


def test_every_dialect_marks_only_plan_cases_as_execution():
    expected = {"postgres": 5, "mysql": 2, "sqlite": 1}
    for name, count in expected.items():
        corpus = load_corpus(CORPUS_PATHS[name], name)
        execution = [c for c in corpus["cases"] if c.get("lane") == "execution"]
        assert len(execution) == count, name
        for case in execution:
            # An execution tag must be earned by pinning a plan, not by habit.
            assert any(
                "EXPLAIN" in step["sql"].upper() for step in case["steps"]
            ), case["id"]


def test_an_unknown_corpus_lane_is_rejected(tmp_path):
    corpus = json.loads(CORPUS_PATHS["sqlite"].read_text())
    corpus["cases"][0]["lane"] = "fastest"
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus))
    with pytest.raises(ValueError, match="lane must be one of"):
        load_corpus(path, "sqlite")
