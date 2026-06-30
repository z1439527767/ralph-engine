"""log_mixin.py — Shared JSONL event-logging mixin.

Used by AdversarialAgent, CompetitionEngine, MetaInspector, HealValidator,
and any other class that needs structured append-only event logging.

Requires self._log_file to be set during __init__ (a Path pointing to a
.jsonl file).
"""

import json
from datetime import datetime


class LogMixin:
    """Mixin providing structured JSONL event logging.

    Usage:
        class MyClass(LogMixin):
            def __init__(self):
                self._log_file = SOME_DIR / "events.jsonl"

            def do_thing(self):
                self._log("thing_done", "details here")
    """

    def _log(self, event: str, detail: str = "") -> None:
        """Append a timestamped event to the JSONL log file.

        Silently ignores all errors (disk full, permission denied, etc.)
        to ensure logging never crashes the caller.
        """
        try:
            with open(self._log_file, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "ts": datetime.now().isoformat(),
                            "event": event,
                            "detail": detail,
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
