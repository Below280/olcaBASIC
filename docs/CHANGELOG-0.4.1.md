# olcaBASIC 0.4.1

Released 01/12/2026. Fixes from the first week of 0.4.0 in use: bug reports from rebuilding the Below280 course models on the new FLCAC and from testing the Day 4 course on it (25 to 30/11/2026), and from an assistant working on an ecoinvent 3.9.1 database (24/11/2026).

## olcaBASIC uses openLCA's maths (changes programs)

Decision, 25/11/2026: the maths in olcaBASIC is the maths in openLCA. Every function and operator has openLCA's name, meaning and order of working, so a formula can be copied from a `.baslca` file into openLCA's parameter tab, or the other way, and gives the same number. The meanings follow openLCA's formula interpreter, olca-formula 2.0.1, read from its source.

**Three functions change meaning.** A program that uses them gives different numbers:

| Name | 0.4.0 | 0.4.1, as openLCA | To keep the 0.4.0 result |
|---|---|---|---|
| `SQR(x)` | square root | x squared | `SQRT(x)` |
| `LOG(x)` | natural log | base 10 | `LN(x)` |
| `INT(x)` | rounds down | cuts towards zero (they differ for negative numbers) | `FLOOR(x)` |

**The order of working changes.** A sign binds tighter than `^`, so `-2 ^ 2` is 4 (it was -4), and `^` goes left to right, so `2 ^ 3 ^ 2` is 64 (it was refused). Write `-(2 ^ 2)` for -4. Two signs in a row (`- -2`) are refused, as openLCA refuses them.

**Values inside brackets are separated with `;`, and only `;`.** `MIN(a; b)`, `LEFT$(t$; 3)`, `FUNCTION total(a; b)`. A comma inside a function's brackets is an error pointing to `;`, because openLCA reads `min(3,2)` as 1 without an error. Outside brackets nothing changes: `PRINT a, b`, an exchange line `"name", amount, unit`, and a SUB call `report a, b` keep their commas.

**Inside a function's brackets, conditions are written as openLCA writes them:** `&` or `&&` for AND, `|` or `||` for OR, `NOT(...)` with its condition in brackets, and `XOR`. The words `AND`, `OR` and `NOT a = 1` are refused there, because openLCA would not read them. They still work in `IF ... THEN` and `WHILE`, which never go into openLCA.

**Names ignore case**, as openLCA's parameter names do: `Mass` and `mass` are one variable, kept under its first spelling. Two `LET`s in a PROCESS block that differ only in case are refused.

**New, with openLCA's names and meanings:** `SQRT`, `LN`, `LG`, `TRUNC`, `FRAC`, `FLOOR`, `CEIL`, `SUM`, `AVG`, `MEAN`, `POWER`, `POW`, `IPOWER` (the exponent is cut to a whole number, as openLCA does), `COT`, `COTAN`, `ASIN`, `ACOS`, `ATAN`, `ARCSIN`, `ARCCOS`, `ARCTAN`, `SINH`, `COSH`, `TANH`, `RANDOM()` and `RAND()` (a new number at every openLCA calculation, noted when one goes into a formula), `PI()` and `E()`, `DIV`, `MOD`, `XOR`, `==`, `!=`, `AND(a; b; ...)`, `OR(...)`, `TRUE()`, `FALSE()`. `MIN`, `MAX`, `SUM`, `AVG` and `MEAN` of nothing are 0, as in openLCA. As in openLCA, a bare `pi` or `e` is a name, not a constant.

**Removed:** `ROUND(x, n)`. openLCA's `round` takes one value; write `ROUND(x * 10) / 10`. `MOD`, `DIV` and `XOR` cannot be variable names (openLCA reads them as operators), and a `SUB` or `FUNCTION` cannot have the name of one of openLCA's functions.

**What stays olcaBASIC's own:** `SGN` and the text functions (`LEN`, `VAL`, `STR$`, `LEFT$` and the rest), for the program. openLCA has none of them, so they are refused in a formula; nothing has one meaning here and another there.

## Formula switches: `IF(condition; a; b)`

openLCA's formulas decide with `if(condition; then; else)`, and the course's electricity switch is built on it. olcaBASIC could not write one: `IF` was only a statement, and a comparison in anything that became a formula was refused. The only way round was a `FORMULA "..."` string that olcaBASIC did not check, and it did not work for a dependent parameter at all.

