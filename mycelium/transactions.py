"""Explicit write transactions with staged reads.

A transaction collects puts and deletes, makes staged values visible to its own
``get`` calls, and commits them as one ``write_batch`` WAL frame. Rollback
discards the staged operations. It does not provide isolation from another
writer or a reader outside the transaction; Mycelium still has one writer.
"""

from __future__ import annotations

from .jsonutil import validate_payload


class Transaction:
    def __init__(self, db):
        self.db = db
        self._operations = {}
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _check_open(self):
        if self._closed:
            raise RuntimeError("transaction is closed")
        self.db._check_open()

    def put(self, key: str, vector, payload=None) -> "Transaction":
        self._check_open()
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        array = self.db.store._vector(vector)
        payload = validate_payload(payload, f"payload for {key!r}")
        self._operations[key] = ("put", array, payload)
        return self

    def put_many(self, keys, vectors, payloads=None) -> "Transaction":
        self._check_open()
        key_list = list(keys)
        if len(key_list) != len(vectors):
            raise ValueError("keys must match the number of vectors")
        if payloads is None:
            payloads = [None] * len(key_list)
        if len(payloads) != len(key_list):
            raise ValueError("payloads must match the number of vectors")
        for key, vector, payload in zip(key_list, vectors, payloads):
            self.put(key, vector, payload)
        return self

    def delete(self, key: str) -> "Transaction":
        self._check_open()
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        self._operations[key] = ("delete",)
        return self

    def delete_many(self, keys) -> "Transaction":
        self._check_open()
        for key in keys:
            self.delete(key)
        return self

    def get(self, key: str):
        self._check_open()
        operation = self._operations.get(key)
        if operation is not None:
            if operation[0] == "delete":
                raise KeyError(key)
            return operation[1], operation[2]
        return self.db.get(key)

    def commit(self):
        self._check_open()
        operations = []
        for key, operation in self._operations.items():
            if operation[0] == "put":
                operations.append(
                    {
                        "op": "put",
                        "key": key,
                        "vector": operation[1],
                        "payload": operation[2],
                    }
                )
            else:
                operations.append({"op": "delete", "key": key})
        result = self.db.write_batch(operations)
        self._closed = True
        self._operations.clear()
        return result

    def rollback(self):
        self._closed = True
        self._operations.clear()

    def __enter__(self) -> "Transaction":
        self._check_open()
        return self

    def __exit__(self, exc_type, exc, traceback):
        if self._closed:
            return False
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False
