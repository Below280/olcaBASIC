# olcaBASIC 0.5.2

Released 03/12/2026.

## `INPUT` asks when a program is run at a terminal

`python -m olcabasic run program.baslca` now asks each `INPUT`, as `RUN "program.baslca"` does at the `>` prompt; Enter takes the `DEFAULT`. In 0.5.1 a program started this way never asked: `INPUT` always took its `DEFAULT`, so `INPUT ... FROM LIST` could not be used to pick from a list.

A program still runs without asking where nobody can answer:

- `python -m olcabasic run program.baslca --unattended`, for a scheduled job
- with no terminal (output piped, or started by another program)
- from a Session or the MCP

There `INPUT` takes its `DEFAULT` and a NOTE says so, as before.

## What MAKE does when what it makes is there already

`MAKE PROCESS`, `MAKE BRIDGE`, `MAKE SYSTEM` and `MAKE FLOW` take `IF EXISTS` on their first line:

```basic
MAKE PROCESS "Bracket" IF EXISTS RENAME
  OUTPUT MAKE FLOW "Bracket", 1, kg, PRODUCT
  INPUT USE PROCESS "BRIDGE | steel | kg", 3, kg
END PROCESS
```

- `USE` uses the one that is there, as it is.
- `PAUSE` stops the program there.
- `RENAME` makes this one under a new name. At a terminal it asks for the name (Enter takes `Bracket (2)`); where nobody can be asked it is `Bracket (2)`. Later lines that name `Bracket` (`INPUT USE PROCESS`, `MAKE SYSTEM`, `CALCULATE`, `VALIDATE`) get the new one, and a renamed process's product flow, named like it, is renamed with it, so the two do not make the same product.
- `ASK` asks at the terminal, saying whether the block matches what is there and listing what differs.

`SET IF EXISTS USE | PAUSE | RENAME | ASK` sets it for every `MAKE` after it, and `python -m olcabasic run --if-exists ...` for the whole run. The `MAKE` line's own `IF EXISTS` wins over `SET`, and `SET` over `--if-exists`.

With none of them, `MAKE` asks at a terminal (Enter uses one that matches and pauses at one that differs). Where nobody can be asked, it does what 0.5.1 did: uses one that matches the block and stops at one that differs.

## Your own processes link to each other directly

A process in any folder whose name starts with `00:` is yours: another process can take it with `INPUT USE PROCESS "Bracket"` directly, whichever `00:` folder the program builds in. Before, only processes in the folders the program was building in counted, so a process from yesterday's folder had to go through a bridge. Background data (ISIC and NAICS folders, the database's library folders, anything else not in a `00:` folder) still goes through a bridge.

## Running a program starts with one line

`python -m olcabasic run program.baslca` starts with `=====running code in olcaBASIC on openLCA=====` in place of the logo and the connection details. The logo is for typing at the `>` prompt. A program that cannot reach openLCA still says so.

## A program that sets no folder builds in "00: Default folder"

With no `SET FOLDER` (or `SET PROCESS FOLDER`), the first `MAKE` or `COPY` puts what it makes in `00: Default folder`, not at the top of the database, and says so once: `No folder specified, so in "00: Default folder"`. A `FOLDER` on the line, and an EPD's own folder, are used as before. A folder path such as `00:training/composites/infrastructure` is one of your own folders like any other name starting with `00:`.

## Deleting your own things is quick

Before deleting a flow, global parameter, actor, source or the like, olcaBASIC checks that nothing uses it. It read every process in the database to do so: about two minutes per item on a 3,000-process database, and an hour on ecoinvent. For something of your own it now reads only your own processes and olcaBASIC's own methods, since background data was there first and is never edited, so it cannot use what you made. Your own means one olcaBASIC made (flows and global parameters are tagged olcaBASIC when made), or one in a `00:` folder (the course database's own global parameters sit in folders called independent and dependent, and the background uses them, so a folder alone is not enough). Elementary flows all sit in compartment folders, so for those only the tag counts. Something of the background's is still looked for everywhere.

Something made outside olcaBASIC (a global parameter made in the openLCA app or with olca-ipc, with no tag and not in a `00:` folder) still needs every process and impact category read, as nothing else shows the background does not use it. On the course database that takes about 13 minutes (the 155 impact categories about 5 of them; openLCA answers about six process reads a second however many are asked at once), and 0.5.1 gave no sign of life while it ran. It now says why it is reading everything, reads your own data first (so a use there is found at once), and prints how far it has got. At a terminal it asks first: `That can take 15 minutes or more on a large database; openLCA itself deletes a parameter far quicker. Delete it with olcaBASIC anyway? [y/n]`, and anything but y leaves it. A program run unattended, or through the MCP, goes ahead as before. `DELETE FLOW` of a flow that is not yours asks the same.

## `DATABASE` on its own is gone

It did what `DATABASE INFO` does. It now says `Type: DATABASE INFO`. `DATABASE FAMILY "name"` stays.

## Fixed

- `DELETE FOLDER ... WITH CONTENTS` left a product system behind, pointing at nothing, when its process had been renamed: a system keeps its name when its process is renamed, and only systems named after one of the folder's processes were looked at. Every system not named after a process outside the folder is now read, and one whose reference process is in the folder is deleted with it.
- `VALIDATE` passed a product system whose reference process had been deleted, and `CALCULATE` then failed in openLCA ("no reference flow defined"). `VALIDATE` now fails it: "The system has no reference process: the process it was built from has been deleted", or that its reference process is not in the database.
- `RESULT()` was cleared by any other `RESULT` query, such as `RESULT FLOWS`. It now keeps the last calculated impacts until the next calculation.
- Messages and help named old commands (`SYSTEM "x"`): they now say `DELETE SYSTEM, MAKE SYSTEM, then VALIDATE`.
- `VALIDATE`, `AUDIT`, `EXTRACT`, `SHOW SYSTEM ... LINKS` and `SHOW PROCESS ... QUALITY` printed Python dictionaries. They now print tables and sentences; the data for Python and the MCP is unchanged. AUDIT's closing note on scaling is addressed to the reader.
- `SHOW PROCESS ... QUALITY` labelled the scores with the wrong indicators: it now takes the names from the process's own data quality system (and the flows' from the exchange system).
- `SHOW SYSTEM "x" LINKS` listed no links. It lists provider, flow and receiving process.
- `RESULT FLOWS` ordered rows by the raw number across units, so 5e14 kBq of tritium came before kilograms of CO2. Rows are now ordered masses first (in kg, so 9,000 g comes before 3.5 kg), then each other unit together.
- A product system built again after one of its processes changed was refused by `CALCULATE` until `VALIDATE` ran. `MAKE SYSTEM` now validates such a system straight away and says whether it passed.
- `RESULT FLOWS FLOW "Carbon dioxide" IN "emission/air"` matched every sub-folder of emission/air too. A compartment named to its end now wins over its sub-folders.
