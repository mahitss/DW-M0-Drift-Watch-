"""Fixed-window fallback for online errors. No River dependency."""

from math import isfinite

from .detectors import ks_test


class ResidualMonitor:
    """Compare adjacent non-overlapping windows by KS once per completed window.

    update returns None during collection, otherwise the current decision.
    The first complete window becomes the initial baseline.
    """

    def __init__(self, window: int = 200, alpha: float = .05) -> None:
        if window < 2 or not 0 < alpha < 1:
            raise ValueError("Invalid window or alpha")
        self.window, self.alpha = window, alpha
        self.previous: list[float] = []
        self.pending: list[float] = []
        self.p_value: float | None = None

    def update(self, residual: float) -> bool | None:
        """Consume one observed residual in chronological order."""
        if not isfinite(residual):
            raise ValueError("Residual must be finite")
        self.pending.append(residual)
        if len(self.pending) < self.window:
            return None
        if self.previous:
            _, self.p_value = ks_test(self.previous, self.pending)
        self.previous, self.pending = self.pending, []
        return None if self.p_value is None else self.p_value <= self.alpha
