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
                "run_sensitivity_csv", "run_parameter_sets",
                "calculate_project"}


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
    for key in ("system", "system_id", "system_name", "method", "method_name",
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


def _type_name(x) -> str:
    rt = getattr(x, "ref_type", None)
    if rt is not None:
        return getattr(rt, "value", str(rt))
    return type(x).__name__


class TracingClient:
    """Stands in for the openLCA client and writes a `write` record for
    every create, update or delete, so a reader of the trace can put the
    changes and the calculations in order without olcaBASIC's own
    checks. Everything else passes straight through."""

    def __init__(self, client, tracer: "Tracer", line_of):
        self._client = client
        self._tracer = tracer
        self._line_of = line_of      # () -> the line being run

    def __getattr__(self, name):
        return getattr(self._client, name)

    def _existed(self, entity) -> Optional[bool]:
        uid = getattr(entity, "id", None)
        if not uid:
            return False
        try:
            return self._client.get_descriptor(type(entity), uid) is not None
        except Exception:
            return None

    def put(self, entity):
        existed = self._existed(entity)
        ref = self._client.put(entity)
        op = {True: "update", False: "create"}.get(existed, "create or update")
        self._tracer.write("write", line=self._line_of(), op=op,
                           type=type(entity).__name__,
                           id=getattr(ref, "id", None) or getattr(entity, "id", None),
                           name=getattr(entity, "name", None))
        return ref

    def delete(self, entity):
        out = self._client.delete(entity)
        self._tracer.write("write", line=self._line_of(), op="delete",
                           type=_type_name(entity),
                           id=getattr(entity, "id", None),
                           name=getattr(entity, "name", None))
        return out

    def rpc_call(self, method, params=None):
        """Raw IPC calls pass through; those that write (data/delete of
        a folder, data/put) are recorded as writes too (0.6.4)."""
        out = self._client.rpc_call(method, params)
        if method in ("data/delete", "data/put") and isinstance(params, dict):
            _, err = out if isinstance(out, tuple) else (out, None)
            if not err:
                self._tracer.write(
                    "write", line=self._line_of(),
                    op="delete" if method == "data/delete" else
                    "create or update",
                    type=params.get("@type"), id=params.get("@id"),
                    name=params.get("name"))
        return out

    def put_source_file(self, *args, **kwargs):
        out = self._client.put_source_file(*args, **kwargs)
        ref = args[0] if args else None
        self._tracer.write("write", line=self._line_of(), op="update",
                           type="Source", id=getattr(ref, "id", ref),
                           name=getattr(ref, "name", None), file=True)
        return out

    def create_product_system(self, process, config=None):
        ref = (self._client.create_product_system(process, config)
               if config is not None
               else self._client.create_product_system(process))
        self._tracer.write("write", line=self._line_of(), op="create",
                           type="ProductSystem",
                           id=getattr(ref, "id", None),
                           name=getattr(ref, "name", None),
                           from_process=getattr(process, "id", None))
        return ref


def database_record(engine) -> Dict[str, Any]:
    """What can be read of the database through IPC: counts, the name
    family, and a fingerprint of its contents (a hash of the IDs and
    names of its processes, flows, product systems and impact methods,
    so two runs can be checked to have used the same database). openLCA
    does not report its version or the database's name through IPC; a
    harness can add them with OLCABASIC_TRACE_CONTEXT."""
    import hashlib
    import olca_schema as o
    client = getattr(engine, "_client", None) or engine.client
    out: Dict[str, Any] = {}
    h = hashlib.sha256()
    for key, cls in (("processes", o.Process), ("flows", o.Flow),
                     ("product_systems", o.ProductSystem),
                     ("impact_methods", o.ImpactMethod)):
        items = sorted((d.id or "", d.name or "")
                       for d in client.get_descriptors(cls))
        out[key] = len(items)
        h.update(key.encode())
        for i, n in items:
            h.update(i.encode())
            h.update(n.encode("utf-8"))
    out["fingerprint"] = h.hexdigest()
    try:
        out["family"] = engine.database_family
    except Exception:
        pass
    return out
