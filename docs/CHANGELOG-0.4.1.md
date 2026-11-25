# olcaBASIC 0.4.1

Fixes from the first days of 0.4.0 in use: a bug report from rebuilding the Below280 course models on the new FLCAC (25/11/2026), and an assistant working on an ecoinvent 3.9.1 database (24/11/2026).

## Formula switches: `IF(condition, a, b)`

openLCA's formulas decide with `if(condition; then; else)`, and the course's electricity switch is built on it. olcaBASIC could not write one: `IF` was only a statement, and a comparison in anything that became a formula was refused. The only way round was a `FORMULA "..."` string that olcaBASIC did not check, and it did not work for a dependent parameter at all.

- `IF(condition, a, b)` is a function in expressions. In the program it gives `a` or `b`; in an amount or a parameter that uses a variable it is written as `if(...; ...; ...)`, nested if need be, so openLCA decides and a parameter set, a scenario or a project variant can flip it.
- A comparison, `AND`, `OR` or `NOT` goes into a formula only as the condition of `IF(...)`, written as openLCA writes it (`and(a; b)`, `or(a; b)`, `not(a)`). On its own it is still refused, because openLCA keeps the old amount when a formula gives it a true or false; the hint now points at `IF(...)`.
- A comparison in the program is a number, 1 or 0, not a true or false, so `PRINT`, arithmetic and `IF(...)` agree with openLCA.
- A `LET` inside a `PROCESS` block that uses another parameter (of the block, or a global one) is a dependent process parameter with its formula, and an amount that uses a block's `LET` is written as a formula naming it. Before, both were written as fixed numbers, so changing the parameter in a scenario changed nothing.
- An amount written as a formula is stored with the value the formula has now, not 0, so `SHOW PROCESS` and the openLCA editor show it.

## Bridges named the other ways

A bridge is now recognised by any of the conventions in use: `BRIDGE | ...`, a name ending `(bridge)`, or a folder with "bridge" or "bridges" in its name (`Bridges`, `bridge processes`, FLCAC's `Bridge Processes`). A correctly bridged course model was refused at `CALCULATE`.

## Reading a database as it is

- The database family is read from the top folders first (ISIC sections mean ecoinvent, NAICS codes the US databases), then from the flow property names. An ecoinvent 3.9.1 database that carries openLCA's own names ("Duration", "Goods transport (mass*distance)") was taken for FLCAC.
- A unit finds a flow property the database has, whichever family's name it carries, or the default property of the unit group that holds it.
- A location filter (`FIND PROCESS ... AT`) matches a process whose location is held as a code ("GB") or as a name ("United Kingdom ...").
- `SHOW GLOBAL PARAMS` picks out the global parameters before applying its limit. openLCA lists process parameters among them, so on a large database it found none.
- `SHOW PROCESS` shows an amount that follows a parameter of the model as `name = value`. Only the parameters olcaBASIC made for plain numbers (`p01_...`) are shown as the number alone.
- `CAT` and `DIR` keep the folders made this session (`CDIR`, `MKDIR`) to the tree they were made in, so a flow folder no longer appears among the processes.

## Not in this release

- A bridge that converts units (6,300,000 USD of buildings per factory; 35.4 MJ per m3 of gas) still has to convert in the process that uses it. Whether a bridge should carry a factor is a design question, kept for 0.5.
- `FORMULA "..."` strings are still passed through unchecked.
