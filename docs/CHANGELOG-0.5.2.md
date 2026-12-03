# olcaBASIC 0.5.2

Released 03/12/2026.

## `INPUT` asks when a program is run at a terminal

`python -m olcabasic run program.baslca` now asks each `INPUT`, as `RUN "program.baslca"` does at the `>` prompt; Enter takes the `DEFAULT`. In 0.5.1 a program started this way never asked: `INPUT` always took its `DEFAULT`, so `INPUT ... FROM LIST` could not be used to pick from a list.

A program still runs without asking where nobody can answer:

- `python -m olcabasic run program.baslca --unattended`, for a scheduled job
- with no terminal (output piped, or started by another program)
- from a Session or the MCP

There `INPUT` takes its `DEFAULT` and a NOTE says so, as before.