- `IF(condition; a; b)` (also `IFF`, `IIF`) is a function in expressions. In the program it gives `a` or `b`; in an amount or a parameter that uses a variable it is written as openLCA's `if(...; ...; ...)`, nested if need be, so openLCA decides and a parameter set, a scenario or a project variant can flip it.
- Its condition is a comparison, joined with `&`, `|`, `XOR` or `NOT(...)` (or `AND(a; b; ...)`, `OR(...)`, `TRUE()`, `FALSE()`), as openLCA writes it. A number as the condition (`IF(sw; 1; 0)`) is refused: openLCA's `if()` does not take one.
- A comparison anywhere else in a formula is still refused. olca-formula's source settles what openLCA does with one: a formula whose value is true or false "does not evaluate to a number", and `(1 = 1) * 5` fails its check ("Non-decimal argument for numeric operator"); on openLCA 2.7.0 such an amount kept its old value. The hint points at `IF(condition; 1; 0)`. A live test records openLCA's answer for `1 = 1`, `2 < 1`, `(1 = 1) * 5` and `if(1 = 1; 1; 0) + (2 > 1)`.
- A comparison in the program is a number, 1 or 0, not a true or false, so `PRINT`, arithmetic and `IF(...)` agree with openLCA.
- A `LET` inside a `PROCESS` block that uses another parameter (of the block, or a global one) is a dependent process parameter with its formula, and an amount that uses a block's `LET` is written as a formula naming it. Before, both were written as fixed numbers, so changing the parameter in a scenario changed nothing.
- An amount written as a formula is stored with the value the formula has now, not 0, so `SHOW PROCESS` and the openLCA editor show it.
- Whole numbers are written into formulas as `3`, not `3.0`, so `if(composite_part_electricity_switch = 0; 1; 0)` reads as the course model does.

The tests work about 110 expressions out three times, in olcaBASIC, as the formula olcaBASIC writes, and as the text itself pasted into openLCA, the last two in a Python port of openLCA's formula interpreter (`tests/olca_formula.py`, which the test database now also calculates with). All three must give the same number, including for negative numbers. Formulas written as in openLCA are also pasted into olcaBASIC and checked the same way.

## Bridges named the other ways

A bridge is now recognised by any of the conventions in use: `BRIDGE | ...`, a name ending `(bridge)`, or a folder with "bridge" or "bridges" in its name (`Bridges`, `bridge processes`). A correctly bridged course model was refused at `CALCULATE`.

On an FLCAC database, FLCAC's library folders (`Bridge Processes`, `Equipment`, `Proxy Processes`, `Other Activities`, `demands`) are background data, like its NAICS folders (decided 30/11/2026). Their top folders carry no classification code, so olcaBASIC had taken their 300 or so processes for a model's own: `DELETE FLOW`, `DELETE PARAMETER` and `DELETE FOLDER ... WITH CONTENTS` read every one. A bridge's `PROVIDER` can name one of them (the microalgae model's citric acid bridge takes `Citric acid Bridge; USLCI to USEEIO`); a model's own process reaches it through a bridge of its own, as with any other background process. On other databases, folders with those names are a model's.

## Results students can read (report of 30/11/2026, before Day 4)

- `CATEGORY "name"` (or `CATEGORIES "a", "b"`) on `CALCULATE`, `RUN SCENARIOS` and `SENSITIVITY` prints only those impact categories, in that order: `CALCULATE "Production of composite part" USING "IPCC" CATEGORY "AR6-100"` prints one row. The result keeps every category, so `RESULT` and `SAVE` work as before. A name the method does not have is refused before anything is calculated, with 'Did you mean' and the method's categories.
- Results are printed as plain decimals, five significant figures with at least two decimals (`159.02`, `4.9665`); scientific notation only below 0.001 or from 1,000,000 up. This is on `CALCULATE`, `RUN SCENARIOS`, `SENSITIVITY` and `RESULT`; `SAVE` keeps full precision. A table's heading is never cut, so its underline matches it.
- `RUN SCENARIOS ... FROM SYSTEM` runs the baseline parameter set first, then the others as stored. `FROM SYSTEM` also works inside a `RUN SCENARIOS ... END RUN` block, as on the first line (it was read as a variable called SYSTEM).
- `SENSITIVITY` with `CATEGORY` prints one table per category with one row per parameter (the result at -n% and +n% and the change), largest effect first, so it stays narrow however many parameters are varied and the top row answers 'which input matters most?'. Without `CATEGORY` it is the table it was, in plain decimals.

## Running a program file

- `python -m olcabasic run file.baslca` prints an error with its line and its hint ('what to type'), as the terminal and the MCP do. It printed the message alone, so a refused `BRIDGE` showed what was wrong and not how to fix it.
- A program file with a parse error exits with code 1, as one with any other error does. It exited with 0.

## Bridges that share a flow, and deleting folders

