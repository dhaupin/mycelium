"""Publication scope for a lane.

A lane is either public or private. Public means the manifest may carry the
recipe and the snapshot may leave the machine. Private means the owner has not
released it: local use is fine, but a portable export must ask explicitly.

This is publication control, not encryption. A local private snapshot still
contains its fitted parameters; do not treat it as a secret file.
"""

from __future__ import annotations

PUBLIC = "public"
PRIVATE = "private"
VISIBILITIES = frozenset({PUBLIC, PRIVATE})


class LaneVisibilityError(ValueError):
    """A lane visibility value is not public or private."""


def normalize_visibility(value: str | None) -> str:
    if value is None:
        return PUBLIC
    scope = str(value).strip().lower()
    if scope not in VISIBILITIES:
        raise LaneVisibilityError(
            f"lane visibility must be one of {sorted(VISIBILITIES)}, not {value!r}"
        )
    return scope


def is_private(value: str | None) -> bool:
    return normalize_visibility(value) == PRIVATE
