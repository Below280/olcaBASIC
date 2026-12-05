# The trace (olcaBASIC 0.6)

A trace records what a Session did, one JSON object a line, appended to one file. It is off unless asked for:

- `Session(trace="run.jsonl")`, or
- the environment variable `OLCABASIC_TRACE` naming the file (the MCP server's Session reads it), with `OLCABASIC_TRACE_CONTEXT` optionally holding a JSON object that goes into the first record (a run ID, the task, the model).

`OLCABASIC_BUILD_TAG`, when set, is recorded with the software versions (for example the git tag a run was made with).

The trace only writes. A program runs and prints the same with or without it (tested).

**A trace holds your model.** It records each program in full and the results it calculated, so on a client's model it holds the client's data: process names, amounts, parameters and impact results. Keep it where the model is kept, and don't send it to anyone you would not send the model to.

## Fields every record has

| Field | Meaning |
|---|---|
| `event` | the kind of record, below |
| `time` | UTC, ISO 8601 with milliseconds |
| `t` | seconds since the trace started (monotonic clock; only goes up) |

## Records

### `start`: once, when the Session opens the trace

| Field | Meaning |
|---|---|
| `schema` | 1 |
| `context` | the object from `OLCABASIC_TRACE_CONTEXT`, or `{}` |
| `versions` | `olcabasic`, `olca-ipc`, `olca-schema`, `b280-olca-mcp` when installed, `build_tag` when set |
| `python`, `platform` | where it ran |

### `mcp_call` and `mcp_reply`: each MCP tool call (B280-olca-MCP 2.2)

| Field | Meaning |
|---|---|
| `tool` | `olcabasic_run`, `olcabasic_help`, `olcabasic_reset` or `python_exec` |
| `arguments` | as the client sent them (`mcp_call`) |
| `reply` | the text the client received (`mcp_reply`) |
| `seconds` | time the call took (`mcp_reply`) |

The records of the program the call ran come between the two.

### `run`: each `Session.run`

| Field | Meaning |
|---|---|
| `run` | 1, 2, 3 ... in this Session |
| `code` | the program, in full |
| `dry_run` | true for a dry run |
| `filename` | the file it came from, if any |

### `line`: each top-level statement of a run

A block (`MAKE PROCESS ... END PROCESS`, `FOR ... NEXT`, a `SUB` call) is one record, at its first line.

| Field | Meaning |
|---|---|
| `run` | which run |
| `line` | the line number in the program |
| `command` | the statement's kind (`Process`, `Calculate`, `Validate` ...) |
| `outcome` | `ok` or `error` (the run stops at the first error) |
| `seconds` | time it took |
| `rule` | the rule's ID when a rule refused it (see `HELP RULES`) |

### `validate`: each validation of a product system

Kept apart so its time can be left out of comparisons: olcaBASIC validates a system automatically before its first calculation in a session and when `MAKE SYSTEM` rebuilds it after a change.

| Field | Meaning |
|---|---|
| `line` | the line that caused it |
| `system_id` | the product system |
| `why` | `VALIDATE`, `before calculating`, `rebuilt after a change` or `EPD CHECK` |
| `seconds` | time it took |
| `valid` | true or false, or null if it could not run |
| `error` | why it could not run, or null |

### `calculation`: each calculation a line made

| Field | Meaning |
|---|---|
| `line` | the line |
| `call` | `calculate`, `monte_carlo`, `run_scenarios`, `run_scenarios_csv`, `run_sensitivity`, `run_sensitivity_csv` or `run_parameter_sets` |
| `system`, `method`, `allocation`, `iterations` | when the result names them |
| `impacts` | up to 50 rows of `category`, `amount`, `unit` (and `mean`, `sd` for Monte Carlo) |
| `scenarios` | the scenario names, for scenario runs |

### `rule`: each refusal by a rule

| Field | Meaning |
|---|---|
| `run` | which run |
| `rule` | the rule's ID |
| `line` | the line refused |
| `outcome` | `refused` (an experiment build that logs a rule instead writes `logged`) |
| `message`, `hint` | what the program was told |

### `run_end`: the end of each run

| Field | Meaning |
|---|---|
| `run` | which run |
| `ok` | true if no error |
| `errors` | the errors, as `Session.run` returns them (`line`, `message`, `hint`, and `rule` when a rule refused) |
| `warnings` | how many NOTEs and WARNINGs it wrote |
| `seconds` | time the run took |

## What the trace does not hold

Model turns and tokens: those belong to whatever calls the model (an evaluation harness), which can write its own records into the same file, with the same `event`, `time` and `t` fields, and its own event names.