- `FLOW "name"` in a `BRIDGE` block names the bridge's own flow, so several bridges make one flow and a process can take it from any of them, as in the Day 2 course model: the grid bridge, the solar bridge and `electricity_switch` all make one electricity flow, and the main process's provider can be changed to the switch. A flow of that name is used if there is one (it must have the bridge's unit, or the error lists its units) and made if not. The bridge process keeps its own name, so each says which provider it links to. Without `FLOW` nothing changes. A bridge keeps the flow it was made with; asking for another is refused.
- A flow named `BRIDGE | ...` is one flow wherever it is asked for, so a switch process's `OUTPUT MAKE FLOW "BRIDGE | Electricity | MJ", 1, MJ, PRODUCT` takes the bridges' flow even from another folder, instead of making a second flow of the same name.
- A bridge never joins another model's bridge without saying so (report of 30/11/2026: on Day 4 the training models already hold `BRIDGE | Steel | kg` and `BRIDGE | Electricity | MJ`). If a bridge of the same name is in another folder, it is used when it has the same provider and conversion (`BRIDGE | Steel | kg already exists in ..., with the same provider. Using it.`), and the block is refused when it doesn't, naming the bridge there and suggesting another name. Without `FLOW`, a bridge whose flow other processes already make is refused, naming them, with `FLOW` as the way to share on purpose.
- `SHOW PROCESS` on a bridge whose flow other processes make says so: `Its flow, BRIDGE | Electricity | MJ, is shared with: BRIDGE | Electricity solar | MJ, electricity_switch`.
- `DELETE FOLDER "path" WITH CONTENTS` clears a folder in one go: the product systems of its processes, its processes, its flows, then the folders (report of 30/11/2026: clearing the Day 4 practice folder took about four minutes and every name, in the right order). Each product system and each process outside the folder (and outside the background folders) is read once, not once per flow; anything there that uses what is in the folder stops it before anything is deleted, named. It refuses background folders and folders holding other kinds of entity, asks first in the terminal (CONFIRM DELETE ON in a program), and lists the global parameters only the deleted processes used, with the `DELETE PARAMETER` lines to remove them.
- `DELETE FOLDER "path"` deletes the folder and the empty folders inside it, in every tree that has a folder with that path (processes, flows, systems and the rest), deepest first. Anything still in them stops it, named. It needs `CONFIRM`, or `CONFIRM DELETE ON` in a program, and refuses background folders. openLCA keys a folder by its type and path, which is how olcaBASIC finds folders that are empty.

## Bridges that convert

A bridge was always 1 unit in, 1 unit out, in the provider's unit. Real bridges convert: FLCAC's own (`Citric acid Bridge; USLCI to USEEIO`: 1 kg out, 2.24 USD in) and the Day 2 course model's (1 Item(s) of a chemical factory takes 6,300,000 USD of Manufacturing buildings; 35.4 MJ of heat takes 1 m3 of natural gas). The course model could not be built as students build it by hand (bug report, 25/11/2026).

- `INPUT amount unit` in a `BRIDGE` block says how much of the provider, in one of the provider flow's own units, one unit of the bridge takes. `OUTPUT amount` gives the bridge's own side when it is not 1. In a `WASTE` bridge the two are the other way round. Without them the bridge is 1:1, as before.
- The amounts can be numbers, variables or formulas. A `LET` in the block is a process parameter of the bridge, and an amount that uses it keeps its formula; a top-level variable becomes a global parameter, as in `MAKE PROCESS`.
- A converting bridge's flow is measured in its own unit's flow property (`Item(s)`: Number of items, `MJ`: Energy). The `INPUT` unit is checked against the provider's flow.
- A bridge whose unit the provider doesn't have, with no `INPUT`, is refused with the fix in the hint: `Add a line such as INPUT 1 USD`.
- Run again with another `INPUT`, the bridge's conversion is updated and the output says so; an identical block changes nothing.
- `SHOW PROCESS` on a bridge adds a line such as `Conversion: 1 Item(s) of the bridge takes 6,300,000 USD of 'Manufacturing buildings'`, and an amount with a formula is shown with its value.

Found the same day:

- `EDIT PROCESS ... ADD INPUT` and `UPDATE INPUT` take amounts that use the process's own parameters (`1 / gas_lhv_mj_per_m3`), as a `PROCESS` block does, and keep the formula. An updated formula stores the value it has, not 0.
- `SYSTEM` printed a run of `ERROR:root:no ID or name given` lines: olca-ipc logs one each time it is asked to look up an empty reference. olcaBASIC already handles the empty result, so the lookup is no longer made.
- `Process not found` and `Flow not found` suggest close names: `Did you mean 'Practice part; at plant'?`
- A variable used in a formula is matched whatever its case, as names now ignore case.

## USD, and units that more than one flow property has

Every USEEIO v2.0 flow is measured in 'Producer price, USD 2012', and FLCAC holds USD in two unit groups ('Currencies' and 'Units of currency'). olcaBASIC found no flow property for USD, so no bridge to USEEIO could be made (bug report, 25/11/2026): the course's chemical factory (6,300,000 USD of Manufacturing buildings) and its phosphate rock (0.185 USD of nonmetallic minerals per kg).

- A bridge is measured in the provider flow's own flow property that has the bridge's unit. A USD bridge to a USEEIO process is in 'Producer price, USD 2012', whatever the database calls its currency groups, and each exchange's USD is the unit of its own property's group.
- `PROPERTY "flow property"` names the property, in a `BRIDGE` block, on `MAKE FLOW` and on an `OUTPUT MAKE FLOW` line, for a unit more than one property has. It is used before the built-in table.
- On FLCAC, USD on its own means 'Producer price, USD 2012', when the database has it.
- A unit that more than one flow property has, with none named, is an error that lists them and suggests `PROPERTY`. A unit that none has says so. Before, both were reported as "openLCA has no factor", which was not the cause.
- `FIND UNIT` lists every flow property that has the unit.
- A product system keeps its process's name. openLCA adds the location's code ("... - US"), and later commands that used the program's name failed.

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
