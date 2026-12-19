"""A killed consumer leaves a marker on a volume. When Docker restarts it, the new process
reads the marker and stays out of the group for the rest of the downtime, so the player
sees its partitions move to another consumer before it comes back."""

import time
from pathlib import Path


def _marker(directory: str, name: str) -> Path:
    return Path(directory) / f"{name}.killed"


def mark_killed(directory: str, name: str, now: float | None = None):
    path = _marker(directory, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(repr(time.time() if now is None else now))


def remaining_downtime(directory: str, name: str, downtime: float, now: float | None = None) -> float:
    """Seconds still to wait. Zero with no marker, an unreadable one, or one older than the downtime."""
    try:
        killed_at = float(_marker(directory, name).read_text())
    except (OSError, ValueError):
        return 0.0
    elapsed = (time.time() if now is None else now) - killed_at
    return downtime - elapsed if 0 <= elapsed < downtime else 0.0


def clear_marker(directory: str, name: str):
    _marker(directory, name).unlink(missing_ok=True)
