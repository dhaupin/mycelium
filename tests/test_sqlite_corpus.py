"""SQ0/SQ1 checks: the SQLite corpus exists and now passes."""

from __future__ import annotations

import json

from experiments.sql_corpus import load_corpus, run_corpus
from experiments.sqlite_corpus import CORPUS_PATH, main, plan
from mycelium_ext.adapters.sql.dialect import DIALECTS, get_dialect


def test_sqlite_dialect_is_implemented():
    assert "sqlite" in DIALECTS
    dialect = get_dialect("sqlite")
    assert dialect.question_params is True
    assert dialect.limit_offset_comma is True
    assert dialect.returning is True
    assert dialect.supports_function("typeof")


def test_sqlite_corpus_shape():
    corpus = load_corpus(CORPUS_PATH, "sqlite")
    assert corpus["dialect"] == "sqlite"
    assert len(corpus["cases"]) == 69
    assert sum(len(case["steps"]) for case in corpus["cases"]) == 202
    assert corpus["notes"]["file_format"].startswith("No .sqlite file")


def test_sqlite_corpus_passes():
    receipt = run_corpus(CORPUS_PATH, dialect="sqlite", write=False)
    assert receipt["cases"] == {"total": 69, "passed": 69, "failed": 0}
    assert receipt["failures"] == []


def test_sqlite_plan_receipt(tmp_path):
    out = tmp_path / "plan.json"
    assert main(["--out", str(out)]) == 0
    receipt = json.loads(out.read_text(encoding="utf-8"))
    assert receipt["format"] == "mycelium-sqlite-corpus-plan@1"
    assert receipt["implemented"] is True
    assert receipt["next_gate"] == "done"
    assert receipt["cases"] == {"total": 69, "steps": 202}
    assert receipt["planned"]["total"] == 0
    assert receipt["planned"]["by_gate"] == {}
    assert receipt["implemented_features"]["total"] == 22
    # T419 records `row-values` as a deliberate later item; T464 adds
    # `standard-paging`; T465 adds `within-group`.
    assert receipt["unsupported"]["total"] == 10
    assert receipt["unsupported"]["by_status"] == {"later": 1, "never": 9}
    assert len(receipt["case_ids"]) == len(set(receipt["case_ids"]))
    assert plan()["corpus_sha256"] == receipt["corpus_sha256"]
