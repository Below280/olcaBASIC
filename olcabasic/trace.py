"""
Trace: a record of what a Session did, one JSON object per line (0.6).

Off unless asked for: Session(trace="run.jsonl"), or the environment
variable OLCABASIC_TRACE naming the file. OLCABASIC_TRACE_CONTEXT may
hold a JSON object (a run ID, a task, a model name...) that goes into
the first record. The MCP server writes its tool calls into the same
file. docs/TRACE_SCHEMA.md describes every record.

The trace only writes; nothing in it changes what a program does or
what it prints.
"""

import json
import os
import platform
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

SCHEMA = 1

# engine calls whose results are calculations
CALCULATIONS = {"calculate", "monte_carlo", "run_scenarios",
                "run_scenarios_csv", "run_sensitivity",
                "run_sensitivity_csv", "run_parameter_sets"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Tracer:
    """Appends records to one file. Safe to share between threads."""

    def __init__(self, path: str, context: Optional[Dict[str, Any]] = None):
        self.path = path
        self.context = dict(context or {})
        self._lock = threading.Lock()
        self._t0 = time.monotonic()
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        self.write("start", schema=SCHEMA, context=self.context,
                   versions=versions(), python=platform.python_version(),
                   platform=platform.platform())

    @classmethod
    def from_environment(cls) -> Optional["Tracer"]:
        path = os.environ.get("OLCABASIC_TRACE", "").strip()
        if not path:
            return None
        context: Dict[str, Any] = {}
        raw = os.environ.get("OLCABASIC_TRACE_CONTEXT", "").strip()
        if raw:
            try:
                context = json.loads(raw)
            except ValueError:
                context = {"unreadable_context": raw}
        return cls(path, context)

    def write(self, event: str, **fields) -> None:
        record = {"event": event, "time": _now(),
                  "t": round(time.monotonic() - self._t0, 4)}
        record.update(fields)
        line = json.dumps(record, default=str, ensure_ascii=False)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def end(self, **fields) -> None:
        self.write("end", **fields)


def versions() -> Dict[str, str]:
    """The software that ran: olcaBASIC, olca-ipc, olca-schema, and the
    MCP server when it is installed."""
    out: Dict[str, str] = {}
    from . import __version__
    out["olcabasic"] = __version__
    for name, module in (("olca-ipc", "olca_ipc"),
                         ("olca-schema", "olca_schema"),
                         ("b280-olca-mcp", "b280_olca_mcp")):
        try:
            from importlib.metadata import version
            out[name] = version(name)
        except Exception:
            try:
                mod = __import__(module)
                out[name] = getattr(mod, "__version__", "?")
            except Exception:
                pass
    tag = os.environ.get("OLCABASIC_BUILD_TAG", "").strip()
    if tag:
        out["build_tag"] = tag
    return out


def calculation_summary(call: str, result: Any) -> Dict[str, Any]:
    """What a calculation gave, short enough for a trace line."""
    if not isinstance(result, dict):
        return {"call": call}
    out: Dict[str, Any] = {"call": call}
    for key in ("system", "system_name", "method", "method_name",
                "allocation", "iterations"):
        if result.get(key) not in (None, ""):
            out[key] = result[key]
    impacts = result.get("impacts") or result.get("results")
    if isinstance(impacts, list):
        rows = []
        for r in impacts[:50]:
            if isinstance(r, dict):
                rows.append({k: r.get(k) for k in
                             ("category", "amount", "unit", "mean", "sd")
                             if r.get(k) is not None})
        out["impacts"] = rows
    scen = result.get("scenarios")
    if isinstance(scen, dict):
        out["scenarios"] = list(scen)[:50]
    elif isinstance(scen, list):
        out["scenarios"] = [s.get("name") if isinstance(s, dict) else s
                            for s in scen[:50]]
    return out
