# olcaBASIC 0.6.0

05/12/2026. Every rule has an ID, refusals name it, and a Session can keep a trace. Nothing a program does changes: a program that ran on 0.5.2 runs the same on 0.6.0, and one that was refused is refused with the same message and hint.

## Rules have IDs

`olcabasic/rules.py` lists the 51 rules olcaBASIC enforces, from `BR-01` (a background process goes through a bridge) to `EPD-16` (proxy data within the programme's limit). Each entry has:

- its category: refuses before writing, checks a result, or protects the database
- what it holds, in a sentence
- its source: a Below280 convention, an openLCA requirement, or a standard (EN 15804+A2, the International EPD System). Clause numbers are added only once checked against the standard's text.
- where it is enforced in the code
- the NOTEs it writes in normal output (`messages`), so they can be found

A rule is a refusal of a program that could have been carried out but would give a wrong model or number, or harm the database. Errors (bad syntax, a name that does not exist, a unit openLCA does not have) are not rules and have no ID.

**Refusals name their rule.** At the terminal the error ends `(rule BR-01)`; in `Session.run` (and the MCP's `olcabasic_run`) the error has `"rule": "BR-01"`. Errors with no rule are unchanged.

**`HELP RULES`** lists the rules by group, and `HELP RULE "BR-01"` shows one with its category, source and where it is enforced. The MCP's `olcabasic_help` takes `rules` the same way. The README's command reference ends with the table, made from the same list.

**Tests.** Each of the 30 shortcut cases is refused by the rule expected for it, every rule ID in the code is in the list, and the database's own protections are never marked as ones that could be relaxed.

## The trace

`Session(trace="run.jsonl")`, or the environment variable `OLCABASIC_TRACE`, writes a record of each run: the program, each top-level statement with its outcome and time, each rule that refused, each validation with its time, and each calculation with its results, one JSON object a line. `OLCABASIC_TRACE_CONTEXT` adds a JSON object of your own to the first record (a run ID, a task). [TRACE_SCHEMA.md](TRACE_SCHEMA.md) describes every record. With no trace asked for, nothing is written, and a traced run prints the same as one without (tested). A trace holds the programs in full and their results, so on a client's model it holds the client's data: keep it with the model.

The trace also has a `database` record (counts, the name family, and a fingerprint of the database's contents), a `write` record for every create, update and delete olcaBASIC makes in openLCA, and each calculation's `system_id`, so a reader can put changes and calculations in order without olcaBASIC's own checks.

Validations are timed on their own because olcaBASIC validates a product system by itself before its first calculation in a session, and when `MAKE SYSTEM` builds it again after a change.

## Why

For the paper on olcaBASIC and the MCP: the experiment compares assistants with and without the rules, and needs each rule to be named in what the assistant was told and in the record of what it did. The release has no way round its rules; an experiment build that logs a rule instead of enforcing it exists only on a tagged branch.

## Fixed

With openLCA's IPC server running but no database open, a program that made a flow or a bridge was refused with 'the database family is not known'. It now says that no database is open in openLCA.
