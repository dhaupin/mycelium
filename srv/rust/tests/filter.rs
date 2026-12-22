//! The `/srv` filter language selects the SQL oracle's keys on the shared fixture.
//!
//! `tests/fixtures/corpus.mycs3` is the committed artifact `tests/test_srv_fixture_sql.py`
//! pins to the SQL door. The nine predicates below are the same nine. `search`
//! returns indices, not keys, so the candidate count is what pins the filter: a
//! `k` equal to the matching rows succeeds and one more must refuse.

use std::path::PathBuf;

use mycelium_rust_srv::{search, snapshot_stats, SrvState};
use serde_json::{json, Value as Json};

fn state() -> SrvState {
    SrvState::new(PathBuf::from("tests/fixtures"), String::new())
}

fn dimension() -> u64 {
    let stats = snapshot_stats(&json!({"name": "corpus.mycs3"}), &state()).expect("stats");
    stats["dim"].as_u64().expect("dim")
}

fn matching_rows(filter: &Json) -> usize {
    let query = vec![0.0; dimension() as usize];
    let base = json!({"name": "corpus.mycs3", "query": query, "where": filter});

    let mut matched = None;
    for k in 1..=8u64 {
        let mut args = base.clone();
        args["k"] = json!(k);
        match search(&args, &state()) {
            Ok(result) => {
                let indices = result["indices"].as_array().expect("indices");
                assert_eq!(indices.len(), k as usize);
            }
            Err(_) => {
                matched = Some(k as usize - 1);
                break;
            }
        }
    }
    matched.expect("k above the fixture size must refuse")
}

#[test]
fn the_nine_shared_predicates_select_the_oracle_counts() {
    let cases = [
        (json!({"i": 3}), 1),
        (json!({"i": {"$ne": 3}}), 7),
        (json!({"i": {"$gt": 4}}), 3),
        (json!({"i": {"$gte": 5}}), 3),
        (json!({"i": {"$lt": 2}}), 2),
        (json!({"i": {"$lte": 1}}), 2),
        (json!({"i": {"$in": [1, 6]}}), 2),
        (json!({"$and": [{"i": {"$gt": 4}}, {"i": {"$lt": 7}}]}), 2),
        (json!({"$or": [{"i": 1}, {"i": 6}]}), 2),
    ];
    for (filter, expected) in cases {
        assert_eq!(matching_rows(&filter), expected, "filter {filter}");
    }
}

#[test]
fn an_absent_filter_searches_every_row() {
    let query = vec![0.0; dimension() as usize];
    let result = search(
        &json!({"name": "corpus.mycs3", "query": query, "k": 8}),
        &state(),
    )
    .expect("search");
    assert_eq!(result["indices"].as_array().expect("indices").len(), 8);
}

#[test]
fn an_unknown_operator_matches_nothing() {
    let query = vec![0.0; dimension() as usize];
    let error = search(
        &json!({"name": "corpus.mycs3", "query": query, "k": 1, "where": {"i": {"$bogus": 1}}}),
        &state(),
    )
    .expect_err("no row matches");
    assert!(error.contains("k must be between 1 and the matching row count"));
}
