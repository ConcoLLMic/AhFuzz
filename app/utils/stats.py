"""Global statistics management module.

Provides global crash and hang counters that can be shared across the project.
Uses thread-safe operations for counter updates.
"""

import threading
from dataclasses import dataclass, field


@dataclass
class GlobalStats:
    """Thread-safe global statistics."""

    _crashes: int = field(default=0, repr=False)
    _hangs: int = field(default=0, repr=False)
    _total_cost: float = field(default=0.0, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def crashes(self) -> int:
        with self._lock:
            return self._crashes

    @crashes.setter
    def crashes(self, value: int) -> None:
        with self._lock:
            self._crashes = value

    @property
    def hangs(self) -> int:
        with self._lock:
            return self._hangs

    @hangs.setter
    def hangs(self, value: int) -> None:
        with self._lock:
            self._hangs = value

    @property
    def total_cost(self) -> float:
        with self._lock:
            return self._total_cost

    @total_cost.setter
    def total_cost(self, value: float) -> None:
        with self._lock:
            self._total_cost = value

    def add_crash(self, count: int = 1) -> None:
        """Increment crash counter."""
        with self._lock:
            self._crashes += count

    def add_hang(self, count: int = 1) -> None:
        """Increment hang counter."""
        with self._lock:
            self._hangs += count

    def add_cost(self, cost: float) -> None:
        """Add to total cost."""
        with self._lock:
            self._total_cost += cost

    def reset(self) -> None:
        """Reset all counters to zero."""
        with self._lock:
            self._crashes = 0
            self._hangs = 0
            self._total_cost = 0.0

    def set(self, crashes: int, hangs: int) -> None:
        """Set both crashes and hangs at once."""
        with self._lock:
            self._crashes = crashes
            self._hangs = hangs

    def get(self) -> tuple[int, int]:
        """Get current (crashes, hangs) tuple."""
        with self._lock:
            return self._crashes, self._hangs

    def to_dict(self) -> dict[str, int | float]:
        """Return dict format for backward compatibility."""
        with self._lock:
            return {
                "crashes": self._crashes,
                "hangs": self._hangs,
                "total_cost": self._total_cost,
            }

    def __str__(self) -> str:
        with self._lock:
            return f"crashes={self._crashes}, hangs={self._hangs}, total_cost={self._total_cost:.6f}"


# Global singleton instance
global_stats = GlobalStats()
