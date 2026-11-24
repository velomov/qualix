"""Quality gates: limits on the numbers of events, absolute or relative to the previous event."""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from qualix.engine.config import GateSpec


def metric_value(data: Mapping[str, Any], path: str) -> Optional[float]:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class Gates:
    """Evaluates gates on events. ``previous`` returns the last earlier event of the same
    component/module/report type (only called by gates with max_increase/max_decrease)."""

    def __init__(
        self,
        gates: Sequence[GateSpec],
        previous: Callable[[Mapping[str, Any]], Optional[Mapping[str, Any]]],
    ) -> None:
        self.gates = list(gates)
        self.previous = previous

    def check(self, task_id: str, event: Mapping[str, Any]) -> Tuple[List[str], List[str]]:
        """(errors, warnings) for one event."""
        errors: List[str] = []
        warnings: List[str] = []
        for gate in self.gates:
            if gate.report_type != event.get("report_type"):
                continue
            if not any(fnmatchcase(task_id, pattern) for pattern in gate.tasks):
                continue
            for message in self._evaluate(gate, event):
                (errors if gate.level == "error" else warnings).append(
                    f"gate {gate.label}: {message}"
                )
        return errors, warnings

    def _evaluate(self, gate: GateSpec, event: Mapping[str, Any]) -> List[str]:
        value = metric_value(event.get("data") or {}, gate.metric)
        if value is None:
            return [f"'{gate.metric}' not found in the event"]
        problems = []
        if gate.min is not None and value < gate.min:
            problems.append(f"{_n(value)} < min {_n(gate.min)}")
        if gate.max is not None and value > gate.max:
            problems.append(f"{_n(value)} > max {_n(gate.max)}")
        if gate.max_increase is not None or gate.max_decrease is not None:
            before_event = self.previous(event)
            before = metric_value((before_event or {}).get("data") or {}, gate.metric)
            if before is not None:
                delta = value - before
                if gate.max_increase is not None and delta > gate.max_increase:
                    problems.append(
                        f"{_n(before)} -> {_n(value)} (+{_n(delta)}, "
                        f"max increase {_n(gate.max_increase)})"
                    )
                if gate.max_decrease is not None and -delta > gate.max_decrease:
                    problems.append(
                        f"{_n(before)} -> {_n(value)} ({_n(delta)}, "
                        f"max decrease {_n(gate.max_decrease)})"
                    )
        return problems


def _n(value: float) -> str:
    return f"{value:g}"


EventKey = Tuple[Optional[str], Optional[str], Optional[str]]  # component, module, report_type


def latest_index(
    events: Sequence[Mapping[str, Any]], exclude_run: Optional[str]
) -> Dict[EventKey, Mapping[str, Any]]:
    """Latest event per (component, module, report_type), ignoring ``exclude_run``."""
    index: Dict[EventKey, Mapping[str, Any]] = {}
    for event in sorted(events, key=lambda e: e.get("timestamp", "")):
        if exclude_run and event.get("run_id") == exclude_run:
            continue
        index[(event.get("component"), event.get("module"), event.get("report_type"))] = event
    return index
