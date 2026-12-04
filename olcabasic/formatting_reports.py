"""
Readable output for the checking and inspecting commands (0.5.2):
VALIDATE, AUDIT, EXTRACT, SHOW SYSTEM ... LINKS and SHOW PROCESS ...
QUALITY. They printed their data as Python dictionaries; the data (for
Python and the MCP) is unchanged, only what a person reads.
"""

from typing import Dict, List

from .formatting import format_table as _table


def fmt_amount(v) -> str:
    if v is None:
        return ""
    try:
        return f"{float(v):.6g}"
    except (TypeError, ValueError):
        return str(v)


def _plural(n: int, word: str, many: str = "") -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def _severity_lines(findings: List[Dict], with_process: bool) -> List[str]:
    order = {"error": 0, "warning": 1, "info": 2}
    rows = []
    for f in sorted(findings, key=lambda f: order.get(f.get("severity"), 3)):
        word = {"error": "ERROR", "warning": "WARNING"}.get(
            f.get("severity"), "note")
        row = [word]
        if with_process:
            row.append(f.get("process", ""))
        row.append(f.get("message", ""))
        rows.append(row)
    return rows


def format_validation(result: Dict) -> str:
    findings = result.get("findings") or []
    problems = [f for f in findings if f.get("severity") in
                ("error", "warning")]
    notes = [f.get("message", "") for f in findings
             if f.get("severity") not in ("error", "warning")]
    s = result.get("summary") or {}
    errors, warnings = s.get("errors", 0), s.get("warnings", 0)
    lines = [f"  Product system: {result.get('system', '')}"]
    if result.get("valid", True):
        lines.append(
            "  Passed" + (f", with {_plural(warnings, 'warning')}"
                          if warnings else "") + ".")
    else:
        lines.append(f"  Did not pass: {_plural(errors, 'error')}, "
                     f"{_plural(warnings, 'warning')}.")
    for f in problems:
        word = "ERROR" if f.get("severity") == "error" else "WARNING"
        lines.append(f"    {word}: {f.get('message', '')}")
    if notes:
        lines.append("  Checked: " + "; ".join(notes) + ".")
    return "\n".join(lines)


def format_audit(result: Dict) -> str:
    findings = result.get("findings") or []
    s = result.get("summary") or {}
    lines = [f"  Folder: {result.get('category', '')} "
             f"({_plural(result.get('process_count', 0), 'process', 'processes')})",
             f"  {_plural(s.get('errors', 0), 'error')}, "
             f"{_plural(s.get('warnings', 0), 'warning')}, "
             f"{_plural(s.get('info', 0), 'note')}"]
    problems = [f for f in findings if f.get("severity") in
                ("error", "warning")]
    if problems:
        lines.append("")
        lines.append(_table(["", "Process", "What AUDIT found"],
                            _severity_lines(problems, True)))
    # notes, one line for each kind, with the processes they are about
    kinds: Dict[str, List[Dict]] = {}
    for f in findings:
        if f not in problems:
            kinds.setdefault(f.get("check", ""), []).append(f)
    for check, fs in kinds.items():
        lines.append("")
        first = fs[0].get("message", "")
        if len(fs) == 1:
            lines.append(f"  Note: {fs[0].get('process', '')}: {first}")
        else:
            lines.append(f"  Note ({len(fs)} processes), for example "
                         f"{fs[0].get('process', '')}: {first}")
            lines.append("    Also: " + ", ".join(
                f.get("process", "") for f in fs[1:]))
    lines.append("")
    lines.append("  AUDIT does not compare amounts between connected "
                 "processes: openLCA scales each process to what the next "
                 "one needs, so 1 kg out feeding 5 kg in is not a "
                 "mismatch.")
    return "\n".join(lines)


