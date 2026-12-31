"""Tests for the local colony store: replay, torn tails, and two processes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import colony_store
from mycelium.colony_store import ColonyStore, ColonyStoreError

REPO_ROOT = Path(__file__).resolve().parents[1]


def _store(tmp_path, chain="chain-1") -> ColonyStore:
    return ColonyStore(tmp_path / "store", chain=chain)


def _seed(store: ColonyStore, *, claims=2, receipts=1, head=4) -> None:
    store.record_handshake(
        relay="https://relay.test",
        device="dev-a",
        device_name="alpha",
        head=0,
        devices=[{"id": "dev-a", "name": "alpha"}, {"id": "dev-b", "name": "beta"}],
    )
    store.record_claims(
        [{"shard": f"shard-{i}", "device": "dev-a", "expires": "2027-01-01T00:00:00Z"}
         for i in range(claims)],
        head=1,
    )
    store.record_receipts(
        [{"receipt_hash": f"hash-{i}", "shard": f"shard-{i}"} for i in range(receipts)],
        head=head,
    )


def _python(*code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", "\n".join(code)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_round_trip_keeps_handshake_claims_receipts_and_head(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    summary = store.summary()
    store.close()

    assert summary["chain"] == "chain-1"
    assert summary["relay"] == "https://relay.test"
    assert summary["device"] == "dev-a"
    assert summary["head"] == 4
    assert summary["devices"] == 2
    assert summary["claims"] == 2
    assert summary["receipts"] == 1

    reopened = ColonyStore(tmp_path / "store", chain="chain-1")
    assert reopened.state() == store.state()
    assert reopened.colony()["claims"]["shard-1"]["device"] == "dev-a"
    reopened.close()


def test_second_process_reads_the_same_state(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    expected = store.summary()
    store.close()

    result = _python(
        "import json",
        "from mycelium.colony_store import ColonyStore",
        f"store = ColonyStore({str(tmp_path / 'store')!r}, chain='chain-1')",
        "print(json.dumps(store.summary()))",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == expected


def test_restart_replays_the_journal_without_the_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(colony_store, "CHECKPOINT_EVERY", 2)
    store = _store(tmp_path)
    _seed(store)
    before = store.state()
    store.close()

    assert (tmp_path / "store" / "state.json").exists()
    (tmp_path / "store" / "state.json").unlink()
    replayed = ColonyStore(tmp_path / "store", chain="chain-1")
    assert replayed.state() == before
    replayed.close()


def test_torn_tail_is_truncated_and_the_store_keeps_appending(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    store.close()

    journal = tmp_path / "store" / "journal.jsonl"
    with journal.open("ab") as handle:
        handle.write(b'{"schema": "mycelium-colony-store-event@1", "seq": 9')

    recovered = ColonyStore(tmp_path / "store", chain="chain-1")
    assert recovered.recovered == 1
    assert recovered.summary()["events"] == 3
    recovered.record_head(6, source="status")
    assert recovered.summary()["head"] == 6
    recovered.close()

    again = ColonyStore(tmp_path / "store", chain="chain-1")
    assert again.recovered == 0
    assert again.summary()["head"] == 6
    again.close()


def test_corrupt_line_before_the_tail_fails_closed(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    store.close()

    journal = tmp_path / "store" / "journal.jsonl"
    lines = journal.read_bytes().split(b"\n")
    lines.insert(1, b'{"schema": "mycelium-colony-store-event@1", "seq": 2, "crc": "00000000"}')
    journal.write_bytes(b"\n".join(lines))

    with pytest.raises(ColonyStoreError, match="CRC"):
        ColonyStore(tmp_path / "store", chain="chain-1")


def test_two_processes_writing_one_store_lose_no_events(tmp_path):
    root = str(tmp_path / "store")
    script = "\n".join(
        [
            "from mycelium.colony_store import ColonyStore",
            f"store = ColonyStore({root!r}, chain='chain-1')",
            "for i in range(25):",
            "    store.record_claims([{'shard': f'shard-{i}', 'device': 'dev-a'}])",
            "store.close()",
        ]
    )
    writers = [
        subprocess.Popen([sys.executable, "-c", script], cwd=REPO_ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    for writer in writers:
        _, stderr = writer.communicate(timeout=180)
        assert writer.returncode == 0, stderr

    store = ColonyStore(root, chain="chain-1")
    assert store.summary()["claims"] == 25
    assert store.summary()["events"] == 50
    store.close()


def test_checkpoint_covers_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(colony_store, "CHECKPOINT_EVERY", 2)
    store = _store(tmp_path)
    _seed(store)
    before = store.state()
    store.close()

    assert (tmp_path / "store" / "state.json").exists()
    reopened = ColonyStore(tmp_path / "store", chain="chain-1")
    assert reopened.state() == before
    reopened.close()


def test_a_stale_head_is_counted_not_applied(tmp_path):
    store = _store(tmp_path)
    _seed(store, head=5)
    store.record_head(3, source="status")
    summary = store.summary()
    assert summary["head"] == 5
    assert summary["staleHeads"] == 1
    store.close()


def test_a_store_refuses_another_chains_data(tmp_path):
    store = _store(tmp_path, chain="chain-1")
    _seed(store)
    store.close()
    with pytest.raises(ColonyStoreError, match="chain"):
        ColonyStore(tmp_path / "store", chain="chain-2")


def test_claims_and_receipts_need_their_keys(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ColonyStoreError, match="shard"):
        store.record_claims([{"device": "dev-a"}])
    with pytest.raises(ColonyStoreError, match="receipt_hash"):
        store.record_receipts([{"shard": "shard-1"}])
    store.close()


def test_cli_reads_the_store_without_a_relay(tmp_path):
    store = _store(tmp_path)
    _seed(store)
    store.close()

    env = {k: v for k, v in os.environ.items() if k != "MYCELIUM_FORAGE_RELAY"}
    result = subprocess.run(
        [sys.executable, "-m", "mycelium", "forage", "store", "--json",
         "--store", str(tmp_path / "store")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["command"] == "forage-store"
    assert payload["head"] == 4
    assert payload["claimShards"] == ["shard-0", "shard-1"]
    assert payload["roster"] == ["dev-a", "dev-b"]


def test_a_claim_recorded_before_a_kill_is_readable_after_it(tmp_path):
    root = str(tmp_path / "store")
    script = "\n".join(
        [
            "import os",
            "from mycelium.colony_store import ColonyStore",
            f"store = ColonyStore({root!r}, chain='chain-1')",
            "store.record_claims([{'shard': 'shard-9', 'device': 'dev-a',"
            " 'expires': '2027-01-01T00:00:00Z'}], head=2)",
            "os._exit(0)",
        ]
    )
    killed = subprocess.run([sys.executable, "-c", script], cwd=REPO_ROOT,
                            capture_output=True, text=True, timeout=120)
    assert killed.returncode == 0, killed.stderr

    store = ColonyStore(root, chain="chain-1")
    assert store.summary()["claims"] == 1
    assert store.summary()["head"] == 2
    assert store.recovered == 0
    store.close()


def test_two_devices_claiming_one_shard_keep_the_later_lease(tmp_path):
    root = str(tmp_path / "store")

    def claim(device: str, expires: str) -> str:
        return "\n".join(
            [
                "from mycelium.colony_store import ColonyStore",
                f"store = ColonyStore({root!r}, chain='chain-1')",
                f"store.record_claims([{{'shard': 'shard-x', 'device': {device!r},"
                f" 'expires': {expires!r}}}])",
                "store.close()",
            ]
        )

    for device, expires in (
        ("dev-a", "2027-01-01T00:15:00Z"),
        ("dev-b", "2027-01-01T00:20:00Z"),
    ):
        run = subprocess.run([sys.executable, "-c", claim(device, expires)],
                             cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
        assert run.returncode == 0, run.stderr

    store = ColonyStore(root, chain="chain-1")
    assert store.summary()["events"] == 2
    assert store.state()["claims"] == {
        "shard-x": {"shard": "shard-x", "device": "dev-b",
                    "expires": "2027-01-01T00:20:00Z"}
    }
    store.close()


def test_a_reader_refuses_a_path_with_no_store(tmp_path):
    with pytest.raises(ColonyStoreError, match="no colony store"):
        ColonyStore(tmp_path / "absent", chain="chain-1", create=False)
    assert not (tmp_path / "absent").exists()

    result = subprocess.run(
        [sys.executable, "-m", "mycelium", "forage", "store", "--json",
         "--store", str(tmp_path / "absent")],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 2
    assert "no colony store" in json.loads(result.stdout)["error"]["message"]
