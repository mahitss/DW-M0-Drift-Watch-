"""Replay memoization must never absorb a transaction or a live stream."""
from backend import service
from backend.schemas import Request


def test_replay_isolation_and_keys(monkeypatch):
    calls = []

    def evaluate(self, req, source, state):
        calls.append(source)
        return {"metrics": {"x": 1}}, {"streaks": {}}, [{"name": "original"}]

    monkeypatch.setattr(service.Monitor, "_evaluate", evaluate)
    monitor = service.Monitor(service.models())
    request = Request(scenario="normal")
    first = monitor.evaluate(request, "normal", {})
    first[0]["created_at"] = "database timestamp"
    first[0]["metrics"]["x"] = 0
    first[1]["streaks"]["foo"] = 2
    first[2][0]["name"] = "modified"
    assert monitor.evaluate(request, "normal", {}) == (
        {"metrics": {"x": 1}}, {"streaks": {}}, [{"name": "original"}])
    assert calls == ["normal"]
    for changes in ({"window": 2}, {"labeled_mode": True}, {"scenario": "concept"}):
        variant = request.model_copy(update=changes)
        monitor.evaluate(variant, variant.scenario, {})
    for _ in range(2):
        monitor.evaluate(Request(batch=[]), "batch:default", {})
    service.Monitor(service.models()).evaluate(request, "normal", {})
    assert calls == ["normal", "normal", "normal", "concept",
                     "batch:default", "batch:default", "normal"]
