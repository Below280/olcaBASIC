# olcaBASIC 0.6.5

Released 11/12/2026. Two small fixes to the dry run, from the same review by Gemini as 0.6.4.

- **A dry run refuses a background folder named outright** (DB-01). Whether a folder is background data is read from its name alone, so `SET PROCESS FOLDER "C:Manufacturing"`, `MOVE ... TO "11: Crops"` or a block with `FOLDER "A:Agriculture"` can be refused without the database. A dry run let them through, and the program was refused only when it ran. A folder built from variables is still checked when the program runs.
- **A dry run lists `EDIT SYSTEM` among the writes.** It changes the database, and was left out of the list.

The shortcut suite also keeps the rule each case is refused by with the case, so olcaBASIC's tests and the MCP server's copy check the same rule IDs, and it has cases for the formula rules (FM-01, FM-02) and the database rules (DB-01, DB-02, DB-03).
