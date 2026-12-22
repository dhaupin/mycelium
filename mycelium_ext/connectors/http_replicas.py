"""Multi-process read-only HTTP replicas over one Mycelium snapshot.

On POSIX, the parent opens and optionally warms one read-only database, then
forks workers so they share the arrays copy-on-write. ``preload=False`` opens
the snapshot separately in each worker. Workers bind the same port with
``SO_REUSEPORT``. The parent does not serve requests; it starts the workers,
waits for them to bind, and forwards shutdown. Writes are deliberately not
supported: a replica set reads one flushed snapshot.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import signal
import socket
import threading
import time
from pathlib import Path

from mycelium.db import MyceliumDB
from mycelium.service_defaults import (
    apply_index_defaults,
    auto_native_threads,
)
from mycelium.store import native
from .http_api_server import MAX_BODY, HttpApiServer
from ..adapters.sql.catalog import Catalog
from ..adapters.sql.executor import Engine


class ReplicaError(RuntimeError):
    """The replica set could not start or a worker exited unexpectedly."""


def _free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _worker_main(
    path: str,
    worker_id: int,
    host: str,
    port: int,
    config: dict,
    db,
    stop_event,
    ready_barrier,
) -> None:
    server = None
    owns_db = db is None
    try:
        threads = config["rayon_threads"]
        if threads is None and config.get("service_defaults", True):
            threads = auto_native_threads(
                config.get("max_concurrent"),
                workers=config.get("workers", 1),
            )
        native.configure_threads(threads)
        if db is not None and not config.get("native_in_workers"):
            # A forked child cannot safely use the parent's native Rayon pool.
            # Keep the shared arrays, but use the Python scan path in workers.
            os.environ["MYCELIUM_NATIVE"] = "off"
        if db is None:
            db = MyceliumDB.open(
                path,
                readonly=True,
                warm_index=config["warm_index"],
            )
        apply_index_defaults(
            db,
            max_concurrent=config.get("max_concurrent"),
            workers=config.get("workers", 1),
            nprobe=config["nprobe"],
            candidates=config["candidates"],
            service_defaults=config.get("service_defaults", True),
        )
        engine = Engine(
            db,
            Catalog.from_store(
                db,
                table=config["table"],
                key=config["key"],
                vector=config["vector"],
            ),
            dialect=config.get("dialect", "postgres"),
            calibration=config.get("calibration"),
        )
        server = HttpApiServer(
            db,
            engine=engine,
            host=host,
            port=port,
            token=config["token"],
            api_keys=config["api_keys"],
            cors=config["cors"],
            max_body=config["max_body"],
            max_concurrent=config["max_concurrent"],
            request_timeout=config["request_timeout"],
            worker_id=worker_id,
            reuse_port=True,
            calibration=config.get("calibration"),
        )

        def watch_stop():
            stop_event.wait()
            server.stop()

        threading.Thread(target=watch_stop, daemon=True).start()
        ready_barrier.wait(timeout=30)
        server.serve_forever()
    except BaseException:
        try:
            ready_barrier.abort()
        except Exception:
            pass
        raise
    finally:
        if server is not None:
            server.stop()
        if owns_db and db is not None:
            db.close()


class HttpReplicaCluster:
    """A parent-managed set of read-only HTTP worker processes.

    ``preload=True`` uses ``fork`` when available to share a parent-opened,
    optionally warmed database. Platforms without ``fork`` fall back to one
    database per worker.
    """

    def __init__(
        self,
        path,
        *,
        workers: int = 2,
        host: str = "127.0.0.1",
        port: int = 0,
        table: str = "documents",
        key: str = "id",
        vector: str = "embedding",
        token: str | None = None,
        api_keys: dict[str, str] | None = None,
        cors: str = "*",
        max_body: int = MAX_BODY,
        max_concurrent: int | None = None,
        request_timeout: float | None = None,
        nprobe: int | None = None,
        candidates: int | None = None,
        rayon_threads: int | None = None,
        warm_index: bool = False,
        preload: bool = True,
        native_in_workers: bool = False,
        service_defaults: bool = True,
        calibration=None,
        dialect: str = "postgres",
    ):
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 2:
            raise ValueError("workers must be an integer of at least 2")
        if not hasattr(socket, "SO_REUSEPORT"):
            raise ReplicaError("multi-process replicas require SO_REUSEPORT")
        if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
            raise ValueError("port must be an integer between 0 and 65535")
        self.path = Path(path)
        if not self.path.is_file():
            raise FileNotFoundError(f"database does not exist: {self.path}")
        wal = Path(f"{self.path}.wal")
        if wal.exists() and wal.stat().st_size:
            raise ValueError(
                f"replicas need a flushed snapshot; {wal} is not empty"
            )
        self.workers = workers
        self.host = host
        self.port = port
        self._port = port
        self.config = {
            "table": table,
            "key": key,
            "vector": vector,
            "token": token,
            "api_keys": dict(api_keys or {}),
            "cors": cors,
            "max_body": max_body,
            "max_concurrent": max_concurrent,
            "request_timeout": request_timeout,
            "nprobe": nprobe,
            "candidates": candidates,
            "rayon_threads": rayon_threads,
            "warm_index": warm_index,
            "native_in_workers": bool(native_in_workers),
            "service_defaults": bool(service_defaults),
            "workers": workers,
            "calibration": calibration,
            "dialect": dialect,
        }
        self.preload = bool(preload)
        self.preloaded = False
        self._db = None
        self._processes: list[mp.Process] = []
        self._stop_event = None
        self._ready = None

    @property
    def worker_pids(self) -> list[int]:
        return [process.pid for process in self._processes if process.pid]

    def start(self) -> "HttpReplicaCluster":
        if self._processes:
            return self
        if self._port == 0:
            self._port = _free_port(self.host)
            self.port = self._port
        methods = mp.get_all_start_methods()
        use_fork = "fork" in methods
        context = mp.get_context("fork" if use_fork else "spawn")
        self._stop_event = context.Event()
        self._ready = context.Barrier(self.workers + 1)
        threads = self.config["rayon_threads"]
        if threads is None and self.config.get("service_defaults", True):
            threads = auto_native_threads(
                self.config.get("max_concurrent"), workers=self.workers
            )
        native.configure_threads(threads)
        if self.preload and use_fork:
            self._db = MyceliumDB.open(
                self.path,
                readonly=True,
                warm_index=self.config["warm_index"],
            )
            apply_index_defaults(
                self._db,
                max_concurrent=self.config.get("max_concurrent"),
                workers=self.workers,
                nprobe=self.config["nprobe"],
                candidates=self.config["candidates"],
                service_defaults=self.config.get("service_defaults", True),
            )
            self.preloaded = True
        for worker_id in range(self.workers):
            process = context.Process(
                target=_worker_main,
                args=(
                    str(self.path),
                    worker_id,
                    self.host,
                    self._port,
                    self.config,
                    self._db,
                    self._stop_event,
                    self._ready,
                ),
                name=f"mycelium-http-{worker_id}",
            )
            process.start()
            self._processes.append(process)
        try:
            self._ready.wait(timeout=30)
        except threading.BrokenBarrierError as error:
            self.stop()
            raise ReplicaError("a replica worker failed to start") from error
        except BaseException:
            self.stop()
            raise
        return self

    def serve_forever(self) -> None:
        self.start()
        previous_sigterm = None
        try:
            if threading.current_thread() is threading.main_thread():
                previous_sigterm = signal.signal(
                    signal.SIGTERM,
                    lambda signum, frame: self._stop_event.set(),
                )
            while not self._stop_event.is_set():
                if any(not process.is_alive() for process in self._processes):
                    if not self._stop_event.is_set():
                        self.stop()
                        raise ReplicaError("a replica worker exited")
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            if previous_sigterm is not None:
                signal.signal(signal.SIGTERM, previous_sigterm)
            self.stop()

    def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        for process in self._processes:
            process.join(timeout=5)
        for process in self._processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        self._processes = []
        if self._db is not None:
            self._db.close()
            self._db = None
            self.preloaded = False

    def __enter__(self) -> "HttpReplicaCluster":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()
