"""Heartbeat organ — health monitoring, idle exploration, self-preservation."""
from src.engine.heartbeat import HeartbeatScheduler
from src.engine.idle_explorer import get_explorer
from src.engine.selfheal import DeadManSwitch, ErrorOracle, LoopDetector, SelfPreservation

__all__ = ["HeartbeatScheduler", "SelfPreservation", "DeadManSwitch", "LoopDetector",
           "ErrorOracle", "HeartbeatOrgan"]


class HeartbeatOrgan:
    """Background health monitor + idle explorer + self-preservation."""

    def __init__(self):
        self.scheduler = HeartbeatScheduler()
        self.preservation = SelfPreservation()
        self.deadman = DeadManSwitch()
        self.loop_detector = LoopDetector()
        self.oracle = ErrorOracle()
        self._explorer = None

    @property
    def explorer(self):
        if self._explorer is None:
            try:
                self._explorer = get_explorer()
            except Exception:
                pass
        return self._explorer

    def tick(self, error_db=None) -> list:
        return self.scheduler.tick(error_db=error_db) or []

    def detect_loop(self, tool_name: str, tool_input: dict) -> bool:
        return self.loop_detector.check(tool_name, tool_input) if hasattr(self.loop_detector, 'check') else False

    def consult_oracle(self, tool_name: str, tool_input: dict) -> str | None:
        return self.oracle.consult(tool_name, tool_input) if hasattr(self.oracle, 'consult') else None
