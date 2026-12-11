# olcaBASIC 0.6.4

Released 11/12/2026. From a second review by Gemini (its Master Fix Specification), every item checked against the code before anything was changed. What was found real is fixed here; what was not is listed at the end.

## Background data

- **Actors, sources, locations and the other simple types in a background folder are not moved, edited or deleted** (DB-02). DB-02 held for processes and flows only, so `MOVE ACTOR`, `EDIT ACTOR` or `DELETE ACTOR` could change an actor filed under a classification code.
- **`EDIT PROCESS ... SET CATEGORY` does not move a process into a background folder** (DB-01). `MOVE` refused it; the EDIT line did not.
- **A process whose record can't be found is not taken as yours.** If openLCA gave no record when olcaBASIC asked which folder a process is in, the change went ahead; it is now refused (DB-02).
- **`IMPORT` writes nothing new into a background folder** (DB-01). Objects that differed from background data were already left alone, but objects the database did not have went in wherever the file put them. The whole import is now refused, listing them, so a model is never half imported.
- **`IMPORT ... OVERWRITE` marks the product systems of the processes it writes over as out of date**, as `EDIT PROCESS` does, and resets an open EPD.

## Checks that can't be made refuse

0.6.3 did this for the checks before a calculation. These were left:

- **`DELETE PROCESS`** went ahead when which product systems hold the process could not be read; it is now refused (DB-04). Deleting an actor, source and the like when where it is used could not be read now names DB-04 too.
- **`CALCULATE PROJECT`** calculated without checking its systems when the project's variants could not be read; it is now refused (VA-02).
- **`INPUT USE FLOW`** went ahead when which processes make the flow could not be read; it is now refused (BR-02).
- **`VALIDATE`** passed when whether background processes are linked with no bridge could not be read; the system now does not pass.
- **The EPD commands** passed over a process they could not read when splitting a module between its own processes and its bridges; they now stop with an error.

## Rules that a different route got round

- **An EPD's provider rules hold for `LINK` and `EDIT PROCESS`.** Inside a `MODULE` block, a process may not take an input from another module's process (EPD-08), or a consumption mix where the manufacturer has direct control (EPD-14). `LINK` and `EDIT PROCESS` on the same process afterwards were not checked.
- **`EPD CHECK` finds a background process linked with no bridge (BR-03) and an out-of-date product system (ST-01).** These were found only at `EPD CALCULATE`.
- **FA-01 holds in a new session.** Whether an elementary flow olcaBASIC made has a characterisation factor was checked only for flows made in the same session, so a program run again in a new session, or through the MCP after a restart, calculated without it. It now checks every elementary flow in the system's own processes that carries olcaBASIC's tag.
- **An open EPD's checks and results are reset by every change to the model**: `LINK`, `MOVE`, `PARAMETERISE`, `DELETE` and `IMPORT` as well as `EDIT PROCESS` and `MAKE`.
- **`UPDATE ... FORMULA "..."` in `EDIT PROCESS` makes the global parameters its formula names**, as the same formula in a `MAKE PROCESS` block does.

## Folders and names

- **Folders match by whole names.** A process, flow or bridge being made was found 'already there' if its folder's name contained the one asked for, so a block for `00: Model` could reuse a process in `000: Model 2`. A folder now matches itself and the folders inside it.
- **Folder paths are checked whole**: a `.` or `..` anywhere in the path, a backslash or a control character is refused.
- **`MAKE FLOW ... IF EXISTS RENAME`** renamed later lines that named a *process* of that name too. A flow's new name is now used only where a flow is named.

## Smaller fixes

- **`MAKE SYSTEM ... UNIT` with a unit the reference flow can't be measured in** left the product system made but unset. The unit is now checked first, and nothing is made.
- **`EPD REPORT` and `EPD DOCUMENT`** made their temporary 1 kWh systems in the bridges folder; they now make them at the top, so no folder is left behind when they are deleted. An error while EPD DOCUMENT reads electricity now gives its line.
- **A NET FLOW whose name has a `|` in it** is read back whole, and **TOTAL** finds a process's own parameters whatever their case (openLCA's parameter names are the same in any case).
- **`RUN "file"`** with a syntax error in the file printed the error, carried on and reported success, and closed the results the calling program had open. It now stops the program with the error, and the results stay open.
- **The trace records every write**: deleting a folder and attaching a file to a source went through calls it did not see. `CALCULATE PROJECT` is recorded as a calculation.

## Rules named

These refusals now name their rule: a changed `MAKE` block that pauses (CB-01 for a process, CB-02 for the rest), a block that can't be compared with what is there (CB-01), a bridge whose provider has no such unit (BR-04), a bridge whose name another process's flow has (BR-05), a shared bridge flow two flows are called (NM-02) or that has no such unit (BR-04), a method not named in full in `MAKE PROJECT` (NM-03), a scenario value for a parameter calculated from a formula (PS-01), the biogenic carbon numbers (EPD-06), a method without GWP-biogenic (EPD-07), and a source or target `LINK` can't tell apart (NM-01).

## Checked and left as they are

- **`DELETE SYSTEM` of a system in a background folder** is allowed. A product system is never background data: databases ship none, and `MAKE SYSTEM` of a background process puts the system beside its process.
- **A raw `FORMULA "..."`** is not checked by the FM rules, on purpose: it is openLCA's own syntax, for what olcaBASIC's expressions don't cover.
- **The FM rules for `IF(`** already apply; a non-mass unit in the carbon checks can't reach the code that would fail, because the parser allows only kg, g and t.
- **The database family** is held for the process, which serves one database at a time.
- **Some errors stay plain errors**: a malformed rating, a location olcaBASIC does not know, a bridge name whose last part is not its unit. They are mistakes in a line, not something a rule refuses.
