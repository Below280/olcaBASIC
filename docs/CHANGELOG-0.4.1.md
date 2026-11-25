# olcaBASIC 0.4.1

Fixes from the first days of 0.4.0 in use: a bug report from rebuilding the Below280 course models on the new FLCAC (25/11/2026), and an assistant working on an ecoinvent 3.9.1 database (24/11/2026).

## olcaBASIC uses openLCA's maths (changes programs)

Decision, 25/11/2026: if openLCA accepts a formula, olcaBASIC accepts it and gives the same value. Every function and operator means in olcaBASIC what it means in openLCA, under the same name, so a formula reads the same in a `.baslca` file, in openLCA's parameter tab and on the course slides, and can be copied either way. olcaBASIC refuses only what openLCA would reject or misread, and says why. The meanings follow openLCA's formula interpreter, olca-formula 2.0.1, read from its source.

**Three functions change meaning.** A program that uses them gives different numbers, so each use warns (once a line, and in a dry run):

| Name | 0.4.0 | 0.4.1, as openLCA | To keep the 0.4.0 result |
|---|---|---|---|
| `SQR(x)` | square root | x squared | `SQRT(x)` |
| `LOG(x)` | natural log | base 10 | `LN(x)` |
| `INT(x)` | rounds down | cuts towards zero (they differ for negative numbers) | `FLOOR(x)` |

**Values inside brackets are separated with `;`, and only `;`.** `MIN(a; b)`, `LEFT$(t$; 3)`, `FUNCTION total(a; b)`. A comma inside a function's brackets is an error pointing to `;`, because openLCA reads `min(3,2)` as 1 without an error. Outside brackets nothing changes: `PRINT a, b`, an exchange line `"name", amount, unit`, and a SUB call `report a, b` keep their commas. Programs that wrote `MIN(a, b)` need the `;`.

**New, with openLCA's names and meanings:** `SQRT`, `LN`, `LG`, `TRUNC`, `FRAC`, `FLOOR`, `CEIL`, `SUM`, `AVG`, `MEAN`, `POWER`, `POW`, `IPOWER` (the exponent is cut to a whole number, as openLCA does), `COT`, `COTAN`, `ASIN`, `ACOS`, `ATAN`, `ARCSIN`, `ARCCOS`, `ARCTAN`, `SINH`, `COSH`, `TANH`, `RANDOM()` and `RAND()` (a new number at every openLCA calculation, noted when one goes into a formula), and the constants `PI` and `E` (written `pi()` and `e()`). `MIN`, `MAX`, `SUM`, `AVG` and `MEAN` of nothing are 0, as in openLCA.

**Operators:** `DIV` (both sides rounded to whole numbers, then divided, dropping the remainder) and `MOD` (the remainder keeps the sign of the number divided), at the level of `*` and `/`; `==` and `!=` for `=` and `<>`; and inside brackets `&`, `&&` for `AND` and `|`, `||` for `OR`.

**What is refused, because openLCA would read it differently:**

- `-a ^ b` without brackets: openLCA reads `-2^2` as 4, maths as -4. Write `(-a) ^ b` or `-(a ^ b)`. (In 0.4.0, `-2 ^ 2` was -4.) `a ^ b ^ c` still needs brackets.
- `E`, `PI`, `MOD` and `DIV` as variable names, and a `SUB` or `FUNCTION` with the name of one of openLCA's functions.
- `ROUND(x; n)` in a formula: openLCA's `round` takes one value. In the program it still rounds to n places.

## Formula switches: `IF(condition; a; b)`

openLCA's formulas decide with `if(condition; then; else)`, and the course's electricity switch is built on it. olcaBASIC could not write one: `IF` was only a statement, and a comparison in anything that became a formula was refused. The only way round was a `FORMULA "..."` string that olcaBASIC did not check, and it did not work for a dependent parameter at all.

- `IF(condition; a; b)` (also `IFF`, `IIF`) is a function in expressions. In the program it gives `a` or `b`; in an amount or a parameter that uses a variable it is written as openLCA's `if(...; ...; ...)`, nested if need be, so openLCA decides and a parameter set, a scenario or a project variant can flip it.
- Its condition is a comparison, joined with `AND`, `OR` or `NOT` (or `AND(a; b; ...)`, `OR(...)`, `TRUE()`, `FALSE()`), written as openLCA writes it. A number as the condition (`IF(sw; 1; 0)`) is refused: openLCA's `if()` does not take one.
- A comparison anywhere else in a formula is still refused. olca-formula's source settles what openLCA does with one: a formula whose value is true or false "does not evaluate to a number", and `(1 = 1) * 5` fails its check ("Non-decimal argument for numeric operator"); on openLCA 2.7.0 such an amount kept its old value. The hint points at `IF(condition; 1; 0)`. A live test records openLCA's answer for `1 = 1`, `2 < 1`, `(1 = 1) * 5` and `if(1 = 1; 1; 0) + (2 > 1)`.
- A comparison in the program is a number, 1 or 0, not a true or false, so `PRINT`, arithmetic and `IF(...)` agree with openLCA.
- A `LET` inside a `PROCESS` block that uses another parameter (of the block, or a global one) is a dependent process parameter with its formula, and an amount that uses a block's `LET` is written as a formula naming it. Before, both were written as fixed numbers, so changing the parameter in a scenario changed nothing.
- An amount written as a formula is stored with the value the formula has now, not 0, so `SHOW PROCESS` and the openLCA editor show it.
- Whole numbers are written into formulas as `3`, not `3.0`, so `if(composite_part_electricity_switch = 0; 1; 0)` reads as the course model does.

The tests work about 90 expressions out twice, in olcaBASIC and in a Python port of openLCA's formula interpreter (`tests/olca_formula.py`), which the test database now also calculates with, and require the same number, including for negative numbers.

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
