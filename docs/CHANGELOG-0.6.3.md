# olcaBASIC 0.6.3

Released 11/12/2026. Found while writing the knowledge base and the paper's experiment.

- **SHOW FLOW and EDIT FLOW take a UUID**, as SHOW PROCESS does. With a UUID they said 'Flow not found'.
- **'Not found' is an error, not a rule.** A flow that wasn't found was refused with rule NM-02; it now gives the error alone. NM-02 is for a name several flows share.
- **FIND CHEMICAL lists what it finds.** It gave how many processes matched PubChem's names for the chemical, but not which. It now shows the CAS number and the other names, then a table of the processes and a table of the flows (product, waste and elementary) whose names contain the chemical's name or one of the others, each with its folder and UUID.
- **A number as the condition of IF(, or as a value of AND( or OR(,** was refused without naming its rule; the refusal now names FM-02.
- **Checks that can't be made refuse.** Before a calculation olcaBASIC reads the database to check that the system has no background link without a bridge (BR-03), still matches its processes (ST-01) and has the allocation factors it needs (AL-01), and when a `MAKE BRIDGE` block is run again, that the bridge still has the provider the block names (CB-02). If openLCA failed to answer one of these reads, the check was passed over and the calculation went ahead; it is now refused, naming the rule and the error. The same goes for a change (EDIT PROCESS, LINK, MOVE, PARAMETERISE) whose product systems could not be read when it was made: they are looked up again before the next calculation, and if they still can't be, nothing is calculated. (Found in a review by Gemini.)
- **Systems to check again after a rebuild are known by name and reference process.** A system built again after a change has a new id, so it was known by its name alone; changing one system then held up another of the same name in another folder. It is now known by its name and the process it is made from.
