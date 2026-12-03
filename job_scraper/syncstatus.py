"""Live progress of the dashboard's start-up syncs (verdict sync, then link sync).

The sync runs in one background thread; the dashboard reads `snapshot()` on every page and on the
`/sync` page. Reporting is best-effort and never raises into the sync.
"""

import threading
import time


class SyncStatus:
    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._state = {
            "running": False,
            "label": "",
            "done": None,
            "total": None,
            "started": None,
            "finished": None,
        }

    def update(self, label, done=None, total=None) -> None:
        """Record the current step; `done` of `total` is optional (a step with no count)."""
        with self._lock:
            if not self._state["running"]:
                self._state["running"] = True
                self._state["started"] = self._clock()
                self._state["finished"] = None
            self._state["label"] = str(label)
            self._state["done"] = done
            self._state["total"] = total

    def finish(self) -> None:
        with self._lock:
            self._state["running"] = False
            self._state["finished"] = self._clock()
            self._state["done"] = self._state["total"] = None

    def snapshot(self) -> dict:
        with self._lock:
            state = dict(self._state)
        state["elapsed"] = (
            max(0, int(self._clock() - state["started"]))
            if state["running"] and state["started"]
            else None
        )
        return state
