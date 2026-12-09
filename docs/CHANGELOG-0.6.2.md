# olcaBASIC 0.6.2

Released 09/12/2026. Fixes found while writing the knowledge base articles for 0.6 and the MCP 2.2.

## VALIDATE ... WITH CALCULATION no longer fails a linked system

The test calculation uses "EF v3.1", or the first method openLCA lists when the database has no EF v3.1. On US LCI that method is USEEIO, which is zero for a system process such as 'Steel; hot rolled coil; at plant'. A linked system was reported as 'All impact results are zero', failed VALIDATE, and every calculation on it was then refused for the session (rule VA-01).

The test now reads the inventory as well. Zero impacts with a non-zero inventory mean the method has no factors for those flows, not that the system is unlinked: VALIDATE passes with a warning naming the method. A system fails only when the inventory is empty too.

## SAVE PROGRAM keeps what ran before an error

A program that stopped with an error was left out of the saved program, even when its earlier lines had changed the model. Running the saved file then rebuilt the model as it was before the change (a steel amount edited to 2.8 kg came back as 3 kg). The saved program now keeps the lines that ran, with a `REM` where the error was, and SAVE PROGRAM says so. A program whose first line failed is still left out.

SAVE PROGRAM also counts the `FIND`, `SHOW`, `DIR` and `PWD` lines and the `MONTECARLO` and `SENSITIVITY` runs it keeps, since RUN repeats them all, so they can be deleted from the file to keep only the model.

## Smaller fixes

- **SAVE RESULTS after RESULT TREE** stopped the program ('SAVE RESULTS doesn't support tree results yet'). It now saves the impacts of the last CALCULATE and a NOTE says the tree itself is not saved.
- **MAKE SYSTEM with no folder set** said the system went in '00: Default folder'. A system now goes in its process's folder unless the line has `FOLDER`.
- **PWD** said '(root)' when nothing was set; it now says where MAKE will build: `00: Default folder (none set)`, and for flows the process folder when only that is set.
- **FIND UNIT** printed field names and a Python list. It now says `kWh is a unit of Energy.`, with any other flow properties that have the unit.
- **Rule FA-01** named `WITHOUT FACTORS`; the keyword is `CALCULATE ... IGNORE FACTORS "flow"`.
- **README:** 'What the language refuses' and 'Deleting' described re-running a `MAKE` as before 0.5.2; they now describe `IF EXISTS`. 'The program in memory' describes the new SAVE PROGRAM.