def format_extract(result: Dict) -> str:
    procs = result.get("processes") or []
    lines = [f"  Folder: {result.get('category', '')} "
             f"({_plural(len(procs), 'process', 'processes')}, "
             f"{_plural(result.get('model_flow_count', 0), 'flow')} made "
             f"here)"]
    for p in procs:
        lines.append("")
        lines.append(f"  {p.get('name', '')}")
        rows = []
        params = {q.get("name"): q for q in p.get("parameters") or []}
        for x in p.get("exchanges") or []:
            amount = x.get("amount")
            formula = x.get("formula") or ""
            q = params.get(formula)
            if q is not None and q.get("formula") is None:
                # an amount olcaBASIC wrote as a parameter of the process
                shown = fmt_amount(q.get("value"))
            elif formula:
                shown = f"{formula}"
            else:
                shown = fmt_amount(amount)
            rows.append([
                "OUTPUT" if not x.get("is_input") else "INPUT",
                shown, x.get("unit", ""), x.get("flow_name", ""),
                ("reference" if x.get("is_qref") else
                 (x.get("provider_name") or ""))])
        lines.append(_table(["", "Amount", "Unit", "Flow",
                             "Provider"], rows))
        named = [q for q in params.values()
                 if not str(q.get("name", "")).startswith("p0")
                 and not str(q.get("name", "")).startswith("p1")]
        if named:
            lines.append("    Parameters: " + ", ".join(
                f"{q['name']} = "
                + (q["formula"] if q.get("formula") else
                   fmt_amount(q.get("value")))
                for q in named))
    providers = result.get("providers_referenced") or {}
    outside = sorted(set(providers.values()))
    if outside:
        lines.append("")
        lines.append(f"  Providers named by these processes: "
                     f"{len(outside)}")
        for name in outside:
            lines.append(f"    {name}")
    return "\n".join(lines)


def format_system_links(result: Dict) -> str:
    links = result.get("links") or []
    lines = [f"  Product system: {result.get('system', '')}"]
    term = result.get("search_term")
    if term and term != "(all)":
        lines.append(f"  Links whose names contain '{term}'")
    rows = [[l.get("provider_name", ""), l.get("flow_name", ""),
             l.get("receiving_process_name", "")] for l in links]
    lines.append(_table(["Provider", "Flow", "Into"], rows))
    total = result.get("total_matching", len(links))
    if result.get("truncated"):
        lines.append(f"  Showing {len(links)} of {total} links. SHOW "
                     f"SYSTEM \"{result.get('system', '')}\" LINKS \"text\" "
                     f"shows those whose names contain the text.")
    else:
        lines.append(f"  {_plural(total, 'link')}.")
    return "\n".join(lines)


def _scores(parsed) -> str:
    if not parsed:
        return ""
    return "; ".join(f"{k} {v}" for k, v in parsed.items())


def format_process_quality(result: Dict) -> str:
    lines = [f"  Process: {result.get('process_name', '')}"]
    pdq = result.get("process_dq_system")
    edq = result.get("exchange_dq_system")
    lines.append(f"  Process data quality system: {pdq or 'none'}")
    lines.append(f"  Flow data quality system:    {edq or 'none'}")
    if result.get("process_dq_entry"):
        lines.append(f"  Process scores {result['process_dq_entry']}: "
                     f"{_scores(result.get('process_dq_parsed'))}")
    exs = result.get("exchanges_with_dq") or []
    total = result.get("total_exchanges", 0)
    if not exs:
        lines.append(f"  None of its {_plural(total, 'flow')} has pedigree "
                     f"scores or a base uncertainty.")
        return "\n".join(lines)
    rows = []
    for x in exs:
        rows.append(["INPUT" if x.get("is_input") else "OUTPUT",
                     x.get("flow", ""), x.get("dq_entry") or "",
                     _scores(x.get("dq_parsed"))])
    lines.append(f"  {len(exs)} of its {_plural(total, 'flow')} have "
                 f"scores:")
    lines.append(_table(["", "Flow", "Scores", "Meaning"], rows))
    return "\n".join(lines)
