# olcaBASIC 0.6.3

Released 11/12/2026. Found while writing the knowledge base and the paper's experiment.

- **SHOW FLOW and EDIT FLOW take a UUID**, as SHOW PROCESS does. With a UUID they said 'Flow not found'.
- **'Not found' is an error, not a rule.** A flow that wasn't found was refused with rule NM-02; it now gives the error alone. NM-02 is for a name several flows share.
- **FIND CHEMICAL lists what it finds.** It gave how many processes matched PubChem's names for the chemical, but not which. It now shows the CAS number and the other names, then a table of the processes and a table of the flows (product, waste and elementary) whose names contain the chemical's name or one of the others, each with its folder and UUID.
- **A number as the condition of IF(, or as a value of AND( or OR(,** was refused without naming its rule; the refusal now names FM-02.
