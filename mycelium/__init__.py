"""Mycelium: compact, portable vector storage on D4/E8 lattices."""

__version__ = "0.5.2"

from .backup import BackupStore
from .collection import Collection, collection_capabilities, open_collection
from .branches import BranchStore
from .changefeed import ChangeFeed
from .db import BatchResult, GetItem, MyceliumDB, ScanItem, ScanPage, ScanView
from .cache import MyceliumCache
from .ann import IvfIndex
from .world import World, WorldError, digest
from .geometry.duoprism import duoprism, polygon_vertices
from .geometry.polytope import Polytope
from .jsonutil import PayloadNotJSONError
from .snapshot_server import SnapshotServer
from .lane_catalog import LaneCatalog, LaneEntry
from .lane_select import LaneChoice, LaneSelector, select_lane
from .vector_shard import (
    VectorShardMatch,
    VectorShardSpec,
    VectorShardedDB,
    VectorShardedRemote,
    partition_records,
    search_vector_shards,
    train_vector_shards,
)
from .remote import HttpRangeSource, RangeStats, RemoteSnapshot
from .replication import (
    HttpReplicationTarget,
    ReplicationConflict,
    ReplicationDiff,
    ReplicationError,
    compare,
    replicate,
)
from .search_budget import BudgetedSearch, SearchBudget, SearchExplain
from .search_calibration import SearchCalibration, SearchPlan
from .store.kv import Match, MyceliumKV
from .store.sharding import ShardedDB, ShardedSearch
from .store.lane_scope import PRIVATE, PUBLIC
from .store.lane_spec import LaneSpec, SearchSpec
from .store.locking import DatabaseLockedError
from .store.receipt import FitSaturationError, FitSaturationWarning
from .transactions import Transaction
from .forage import FORAY_SCHEMA, RECEIPT_SCHEMA, ForageError, run_foray, verify_foray
from .colony import ColonyError, empty_colony, merge
from .pools import default_pool, official_pools, pool_summary, resolve_pools
from .symbiont import SymbiontConfig, SymbiontError, run_symbiont

__all__ = [
    "MyceliumDB",
    "MyceliumCache",
    "IvfIndex",
    "World",
    "WorldError",
    "Collection",
    "collection_capabilities",
    "open_collection",
    "BackupStore",
    "BranchStore",
    "ChangeFeed",
    "SnapshotServer",
    "Transaction",
    "MyceliumKV",
    "Match",
    "ShardedDB",
    "ShardedSearch",
    "BatchResult",
    "GetItem",
    "ScanItem",
    "ScanPage",
    "ScanView",
    "LaneSpec",
    "LaneCatalog",
    "LaneEntry",
    "LaneChoice",
    "LaneSelector",
    "select_lane",
    "VectorShardMatch",
    "VectorShardSpec",
    "VectorShardedDB",
    "VectorShardedRemote",
    "partition_records",
    "search_vector_shards",
    "train_vector_shards",
    "SearchSpec",
    "PUBLIC",
    "PRIVATE",
    "DatabaseLockedError",
    "FitSaturationError",
    "FitSaturationWarning",
    "PayloadNotJSONError",
    "HttpRangeSource",
    "RangeStats",
    "RemoteSnapshot",
    "ReplicationDiff",
    "ReplicationError",
    "ReplicationConflict",
    "HttpReplicationTarget",
    "compare",
    "replicate",
    "SearchBudget",
    "SearchExplain",
    "SearchCalibration",
    "SearchPlan",
    "BudgetedSearch",
    "Polytope",
    "duoprism",
    "polygon_vertices",
    "FORAY_SCHEMA",
    "RECEIPT_SCHEMA",
    "ForageError",
    "run_foray",
    "verify_foray",
    "ColonyError",
    "empty_colony",
    "merge",
    "SymbiontConfig",
    "SymbiontError",
    "run_symbiont",
    "default_pool",
    "official_pools",
    "pool_summary",
    "resolve_pools",
    "__version__",
]
