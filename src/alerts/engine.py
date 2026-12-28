"""Stateful alert policy. Use a separate engine per monitored stream."""

from math import isnan
from typing import Any


class AlertEngine:
    """Require consecutive evidence for the same signal before escalating."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.required = config["drift_policy"]["confirmation_windows"]
        self.policy = config["risk"]
        self.streaks: dict[str, int] = {}
        self.active = False

    def update(self, status: str, *, risk: float | None = None, anomaly_rate: float = 0,
               missing_rate: float = 0, range_error_count: int = 0,
               degraded: bool = False) -> dict[str, Any]:
        """Consume one closed window. Degradation must be confirmed by labels."""
        if status not in {"DRIFT", "NO_DRIFT", "PARTIAL", "INSUFFICIENT_EVIDENCE"}:
            raise ValueError("Unknown drift status")
        # No complete weather rows means no anomaly score. Still act on corruption.
        unavailable = isnan(anomaly_rate)
        for value in (risk, None if unavailable else anomaly_rate, missing_rate):
            if value is not None and not 0 <= value <= 1:
                raise ValueError("Invalid rate or probability")
        signals = {
            "drift": status == "DRIFT",
            "risk": risk is not None and risk >= self.policy["risk_threshold"],
            "anomalies": anomaly_rate >= self.policy["anomaly_threshold"],
            "quality": missing_rate > 0 or range_error_count > 0,
        }
        critical = missing_rate >= self.policy["critical_missing_rate"] or range_error_count > 0
        reasons = [name for name, present in signals.items() if present]
        if degraded:
            reasons.append("performance")
        insufficient = unavailable or status in {"PARTIAL", "INSUFFICIENT_EVIDENCE"}
        self.streaks = {} if insufficient else {
            name: self.streaks.get(name, 0) + 1 for name in reasons
        }
        confirmed = [k for k, n in self.streaks.items() if n >= self.required]
        if critical or degraded:
            level = "CRITICAL"
            self.active = True
        elif insufficient:
            level = "INSUFFICIENT_EVIDENCE"
        elif confirmed:
            level = "WARNING"
            self.active = True
        elif reasons:
            level = "INFO"
        else:
            level = "RECOVERY" if self.active else "NORMAL"
            self.active = False
        return dict(level=level, reasons=reasons, confirmed=confirmed, risk=risk)
