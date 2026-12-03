# olcaBASIC 0.5.1

Released 02/12/2026. One command for each job: where two commands did the same thing, one goes, and its error says what to type instead. Programs written for 0.5.0 need the changes below; every one is refused with the line to type, so a program can be brought up to date by running it.

## `PRINT` only prints (changes programs)

`FIND` searches, `SHOW` gives the detail of one thing, and `PRINT` prints values. The list and detail forms of `PRINT` are gone:

| 0.5.0 | 0.5.1 |
|---|---|
| `PRINT PROCESSES("text")` | `FIND PROCESS "text"` |
| `PRINT METHODS` | `FIND METHOD ""` |
| `PRINT SYSTEMS` | `FIND SYSTEM ""` |
| `PRINT FLOWS("text")` | `FIND FLOW "text"` |
| `PRINT DETAILS("process")` | `SHOW PROCESS "process"` |
| `PRINT QUALITY("process")` | `SHOW PROCESS "process" QUALITY` |
| `PRINT PARAMS("system")` | `SHOW SYSTEM "system" PARAMS` |
| `PRINT GLOBAL PARAMS`, `SHOW GLOBAL PARAMS` | `FIND PARAMETER ""` |
| `PRINT LINKS("system")` | `SHOW SYSTEM "system" LINKS` |
| `PRINT UNITS("kg")` | `FIND UNIT "kg"` |
| `PRINT DATABASE` | `DATABASE INFO` |
| `PRINT DQ SYSTEMS` | `FIND DQ SYSTEM ""`, then `SHOW DQ SYSTEM "name"` |

`PRINT RESULTS` stays. `SHOW DQ SYSTEM "name"` numbers the indicators and lists their scores. `FIND <type>` takes `TOP n` and `SAVE "file.csv"` for every type, and `FIND PARAMETER` lists name, value and formula.

## `PRINT` takes `;` as BBC BASIC did

A `;` joins two items with no gap, a `,` keeps its two spaces, and a `;` at the end of the line keeps the line open for the next `PRINT`. `PRINT` on its own ends the line.

```basic
PRINT "Total: "; total; " kg CO2 eq"
FOR i = 1 TO 3
  PRINT i; " ";
NEXT
PRINT
```

The "use , to separate PRINT items" error is gone. An open line is written before any other output, before an error, and at the end of the run.

## One way to read a result (changes programs)

`CONTRIBUTION`, `TREE` and `INVENTORY` calculated the system again each time. They are gone; `CALCULATE` leaves a result open and `RESULT` reads it:

| 0.5.0 | 0.5.1 |
|---|---|
| `CONTRIBUTION "s" USING "m" TOP 10` | `CALCULATE "s" USING "m"`, then `RESULT CONTRIBUTION BY PROCESS TOP 10` |
| `TREE "s" USING "m" CATEGORY "c" LEVELS 3` | `CALCULATE "s" USING "m"`, then `RESULT TREE CATEGORY "c" LEVELS 3` |
| `INVENTORY "s" USING "m" MAX 50` | `CALCULATE "s" USING "m"`, then `RESULT FLOWS TOP 50` |

`RESULT TREE CATEGORY` now shows the pedigree scores on every branch, as `TREE` did; `NOQUALITY` leaves them out. Its data (for Python and the MCP) has the same shape as every other `RESULT` query, with the tree as well, and `SAVE` writes level, process, location, amount, share and pedigree.

## `CHECK` is gone; `VALIDATE` says what it checked (changes programs)

`CHECK` tier 1 ran `VALIDATE`'s checks, tier 2 pointed at `EXTRACT FOLDER` and tier 3 was a reminder. `VALIDATE` now ends a passing check with: "The model is structurally sound; whether its results are plausible is for a person to judge."

## `MAKE` for everything that creates something (changes programs)

`PROCESS`, `FLOW`, `BRIDGE` and `SYSTEM` on their own are refused: `MAKE PROCESS`, `MAKE FLOW`, `MAKE BRIDGE` and `MAKE SYSTEM`. `HELP` lists the commands under those names.

## Other renames (change programs)

- `STORE RESULT "name"` writes the open result into the database (it was `SAVE RESULT AS`). `SAVE` always writes a file. `EXPORT RESULTS TO` is gone: `SAVE RESULTS`.
- The type words are openLCA's own: `UNIT GROUP` (was `UNITS`) and `FLOW PROPERTY` (was `PROPERTY`), in `FIND`, `SHOW`, `MAKE`, `EDIT`, `MOVE`, `DELETE` and `EXPORT`.
- `EPD STATUS` and `EPD CLOSE` have an entry each in `HELP`.

The aliases that stay: `CAT`/`LS`, `DIR`/`CD`, `PARAM`, `QUIT`, `LET` (optional), `SET FOLDER`, `DATABASE`, `DATA SECONDARY`/`PROXY`/`CONTROL`.

## New: `COPY`, `RENAME` and `IMPORT`

- **`COPY <type> "x" AS "y" [FOLDER "path"]`** writes a copy with a new UUID, in the `FOLDER` on the line, else the build folder, else beside the original. A copy of background data always goes in your own folder. A copied impact method brings copies of its categories and is tagged olcaBASIC, so `EDIT METHOD` changes the copy and leaves the licensed method alone; a copied process says that two processes now make its product.
- **`RENAME <type> "x" AS "y"`** keeps the UUID, so whatever links to it still finds it. Renaming a global parameter changes every formula and parameter redefinition that names it, as openLCA does, and says where (a process or category with a parameter of its own of that name is left alone). Background processes are not read or changed (there are thousands of them). Refused on background data (the error suggests `COPY`) and on a name that is taken.
- **`IMPORT "file.json"` or `IMPORT "file.zip"`** reads openLCA JSON-LD and writes each object with its UUID and folder, what others point at first. As in openLCA's import, the database wins where an object is there already (a NOTE names those that differ from the file), and `IMPORT ... OVERWRITE` makes the file win. Background data in the database is never written over.

`HELP COPY`, `HELP RENAME` and `HELP IMPORT`, the README's "Copying, renaming and importing", and the notes of `MAKE METHOD` and `EDIT METHOD` cover them.

## Also

- The overview `HELP` gives one-word aliases (`CAT/LS`, `DIR/CD`, `EXIT/QUIT`).
- The terminal's tab completion drops the removed commands and knows the new ones.
- `Session.run(..., dry_run=True)` lists `COPY`, `RENAME` and `IMPORT` among the writes.
