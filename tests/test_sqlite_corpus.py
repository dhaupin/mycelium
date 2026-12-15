"""SQ0 checks: the SQLite/D1 corpus is collected and honestly marked planned."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from experiments.sql_corpus import load_corpus, run_corpus
from experiments.sqlite_corpus import CORPUS_PATH, main, plan
from mycelium.sql.dialect import DIALECTS


def test_sqlite_is_not_implemented():
    assert "sqlite" not in DIALECTS
    with pytest.raises(ValueError, match="dialect must be one of"):
        load_corpus(CORPUS_PATH)
    with pytest.raises(ValueError, match="planned but not implemented"):
        run_corpus(CORPUS_PATH, dialect="sqlite")


def test_sqlite_corpus_shape():
    corpus = load_corpus(CORPUS_PATH, "sqlite", allow_planned=True)
    assert corpus["dialect"] == "sqlite"
    assert len(corpus["cases"]) == 21
    assert sum(len(case["steps"]) for case in corpus["cases"]) == 29
    assert corpus["notes"]["file_format"].startswith("No .sqlite file")


def test_sqlite_plan_receipt(tmp_path):
    out = tmp_path / "plan.json"
    assert main(["--out", str(out)]) == 0
    receipt = json.loads(out.read_text(encoding="utf-8"))
    assert receipt["format"] == "mycelium-sqlite-corpus-plan@1"
    assert receipt["implemented"] is False
    assert receipt["next_gate"] == "SQ1"
    assert receipt["cases"] == {"total": 21, "steps": 29}
    assert receipt["planned"]["total"] == 14
    assert receipt["planned"]["by_gate"] == {"SQ2": 2, "SQ3": 7, "SQ4": 2, "SQ5": 3}
    assert receipt["unsupported"]["total"] == 15
    assert receipt["unsupported"]["by_status"] == {"later": 7, "never": 8}
    assert len(receipt["case_ids"]) == len(set(receipt["case_ids"]))
    assert plan()["corpus_sha256"] == receipt["corpus_sha256"]
