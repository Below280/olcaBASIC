# olcaBASIC 0.5.0

Released 02/12/2026. From the Day 4 slide work of 01/12/2026: the line that writes to openLCA says so, and each of the Day 4 Python scripts has an olcaBASIC equivalent that does the same job.

## `PARAMETER` makes openLCA parameters; `LET` is a program variable (changes programs)

Before, `LET` did two jobs. A top-level variable used as an amount became a global parameter, and a `LET` inside `MAKE PROCESS` was a process parameter. So whether a value ended up in the database depended on how it was used later, and with `FOR`, `WHILE` and `FUNCTION` in the language a loop counter or a helper value could become a global parameter in the user's database.

| Keyword | Means | Where it lives |
|---|---|---|
| `LET x = …` (or `x = …`) | a program variable, as in any BASIC | in the program only; never written to openLCA |
| `PARAMETER x = …` (or `PARAM`) | an openLCA parameter | top level: a global parameter. Inside `MAKE PROCESS` or a `BRIDGE` block: a parameter of that process. Inside `SCENARIO`: that parameter's value in the scenario |

- **`PARAMETER` does everything `LET` did for parameters:** a parameter defined from other parameters keeps its formula, `UNCERTAINTY` works on it, and it is written when a process, `LINK` or `EDIT` uses it.
- **A `LET` variable used in an amount** goes to openLCA as its value, a fixed number, with a NOTE once per variable: `bracket_steel is a program variable, not a PARAMETER, so the amount is the fixed number 2. Use PARAMETER bracket_steel = 2 to keep it as a parameter.` In a formula with parameters it is written as its number: `per_part * parts` with `LET parts = 4` is `(per_part * 4)`. The same holds for a `FOR` or `FOR EACH` variable, so a loop that builds processes makes no parameter.
- **`LET` inside `MAKE PROCESS`, `BRIDGE` or `SCENARIO` is refused,** with the fix: `Inside a process, parameters are written PARAMETER name = value.` (`SET` inside `SCENARIO` is refused the same way.)
- **`EDIT PROCESS`** takes `ADD PARAMETER` and `UPDATE PARAMETER` as well as `ADD PARAM` and `UPDATE PARAM`.
- **`UPDATE PARAMETER name = value`** stays: it writes the global parameter now, where `PARAMETER` writes it when something uses it.
- **`UNCERTAINTY` needs `PARAMETER`:** `LET a = 1 UNCERTAINTY …` is refused.
- **`PARAMETER` goes at the top level,** not inside a `SUB` or `FUNCTION` (a `SUB`'s variables were always plain values).
- **`HELP LET`** says that `LET` never writes to openLCA and points to `HELP PARAMETER`.

Changed to match: `HELP` (`LET`, `PARAMETER`, `MAKE PROCESS`, `BRIDGE`, `SCENARIO`, `MONTECARLO`, `FUNCTION`), the README, the EPD sensitivity template, `SHOW PROCESS … FIELDS` (prints `PARAMETER name UNCERTAINTY …`), `test_features.baslca` and its 0.3.0 copy in `tests/golden`, and the tests.

Also: `STR$(1)` is `1`, not `1.0`.

## Numbered lists, `TOP n` and `SAVE` (Python scripts 1 and 3)

`FIND PROCESS`, `FIND FLOW`, `FIND SYSTEM`, `FIND METHOD`, `PRINT PROCESSES`, `PRINT SYSTEMS` and `PRINT METHODS` number their lines (1, 2, 3 …). `TOP n` gives the first n, in the order openLCA returns them, as `client.get_descriptors(o.Process)[:n]` does; `FIND PROCESS ""` finds every process. `SAVE "file.csv"` writes the list. `SAVE` also goes on `PRINT PARAMS`, `PRINT GLOBAL PARAMS` and `SHOW GLOBAL PARAMS`.

```basic
FIND PROCESS "" TOP 5
PRINT METHODS
```

## Parameter values from a file (Python script 2)

```basic
SHOW SYSTEM "Production of composite part" PARAMS FROM "parameters.csv"
  SAVE "parameters_values.csv"
```

`FROM` reads the first column of the file, under its header row, and looks each name up in the system's parameters and then the global ones. A name found in neither is listed as `NOT FOUND` and does not stop the command. `SAVE` writes `name,value,scope,formula`: scope is the process the parameter belongs to, or `global`; the formula is given for global parameters. `SAVE` can end the line or start the next one.

## `INPUT` that runs unattended and picks from a list (Python scripts 3 to 5)

```basic
FIND PROCESS "" TOP 5
INPUT "Pick a process (number)", choice FROM LIST DEFAULT 1
SYSTEM choice
```

- **`DEFAULT value`:** at the terminal Enter takes it. Run from a file (`python -m olcabasic run`), a `Session` or the MCP, nobody is asked: the DEFAULT is used and a NOTE says so. Without a DEFAULT there, `INPUT` stops with an error that shows the fix. A program that runs unattended never waits.
- **`FROM LIST`** picks from the last numbered list. The answer is a number on the list or a name on it, and the variable gets the item's name (its UUID if the list holds the name twice), ready for `SYSTEM`, `CALCULATE` or `USING`. At the terminal a wrong answer is asked again, with the names close to it; unattended it is an error.

`FROM LIST` is a deliberate choice over picking from any list a number lands on: a program can ask "how many runs?" straight after a list, and that answer has to stay a number.

## Sensitivity on many parameters (Python script 7)

```basic
SENSITIVITY ON "Production of composite part" USING "IPCC" BY 20% CATEGORY "AR6-100"
  VARY ALL IN PROCESS "Production of composite part"
END SENSITIVITY
```

`VARY ALL IN PROCESS "name"` varies the system's input parameters of that process; `VARY ALL "text"` those whose names contain the text. Parameters at 0 are left out (a percentage of 0 is 0) and named in a NOTE, and so are olcaBASIC's own numbered amounts (`p01_…`). A bare `VARY ALL` is refused: the composite system has 234 parameters once FLCAC's own are counted, about 470 calculations.

## A result into a variable

```basic
FOR EACH e IN 170, 200
  SCENARIO "Run"
    PARAMETER composite_part_electricity = e
  END SCENARIO
  RUN SCENARIOS ON "Production of composite part" USING "IPCC" CATEGORY "AR6-100"
  LET gwp = RESULT("AR6-100")
  PRINT e, gwp
NEXT
```

`RESULT("category")` is the amount of an impact category in the last `CALCULATE`, or in the scenario of the last `RUN SCENARIOS` when it ran one; with several it asks which. `RESULT("category"; name)` reads the result kept with `CALCULATE … AS name`, or the scenario of that name (the values are separated with `;`, as in every function). It is the program's own, like `SGN`: it goes into a `LET` variable, and `PARAMETER x = RESULT(…)` is refused with the way round it (`LET v = RESULT(…)`, then `PARAMETER x = v`).

## Smaller

- A dry run no longer says `PRINT a, b` needs a connection, and counts `VARY ALL` as something to vary.

## From the live run of the course's rebuild scripts (02/12/2026)

- **A flow that is in a process twice is compared as a set.** `PMMA production` takes grid electricity twice (polymerisation and extrusion); the database held the two exchanges in the other order, and the block was refused as changed. Equal exchanges are now paired first, then each remaining one with the stored exchange it differs from least, so a real change is still reported as one difference.
- **A global parameter is found whatever its case, and with a space at the end of its name.** The course database's `factory_impact_per_part ` (typed with a trailing space) was not matched by the program's `factory_impact_per_part`, and a second global of that name was made. Now the existing one is updated and given the program's spelling, with a NOTE; its id stays. Two globals that match one name are refused, with their ids, because a formula could mean either.
- **One wording for a bridge that is there already:** `Bridge exists: BRIDGE | Steel | kg (kg)`, and for one in another model's folder `Bridge exists: BRIDGE | Steel | kg (kg), in 00: Training/..., with the same provider. Using it.`
