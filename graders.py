"""
Computer Use Gym — Grader Library

Reusable grading components for analyzing agent behavior.
Each grader takes a trace (list of steps) and returns structured analysis.

Usage:
    from graders import grade_episode
    report = grade_episode(trace, verify_fn, final_state)
    # report.passed, report.failure_type, report.metrics
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class GradeReport:
    """Structured grading result for one episode."""
    passed: bool
    failure_type: Optional[str] = None  # None if passed
    metrics: dict = field(default_factory=dict)
    details: str = ""


# ===== Individual Graders =====

class StuckDetector:
    """Detect when agent repeatedly performs the same action.

    STUCK = agent clicks same coordinates (within tolerance) for N consecutive steps.
    This is the #1 failure mode in computer-use agents.
    """

    def __init__(self, repeat_threshold=3, coordinate_tolerance=20):
        self.repeat_threshold = repeat_threshold
        self.tolerance = coordinate_tolerance

    def check(self, trace: list) -> dict:
        if not trace:
            return {"stuck": False, "max_repeat": 0, "stuck_at": None}

        max_repeat = 1
        current_repeat = 1
        stuck_at = None

        for i in range(1, len(trace)):
            prev = trace[i - 1].get("action", {})
            curr = trace[i].get("action", {})

            if self._same_action(prev, curr):
                current_repeat += 1
                if current_repeat > max_repeat:
                    max_repeat = current_repeat
                    stuck_at = {
                        "step": i,
                        "action": curr,
                        "repeat_count": current_repeat,
                    }
            else:
                current_repeat = 1

        return {
            "stuck": max_repeat >= self.repeat_threshold,
            "max_repeat": max_repeat,
            "stuck_at": stuck_at,
        }

    def _same_action(self, a, b):
        if a.get("type") != b.get("type"):
            return False
        if a.get("type") == "CLICK":
            dx = abs(a.get("x", 0) - b.get("x", 0))
            dy = abs(a.get("y", 0) - b.get("y", 0))
            return dx <= self.tolerance and dy <= self.tolerance
        if a.get("type") == "TYPE":
            return a.get("text") == b.get("text")
        if a.get("type") == "KEY":
            return a.get("key") == b.get("key")
        return True  # SCROLL, DONE — same type = same action


class PrematureDoneChecker:
    """Detect when agent declares DONE but task is not actually complete.

    This is Type B failure in RLVR taxonomy: agent believes it succeeded
    but the verifier says otherwise. Indicates overconfidence or
    misreading the UI state.
    """

    def check(self, trace: list, passed: bool) -> dict:
        agent_said_done = any(t.get("action", {}).get("type") == "DONE" for t in trace)
        done_step = None
        for t in trace:
            if t.get("action", {}).get("type") == "DONE":
                done_step = t.get("step")
                break

        return {
            "premature_done": agent_said_done and not passed,
            "agent_said_done": agent_said_done,
            "done_step": done_step,
            "task_passed": passed,
        }


class GroundingErrorDetector:
    """Detect grounding errors — agent clicks wrong elements.

    Heuristic: if agent clicks diverse coordinates but never triggers
    the expected state change, it's likely misidentifying UI elements.
    """

    def check(self, trace: list) -> dict:
        click_positions = []
        for t in trace:
            action = t.get("action", {})
            if action.get("type") == "CLICK":
                click_positions.append((action.get("x", 0), action.get("y", 0)))

        if len(click_positions) < 2:
            return {"grounding_errors": False, "click_spread": 0, "n_clicks": len(click_positions)}

        # Calculate click spread (standard deviation of positions)
        xs = [p[0] for p in click_positions]
        ys = [p[1] for p in click_positions]
        x_spread = max(xs) - min(xs)
        y_spread = max(ys) - min(ys)

        # High spread + failure = likely grounding errors
        return {
            "grounding_errors": None,  # Needs pass/fail context
            "click_spread": max(x_spread, y_spread),
            "n_clicks": len(click_positions),
            "click_positions": click_positions,
            "x_range": (min(xs), max(xs)),
            "y_range": (min(ys), max(ys)),
        }


class EfficiencyAnalyzer:
    """Analyze step efficiency — how many actions were productive."""

    def check(self, trace: list) -> dict:
        n_total = len(trace)
        n_clicks = sum(1 for t in trace if t.get("action", {}).get("type") == "CLICK")
        n_types = sum(1 for t in trace if t.get("action", {}).get("type") == "TYPE")
        n_keys = sum(1 for t in trace if t.get("action", {}).get("type") == "KEY")
        n_scrolls = sum(1 for t in trace if t.get("action", {}).get("type") == "SCROLL")
        n_unknown = sum(1 for t in trace if t.get("action", {}).get("type") == "UNKNOWN")
        n_errors = sum(1 for t in trace if t.get("error"))

        return {
            "total_steps": n_total,
            "clicks": n_clicks,
            "types": n_types,
            "keys": n_keys,
            "scrolls": n_scrolls,
            "unknown": n_unknown,
            "errors": n_errors,
            "action_distribution": {
                "click": n_clicks / max(n_total, 1),
                "type": n_types / max(n_total, 1),
                "key": n_keys / max(n_total, 1),
                "scroll": n_scrolls / max(n_total, 1),
            },
        }


# ===== Composite Grader =====

def grade_episode(trace: list, passed: bool) -> GradeReport:
    """Run all graders on an episode trace and produce a unified report.

    Returns a GradeReport with:
    - passed: bool
    - failure_type: "STUCK" | "PREMATURE_DONE" | "GROUNDING_ERROR" | "TIMEOUT" | None
    - metrics: dict of all grader outputs
    """
    stuck = StuckDetector().check(trace)
    premature = PrematureDoneChecker().check(trace, passed)
    grounding = GroundingErrorDetector().check(trace)
    efficiency = EfficiencyAnalyzer().check(trace)

    # Determine failure type
    failure_type = None
    if not passed:
        if stuck["stuck"]:
            failure_type = "STUCK"
        elif premature["premature_done"]:
            failure_type = "PREMATURE_DONE"
        elif grounding["click_spread"] > 400 and efficiency["total_steps"] > 10:
            failure_type = "GROUNDING_ERROR"
        else:
            failure_type = "TIMEOUT"

    # Build details string
    details_parts = []
    if stuck["stuck"]:
        details_parts.append(f"STUCK: repeated action {stuck['max_repeat']}x at step {stuck['stuck_at']['step']}")
    if premature["premature_done"]:
        details_parts.append(f"PREMATURE_DONE: agent said DONE at step {premature['done_step']} but task failed")
    details_parts.append(f"Efficiency: {efficiency['total_steps']} steps ({efficiency['clicks']} clicks, {efficiency['types']} types, {efficiency['keys']} keys)")

    return GradeReport(
        passed=passed,
        failure_type=failure_type,
        metrics={
            "stuck": stuck,
            "premature_done": premature,
            "grounding": grounding,
            "efficiency": efficiency,
        },
        details=" | ".join(details_parts),
    )


# ===== CLI Demo =====

if __name__ == "__main__":
    print("=" * 60)
    print("  Grader Library Demo")
    print("=" * 60)

    # Simulate a STUCK trace
    stuck_trace = [
        {"step": i, "action": {"type": "CLICK", "x": 253, "y": 218}, "action_raw": "CLICK 253 218"}
        for i in range(10)
    ]

    report = grade_episode(stuck_trace, passed=False)
    print(f"\n[Simulated STUCK episode]")
    print(f"  Passed: {report.passed}")
    print(f"  Failure type: {report.failure_type}")
    print(f"  Details: {report.details}")

    # Simulate a PREMATURE_DONE trace
    done_trace = [
        {"step": 0, "action": {"type": "CLICK", "x": 100, "y": 200}, "action_raw": "CLICK 100 200"},
        {"step": 1, "action": {"type": "CLICK", "x": 300, "y": 400}, "action_raw": "CLICK 300 400"},
        {"step": 2, "action": {"type": "DONE"}, "action_raw": "DONE"},
    ]

    report = grade_episode(done_trace, passed=False)
    print(f"\n[Simulated PREMATURE_DONE episode]")
    print(f"  Passed: {report.passed}")
    print(f"  Failure type: {report.failure_type}")
    print(f"  Details: {report.details}")

    # Simulate a SUCCESS trace
    success_trace = [
        {"step": 0, "action": {"type": "CLICK", "x": 400, "y": 300}, "action_raw": "CLICK 400 300"},
        {"step": 1, "action": {"type": "CLICK", "x": 500, "y": 500}, "action_raw": "CLICK 500 500"},
        {"step": 2, "action": {"type": "DONE"}, "action_raw": "DONE"},
    ]

    report = grade_episode(success_trace, passed=True)
    print(f"\n[Simulated SUCCESS episode]")
    print(f"  Passed: {report.passed}")
    print(f"  Failure type: {report.failure_type}")
    print(f"  Details: {report.details}")
