"""
The olcaBASIC command reference: one entry per command.

This is the only place commands are documented. HELP, HELP <topic>,
HELP <command>, the command reference in the README and the overview
the MCP server gives to an assistant are all generated from the entries
below, so they cannot drift apart. A test checks that every statement
the parser can produce has an entry here, and that every example parses.

To document a new command, add a Command to COMMANDS. To refresh the
README after a change:

    python -m olcabasic.registry --readme README.md
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# Dialects. olcaBASIC speaks three, plus its own LCA commands.
BASIC = "BASIC"            # Dartmouth BASIC, 1964 onwards
ACORN = "Acorn"            # Acorn Electron / BBC Micro filing commands
LINUX = "Linux"            # shell equivalents of the Acorn commands
OLCA = "olcaBASIC"         # the LCA commands

# Topics, in the order HELP lists them.
TOPICS: Dict[str, str] = {
    "NAVIGATION": "Moving round the database's folders",
    "EXPLORE": "Finding and inspecting what is in the database",
    "BUILD": "Creating flows, processes, bridges and product systems",
    "EDIT": "Changing what already exists",
    "ENTITIES": "Actors, sources, units, locations, methods and every "
                "other type",
    "PARAMETERS": "PARAMETER for openLCA parameters, LET for the program",
    "CALCULATE": "Impact results and where they come from",
    "RESULT": "Reading more from a result that is open",
    "SCENARIOS": "Scenarios and sensitivity analysis",
    "CHECK": "Checking a model before trusting its results",
    "EPD": "Environmental product declarations (EN 15804+A2)",
    "OUTPUT": "Showing and saving results",
    "PROGRAMMING": "BASIC: variables, loops, conditions, subroutines",
    "SESSION": "Help and housekeeping",
}

# Old HELP topic names that still work.
TOPIC_ALIASES = {"RESULTS": "RESULT", "FOLDER": "NAVIGATION", "FOLDERS": "NAVIGATION",
                 "BASIC": "PROGRAMMING", "AUDIT": "CHECK",
                 "SENSITIVITY ANALYSIS": "SCENARIOS"}


@dataclass(frozen=True)
class Command:
    name: str                       # primary form, e.g. "CAT"
    usage: str                      # one line
    summary: str                    # one line, no full stop
    example: str                    # a program that parses
    topic: str
    dialect: str = OLCA
    aliases: Tuple[str, ...] = ()   # other words for the same command
    alias_dialect: str = ""         # dialect of the aliases, if different
    syntax: str = ""                # full form, several lines; default usage
    notes: str = ""                 # detail shown by HELP <command>
    statements: Tuple[str, ...] = ()  # AST classes this entry documents

    @property
    def heading(self) -> str:
        """'CAT / LS': the primary form and its aliases side by side."""
        return " / ".join((self.name,) + self.aliases)

    @property
    def full_syntax(self) -> str:
        return self.syntax or self.usage

    @property
    def ipc(self) -> Tuple[str, ...]:
        """The openLCA IPC methods this command uses (see IPC_USE)."""
        return IPC_USE.get(self.name, ())


COMMANDS: List[Command] = [

    # ── NAVIGATION ───────────────────────────────────────────
    Command(
        name="CAT", aliases=("LS",), dialect=ACORN, alias_dialect=LINUX,
        topic="NAVIGATION",
        usage='CAT ["folder"] [FLOWS|PROCESSES|SYSTEMS] [*pattern*]',
        summary="List the folders and entries in the current folder",
        example='CAT\nCAT "00: My model"\nLS *concrete*',
        notes="CAT lists a folder, as *CAT did on the Acorn Electron. It "
              "does not print a file as the Linux cat does.",
        statements=("CatStmt",)),
    Command(
        name="DIR", aliases=("CD",), dialect=ACORN, alias_dialect=LINUX,
        topic="NAVIGATION",
        usage='DIR "folder"',
        summary="Go to a folder (DIR on its own shows where you are)",
        example='DIR "C:Manufacturing"\nCD "00: My model"\nDIR\nCD /',
        notes="The folder can be relative to the current one or a full "
              "path. DIR \"/\" and CD / go to the top level. A folder "
              "that does not exist is an error: use CDIR or MKDIR to "
              "create one.",
        statements=("DirStmt", "CdStmt")),
    Command(
        name="UP", aliases=("CD ..",), dialect=ACORN, alias_dialect=LINUX,
        topic="NAVIGATION",
        usage="UP",
        summary="Go up one folder",
        example="UP\nCD ..",
        statements=("UpStmt",)),
    Command(
        name="BACK", aliases=("CD -",), dialect=ACORN, alias_dialect=LINUX,
        topic="NAVIGATION",
        usage="BACK",
        summary="Go back to the folder you were in before",
        example="BACK\nCD -",
        statements=("BackStmt",)),
    Command(
        name="CDIR", dialect=ACORN, topic="NAVIGATION",
        usage='CDIR "name"',
        summary="Create a folder, go into it, and build there from now on",
        example='CDIR "00: My model"',
        notes="The folder appears in openLCA when the first process or "
              "flow is built in it. CDIR goes into the new folder, as "
              "*CDIR followed by *DIR would on an Acorn; the Linux MKDIR "
              "creates it and stays where you are.",
        statements=("CdirStmt",)),
    Command(
        name="MKDIR", dialect=LINUX, topic="NAVIGATION",
        usage='MKDIR "name"',
        summary="Create a folder without going into it",
        example='MKDIR "00: My model"',
        notes="Unlike CDIR, MKDIR does not move you and does not change "
              "where new processes are built. Follow it with DIR, or with "
              "SET PROCESS FOLDER, to use the folder.",
        statements=("MkdirStmt",)),
    Command(
        name="PWD", dialect=LINUX, topic="NAVIGATION",
        usage="PWD",
        summary="Show where you are browsing and where new things are built",
        example="PWD",
        statements=("PwdStmt",)),
    Command(
        name="NAVIGATE", topic="NAVIGATION",
        usage="NAVIGATE PROCESSES|FLOWS|METHODS|SYSTEMS",
        summary="Choose which tree CAT, DIR and UP move through",
        example="NAVIGATE FLOWS",
        notes="NAVIGATE on its own shows a menu in the terminal.",
        statements=("NavigateStmt",)),
    Command(
        name="SET PROCESS FOLDER", aliases=("SET FOLDER",), topic="NAVIGATION",
        usage='SET PROCESS FOLDER "path"',
        summary="Say where new processes are built",
        example='SET PROCESS FOLDER "00: My model"',
        notes="Browsing never changes where things are built. Only SET "
              "PROCESS FOLDER, SET FLOW FOLDER and CDIR do.",
        statements=("SetFolderStmt",)),
    Command(
        name="SET FLOW FOLDER", topic="NAVIGATION",
        usage='SET FLOW FOLDER "path"',
        summary="Say where new flows are built",
        example='SET FLOW FOLDER "00: My model/Flows"',
        notes="Without it, new flows go in the process folder (SET "
              "FOLDER), and with neither in \"00: Default folder\". "
              "Elementary flows go in their compartment (TO AIR and the "
              "like).",
        statements=("SetFolderStmt",)),

    # ── EXPLORE ──────────────────────────────────────────────
    Command(
        name="FIND PROCESS", topic="EXPLORE",
        usage='FIND PROCESS "text" [AT "location"] [IN "folder"] [TOP n] [SAVE "file.csv"]',
        summary="Search processes by name",
        example='FIND PROCESS "cement"\nFIND PROCESS "electricity" IN "D:Electricity"\nFIND PROCESS "" TOP 5',
        notes="Shows name, folder and UUID. Use it to get the exact name "
              "or the UUID for USE PROCESS and PROVIDER. FIND PROCESS \"\" "
              "finds every process (the first 20 without TOP).\n"
              "Lines are numbered, so INPUT ... FROM LIST can pick one. TOP n "
              "gives the first n, in the order openLCA returns them. SAVE "
              "\"file.csv\" writes the list.",
        statements=("FindStmt",)),
    Command(
        name="FIND FLOW", topic="EXPLORE",
        usage='FIND FLOW "text" [IN "folder"] [TOP n] [SAVE "file.csv"]',
        summary="Search flows by name",
        example='FIND FLOW "Carbon dioxide"',
        statements=("FindStmt",)),
    Command(
        name="FIND SYSTEM", topic="EXPLORE",
        usage='FIND SYSTEM "text" [TOP n] [SAVE "file.csv"]',
        summary="Search product systems by name",
        example='FIND SYSTEM "concrete"',
        notes="Lines are numbered, so INPUT ... FROM LIST can pick one. TOP n "
              "gives the first n, in the order openLCA returns them. SAVE "
              "\"file.csv\" writes the list.",
        statements=("FindStmt",)),
    Command(
        name="FIND METHOD", topic="EXPLORE",
        usage='FIND METHOD "text" [TOP n] [SAVE "file.csv"]',
        summary="Search impact methods by name",
        example='FIND METHOD "EF"',
        notes="Lines are numbered, so INPUT ... FROM LIST can pick one. TOP n "
              "gives the first n, in the order openLCA returns them. SAVE "
              "\"file.csv\" writes the list.",
        statements=("FindStmt",)),
    Command(
        name="FIND UNIT", topic="EXPLORE",
        usage='FIND UNIT "unit"',
        summary="Look up a unit and the flow property it belongs to",
        example='FIND UNIT "kWh"',
        statements=("FindStmt",)),
    Command(
        name="FIND CHEMICAL", topic="EXPLORE",
        usage='FIND CHEMICAL "name or CAS number"',
        summary="Look up a chemical's CAS number and other names on PubChem, and list the processes and flows with those names",
        example='FIND CHEMICAL "caustic soda"',
        notes="This sends the name to PubChem over the internet. The "
              "processes and flows whose names contain the chemical's name "
              "or one of its other names are listed with their folders and "
              "UUIDs, for SHOW PROCESS or SHOW FLOW.",
        statements=("FindStmt",)),
    Command(
        name="SHOW PROCESS", topic="EXPLORE",
        usage='SHOW PROCESS "name" [INPUTS|OUTPUTS|PARAMS|QUALITY|FIELDS|DOCUMENT|ALLOCATION|SOCIAL]',
        summary="Show a process: exchanges, parameters, data quality, and its other fields",
        syntax='SHOW PROCESS "name" [INPUTS|OUTPUTS|PARAMS|QUALITY|LOCATION|'
               'DESCRIPTION|\n                     FIELDS|DOCUMENT|ALLOCATION|SOCIAL]',
        example='SHOW PROCESS "Concrete block"\nSHOW PROCESS "Concrete block" INPUTS',
        notes="FIELDS shows what MAKE PROCESS can set besides the "
              "exchanges: type, uncertainty, avoided products, costs, "
              "sites, allocation factors, documentation and social "
              "aspects, in the form they are typed. DOCUMENT, ALLOCATION "
              "and SOCIAL show one of those.",
        statements=("ShowStmt",)),
    Command(
        name="SHOW FLOW", topic="EXPLORE",
        usage='SHOW FLOW "name or UUID" [UNITS|DESCRIPTION|FIELDS|USAGE [LIMIT n]]',
        summary="Show a flow: type, folder, units, or where it is used",
        example='SHOW FLOW "Concrete block" UNITS\nSHOW FLOW "Concrete block" USAGE LIMIT 5',
        notes="USAGE lists the processes and impact categories that use "
              "the flow. openLCA cannot answer that directly, so every "
              "process is read until LIMIT uses are found (10 by default): "
              "slow on a large database.",
        statements=("ShowStmt",)),
    Command(
        name="SHOW SYSTEM", topic="EXPLORE",
        usage='SHOW SYSTEM "name" [PARAMS ["text"] [FROM "names.csv"] [SAVE "values.csv"] | LINKS ["text"] | SETS | GROUPS]',
        summary="Show a product system, its parameters, links, parameter sets or groups",
        example='SHOW SYSTEM "Concrete block"\nSHOW SYSTEM "Concrete block" LINKS "electricity"\n'
                'SHOW SYSTEM "Concrete block" PARAMS FROM "parameters.csv" SAVE "values.csv"',
        notes="Without a sub-command it shows the folder, the UUID and "
              "whether the system passed VALIDATE in this session.\n"
              "PARAMS FROM \"file.csv\" reads names from the first column "
              "of the file (under a header row) and looks each one up in "
              "the system's parameters and then the global ones; a name "
              "found in neither is listed as NOT FOUND. SAVE writes name, "
              "value, scope (the process, or global) and formula. SAVE "
              "can go at the end of the line or on the line after it.",
        statements=("ShowStmt",)),
    Command(
        name="DATABASE INFO",
        topic="EXPLORE",
        usage="DATABASE INFO",
        summary="Count what is in the database and name its family",
        example="DATABASE INFO",
        statements=("PrintStmt",)),
    Command(
        name="DATABASE FAMILY", topic="EXPLORE",
        usage='DATABASE FAMILY "ecoinvent"|"flcac"',
        summary="Say which flow property names the database uses",
        example='DATABASE FAMILY "ecoinvent"',
        notes="The family is detected when olcaBASIC connects. ecoinvent "
              "covers ecoinvent, EN15804GD, HiQLCD and BAFU; flcac covers "
              "the US LCA Commons, US LCI and USEEIO.",
        statements=("PrintStmt",)),

    # ── BUILD ────────────────────────────────────────────────
    Command(
        name="MAKE PROCESS", topic="BUILD",
        usage='MAKE PROCESS "name" ... END PROCESS',
        summary="Create a process from INPUT and OUTPUT lines",
        syntax='''MAKE PROCESS "name" [LOCATION "code"] [IF EXISTS USE|PAUSE|RENAME|ASK]
  [FOLDER "path"]
  [DESCRIPTION "text"]
  [FLOW SCHEMA "data quality system"]
  [PROCESS SCHEMA "data quality system"]
  [PARAMETER name = value]
  OUTPUT MAKE FLOW "product", amount, unit, PRODUCT
  INPUT USE PROCESS "process name", amount, unit [LOCATION "code"] [PROVIDER "uuid"]
  INPUT USE FLOW "flow name or uuid", amount, unit [FOLDER "path"]
  INPUT MAKE FLOW "new flow", amount, unit
  OUTPUT "elementary flow", amount, unit TO AIR|WATER|SOIL
  INPUT "resource", amount, unit FROM NATURE
  OUTPUT MAKE FLOW "waste", amount, unit, WASTE
  [... PEDIGREE (1,2,1,1,3)] [COMMENT "text"] [FORMULA "expression"]
  [... UNCERTAINTY LOGNORMAL gm, gsd | NORMAL mean, sd |
       TRIANGLE min, mode, max | UNIFORM min, max] [BASE UNCERTAINTY n]
  [... AVOIDED] [COST value [FORMULA "x"] CURRENCY "code"]
  [... SITE "location code"] [PROPERTY "flow property"]
  [PARAMETER name = value UNCERTAINTY ...]
  [TYPE UNIT | TYPE LCI RESULT] [INFRASTRUCTURE]
  [PROCESS PEDIGREE (1,2,1,1)]
  [DEFAULT ALLOCATION PHYSICAL|ECONOMIC|CAUSAL|NONE]
  [ALLOCATION PHYSICAL|ECONOMIC
     "product", share
   END ALLOCATION]
  [ALLOCATION CAUSAL
     "product", share FOR INPUT|OUTPUT "flow"
   END ALLOCATION]
  [DOCUMENT
     TIME "text" | GEOGRAPHY "text" | TECHNOLOGY "text" | ...
   END DOCUMENT]
  [SOCIAL "indicator", "raw value", risk level [ACTIVITY n]
          [COMMENT "text"] [SOURCE "name"] [QUALITY (scores)]]
  [SOCIAL SCHEMA "data quality system"]
  [DATA PRIMARY|SECONDARY|PROXY SOURCE "type" PROVIDER "who" YEAR n]
  [CONTROL DIRECT|NONE]
END PROCESS''',
        example='''MAKE PROCESS "Concrete block"
  FOLDER "00: My model"
  OUTPUT MAKE FLOW "Concrete block", 1, m3, PRODUCT
  INPUT USE PROCESS "BRIDGE | Cement | kg", 300, kg
  OUTPUT "Carbon dioxide, fossil", 5, kg TO AIR
END PROCESS''',
        notes="Exactly one line is marked PRODUCT: the reference product.\n"
              "Run again for a process that exists, the block changes "
              "nothing, as long as it still says what the database holds. "
              "If it does not (an amount, a formula, a provider, a "
              "parameter or any other line differs), it is an error that "
              "lists the differences: change the process with EDIT "
              "PROCESS, or DELETE PROCESS and run the block again.\n"
              "An OUTPUT whose name matches no flow is an error: OUTPUT "
              "MAKE FLOW creates one. A new elementary flow (MAKE FLOW ... "
              "TO AIR) has no characterisation factor in any method, and "
              "calculating is refused until it has one or is accepted "
              "with IGNORE FACTORS (HELP CALCULATE).\n"
              "USE PROCESS finds an existing process and links it as the "
              "provider; USE FLOW links a flow with no provider, and is "
              "refused for a flow that only background processes make "
              "(that would link one with no bridge); MAKE FLOW "
              "creates the flow, or reuses one with the same name.\n"
              "A name that matches several processes or flows is an error "
              "that lists them: pick a process with LOCATION or PROVIDER, "
              "and a flow with FOLDER or its UUID.\n"
              "An amount written as a number becomes a process parameter. "
              "An amount written with a PARAMETER stays a formula that "
              "names it; one written with a LET variable goes in as the "
              "variable's value, a fixed number, and a NOTE says so.\n"
              "UNCERTAINTY puts a distribution on an amount, for MONTECARLO. "
              "The numbers are checked: a geometric standard deviation "
              "above 1, a standard deviation above 0, minimum <= mode <= "
              "maximum.\n"
              "AVOIDED marks a co-product as an avoided product (never the "
              "reference product). COST needs a currency that exists "
              "(FIND CURRENCY). SITE gives the exchange its own location, "
              "for regionalised calculation; LOCATION on the same line "
              "still picks the provider.\n"
              "ALLOCATION blocks hold the factors of one method: one line "
              "per product, shares between 0 and 1 that add up to 1. "
              "Causal factors are given per exchange (FOR INPUT \"flow\").\n"
              "DOCUMENT holds openLCA's process documentation, one field "
              "per line: COMPLETENESS, COMPLIANCE, COPYRIGHT YES|NO, "
              "CREATED, DATA COLLECTION, DATA SELECTION, DATA TREATMENT, "
              "DOCUMENTOR, FLOW COMPLETENESS, GENERATOR, GEOGRAPHY, "
              "INTENDED APPLICATION, INVENTORY METHOD, MODELLING "
              "CONSTANTS, OWNER, PROJECT, PUBLICATION, RESTRICTIONS, "
              "REVIEW, SAMPLING, SOURCE, TECHNOLOGY, TIME, USE ADVICE, "
              "VALID FROM, VALID UNTIL. Dates are DD/MM/YYYY or "
              "YYYY-MM-DD. Actors and sources are named, and must exist "
              "(MAKE ACTOR, MAKE SOURCE).\n"
              "Every line of the block is checked before anything is "
              "written. SHOW PROCESS \"name\" FIELDS reads these back.\n"
              "Running the block twice does not create a second process: "
              "it warns and leaves the first one alone.\n"
              "DATA and CONTROL declare where the data comes from and "
              "whether the manufacturer controls the process (HELP DATA PRIMARY).",
        statements=("ProcessStmt",)),
    Command(
        name="MAKE FLOW", topic="BUILD",
        usage='MAKE FLOW "name", unit, PRODUCT|WASTE|ELEMENTARY [FOLDER "path"]',
        summary="Create a flow (or reuse the one that already has that name)",
        syntax='''MAKE FLOW "name", unit, PRODUCT|WASTE|ELEMENTARY [FOLDER "path"]
    [IF EXISTS USE|PAUSE|RENAME|ASK]
  [CAS "number"] [FORMULA "chemical formula"] [SYNONYMS "a; b"]
  [DESCRIPTION "text"] [LOCATION "code"] [INFRASTRUCTURE]
  [PROPERTY "flow property"]
MAKE FLOW "name", unit TO AIR|WATER|SOIL
MAKE FLOW "name", unit FROM NATURE''',
        example='MAKE FLOW "Concrete block", m3, PRODUCT',
        notes="FLOW without MAKE looks for an existing flow first. The "
              "extra fields are written when the flow is created; on a "
              "flow that exists already they are left alone (EDIT FLOW "
              "changes them).\n"
              "PROPERTY names the flow property the flow is measured in, "
              "for a unit more than one has (USD on FLCAC is in "
              "'Producer price, USD 2012' and others). FIND UNIT lists "
              "them. The same PROPERTY works on an OUTPUT MAKE FLOW line.",
        statements=("FlowStmt",)),
    Command(
        name="MAKE BRIDGE", topic="BUILD",
        usage='MAKE BRIDGE "name", unit [WASTE] ... END BRIDGE',
        summary="Create a bridge process between your model and a background process",
        syntax='''MAKE BRIDGE "name", unit [WASTE] [IF EXISTS USE|PAUSE|RENAME|ASK]
  FOLDER "path"
  PROVIDER "process name or uuid" [LOCATION "code"]
  [FLOW "name of the bridge flow"]
  [PARAMETER name = value]
  [INPUT amount unit]            (OUTPUT for a WASTE bridge)
  [OUTPUT amount]                (INPUT for a WASTE bridge)
  [PROPERTY "flow property"]
  [DATA PRIMARY|SECONDARY|PROXY SOURCE "type" PROVIDER "who" YEAR n]
  [ELECTRICITY CONTRACT|RESIDUAL|CONSUMPTION]
  [COUNTRY "code"] [REGION "grid region"] [ENERGY SOURCE "text"]
  [LOCATION BASED PROVIDER "process name or uuid"]
END BRIDGE''',
        example='''MAKE BRIDGE "BRIDGE | Cement | kg", kg
  FOLDER "00: My model/bridges"
  PROVIDER "0f0f0f0f-0000-0000-0000-000000000000"
END BRIDGE

MAKE BRIDGE "Chemical factory", Item(s)
  PROVIDER "Manufacturing buildings" LOCATION "US"
  INPUT 6300000 USD
END BRIDGE

MAKE BRIDGE "Heat", MJ
  PROVIDER "Natural gas; combusted in industrial boiler" LOCATION "US"
  PARAMETER gas_lhv_mj_per_m3 = 35.4
  INPUT 1 / gas_lhv_mj_per_m3 m3
END BRIDGE''',
        notes="A bridge has the bridge flow as its product and one input "
              "from the background process. Your own processes use the "
              "bridge, so the background process can be swapped in one "
              "place.\n"
              "A bridge can convert: INPUT says how much of the provider, "
              "in one of the provider flow's own units, one unit of the "
              "bridge takes (1 Item(s) of a chemical factory takes "
              "6,300,000 USD of buildings). OUTPUT gives the bridge's "
              "side when it is not 1 (OUTPUT 35.4 with INPUT 1 m3: 35.4 "
              "MJ of heat per m3 of gas). For a WASTE bridge the two are "
              "the other way round: OUTPUT is what goes to the treatment. "
              "The amounts can be numbers, variables or formulas; a "
              "PARAMETER in the block is a parameter of the bridge, and an "
              "amount "
              "that uses one keeps its formula in openLCA. SHOW PROCESS "
              "shows the conversion.\n"
              "FLOW names the bridge's own flow, so several bridges make one "
              "flow and a process can take it from any of them: the grid "
              "and solar bridges and the switch that chooses between them "
              "all make 'BRIDGE | Electricity | MJ'. A flow of that name "
              "is used if there is one (it must have the bridge's unit) "
              "and made if not; the bridge process keeps its own name. A "
              "switch process makes the same flow with OUTPUT MAKE FLOW "
              "\"BRIDGE | Electricity | MJ\", 1, MJ, PRODUCT, from any "
              "folder: a flow named BRIDGE | ... is one flow wherever it is "
              "asked for. SHOW PROCESS on a bridge names the others that "
              "make its flow. A bridge keeps the flow it was made with.\n"
              "Two processes never share a bridge's name. If a bridge of "
              "that name is in another folder (another model's), it is "
              "used when it has the same provider and conversion, and "
              "the block is refused when it doesn't, with a suggestion "
              "for another name. Without FLOW, a bridge whose flow other "
              "processes make already is refused too: sharing a flow "
              "takes FLOW.\n"
              "A converting bridge's flow is measured in its own unit's "
              "flow property (Item(s): Number of items). Without INPUT the "
              "bridge is 1:1 and its flow is measured in the provider "
              "flow's own property that has the bridge's unit: a USD "
              "bridge to a USEEIO process is in 'Producer price, USD "
              "2012'. PROPERTY names it when the unit is in more than "
              "one.\n"
              "Bridges are always named BRIDGE | what | unit. A plain name "
              "(MAKE BRIDGE \"Cement\", kg) is given that form. PROVIDER takes "
              "a UUID, a name that only one process has, or a name with "
              "LOCATION \"code\" when several locations share it.\n"
              "Every background input goes through a bridge: a process "
              "outside the folders the program builds in, and outside "
              "your own folders (names starting with '00:'), cannot be "
              "named in MAKE PROCESS, EDIT PROCESS or LINK. Your own "
              "processes in any 00: folder link to each other directly. "
              "EDIT PROCESS on a "
              "bridge may name background processes, which is how a "
              "bridge with several providers (a mix) is made.\n"
              "Run again for a bridge that exists, the block changes "
              "nothing (its DATA and ELECTRICITY declarations are "
              "updated, and so is its conversion, if INPUT gives "
              "another; a block without INPUT leaves the conversion as it "
              "is). If it names another provider than the bridge "
              "has, that is an error: change the bridge with EDIT "
              "PROCESS, or DELETE PROCESS and run the block again.\n"
              "While an EPD is active a bridge with no FOLDER line goes "
              "into the EPD's Bridges folder. DATA and ELECTRICITY are "
              "described under HELP DATA PRIMARY and HELP ELECTRICITY.",
        statements=("BridgeStmt",)),
    Command(
        name="MAKE SYSTEM", topic="BUILD",
        usage='MAKE SYSTEM "process" [... END SYSTEM]',
        summary="Create the product system for a process",
        syntax='''MAKE SYSTEM "process name" [IF EXISTS USE|PAUSE|RENAME|ASK]
  [LINKING PREFER_DEFAULTS|ONLY_DEFAULTS|IGNORE_DEFAULTS]
  [PREFER UNIT PROCESSES | PREFER SYSTEM PROCESSES]
  [CUTOFF fraction]
  [TARGET amount, unit [PROPERTY "flow property"]]
  [FOLDER "path"]
  [PARAMETER SET "name" [BASELINE]
     name = value [IN PROCESS "process"]
   END PARAMETER SET]
  [ANALYSIS GROUP "name"
     "process" [LOCATION "code"]
   END ANALYSIS GROUP]
END SYSTEM''',
        example='MAKE SYSTEM "Concrete block"',
        notes="MAKE SYSTEM \"process\" on one line builds the system with "
              "the defaults. The lines below it (LINKING, PREFER, CUTOFF, "
              "TARGET, FOLDER, PARAMETER SET, ANALYSIS GROUP) are only "
              "needed to change them, and END SYSTEM closes the block when "
              "there are any.\n"
              "LINKING says what openLCA does with default providers: "
              "PREFER_DEFAULTS uses them where they are set, ONLY_DEFAULTS "
              "links nothing else (ONLY_LINK_PROVIDERS is the same, in "
              "the words of openLCA's own dialogue), IGNORE_DEFAULTS lets "
              "openLCA choose every provider itself. PREFER decides "
              "between unit and system processes where no default "
              "settles it; CUTOFF leaves out supply chains below that "
              "fraction.\n"
              "PARAMETER SET stores a scenario on the system; the one "
              "marked BASELINE is what a plain CALCULATE uses. ANALYSIS "
              "GROUP names processes whose results RESULT ... BY GROUP "
              "adds up. EDIT SYSTEM changes both later.\n"
              "Linking defaults to PREFER_DEFAULTS. One system is built "
              "at a time. If the system already exists it is reused: "
              "DELETE SYSTEM first to rebuild it after changing a process.",
        statements=("SystemStmt",)),
    Command(
        name="LINK", topic="BUILD",
        usage='LINK PROCESS "source" TO PROCESS "target" WITH amount, unit',
        summary="Add the source's product as an input of the target",
        example='LINK PROCESS "Cement supply" TO PROCESS "Concrete block" WITH 300, kg',
        notes="The source has to be a bridge or a process of the program's "
              "own folders. Product systems that hold the target are out "
              "of date afterwards: DELETE SYSTEM, MAKE SYSTEM, VALIDATE.",
        statements=("LinkStmt",)),
    Command(
        name="MOVE", topic="BUILD",
        usage='MOVE <type> "name" TO "folder"',
        summary="Move an entity of any type to another folder",
        example='MOVE PROCESS "Concrete block" TO "00: My model/A3"\n'
                'MOVE FLOW "Concrete block" TO "00: My model/Flows"',
        notes="MOVE ... TO FOLDER moves it to the current build folder. "
              "Only the folder changes: links are by UUID and are not "
              "affected. A name shared by several entries is refused: use "
              "the UUID. Moving a process marks the product systems that "
              "hold it as out of date (which folder a process is in "
              "decides whether it is the program's own): build them again "
              "and VALIDATE before calculating.\n"
              "The type is any of: PROCESS, SYSTEM, FLOW, FLOW PROPERTY, UNIT GROUP, PARAMETER (global parameter), METHOD, CATEGORY (impact category), LOCATION, DQ SYSTEM, ACTOR, SOURCE, CURRENCY, SOCIAL INDICATOR, PROJECT, RESULT (stored result), EPD and FLOW MAP. Flow maps cannot be "
              "reached through openLCA's IPC server, so MOVE FLOW MAP is "
              "refused.",
        statements=("MoveStmt", "EntityMoveStmt")),
    Command(
        name="SET IF EXISTS", topic="BUILD",
        usage="SET IF EXISTS USE | PAUSE | RENAME | ASK",
        summary="What MAKE does when what it makes is there already",
        example='SET IF EXISTS USE\n'
                'MAKE PROCESS "Bracket" IF EXISTS RENAME\n'
                '  OUTPUT MAKE FLOW "Bracket", 1, kg, PRODUCT\n'
                'END PROCESS',
        notes="For MAKE PROCESS, MAKE BRIDGE, MAKE SYSTEM and MAKE FLOW. "
              "USE uses the one that is there, as it is. PAUSE stops the "
              "program there. RENAME makes this one under a new name: "
              "asked at a terminal, where Enter takes 'name (2)', and "
              "'name (2)' where nobody can be asked; later lines that name "
              "the old one get the new one, and a renamed process's "
              "product flow, named like it, is renamed too. ASK asks at "
              "the terminal, saying whether the block matches what is "
              "there.\n"
              "IF EXISTS on a MAKE line is for that line and wins over SET "
              "IF EXISTS, which is for every MAKE after it; python -m "
              "olcabasic run --if-exists use|pause|rename|ask is for the "
              "whole run. With none of them, MAKE asks at a terminal; "
              "where nobody can be asked it uses one that matches the "
              "block and pauses at one that differs.",
        statements=("SetIfExistsStmt",)),
    Command(
        name="COPY", topic="BUILD",
        usage='COPY <type> "name" AS "new name" [FOLDER "folder"]',
        summary="Copy an entity of any type under a new name",
        example='SET PROCESS FOLDER "00: My model"\n'
                'COPY PROCESS "Concrete block" AS "Concrete block, low cement"\n'
                'COPY METHOD "EF v3.1" AS "EF v3.1, my factors"',
        notes="The copy has a new UUID and is otherwise the same. It goes "
              "in the FOLDER on the line, else the build folder (SET PROCESS "
              "FOLDER; SET FLOW FOLDER for a flow), else beside the "
              "original. A copy of background data always goes in your own "
              "folder (\"00: Default folder\" if none is set). A copied "
              "process makes the "
              "same product as the original, so name the one you mean where "
              "you use it. A copied impact method gets copies of its "
              "categories and is tagged olcaBASIC, so EDIT METHOD changes "
              "the copy and leaves the original alone.\n"
              "The type is any of: PROCESS, SYSTEM, FLOW, FLOW PROPERTY, "
              "UNIT GROUP, PARAMETER, METHOD, CATEGORY, LOCATION, DQ SYSTEM, "
              "ACTOR, SOURCE, CURRENCY, SOCIAL INDICATOR, PROJECT, RESULT and "
              "EPD.",
        statements=("CopyStmt",)),
    Command(
        name="RENAME", topic="BUILD",
        usage='RENAME <type> "name" AS "new name"',
        summary="Give an entity a new name, keeping its UUID",
        example='RENAME PROCESS "Concrete block" AS "Concrete block, C30/37"',
        notes="Links in openLCA are by UUID, so whatever uses the entity "
              "still finds it. Renaming a process leaves its product flow's "
              "name as it was: RENAME FLOW changes that. Formulas name a "
              "global parameter, so, as in openLCA, renaming one changes "
              "every formula and parameter redefinition that names it "
              "(not in a process or category with a parameter of its own "
              "of that name), and says where. Background processes are "
              "not read or changed. Background data is not renamed: COPY "
              "it under the new name instead.",
        statements=("RenameStmt",)),
    Command(
        name="IMPORT", topic="BUILD",
        usage='IMPORT "file.json" | "file.zip" [OVERWRITE]',
        summary="Read openLCA JSON-LD into the database",
        example='IMPORT "Concrete block.zip"',
        notes="A .json file holds one object (or a list); a .zip is laid "
              "out as openLCA and EXPORT write it. Each object keeps its "
              "UUID and folder, and what others point at is written first. "
              "Where an object is in the database already, the database "
              "wins, as with openLCA's 'never update existing data sets': "
              "a NOTE names those that differ from the file. With "
              "OVERWRITE the file wins, as with 'overwrite all existing "
              "data sets'. Background data in the database is never "
              "written over.",
        statements=("ImportStmt",)),
    Command(
        name="DELETE", topic="BUILD",
        usage='DELETE <type> "name or uuid" [CONFIRM]',
        summary="Delete an entity of any type that nothing else uses, or an empty folder",
        example='CONFIRM DELETE ON\nDELETE SYSTEM "Concrete block"\nDELETE PROCESS "Concrete block"\nDELETE FLOW "Concrete block"\nDELETE FOLDER "00: olcaBASIC practice" WITH CONTENTS',
        notes="DELETE FOLDER \"path\" WITH CONTENTS clears a folder you "
              "made in one go: the product systems of its processes, its "
              "processes and its flows, in that order, then the folders. "
              "It reads each product system and each process outside the "
              "folder once (not once per flow), and if anything there uses "
              "what is in the folder, nothing is deleted and it is named. "
              "It lists what it will delete and asks first in the "
              "terminal; a program needs CONFIRM DELETE ON. Global "
              "parameters are not in a folder: the ones only the folder's "
              "processes used are listed at the end, with the DELETE "
              "PARAMETER lines to remove them.\n"
              "DELETE FOLDER \"path\" deletes the folder and the empty "
              "folders inside it, in every tree that has a folder with that "
              "path (processes, flows, systems, ...). Anything still in "
              "them stops it, named. Background folders are refused.\n"
              "Deleting cannot be undone. In the terminal olcaBASIC asks "
              "first; a program must say CONFIRM DELETE ON. A name that "
              "matches several entries is refused: use the UUID.\n"
              "DELETE FLOW first checks that nothing uses the flow and "
              "refuses if anything does, naming it. For a flow of your "
              "own (one olcaBASIC made, or a product or waste flow in a "
              "00: folder) it reads only your own processes and "
              "methods, which is quick: background data was there first "
              "and is never edited, so it cannot use it. For a background "
              "flow it reads every process, which is slow on a large "
              "database. Delete the system, then the process, then its "
              "flows.\n"
              "The type is any of: PROCESS, SYSTEM, FLOW, FLOW PROPERTY, UNIT GROUP, PARAMETER (global parameter), METHOD, CATEGORY (impact category), LOCATION, DQ SYSTEM, ACTOR, SOURCE, CURRENCY, SOCIAL INDICATOR, PROJECT, RESULT (stored result), EPD and FLOW MAP. Every type is "
              "checked the same way: an actor, source, currency, location, "
              "data quality system, social indicator or global parameter "
              "that a process still points at is not deleted. For one "
              "of your own (tagged olcaBASIC, as everything olcaBASIC "
              "makes is, or in a 00: folder) only your own data is read. "
              "For one made elsewhere (in the openLCA app, or with "
              "olca-ipc) every process and impact category is read, your "
              "own first: 15 minutes or more on a large database, with the "
              "progress shown. At a terminal it says so and asks first "
              "([y/n]); a program goes ahead. A later openLCA with "
              "data/get/usage will answer this directly. A unit group used by a flow property, or a flow "
              "property used by a flow, is not deleted.\n"
              "DELETE METHOD and DELETE CATEGORY on a method olcaBASIC did "
              "not make are refused without CONFIRM, and with it need a "
              "person at the terminal to answer YES: they cannot be done "
              "through a Session or the MCP. Deleting a method olcaBASIC "
              "made also deletes its categories. Flow maps cannot be "
              "reached through IPC, so DELETE FLOW MAP is refused.",
        statements=("DeleteStmt", "EntityDeleteStmt")),
    Command(
        name="CONFIRM DELETE", topic="BUILD",
        usage="CONFIRM DELETE ON|OFF",
        summary="Let a program delete without being asked each time",
        example="CONFIRM DELETE ON",
        statements=("ConfirmDeleteStmt",)),

    # ── EDIT ─────────────────────────────────────────────────
    Command(
        name="EDIT PROCESS", topic="EDIT",
        usage='EDIT PROCESS "name" ... END EDIT',
        summary="Add, remove or update exchanges and parameters of a process",
        syntax='''EDIT PROCESS "name or uuid"
  ADD INPUT|OUTPUT ...                 (same forms as in MAKE PROCESS)
  ADD PARAM name = value
  REMOVE INPUT|OUTPUT "flow or provider name"
         [PROVIDER "name or uuid"] [LOCATION "code"] [AMOUNT n] [INDEX n]
  UPDATE INPUT|OUTPUT "name" [INDEX n], amount [, unit]
  UPDATE INPUT|OUTPUT "name" [LOCATION "code"] [PROVIDER "uuid"]
                             [PEDIGREE (1,2,1,1,3)] [COMMENT "text"]
  UPDATE INPUT|OUTPUT "name" [UNCERTAINTY ... | UNCERTAINTY NONE]
                             [AVOIDED | NOT AVOIDED] [SITE "code" | NO SITE]
                             [COST value CURRENCY "code" | NO COST]
  UPDATE PARAM name = value [UNCERTAINTY ...]
  UPDATE PARAM name UNCERTAINTY ... | UNCERTAINTY NONE
  SET DESCRIPTION|FOLDER|LOCATION "value"
  ALLOCATION ... END ALLOCATION        (replaces that method's factors)
  REMOVE ALLOCATION [PHYSICAL|ECONOMIC|CAUSAL]
  DEFAULT ALLOCATION PHYSICAL|ECONOMIC|CAUSAL|NONE
  DOCUMENT ... END DOCUMENT            (sets the fields it names)
  SOCIAL "indicator", "raw value", risk level ...
  REMOVE SOCIAL "indicator"
  TYPE UNIT | TYPE LCI RESULT
  INFRASTRUCTURE [YES|NO]
END EDIT''',
        example='''EDIT PROCESS "Concrete block"
  UPDATE INPUT "BRIDGE | Cement | kg", 320, kg
  SET DESCRIPTION "Mix revised"
END EDIT''',
        notes="Every product system that holds the process is out of "
              "date after the edit, and nothing can be calculated on it "
              "until it is built again and passes VALIDATE: DELETE SYSTEM, "
              "MAKE SYSTEM, VALIDATE. (An edit that only sets the description, "
              "DOCUMENT fields, DATA, CONTROL or RATING lines changes no "
              "result and leaves the systems as they are.)\n"
              "If a flow appears more than once in the process, say which "
              "exchange you mean: INDEX n (the error lists them with their "
              "index), or for REMOVE also PROVIDER, LOCATION or AMOUNT.",
        statements=("EditProcessStmt",)),
    Command(
        name="EDIT FLOW", topic="EDIT",
        usage='EDIT FLOW "name" ... END EDIT',
        summary="Change a flow: its properties, CAS number, formula, synonyms, location",
        syntax='''EDIT FLOW "name"
  ADD PROPERTY "Mass" AS 2400 kg PER m3
  UPDATE PROPERTY "Mass" AS 2350 kg PER m3
  SET REFERENCE "Mass"
  SET CAS|FORMULA|SYNONYMS|DESCRIPTION|LOCATION "value" | NONE
  SET INFRASTRUCTURE YES|NO
END EDIT''',
        example='''EDIT FLOW "Concrete block"
  ADD PROPERTY "Mass" AS 2400 kg PER m3
END EDIT''',
        statements=("EditFlowStmt",)),
    Command(
        name="EDIT SYSTEM", topic="EDIT",
        usage='EDIT SYSTEM "name" ... END EDIT',
        summary="Change the parameter sets and analysis groups of a product system",
        syntax='''EDIT SYSTEM "name"
  PARAMETER SET "name" [BASELINE] [DESCRIPTION "text"]
    name = value [IN PROCESS "process"]
  END PARAMETER SET
  ANALYSIS GROUP "name" [COLOUR "#rrggbb"]
    "process" [LOCATION "code"]
  END ANALYSIS GROUP
  REMOVE PARAMETER SET "name"
  REMOVE ANALYSIS GROUP "name"
  SET DESCRIPTION "text"
END EDIT''',
        example='''EDIT SYSTEM "Concrete block"
  PARAMETER SET "Low cement"
    cement_mass = 250
  END PARAMETER SET
  ANALYSIS GROUP "Binder"
    "BRIDGE | Cement | kg"
  END ANALYSIS GROUP
END EDIT''',
        notes="A parameter set is one of openLCA's stored scenarios: "
              "values for parameters of the system. A value without IN "
              "PROCESS sets every input parameter of that name (the "
              "global one and each process's own). The set marked "
              "BASELINE is what a plain CALCULATE uses; CALCULATE ... "
              "PARAMETER SET \"name\" uses another, and RUN SCENARIOS "
              "... FROM SYSTEM runs them all.\n"
              "An analysis group names processes of the system. RESULT "
              "IMPACTS BY GROUP then adds up the results per group; a "
              "process in no group counts with what it supplies. A "
              "process can be in one group only.\n"
              "A block with the name of a stored set or group replaces "
              "it. SHOW SYSTEM \"name\" SETS and ... GROUPS read them "
              "back.",
        statements=("EditSystemStmt",)),

    # ── ENTITIES ─────────────────────────────────────────────
    Command(
        name="FIND <TYPE>", topic="ENTITIES",
        usage='FIND <type> ["text"] [IN "folder"] [TOP n] [SAVE "file.csv"]',
        summary="List entities of any type, by part of a name",
        example='FIND ACTOR "Example"\nFIND CURRENCY\nFIND LOCATION "United" '
                'IN "Countries"\nFIND DQ SYSTEM',
        notes="The type is any of: FLOW PROPERTY, UNIT GROUP, "
              "PARAMETER (global parameter), CATEGORY (impact "
              "category), LOCATION, DQ SYSTEM, ACTOR, SOURCE, CURRENCY, "
              "SOCIAL INDICATOR, PROJECT, RESULT (stored result) and EPD. "
              "FIND PROCESS, FIND FLOW, FIND SYSTEM, FIND METHOD and FIND "
              "UNIT have their own entries. Without text every entity of "
              "the type is listed. IMPACT CATEGORY and STORED RESULT are "
              "accepted as longer forms.\n"
              "Lines are numbered, so INPUT ... FROM LIST can pick one. TOP "
              "n gives the first n, and SAVE \"file.csv\" writes the list. "
              "FIND PARAMETER lists the global parameters with their values "
              "and formulas (and SAVE writes name, value, scope and "
              "formula).\n"
              "Flow maps are the one type openLCA's IPC server cannot "
              "reach: FIND FLOW MAP says so.",
        statements=("EntityFindStmt",)),
    Command(
        name="SHOW <TYPE>", topic="ENTITIES",
        usage='SHOW <type> "name or uuid" [JSON | USAGE]',
        summary="Show an entity of any type, as fields, as JSON-LD, or where it is used",
        example='SHOW ACTOR "Example Consulting"\nSHOW METHOD "My method"\n'
                'SHOW LOCATION "United Kingdom" JSON\n'
                'SHOW SOURCE "Synthetic report 2024" USAGE\nSHOW PROCESS "Concrete block" JSON',
        notes="Works for every type: PROCESS, SYSTEM, FLOW, FLOW PROPERTY, UNIT GROUP, PARAMETER (global parameter), METHOD, CATEGORY (impact category), LOCATION, DQ SYSTEM, ACTOR, SOURCE, CURRENCY, SOCIAL INDICATOR, PROJECT, RESULT (stored result), EPD and FLOW MAP.\n"
              "JSON prints the entity as openLCA stores it (JSON-LD). It "
              "is read only: no command writes JSON into the database, "
              "because that would let a program put anything in, past "
              "every rule.\n"
              "USAGE lists what points at the entity. olcaBASIC "
              "reads every entity that could point at it, which for "
              "actors, sources, currencies, locations, data quality "
              "systems, social indicators and global parameters means "
              "every process: slow on a large database, but complete. "
              "A later openLCA whose server answers data/get/usage will be "
              "asked directly. SHOW PROCESS ... USAGE and SHOW SYSTEM ... "
              "USAGE need that method; openLCA 2.7.0 does not have it. "
              "SHOW FLOW ... USAGE has its own entry.\n"
              "SHOW PARAMETER \"name\" gives a global parameter as name = "
              "value, or its formula; SHOW PARAMETER \"name\" DESCRIPTION "
              "its description.\n"
              "SHOW DQ SYSTEM \"name\" lists the system's indicators "
              "numbered in position order: PEDIGREE (...) takes one score "
              "per indicator, in that order. FIND DQ SYSTEM \"\" lists the "
              "names.",
        statements=("EntityShowStmt", "ShowStmt")),
    Command(
        name="MAKE ACTOR", topic="ENTITIES",
        usage='MAKE ACTOR "name" [FOLDER "path"] ... END ACTOR',
        summary="Make an actor: a person or an organisation",
        syntax='''MAKE ACTOR "name" [FOLDER "path"]
    ADDRESS "text"
    CITY "text"
    POSTCODE "text"
    COUNTRY "text"
    EMAIL "text"
    PHONE "text"
    FAX "text"
    WEBSITE "text"
    DESCRIPTION "text"
END ACTOR''',
        example='MAKE ACTOR "Example Consulting"\n    CITY "Leeds"\n'
                '    COUNTRY "United Kingdom"\n    EMAIL "lca@example.org"\n'
                'END ACTOR',
        notes="Every line is optional. Actors are what a process's DOCUMENT "
              "block (GENERATOR, DOCUMENTOR, OWNER, REVIEW ... BY) and an "
              "EPD (manufacturer, verifier, programme operator) point at. "
              "Without FOLDER the actor goes into the process folder, and "
              "the output says so once. Making an actor that exists changes "
              "nothing: EDIT ACTOR \"name\" ... END EDIT changes one.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE SOURCE", topic="ENTITIES",
        usage='MAKE SOURCE "name" [FOLDER "path"] ... END SOURCE',
        summary="Make a source: a report, standard or dataset reference",
        syntax='''MAKE SOURCE "name" [FOLDER "path"]
    REFERENCE "full citation"
    URL "address"
    YEAR n
    ATTACH "file"
    DESCRIPTION "text"
END SOURCE''',
        example='MAKE SOURCE "Synthetic report 2024"\n'
                '    REFERENCE "Author, A. (2024). A report."\n'
                '    YEAR 2024\nEND SOURCE',
        notes="ATTACH uploads a file (a PDF, say) into the database next "
              "to the source; it needs openLCA 2.6.2 or later, and on an "
              "older server the source is saved and the error says the "
              "file was not attached. Sources are what DOCUMENT blocks "
              "(SOURCE, PUBLICATION, REVIEW ... REPORT), data quality "
              "systems and methods point at.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE CURRENCY", topic="ENTITIES",
        usage='MAKE CURRENCY "name" [FOLDER "path"] ... END CURRENCY',
        summary="Make a currency, for costs on exchanges",
        syntax='''MAKE CURRENCY "name" [FOLDER "path"]
    CODE "ISO code"
    FACTOR n
    REFERENCE "reference currency"
    DESCRIPTION "text"
END CURRENCY''',
        example='MAKE CURRENCY "Test pound"\n    CODE "TGB"\n    FACTOR 1.17\n'
                'END CURRENCY',
        notes="FACTOR is how many units of the reference currency one "
              "unit of this currency is worth. The first currency in a "
              "database is its own reference, with factor 1. After that "
              "FACTOR is required, and REFERENCE only when the database "
              "has more than one reference currency.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE LOCATION", topic="ENTITIES",
        usage='MAKE LOCATION "name" [FOLDER "path"] ... END LOCATION',
        summary="Make a location, with coordinates or a GeoJSON shape",
        syntax='''MAKE LOCATION "name" [FOLDER "path"]
    CODE "code"
    LATITUDE n
    LONGITUDE n
    GEOMETRY "file.geojson"
    DESCRIPTION "text"
END LOCATION''',
        example='MAKE LOCATION "Example site"\n    CODE "EX-1"\n'
                '    LATITUDE 53.8\n    LONGITUDE -1.55\nEND LOCATION',
        notes="CODE is required: it is what LOCATION \"code\" on a process "
              "or exchange refers to. GEOMETRY reads one geometry from a "
              "GeoJSON file (a geometry, a feature, or a collection of "
              "exactly one feature), used by regionalised calculation.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE UNIT GROUP", topic="ENTITIES",
        usage='MAKE UNIT GROUP "name" [FOLDER "path"] ... END UNIT GROUP',
        summary="Make a unit group: units and their conversion factors",
        syntax='''MAKE UNIT GROUP "name" [FOLDER "path"]
    UNIT "name", factor [REFERENCE] [SYNONYMS "a; b"]
    ...
    DESCRIPTION "text"
END UNIT GROUP''',
        example='MAKE UNIT GROUP "Units of test"\n    UNIT "tu", 1 REFERENCE\n'
                '    UNIT "ktu", 1000 SYNONYMS "kilotest"\nEND UNIT GROUP',
        notes="Exactly one unit is the REFERENCE, with factor 1; every "
              "other factor says how many reference units one of that "
              "unit is. A unit group is used through a flow property: "
              "MAKE FLOW PROPERTY. EDIT UNIT GROUP replaces the list of units and "
              "keeps the identity of units whose names stay.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE FLOW PROPERTY",
        topic="ENTITIES",
        usage='MAKE FLOW PROPERTY "name" [FOLDER "path"] ... END FLOW PROPERTY',
        summary="Make a flow property: a quantity measured in a unit group",
        syntax='''MAKE FLOW PROPERTY "name" [FOLDER "path"]
    UNITS "unit group"
    TYPE PHYSICAL|ECONOMIC
    DESCRIPTION "text"
END FLOW PROPERTY''',
        example='MAKE FLOW PROPERTY "Test quantity"\n    UNITS "Units of mass"\n'
                'END FLOW PROPERTY',
        notes="UNITS is required. TYPE is PHYSICAL unless ECONOMIC is "
              "given. A unit made with MAKE UNIT GROUP can be used in MAKE FLOW "
              "once exactly one flow property uses its unit group.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE SOCIAL INDICATOR", topic="ENTITIES",
        usage='MAKE SOCIAL INDICATOR "name" [FOLDER "path"] ... END SOCIAL INDICATOR',
        summary="Make a social indicator, for SOCIAL lines on a process",
        syntax='''MAKE SOCIAL INDICATOR "name" [FOLDER "path"]
    ACTIVITY VARIABLE "text"
    ACTIVITY QUANTITY "flow property"
    ACTIVITY UNIT "unit"
    MEASURED IN "unit of measurement"
    EVALUATION "evaluation scheme"
    DESCRIPTION "text"
END SOCIAL INDICATOR''',
        example='MAKE SOCIAL INDICATOR "Test working hours"\n'
                '    ACTIVITY VARIABLE "Working hours"\n'
                '    ACTIVITY UNIT "h"\n    MEASURED IN "h per week"\n'
                'END SOCIAL INDICATOR',
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE DQ SYSTEM", topic="ENTITIES",
        usage='MAKE DQ SYSTEM "name" [FOLDER "path"] ... END DQ SYSTEM',
        summary="Make a data quality system: indicators and their scores",
        syntax='''MAKE DQ SYSTEM "name" [FOLDER "path"]
    SOURCE "source"
    UNCERTAINTIES YES|NO
    INDICATOR "name"
    SCORE n "label" [DESCRIPTION "text"] [UNCERTAINTY n]
    ...
    DESCRIPTION "text"
END DQ SYSTEM''',
        example='MAKE DQ SYSTEM "Test quality"\n    INDICATOR "Reliability"\n'
                '    SCORE 1 "Verified data"\n    SCORE 2 "Estimate"\n'
                '    INDICATOR "Completeness"\n    SCORE 1 "All sites"\n'
                '    SCORE 2 "Some sites"\nEND DQ SYSTEM',
        notes="Each INDICATOR line is followed by its SCORE lines, "
              "numbered from 1. Every indicator has the same number of "
              "scores. UNCERTAINTY on a score is the factor openLCA uses "
              "when the system has UNCERTAINTIES YES.",
        statements=("MakeEntityStmt",)),
    Command(
        name="EDIT <TYPE>", topic="ENTITIES",
        usage='EDIT ACTOR|SOURCE|CURRENCY|LOCATION|UNIT GROUP|FLOW PROPERTY|SOCIAL INDICATOR|DQ SYSTEM "name" ... END EDIT',
        summary="Change an actor, source, currency, location, unit group, flow property, social indicator or data quality system",
        example='EDIT ACTOR "Example Consulting"\n    CITY "York"\nEND EDIT',
        notes="The block takes the same lines as the MAKE block of the "
              "type. Only the lines given change; the rest stays. UNIT "
              "lines (unit groups) and INDICATOR and SCORE lines (data "
              "quality systems) replace the whole list. To move an "
              "entity use MOVE, to rename one RENAME (it keeps the UUID, so "
              "links to it hold), and to start a variant COPY.",
        statements=("MakeEntityStmt",)),
    Command(
        name="MAKE METHOD", topic="ENTITIES",
        usage='MAKE METHOD "name" [FOLDER "path"] ... END METHOD',
        summary="Make an impact method: categories, factors, normalisation and weighting",
        syntax='''MAKE METHOD "name" [FOLDER "path"]
    DESCRIPTION "text"
    SOURCE "source"
    CODE "code"
    CATEGORY "name" UNIT "reference unit" [INPUT|OUTPUT] [CODE "code"]
        DESCRIPTION "text"
        PARAM name = value | FORMULA "formula"
        FACTOR "flow" [IN "compartment"], value [PER unit]
               [FORMULA "formula"] [LOCATION "code"] [UNCERTAINTY ...]
        ...
    END CATEGORY
    NW SET "name" [UNIT "weighted unit"]
        "category", normalisation [, weighting]
        ...
    END NW SET
END METHOD''',
        example='MAKE METHOD "Test method"\n'
                '    CATEGORY "Test climate" UNIT "kg CO2 eq"\n'
                '        FACTOR "Methane, fossil", 29.8\n'
                '        FACTOR "Carbon dioxide, fossil" IN "unspecified", 1\n'
                '    END CATEGORY\n'
                '    NW SET "Test set" UNIT "pt"\n'
                '        "Test climate", 8000, 0.2\n'
                '    END NW SET\nEND METHOD',
        notes="A FACTOR is for an elementary flow that exists. A name "
              "shared by several flows needs IN \"compartment\" (part of "
              "the flow's folder path) or the UUID. The value is per "
              "reference unit of the flow unless PER unit says otherwise. "
              "LOCATION makes a regionalised factor.\n"
              "In an NW SET each line gives a category of this method, "
              "its normalisation factor and, optionally, its weighting "
              "factor; NONE leaves one out. A normalised result is the "
              "total divided by the normalisation factor; a weighted "
              "result is that times the weighting factor (CALCULATE ... "
              "NW SET \"name\", then RESULT NORMALISED and RESULT "
              "WEIGHTED).\n"
              "Everything is checked before anything is written. Methods "
              "and categories olcaBASIC makes are tagged olcaBASIC, which "
              "is how EDIT METHOD and DELETE METHOD tell them from a "
              "licensed method pack. Making a method that exists changes "
              "nothing. To start from a method you have, COPY METHOD "
              "\"name\" AS \"new name\" gives a copy of your own, with "
              "copies of its categories, to change with EDIT METHOD.",
        statements=("MethodStmt",)),
    Command(
        name="EDIT METHOD", topic="ENTITIES",
        usage='EDIT METHOD "name" [CONFIRM] ... END EDIT',
        summary="Change the categories, factors and NW sets of an impact method",
        syntax='''EDIT METHOD "name" [CONFIRM]
    DESCRIPTION "text"
    CATEGORY "name" [UNIT "reference unit"]
        FACTOR "flow" [IN "compartment"], value ...
        REMOVE FACTOR "flow" [IN "compartment"]
        PARAM name = value
    END CATEGORY
    REMOVE CATEGORY "name"
    NW SET "name" [UNIT "weighted unit"]
        "category", normalisation [, weighting]
    END NW SET
    REMOVE NW SET "name"
END EDIT''',
        example='EDIT METHOD "Test method"\n'
                '    CATEGORY "Test climate"\n'
                '        FACTOR "Methane, fossil", 27.0\n'
                '    END CATEGORY\nEND EDIT',
        notes="In a category that exists, a FACTOR line adds a factor, or "
              "replaces the one the flow (and location) already has; "
              "REMOVE FACTOR takes one out. A category that does not exist "
              "is added (it needs UNIT). An NW SET block replaces the set "
              "of that name or adds it. Everything is checked before "
              "anything is written.\n"
              "A method olcaBASIC did not make (anything without the "
              "olcaBASIC tag: the methods of ecoinvent, of openLCA Nexus "
              "method packs, of the EN 15804 add-on) follows the "
              "PARAMETERISE rule. Without CONFIRM the edit is refused, and "
              "the error says how many factors would change and to back "
              "the database up first. With CONFIRM a person at the "
              "terminal has to answer YES; through a Session or the MCP "
              "it is refused. Such methods are licensed and shared by "
              "every model in the database: COPY METHOD \"name\" AS "
              "\"new name\" makes a copy of your own (its categories are "
              "copied too, and the copy is tagged olcaBASIC), which EDIT "
              "METHOD changes without CONFIRM.",
        statements=("MethodStmt",)),
    Command(
        name="PARAMETERISE PROCESS", aliases=("PARAMETERIZE PROCESS",),
        topic="EDIT",
        usage='PARAMETERISE PROCESS "name" [LOCATION "code"] [ALL] CONFIRM',
        summary="Replace the fixed amounts of a process with parameters",
        example='PARAMETERISE PROCESS "Grid mix, test" CONFIRM',
        notes="For a process of the background database whose amounts you "
              "want to vary: the shares of a market mix, say. Every product "
              "and waste exchange with a fixed amount gets a process "
              "parameter holding that amount, and the exchange takes the "
              "parameter as its formula. Results do not change until a "
              "scenario or a sensitivity analysis varies a parameter. "
              "Elementary flows and exchanges that already have a formula "
              "are left alone.\n"
              "ALL takes the elementary flows (emissions and resources) "
              "too. Because it rewrites every amount, it asks twice before "
              "it writes anything: type YES, then PARAMETERISE. Any other "
              "answer cancels it with nothing changed. Only a person at "
              "the olcaBASIC terminal can answer, so ALL cannot run through "
              "a Session or the MCP.\n"
              "This changes the process for good. It cannot be undone "
              "without restoring a backup of the database, so back the "
              "database up in openLCA first. Without CONFIRM the command is "
              "refused and says how many amounts it would change.\n"
              "A name that several processes share needs LOCATION \"code\" "
              "or the UUID.\n"
              "Product systems that hold the process are out of date "
              "afterwards: DELETE SYSTEM, MAKE SYSTEM, VALIDATE before "
              "calculating.",
        statements=("ParameteriseStmt",)),

    # ── PARAMETERS ───────────────────────────────────────────
    Command(
        name="LET", dialect=BASIC, topic="PARAMETERS",
        usage="LET name = expression",
        summary="Set a program variable (LET may be left out: name = expression)",
        example="LET n = 3\nLET label$ = \"run \" + STR$(n)",
        notes="LET never writes to openLCA. A LET variable is the "
              "program's own, as in any BASIC: a loop counter, a "
              "helper value, text. It is gone when the program ends. "
              "Text variables end in $: LET folder$ = \"00: X\".\n"
              "A LET variable used in an amount goes to openLCA as its "
              "value, a fixed number, and a NOTE says so. For a value "
              "that openLCA keeps, follows in scenarios or varies in "
              "SENSITIVITY, use PARAMETER (HELP PARAMETER).\n"
              "Inside MAKE PROCESS, BRIDGE and SCENARIO blocks LET is "
              "refused: those blocks take PARAMETER.",
        statements=("LetStmt",)),
    Command(
        name="PARAMETER", aliases=("PARAM",), topic="PARAMETERS",
        usage="PARAMETER name = expression [UNCERTAINTY ...]",
        syntax="PARAMETER name = expression\n"
               "  [UNCERTAINTY LOGNORMAL gm, gsd | NORMAL mean, sd |\n"
               "               TRIANGLE min, mode, max | UNIFORM min, max | NONE]",
        summary="Make an openLCA parameter",
        example="PARAMETER cement_mass = 300\n"
                "PARAMETER water_mass = cement_mass * 0.5",
        notes="Where it goes decides what it is. At the top level of a "
              "program: a global parameter, written to openLCA when a "
              "process, LINK or EDIT uses it (UPDATE PARAMETER writes it "
              "straight away). Inside MAKE PROCESS or a BRIDGE block: a "
              "parameter of that process. Inside SCENARIO: that "
              "parameter's value in the scenario.\n"
              "A parameter defined from other parameters keeps its "
              "formula in openLCA, so it follows them in scenarios. A LET "
              "variable in the expression goes in as its value.\n"
              "In the program a parameter is used like any variable. "
              "PARAMETER goes at the top level, not inside a SUB or "
              "FUNCTION.\n"
              "UNCERTAINTY gives the parameter a distribution for "
              "MONTECARLO (HELP MAKE PROCESS has the rules for the "
              "numbers); UNCERTAINTY NONE takes it away again.",
        statements=("LetStmt",)),
    Command(
        name="UPDATE PARAMETER", topic="PARAMETERS",
        usage="UPDATE PARAMETER name = expression",
        summary="Set a global parameter and write it to openLCA now",
        example="UPDATE PARAMETER cement_mass = 320",
        statements=("UpdateParamStmt",)),

    # ── CALCULATE ────────────────────────────────────────────
    Command(
        name="CALCULATE", topic="CALCULATE",
        usage='CALCULATE "system" USING "method" [ALLOCATE method] [AS name]',
        summary="Calculate the impacts of a product system and keep the result open",
        syntax='''CALCULATE "system" USING "method"
  [ALLOCATE AS_DEFINED|PHYSICAL|ECONOMIC|CAUSAL|NONE]
  [AMOUNT n unit [PROPERTY "flow property"]]
  [WITH COSTS] [WITH REGIONALISATION]
  [NW SET "name"] [PARAMETER SET "name"]
  [IGNORE FACTORS "flow"]
  [CATEGORY "name" | CATEGORIES "name", "name"]
  [AS name]''',
        example='CALCULATE "Concrete block" USING "EF v3.1"\n'
                'CALCULATE "Concrete block" USING "EF v3.1" AMOUNT 2 m3 '
                'WITH COSTS AS doubled\n'
                'CALCULATE "Concrete block" USING "IPCC" CATEGORY "AR6-100"',
        notes="CATEGORY (or CATEGORIES, with several names) prints only "
              "those impact categories, in that order; the open result "
              "keeps every one, so RESULT and SAVE work as without it. A "
              "name the method does not have is refused before anything "
              "is calculated, with the names close to it. The same "
              "CATEGORY works on RUN SCENARIOS and SENSITIVITY.\n"
              "USING is required: there is no default method. ALLOCATE "
              "takes AS_DEFINED (the default), PHYSICAL, ECONOMIC, CAUSAL "
              "or NONE.\n"
              "The result stays open in openLCA as the current result, so "
              "RESULT commands can read more from it without calculating "
              "again. It is closed by the next CALCULATE, by CLOSE RESULT, "
              "at the end of a program run from a file and when the "
              "session ends. AS name keeps a result open under a name "
              "alongside the current one (RESULT ... IN name). A session "
              "holds at most 5 open results.\n"
              "AMOUNT calculates for another amount of the product than "
              "the system's own target. WITH COSTS adds the costs on the "
              "exchanges (RESULT COSTS). WITH REGIONALISATION uses the "
              "locations on exchanges and regional factors. NW SET names "
              "a normalisation and weighting set of the method (RESULT "
              "NORMALISED, RESULT WEIGHTED). PARAMETER SET uses a "
              "parameter set stored on the system. WITH REGIONALIZATION is "
              "accepted as a spelling. The words can come in any order "
              "after the method.\n"
              "Refused, like every command that calculates: a system that "
              "failed VALIDATE (a system not checked in this session is "
              "checked first); a system that is out of date because one "
              "of its processes was edited, linked, moved or parameterised, "
              "or because its links no longer match what its processes "
              "ask for, however the change was made (build it again, then "
              "VALIDATE); ALLOCATE PHYSICAL or "
              "ECONOMIC when a process with several products has no "
              "factors for that method; and a method with no "
              "characterisation factor for an elementary flow the program "
              "created. IGNORE FACTORS \"flow\" accepts the last one "
              "knowingly, for that flow and method, for the rest of the "
              "session, and the output says so.",
        statements=("CalculateStmt",)),
    Command(
        name="MONTECARLO", topic="CALCULATE",
        usage='MONTECARLO "system" USING "method" [RUNS n]',
        summary="Run a Monte Carlo simulation and report the spread per category",
        example='MONTECARLO "Concrete block" USING "EF v3.1" RUNS 500',
        notes="RUNS defaults to 1000. Reports mean, standard deviation, "
              "coefficient of variation, minimum, maximum, median and the "
              "5th and 95th percentiles.\n"
              "Refused before the runs start when nothing is uncertain: "
              "no exchange or parameter of the foreground has an "
              "UNCERTAINTY and two trial runs give the same results. Put "
              "UNCERTAINTY on the INPUT, OUTPUT or PARAMETER lines that are "
              "uncertain.",
        statements=("MonteCarloStmt",)),

    # ── RESULT ───────────────────────────────────────────────
    Command(
        name="RESULT IMPACTS", topic="RESULT",
        usage='RESULT IMPACTS [CATEGORY "x"] [BY GROUP | BY TAG]',
        summary="Impact totals of the open result, whole or by analysis group or tag",
        syntax='''RESULT IMPACTS [CATEGORY "category"]
RESULT IMPACTS BY GROUP [CATEGORY "category"]
RESULT IMPACTS BY TAG CATEGORY "category"''',
        example='RESULT IMPACTS\nRESULT IMPACTS CATEGORY "Climate change"\n'
                'RESULT IMPACTS BY GROUP',
        notes="Every RESULT command reads the current result (the last "
              "CALCULATE), or a named one with IN name. Each can end with "
              "TOP n (the n largest rows) and SAVE \"file.csv\".\n"
              "BY GROUP needs analysis groups on the product system (EDIT "
              "SYSTEM ... ANALYSIS GROUP). A process that is in no group "
              "counts towards the group of what it supplies. BY TAG sums "
              "the direct results of the processes carrying each tag, and "
              "needs the result/tag-results-of-* methods, which openLCA "
              "2.7.0 does not have yet.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT CATEGORIES", topic="RESULT",
        usage="RESULT CATEGORIES",
        summary="List the impact categories of the open result",
        example="RESULT CATEGORIES",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT PROCESSES", topic="RESULT",
        usage="RESULT PROCESSES",
        summary="List the processes of the calculated system",
        example="RESULT PROCESSES TOP 20",
        notes="These are the names OF PROCESS accepts in the other RESULT "
              "commands.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT DEMAND", topic="RESULT",
        usage="RESULT DEMAND",
        summary="Show the product and amount the result was calculated for",
        example="RESULT DEMAND",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT FLOWS", topic="RESULT",
        usage='RESULT FLOWS [OF PROCESS "x" [DIRECT]] [FLOW "y"] [LIST]',
        summary="Inventory: elementary flows of the system or of one process",
        syntax='''RESULT FLOWS [FLOW "flow" [IN "compartment"]]
RESULT FLOWS LIST
RESULT FLOWS OF PROCESS "process" [DIRECT] [FLOW "flow"]
RESULT FLOWS BY GROUP FLOW "flow"
RESULT FLOWS BY TAG FLOW "flow"''',
        example='RESULT FLOWS TOP 20\n'
                'RESULT FLOWS OF PROCESS "Kiln" DIRECT\n'
                'RESULT FLOWS FLOW "Carbon dioxide, fossil" IN "air"',
        notes="Without a process: the totals of the whole system. OF "
              "PROCESS gives one process with everything that supplies "
              "it, or with DIRECT only what its own exchanges emit and "
              "take. LIST names the flows without amounts.\n"
              "Flows in different units cannot be compared, so the rows "
              "are ordered masses first (largest in kg first), then each "
              "other unit together; TOP n cuts that order.\n"
              "A flow name that exists in several compartments needs IN "
              "\"compartment\" straight after it (part of the path is "
              "enough; a compartment named to its end, such as "
              "\"emission/air\", wins over its sub-folders). A process name shared by several processes needs "
              "LOCATION \"code\" after it.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT FLOW", topic="RESULT",
        usage='RESULT FLOW "y" BY PROCESS',
        summary="Show which processes one elementary flow comes from",
        example='RESULT FLOW "Carbon dioxide, fossil" IN "air" BY PROCESS TOP 10',
        notes="Direct amounts: what each process itself emits or takes.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT CONTRIBUTION", topic="RESULT",
        usage='RESULT CONTRIBUTION BY PROCESS|BY FLOW|OF PROCESS "x" [DIRECT] [CATEGORY "y"]',
        summary="Contributions to the impacts, by process or by elementary flow",
        syntax='''RESULT CONTRIBUTION BY PROCESS [DIRECT] [CATEGORY "category"]
RESULT CONTRIBUTION OF PROCESS "process" [DIRECT] [CATEGORY "category"]
RESULT CONTRIBUTION BY FLOW [CATEGORY "category" [FLOW "flow"]]''',
        example='RESULT CONTRIBUTION BY PROCESS DIRECT CATEGORY "Climate change" TOP 10\n'
                'RESULT CONTRIBUTION BY FLOW CATEGORY "Climate change" TOP 5\n'
                'RESULT CONTRIBUTION OF PROCESS "Kiln"',
        notes="BY PROCESS without DIRECT gives each process with its "
              "whole supply chain, so the shares add up to more than "
              "100%; with DIRECT each process counts only its own "
              "exchanges and the shares add up to 100%. Without DIRECT "
              "and on a large database it asks openLCA about every "
              "process, which takes minutes: DIRECT with a CATEGORY is "
              "one question.\n"
              "BY FLOW shows which emissions and resources drive a "
              "category.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT FACTORS", topic="RESULT",
        usage='RESULT FACTORS CATEGORY "x" [FLOW "y"]',
        summary="Characterisation factors of a category for the flows of the inventory",
        example='RESULT FACTORS CATEGORY "Climate change" TOP 10',
        notes="A flow with factor 0 is not characterised by that category.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT INTENSITY", topic="RESULT",
        usage='RESULT INTENSITY OF PROCESS "x" [CATEGORY "y" | FLOWS | FLOW "y"]',
        summary="Impacts or flows of one unit of a process's product, with its supply chain",
        example='RESULT INTENSITY OF PROCESS "Kiln"\n'
                'RESULT INTENSITY OF PROCESS "Kiln" FLOWS TOP 10',
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT SCALING", topic="RESULT",
        usage='RESULT SCALING [OF PROCESS "x" [UNSCALED]]',
        summary="Scaling factors, or the product and waste flows of one process",
        example='RESULT SCALING TOP 20\nRESULT SCALING OF PROCESS "Kiln"',
        notes="A scaling factor says how many times a process runs to "
              "meet the demand. OF PROCESS lists the process's product "
              "(positive) and its inputs (negative) at that scaling; "
              "UNSCALED lists them as written in the process.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT TOTALITY", topic="RESULT",
        usage='RESULT TOTALITY [OF PROCESS "x"]',
        summary="Totality factors: total requirements corrected for loops",
        example="RESULT TOTALITY TOP 20",
        notes="The same as RESULT REQUIREMENTS unless the supply chain "
              "has loops, in which case the factor stops a loop being "
              "counted twice.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT REQUIREMENTS", topic="RESULT",
        usage='RESULT REQUIREMENTS [OF PROCESS "x"]',
        summary="How much of each product the system needs in total",
        example='RESULT REQUIREMENTS TOP 20\n'
                'RESULT REQUIREMENTS OF PROCESS "Kiln"',
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT TREE", topic="RESULT",
        usage='RESULT TREE CATEGORY "x" [NOQUALITY] | FLOW "y" | COSTS [LEVELS n] [TOP n]',
        summary="Upstream tree of a category (with pedigree scores), an elementary flow or the costs",
        example='RESULT TREE CATEGORY "Climate change" LEVELS 3 TOP 5\n'
                'RESULT TREE FLOW "Carbon dioxide, fossil" IN "air"',
        notes="LEVELS defaults to 3 and TOP to 5; TOP is the number of "
              "branches kept at each level, the rest are summed.\n"
              "A CATEGORY tree shows the pedigree scores on the exchange "
              "that links each branch to its parent, flags scores of 4 "
              "or 5 and links with none, and ends with how much of the "
              "result passes through weak or unscored data. NOQUALITY "
              "leaves them out. SAVE writes level, process, location, "
              "amount, share and pedigree.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT COSTS", topic="RESULT",
        usage='RESULT COSTS [BY PROCESS | BY GROUP | OF PROCESS "x" [DIRECT] | TREE]',
        summary="Life cycle costs of a result calculated WITH COSTS",
        syntax='''RESULT COSTS
RESULT COSTS BY PROCESS | BY GROUP | BY TAG
RESULT COSTS OF PROCESS "process" [DIRECT]
RESULT COSTS INTENSITY OF PROCESS "process"
RESULT COSTS TREE [LEVELS n] [TOP n]''',
        example='RESULT COSTS\nRESULT COSTS BY PROCESS TOP 10',
        notes="Needs CALCULATE ... WITH COSTS, and costs on the exchanges "
              "(COST in MAKE PROCESS). Costs are net: what a process pays "
              "for its inputs less what it earns from its products.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT NORMALISED", aliases=("RESULT NORMALIZED",),
        topic="RESULT",
        usage="RESULT NORMALISED",
        summary="Normalised results of a result calculated with an NW SET",
        example="RESULT NORMALISED",
        notes="Each total divided by the set's normalisation factor.",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT WEIGHTED", topic="RESULT",
        usage="RESULT WEIGHTED",
        summary="Normalised and weighted results of a result calculated with an NW SET",
        example="RESULT WEIGHTED",
        statements=("ResultQueryStmt",)),
    Command(
        name="RESULT SANKEY", topic="RESULT",
        usage='RESULT SANKEY CATEGORY "x" | FLOW "y" [MIN SHARE n%] [MAX NODES n] [SAVE "file.json"]',
        summary="Nodes and links for a Sankey diagram of a category or a flow",
        example='RESULT SANKEY CATEGORY "Climate change" MIN SHARE 1% '
                'MAX NODES 30 SAVE "sankey.json"',
        notes="MIN SHARE leaves out processes below that share of the "
              "total; MAX NODES limits their number. The data is nodes "
              "and links, so it saves as JSON, not CSV. openLCA cannot "
              "make one for costs.",
        statements=("ResultQueryStmt",)),
    Command(
        name="STORE RESULT", topic="RESULT",
        usage='STORE RESULT "name" [FOLDER "path"] [REPLACE] [IN name]',
        summary="Store the open result in the database as an openLCA result",
        example='CALCULATE "Concrete block" USING "EF v3.1"\n'
                'STORE RESULT "Concrete block, A1-A3"',
        notes="Writes openLCA's own Result entity: the product system, the "
              "method, the impact totals and the inventory with its "
              "reference flow. Stored results are what an EPD's modules "
              "point at (EPD SAVE makes them itself). A stored result of "
              "that name is not written over unless REPLACE is given. "
              "DESCRIPTION \"text\" adds a description. FIND RESULT, SHOW "
              "RESULT, MOVE RESULT and DELETE RESULT work on stored "
              "results. The open result stays open.",
        statements=("SaveResultAsStmt",)),
    Command(
        name="CLOSE RESULT", topic="RESULT",
        usage="CLOSE RESULT [name | ALL]",
        summary="Close the current result, a named one, or all of them",
        example="CLOSE RESULT\nCLOSE RESULT base\nCLOSE RESULT ALL",
        notes="A result uses memory in openLCA until it is closed. "
              "olcaBASIC closes results itself at the next CALCULATE (the "
              "current one), at the end of a program run from a file, on "
              "reset and when the session ends.",
        statements=("CloseResultStmt",)),

    # ── SCENARIOS ────────────────────────────────────────────
    Command(
        name="SCENARIO", topic="SCENARIOS",
        usage='SCENARIO "name" ... END SCENARIO',
        summary="Define a scenario as a set of parameter values",
        syntax='''SCENARIO "name"
  PARAMETER name = value
END SCENARIO''',
        example='''SCENARIO "Low cement"
  PARAMETER cement_mass = 250
END SCENARIO''',
        notes="A scenario sets parameters (PARAMETER, or PARAM), never "
              "LET variables; the value can be any expression, a "
              "program variable included. A parameter calculated from "
              "others cannot be set in a scenario: set the parameters it "
              "is calculated from.",
        statements=("ScenarioStmt",)),
    Command(
        name="RUN SCENARIOS", topic="SCENARIOS",
        usage='RUN SCENARIOS ON "system" USING "method"',
        summary="Calculate every scenario defined so far",
        syntax='''RUN SCENARIOS ON "system" USING "method" [ALLOCATE method]
    [CATEGORY "name" | CATEGORIES "name", "name"]
  [FROM CSV "scenarios.csv" | FROM SYSTEM]
  [SAVE "results.csv"]
END RUN
RUN SCENARIOS ON "system" USING "method" FROM SYSTEM''',
        example='RUN SCENARIOS ON "Concrete block" USING "EF v3.1"',
        notes="CATEGORY prints only the categories it names (the stored "
              "results keep them all), as on CALCULATE.\n"
              "FROM SYSTEM runs the parameter sets stored on the product "
              "system (SYSTEM ... PARAMETER SET, EDIT SYSTEM).\n"
              "With FROM CSV the scenarios come from a file whose first "
              "column is Parameter and whose other columns are scenarios. "
              "The scenarios are cleared after the run.",
        statements=("RunScenariosStmt",)),
    Command(
        name="MAKE PROJECT", topic="SCENARIOS",
        usage='MAKE PROJECT "name" [FOLDER "path"] ... END PROJECT',
        summary="Make a project: variants of product systems to compare",
        syntax='''MAKE PROJECT "name" [FOLDER "path"]
    METHOD "method"
    NW SET "name"
    WITH COSTS
    WITH REGIONALISATION
    DESCRIPTION "text"
    VARIANT "name" SYSTEM "system" [AMOUNT n unit] [ALLOCATE method] [DISABLED]
        name = value [IN PROCESS "process"]
        DESCRIPTION "text"
    END VARIANT
    ...
END PROJECT''',
        example='MAKE PROJECT "Block options"\n'
                '    METHOD "EF v3.1"\n'
                '    VARIANT "Base" SYSTEM "Concrete block"\n'
                '    END VARIANT\n'
                '    VARIANT "Less cement" SYSTEM "Concrete block" AMOUNT 1 kg\n'
                '        cement_mass = 0.10\n'
                '    END VARIANT\nEND PROJECT',
        notes="METHOD is required. A variant is a product system with an "
              "amount (the system's own target when AMOUNT is left out), "
              "an allocation method and parameter values. A parameter "
              "value without IN PROCESS sets every copy of that parameter "
              "in the system. The project is stored in openLCA, where its "
              "own project report can be opened; CALCULATE PROJECT "
              "compares the variants from olcaBASIC. Making a project "
              "that exists changes nothing: delete it and make it again "
              "to change it.",
        statements=("ProjectStmt",)),
    Command(
        name="CALCULATE PROJECT", topic="SCENARIOS",
        usage='CALCULATE PROJECT "name"',
        summary="Calculate every enabled variant of a project and compare them",
        example='CALCULATE PROJECT "Block options"',
        notes="openLCA's IPC server has no project calculation, so each "
              "enabled variant is one ordinary calculation with the "
              "variant's system, amount, allocation and parameter values "
              "and the project's method. With an NW SET the normalised "
              "and weighted results are shown too. SAVE RESULTS writes "
              "the comparison. Every result is disposed.",
        statements=("CalculateProjectStmt",)),
    Command(
        name="SENSITIVITY", topic="SCENARIOS",
        usage='SENSITIVITY ON "system" USING "method" BY n% ... END SENSITIVITY',
        summary="Vary parameters up and down by a percentage, one at a time",
        syntax='''SENSITIVITY ON "system" USING "method" BY n% [ALLOCATE method]
    [CATEGORY "name" | CATEGORIES "name", "name"]
  VARY parameter [, parameter]
  VARY ALL IN PROCESS "name"
  VARY ALL "text"
  [FROM "parameters.csv"]
  [SAVE "results.csv"]
END SENSITIVITY''',
        example='''SENSITIVITY ON "Concrete block" USING "EF v3.1" BY 10%
  VARY cement_mass
END SENSITIVITY

SENSITIVITY ON "Production of composite part" USING "IPCC" BY 20% CATEGORY "AR6-100"
  VARY composite_part_electricity, composite_part_carbon_fibre
END SENSITIVITY

SENSITIVITY ON "Production of composite part" USING "IPCC" BY 20% CATEGORY "AR6-100"
  VARY ALL IN PROCESS "Production of composite part"
END SENSITIVITY''',
        notes="BY is required: there is no default range. So is at least "
              "one VARY line or a FROM file.\n"
              "VARY ALL IN PROCESS \"name\" varies the input parameters "
              "of that process in the system; VARY ALL \"text\" those "
              "whose names contain the text. Parameters at 0 are left out "
              "(a percentage of 0 is 0), and a NOTE names them. A bare "
              "VARY ALL is refused: a system can hold hundreds of "
              "parameters, the background's own among them, and each is "
              "two calculations.\n"
              "With CATEGORY, each category it names gets a table with one "
              "row per parameter: the result at -n% and +n%, and the "
              "change from the baseline, largest effect first, so the "
              "top row is the parameter that matters most. Without it, "
              "every category, with a pair of columns per parameter. "
              "Numbers are plain decimals (scientific notation only below "
              "0.001 or from 1,000,000 up); SAVE keeps full precision and "
              "every category.",
        statements=("SensitivityStmt",)),

    # ── CHECK ────────────────────────────────────────────────
    Command(
        name="VALIDATE", topic="CHECK",
        usage='VALIDATE "system" [WITH CALCULATION]',
        summary="Check the structure of a product system",
        example='VALIDATE "Concrete block"',
        notes="Checks the reference process, its reference product, the "
              "links and the parameters. It does not check whether the "
              "amounts are right. If a system fails, calculations on it "
              "are refused for the rest of the session until VALIDATE "
              "passes.",
        statements=("ValidateStmt",)),
    Command(
        name="AUDIT", topic="CHECK",
        usage='AUDIT [FOLDER] "folder"',
        summary="Look for structural problems in the processes of a folder",
        example='AUDIT FOLDER "00: My model"',
        statements=("AuditStmt",)),
    Command(
        name="EXTRACT", topic="CHECK",
        usage='EXTRACT [FOLDER] "folder"',
        summary="List every process and exchange in a folder, to compare with source data",
        example='EXTRACT FOLDER "00: My model"',
        statements=("ExtractStmt",)),

    # ── EPD ──────────────────────────────────────────────────
    Command(
        name="EPD", topic="EPD",
        usage='EPD "product name" ... END EPD',
        summary="Define an EPD: unit, method, folder, modules and programme",
        syntax='''EPD "product name"
  [PROGRAMME "IES" [GPI "5.1.0"]]
  [PCR "name" [VERSION "n"]]
  [DATABASE "name" [VERSION "n"]]
  DECLARED UNIT amount, unit | FUNCTIONAL UNIT amount, unit
  METHOD "EN15804+A2 (EF 3.1)" [CATEGORIES n]
  FOLDER "path"
  MODULES A1, A2, A3, C1, C2, C3, C4, D
  BIOGENIC CARBON YES|NO
  [BIOGENIC CONTENT PRODUCT n kg C [PACKAGING n kg C]]
  [BIOGENIC CONTENT PRODUCT FROM MASS n kg DRY [PACKAGING n kg C]]
  [BIOGENIC EXPORT A1|A2|A3 "co-product", n kg C]
  [CUTOFF module "item", n%]
  [GWP INDICATOR "category name"]
  [EXEMPT C AND D
     INTEGRATED "text"
     NOT IDENTIFIABLE "text"
     END OF LIFE SCENARIOS "text"
   END EXEMPT]
END EPD''',
        example='''EPD "Concrete block"
  DECLARED UNIT 1, m3
  METHOD "EN15804+A2 (EF 3.1)"
  FOLDER "00: Concrete block EPD"
  MODULES A1, A2, A3, C1, C2, C3, C4, D
  BIOGENIC CARBON NO
END EPD''',
        notes="The block is checked as it is read, and nothing is built "
              "if it is wrong.\n"
              "Modules: A1, A2 and A3 are always declared. C1 to C4 and D "
              "are declared together, or left out together with an EXEMPT "
              "C AND D block that justifies it. The exemption is refused "
              "for a product with biogenic carbon (EN 15804+A2, clause "
              "5.2). A4, A5 and B1 to B7 are options. The EPD type follows "
              "from the modules and is written into the report.\n"
              "Unit: FUNCTIONAL UNIT is only for types with options or "
              "cradle to grave.\n"
              "Method: it has to be an EN 15804+A2 method with the full "
              "indicator set (38 categories for \"EN15804+A2 (EF 3.1)\"). "
              "CATEGORIES n states another size.\n"
              "PROGRAMME adds a programme operator's rules. They are "
              "errors, with no override. PROGRAMME \"IES\" is the "
              "International EPD System; with it, DATA is required on "
              "every process and bridge, and EPD DATA QUALITY has to pass "
              "before EPD REPORT.\n"
              "CUTOFF declares what was left out of a module, as a share "
              "of mass or energy.\n"
              "BIOGENIC CARBON YES needs BIOGENIC CONTENT: the kg of "
              "biogenic carbon in the product (and the packaging) per "
              "declared unit (EN 15804+A2, 6.4.4 and 7.2.5), or FROM MASS "
              "n kg DRY, which takes the oven-dry mass of wood at 0.5 kg "
              "of carbon per kg (EN 16485, 6.3.4.2). EPD CALCULATE then "
              "checks the biogenic CO2 in the GWP-biogenic indicator: in "
              "A1 to A3 it equals the content times 44/12, taken up; over "
              "A to C it sums to zero; in D it is zero. A balance that "
              "does not close is an error and the results are not kept. "
              "Methane and other biogenic gases are left out of the "
              "balance. BIOGENIC EXPORT declares a co-product that leaves "
              "A1 to A3 with its carbon (sawdust, chips); the report lists "
              "it, and the error says so when exactly that carbon is "
              "missing. Packaging carbon is expected in A1 to A3 only "
              "when A5 is declared; otherwise its release is reported in "
              "A1 to A3 (PCR 2019:14, Annex 2). The renewable primary "
              "energy used as material (PERM) is not checked: the PCR "
              "allows three ways of declaring it (Annex 3, options A to "
              "C).\n"
              "The steps: EPD block, bridges, MODULE blocks, EPD SYSTEMS, "
              "EPD CHECK, EPD CALCULATE, EPD DATA QUALITY, EPD REPORT. NEW "
              "FROM TEMPLATE \"epd_skeleton\" AS \"my_epd.baslca\" "
              "writes a starting point.",
        statements=("EpdStmt",)),
    Command(
        name="MODULE", topic="EPD",
        usage='MODULE code ... TOTAL "name" ... END MODULE',
        summary="Build the processes of one EPD module and the process that adds them up",
        syntax='''MODULE A1
  MAKE PROCESS "name"
    ...
  END PROCESS
  [NET FLOW "flow", amount, unit [QUALITY n%]]     (module D)
  TOTAL "name" [AS "flow", amount, unit]
END MODULE''',
        example='''MODULE A1
  MAKE PROCESS "Cement supply"
    OUTPUT MAKE FLOW "Cement, supplied", 300, kg, PRODUCT
    INPUT USE PROCESS "BRIDGE | Cement | kg", 300, kg
  END PROCESS
  TOTAL "Raw material supply"
END MODULE''',
        notes="Names are given without the prefix: the process above "
              "becomes \"A1 | Cement supply\" and the total \"A1: Raw "
              "material supply\", both in the module's folder.\n"
              "Amounts are per declared unit. TOTAL takes the whole output "
              "of each process of the module, with the declared unit as "
              "its own product (or the product given after AS). A process "
              "whose output goes into another process of the same module "
              "is counted through that one.\n"
              "An input has to come from a bridge or from a process in "
              "the EPD folder. A background process used directly is an "
              "error, and so is a process that belongs to another module: "
              "its impacts would be counted in both.\n"
              "A module with nothing in it still needs its TOTAL line; "
              "its results are zero.\n"
              "NET FLOW, in MODULE D, declares what leaves the product "
              "system and its quality factor.",
        statements=("ModuleStmt",)),
    Command(
        name="EPD SYSTEMS", topic="EPD",
        usage="EPD SYSTEMS",
        summary="Create one product system per module total, one at a time",
        example="EPD SYSTEMS",
        notes="Uses LINKING PREFER_DEFAULTS. A system that already exists "
              "is reused, with a warning.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD CHECK", topic="EPD",
        usage='EPD CHECK [SKIP "reason"]',
        summary="Validate every module system and list what is missing",
        example='EPD CHECK\nEPD CHECK SKIP "Checked this morning, nothing has changed"',
        notes="Validates each product system, lists processes with no "
              "pedigree scores or no description, and applies the "
              "programme's rules to the model as built. It checks "
              "structure and declarations only.\n"
              "EPD CALCULATE is refused until this has passed. Without a "
              "PROGRAMME, EPD CHECK SKIP \"reason\" goes on without it, "
              "and the reason is written into the report. Under a "
              "PROGRAMME there is no SKIP: the EPD is checked.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD CALCULATE", topic="EPD",
        usage="EPD CALCULATE",
        summary="Calculate every module with the EPD method",
        example="EPD CALCULATE",
        notes="Shows indicator by module, with A1-A3 as the one total. "
              "Module D is never part of a total.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD DATA QUALITY", topic="EPD",
        usage='EPD DATA QUALITY [PARAMETER SET "name" | FROM "scenarios.csv"]',
        summary="Do the programme's data quality arithmetic and apply its limits",
        example="EPD DATA QUALITY",
        notes="Needs PROGRAMME in the EPD block. From the DATA lines and "
              "the results it works out: the processes above 10% of "
              "GWP-GHG in A1-A3, with their source and data category; the "
              "share of primary data; the share of each indicator that "
              "comes from proxy data; the age of the data; and the "
              "processes that give 80% of each indicator. A limit that is "
              "passed is an error (GPI 5.1.0, A.5).\n"
              "The coverage and the proxy limit run over the environmental "
              "impact indicators only: the core and additional indicators "
              "of EN 15804+A2 (Tables 3 and 4) and GWP-GHG. They are picked "
              "by the code at the end of each category name (GWP-total, "
              "ODP, AP and so on). Resource use, waste and output flow "
              "indicators are reported, not counted.\n"
              "Residual check: in every module, for every indicator, the "
              "module's own processes and its bridges have to add up to "
              "the module total (within 0.1%). A gap is an error naming "
              "the module, the indicator and the size; the usual cause is "
              "an input that does not go through a bridge.\n"
              "Ratings: every dataset in the 80% coverage has to carry "
              "RATING GEOGRAPHY, RATING TECHNOLOGY and RATING TIME (HELP "
              "RATING). EPD DATA QUALITY refuses while one is missing; EPD "
              "DQ SHEET lists what is needed.\n"
              "PARAMETER SET \"name\" runs the analysis with the values of "
              "that stored parameter set (EDIT SYSTEM ... PARAMETER SET) "
              "on the module systems that have it. FROM \"scenarios.csv\" "
              "runs it once per scenario of the file (a Parameter column, "
              "then one column per scenario). Each scenario gets the same "
              "checks. A parameter that no module holds is an error. The "
              "gate before EPD REPORT is the run without scenarios.\n"
              "The thresholds are named values in the programme profile.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD REPORT", topic="EPD",
        usage='EPD REPORT "file.csv" [LOCATION BASED]',
        summary="Write the results table and the declarations to a CSV file",
        example='EPD REPORT "results.csv"',
        notes="The header gives the product, EPD type, unit, method, "
              "database family, olcaBASIC version, date, programme, PCR and "
              "database. Then the cut-offs, the electricity used by "
              "processes under direct control (approach, energy source and "
              "climate impact per kWh), the net flows of module D, the "
              "data sources, and the indicators by module with A1-A3 "
              "added up and D on its own.\n"
              "Under a programme it is refused until EPD DATA QUALITY has "
              "passed.\n"
              "LOCATION BASED adds a second table with every electricity "
              "bridge on its LOCATION BASED PROVIDER.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD SAVE", topic="EPD",
        usage='EPD SAVE [REPLACE] [MANUFACTURER "actor"] [VERIFIER "actor"] ...',
        summary="Write the EPD into openLCA as its own EPD entity, with a stored result per module",
        syntax='''EPD SAVE [REPLACE]
    [MANUFACTURER "actor"] [VERIFIER "actor"] [OPERATOR "actor"]
    [GENERATOR "actor"] [PCR "source"] [REGISTRATION "number"] [URN "urn"]
    [VALID FROM "DD/MM/YYYY"] [VALID UNTIL "DD/MM/YYYY"]
    [DESCRIPTION "text"]''',
        example='EPD SAVE\nEPD SAVE REPLACE VERIFIER "Example Verifier" '
                'VALID FROM "12/11/2026" VALID UNTIL "11/11/2031"',
        notes="Refused until EPD REPORT has passed: what is stored is "
              "what the report declares. Each declared module is "
              "calculated once more and stored as an openLCA result "
              "called \"EPD name | module\" in the Results folder of the "
              "EPD; if a number differs from the report, the model has "
              "changed and EPD SAVE stops. Then the EPD entity is "
              "written in the EPD's folder: the product flow (the output "
              "of A3), the declared unit, and one module entry per "
              "declared module pointing at its stored result. The EPD "
              "can then be opened, exported and sent on from openLCA. "
              "The CSV report stays as it is.\n"
              "The actors and the PCR source must exist (MAKE ACTOR, MAKE "
              "SOURCE). An EPD of the same name is not written over "
              "without REPLACE. SHOW EPD, FIND EPD, MOVE EPD and DELETE "
              "EPD work on stored EPDs.\n"
              "EPD SYSTEMS also sets one analysis group per module on "
              "each module's product system, named after the module, so "
              "openLCA and RESULT ... BY GROUP show results by module.",
        statements=("EpdCommandStmt",)),
    Command(
        name="RATING", topic="EPD",
        usage='RATING GEOGRAPHY|TECHNOLOGY|TIME "level" REASON "why"',
        summary="Rate how well a dataset represents what it stands for",
        syntax='''RATING GEOGRAPHY "level" REASON "why"
RATING TECHNOLOGY "level" REASON "why"
RATING TIME "level" REASON "why"''',
        example='''EDIT PROCESS "BRIDGE | Steel | kg"
  RATING GEOGRAPHY "Fair" REASON "Global average used for a national supply"
  RATING TECHNOLOGY "Good" REASON "Same route, average plant"
  RATING TIME "Good" REASON "Valid 2018 to 2024"
END EDIT''',
        notes="A line inside BRIDGE, MAKE PROCESS or EDIT PROCESS. The "
              "levels are Very good, Good, Fair, Poor and Very poor: the "
              "scale of the two data quality schemes in EN 15804+A2, Annex "
              "E, which the International EPD System allows (GPI 5.1.0, "
              "A.5.4). A level that is not on the scale is an error. "
              "REASON is required.\n"
              "The ratings are stored on the process as tags, so they "
              "stay with the model. A rating on a bridge that several "
              "products share counts for each of them. EPD DATA QUALITY "
              "needs all three on every dataset in the 80% coverage; EPD "
              "DQ SHEET and EPD DQ TABLE write them out.",
        statements=("EditProcessStmt",)),
    Command(
        name="EPD DQ SHEET", topic="EPD",
        usage='EPD DQ SHEET "file.csv"',
        summary="Write the register of the datasets the data quality assessment has to cover",
        example='EPD DQ SHEET "dq_register.csv"',
        notes="One row per dataset that is above 10% of GWP-GHG in A1-A3 "
              "or in the 80% coverage of any impact indicator: its "
              "modules and shares, its data declaration, the background "
              "process behind a bridge (name, location, validity, "
              "technology, geography and time descriptions, data quality "
              "system), and the ratings and reasons recorded so far. It "
              "runs before EPD DATA QUALITY passes, so it shows what still "
              "needs a RATING.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD DQ TABLE", topic="EPD",
        usage='EPD DQ TABLE "file.md"',
        summary="Write the data quality assessment table for the accompanying report",
        example='EPD DQ TABLE "data_quality_assessment.md"',
        notes="A Markdown table: dataset, products, and the geographical, "
              "technical and temporal representativeness ratings with "
              "their reasons. It covers every product assessed in the "
              "session so far, so with several products in one program, "
              "run it after the last one (or after each: the file is "
              "written again with one more product).",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD SENSITIVITY", topic="EPD",
        usage='EPD SENSITIVITY BY n% ... END EPD SENSITIVITY',
        summary="Vary groups of parameters together and sum the modules",
        syntax='''EPD SENSITIVITY BY n% [SAVE "file.csv"]
  GROUP "name" VARY parameter, parameter, ...
  ...
END EPD SENSITIVITY''',
        example='''EPD SENSITIVITY BY 20% SAVE "sensitivity.csv"
  GROUP "Electricity" VARY kiln_kwh, saw_kwh
  GROUP "Transport" VARY road_tkm
END EPD SENSITIVITY''',
        notes="Needs EPD CALCULATE first: its results are the baseline. "
              "The parameters of a group move together, down and then up "
              "by the percentage, each from its own value. Only the "
              "module systems that hold a parameter of the group are "
              "calculated again; the others keep their baseline. Results "
              "are summed per indicator over A to C; module D is shown on "
              "its own and never added.\n"
              "A parameter that no module holds is an error naming it "
              "(a typing mistake does not pass as 'no effect'). A module "
              "holds the input parameters of its own processes and "
              "bridges, and the global parameters their formulas use. "
              "SAVE writes the table: indicator, unit, modules, baseline, "
              "then down and up for each group.",
        statements=("EpdSensitivityStmt",)),
    Command(
        name="EPD DOCUMENT", topic="EPD",
        usage='EPD DOCUMENT "file.docx" ... END EPD DOCUMENT',
        summary="Write the EPD itself, in the sections of the International EPD System",
        syntax='''EPD DOCUMENT "file.docx" | "file.md"
  STATEMENTS "statements.txt"
  OWNER "name"
  OWNER ADDRESS "address"
  OWNER CONTACT "e-mail or phone"
  OWNER DESCRIPTION "the organisation"
  [PRACTITIONER "who did the LCA, with contact details"]
  PRODUCT DESCRIPTION "what it is, its performance and use"
  PRODUCT IDENTIFICATION "standard, concession or other means"
  [PRODUCT CODE "UN CPC", "code", "name"]
  MANUFACTURING "the main processes"
  SITE "city, country"                       (one per site)
  [LIFESPAN "text"] [WEBSITE "address"] [RSL "text"]
  CONTENT "material", n kg [RECYCLED n%] [PRECONSUMER n%] [BIOGENIC n%]
  [PACKAGING "material", n kg]
  SVHC NONE | SVHC "name", "EC No.", "CAS No.", n%
  GEOGRAPHY module, module ... "scope"       (every declared module)
  SCENARIO module, module ... "description"  (every declared module after A3)
  OMITTED module, module ... "why"           (every module not declared)
  [MASS PER UNIT n] [AREA DENSITY n] [THICKNESS n] [DENSITY n] [LINEAR DENSITY n]
  [SOFTWARE "name and version"] [METHOD VERSION "EF 3.1"]
  [INFRASTRUCTURE "how capital goods are modelled"]
  [VERIFICATION "how"] [VERIFIER "who"] [APPROVED BY "who"] [TOOL "name"]
  [FOLLOW UP YES|NO]
  [REGISTRATION "number"] [VERSION DATE "YYYY-MM-DD"] [VALID UNTIL "YYYY-MM-DD"]
  [LICENSEE "name"] [DIAGRAM "file"] [IMAGE "file"] [LOGO "file"]
  [HISTORY "YYYY-MM-DD", "what changed"] [REFERENCE "text"]
  [ABBREVIATION "short", "meaning"] [ADDITIONAL "text"]
END EPD DOCUMENT''',
        example='''EPD DOCUMENT "epd.docx"
  STATEMENTS "ies_statements.txt"
  OWNER "Example Timber Ltd"
  OWNER ADDRESS "1 Mill Lane, Hexham, United Kingdom"
  OWNER CONTACT "epd@example.com"
  OWNER DESCRIPTION "A family sawmill."
  PRODUCT DESCRIPTION "Kiln-dried sawn softwood for construction."
  PRODUCT IDENTIFICATION "Strength class C16 to EN 338"
  MANUFACTURING "Logs are sawn, kiln-dried and planed."
  SITE "Hexham, United Kingdom"
  CONTENT "Timber", 1 kg BIOGENIC 100%
  SVHC NONE
  GEOGRAPHY A1, A2, A3, C1, C2, C3, C4, D "GB"
  SCENARIO C1, C2, C3, C4, D "Demolished by hand, 90% burnt for energy"
  OMITTED A4, A5, B1, B2, B3, B4, B5, B6, B7 "Depend on the building"
END EPD DOCUMENT''',
        notes="Writes the EPD as a Word file (.docx, which LibreOffice "
              "and Google Docs open too, and LibreOffice saves as .odt or "
              "PDF) or as Markdown (.md), in the sections and "
              "order of GPI 5.1.0, 7.4: cover page, general information, "
              "the EPD owner, the product, the content declaration, LCA "
              "information, environmental performance, version history, "
              "abbreviations and references. Needs PROGRAMME \"IES\" and "
              "is refused until EPD REPORT has passed: the document "
              "declares what the report declares.\n"
              "From the model: the product, the declared unit, the EPD "
              "type, the modules, every result to two significant digits "
              "(7.2), the data sources and the share of primary data, the "
              "data quality ratings of the datasets that give 80% of each "
              "impact indicator, cut-offs, electricity, biogenic carbon, "
              "module D's net flows and the method. From the block: what "
              "only the EPD owner knows. Anything the programme requires "
              "that is missing is refused, all of it listed at once, and "
              "nothing is written.\n"
              "Every declared module needs a GEOGRAPHY, every declared "
              "module after A3 a SCENARIO, and every module not declared "
              "a reason (OMITTED), except C and D under an EXEMPT block. "
              "With biogenic carbon, every CONTENT line gives BIOGENIC n%. "
              "A declared unit that is not a mass needs MASS PER UNIT; "
              "area, volume and length units need their density.\n"
              "The statements the programme requires word for word are "
              "not part of olcaBASIC: keep them in a text file of your "
              "own, one 'key: text' per line, with the keys cover, "
              "iso14025, operator, ownership, comparability, relative, "
              "end_of_life and primary_share, and name it with "
              "STATEMENTS. Until the statements, the registration number, "
              "the dates, the verification details, the software, the "
              "method version, the diagram, the picture and the logo are "
              "all given, the document is marked as a draft and lists "
              "what is missing. It still has to be verified before it is "
              "published.",
        statements=("EpdDocumentStmt",)),
    Command(
        name="EPD EXPORT MODEL", topic="EPD",
        usage='EPD EXPORT MODEL "file.json"',
        summary="Write the whole model of the EPD folder as JSON, for a verifier",
        example='EPD EXPORT MODEL "model.json"',
        notes="Every process in the EPD folder with every exchange field "
              "(amount, formula, unit, provider, uncertainty, cost, data "
              "quality entry), its parameters, allocation factors, "
              "documentation and tags; the flows those processes use; the "
              "global parameters the model uses; and the module systems "
              "with their parameter sets and analysis groups. It only "
              "reads. Names of background datasets the model buys from "
              "appear as providers: check the database licence before "
              "passing the file on.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD STATUS", topic="EPD",
        usage="EPD STATUS",
        summary="Show how far the active EPD has got",
        example="EPD STATUS",
        notes="Names the EPD, its unit, method and programme, then each "
              "module (its total process and whether it has a system), "
              "and which of EPD CHECK, EPD CALCULATE and the programme's "
              "steps have run.",
        statements=("EpdCommandStmt",)),
    Command(
        name="EPD CLOSE", topic="EPD",
        usage="EPD CLOSE",
        summary="End EPD mode",
        example="EPD CLOSE",
        notes="What was built stays in the database. A new EPD block "
              "starts EPD mode again.",
        statements=("EpdCommandStmt",)),
    Command(
        name="DATA PRIMARY", topic="EPD",
        aliases=("DATA SECONDARY", "DATA PROXY", "CONTROL"),
        usage='DATA PRIMARY|SECONDARY|PROXY SOURCE "type" PROVIDER "who" YEAR n',
        summary="Declare where the data of a process or bridge comes from",
        syntax='''DATA PRIMARY SOURCE "Collected" PROVIDER "EPD owner" YEAR 2025
DATA SECONDARY SOURCE "Database" PROVIDER "ecoinvent 3.11" YEAR 2024
DATA PROXY SOURCE "Database" PROVIDER "ecoinvent 3.11" YEAR 2019 REASON "why"
  [SHARE n%]
CONTROL DIRECT|NONE''',
        example='''EDIT PROCESS "A3 | Manufacturing"
  DATA PRIMARY SOURCE "Collected" PROVIDER "EPD owner" YEAR 2025
  CONTROL DIRECT
END EDIT''',
        notes="A line inside MAKE PROCESS, BRIDGE or EDIT PROCESS. "
              "SOURCE is the type of source (collected data, a database, "
              "an EPD), PROVIDER is who or what it came from, YEAR is the "
              "reference year. PROXY needs REASON. SHARE n% states the "
              "share of primary data when it is neither all nor nothing, "
              "for example for data taken from another EPD.\n"
              "CONTROL says whether the manufacturer controls the process "
              "directly. A3 is taken to be under direct control unless a "
              "process says CONTROL NONE.\n"
              "It is stored on the process as tags (epd:data=PRIMARY and "
              "so on), and the year also as the validity dates of the "
              "process documentation.\n"
              "DATA followed by values, on a line outside these blocks, is "
              "still the statement that queues values for READ INPUTS FROM "
              "DATA (HELP DATA).",
        statements=("EditProcessStmt",)),
    Command(
        name="ELECTRICITY", topic="EPD",
        usage='ELECTRICITY CONTRACT|RESIDUAL|CONSUMPTION',
        summary="Declare how the electricity of a bridge is modelled",
        syntax='''ELECTRICITY CONTRACT|RESIDUAL|CONSUMPTION
COUNTRY "code"
[REGION "grid region"]
[ENERGY SOURCE "text"]
[LOCATION BASED PROVIDER "process name or uuid"]''',
        example='''MAKE BRIDGE "Electricity", kWh
  PROVIDER "0f0f0f0f-0000-0000-0000-000000000000"
  ELECTRICITY RESIDUAL
  COUNTRY "GB"
  ENERGY SOURCE "Residual mix, United Kingdom"
END BRIDGE''',
        notes="Lines inside a BRIDGE block. CONTRACT is electricity "
              "backed by a contractual instrument, RESIDUAL the residual "
              "mix of the market, CONSUMPTION the consumption mix.\n"
              "Under PROGRAMME \"IES\": a consumption-mix bridge is "
              "refused in an A1 to A3 process under the manufacturer's "
              "direct control (GPI 5.1.0, A.7.1); for Australia, Brazil, "
              "Canada, China, India and the USA a residual or consumption "
              "mix needs REGION, the grid region (A.6.2).\n"
              "LOCATION BASED PROVIDER gives the bridge a second provider, "
              "the consumption mix, used only for the location-based "
              "results of EPD REPORT ... LOCATION BASED.",
        statements=("BridgeStmt",)),
    Command(
        name="NEW FROM TEMPLATE", topic="EPD",
        usage='NEW FROM TEMPLATE "name" AS "file.baslca"',
        summary="Copy a template program into the working folder",
        example='NEW FROM TEMPLATE "epd_skeleton" AS "my_epd.baslca"',
        notes="Templates: epd_skeleton (the EPD block and empty modules, "
              "with a comment at every decision), bridges_common (bridge "
              "patterns for electricity, road transport, water, landfill "
              "and incineration), sensitivity_epd (sensitivity on the "
              "main A1 and A3 parameters). It does not write over a file "
              "that exists.",
        statements=("NewFromTemplateStmt",)),

    # ── OUTPUT ───────────────────────────────────────────────
    Command(
        name="PRINT RESULTS", topic="OUTPUT",
        usage="PRINT RESULTS",
        summary="Show the most recent results again",
        example="PRINT RESULTS",
        statements=("PrintResultsStmt",)),
    Command(
        name="SAVE RESULTS", topic="OUTPUT",
        usage='SAVE RESULTS "file.csv"',
        summary="Write the most recent results to a CSV file",
        example='SAVE RESULTS "results.csv"',
        notes="SAVE always writes a file (SAVE RESULTS, SAVE PROGRAM, and "
              "SAVE \"file.csv\" at the end of a list or RESULT line). "
              "STORE RESULT writes into the openLCA database.",
        statements=("SaveResultsStmt",)),
    Command(
        name="EXPORT <TYPE>", topic="OUTPUT",
        usage='EXPORT <type> "name or uuid" TO "file.zip"',
        summary="Have openLCA write an entity and what it depends on as JSON-LD",
        example='EXPORT PROCESS "Concrete block" TO "concrete_block.zip"\n'
                'EXPORT SYSTEM "Concrete block" TO "system.zip"',
        notes="openLCA writes the zip file itself, on the machine openLCA "
              "runs on, with everything the entity refers to (a system "
              "brings its processes and flows). The file can be imported "
              "into another openLCA database. Works for every type but "
              "flow maps. Licensed background data is exported with the "
              "model if the model uses it: check the licence before "
              "passing a file on.",
        statements=("EntityExportStmt",)),
    Command(
        name="SAVE PROGRAM", aliases=('SAVE "file.baslca"',), topic="OUTPUT",
        usage='SAVE PROGRAM "file.baslca"',
        summary="Write the program in memory to a file",
        example='SAVE PROGRAM "my_model.baslca"',
        notes="The program in memory is what LOAD put there, plus every "
              "program that has run since. A program that stopped with an "
              "error is kept up to the error, with a REM where it stopped, "
              "because the lines before it may have changed the model. The "
              "file is the reproducible record of the work: RUN "
              "\"my_model.baslca\" repeats it, FIND, SHOW and MONTECARLO "
              "lines too (a NOTE counts them, so they can be deleted from "
              "the file). SAVE with a name ending in .baslca does the same.",
        statements=("SaveProgramStmt",)),

    # ── PROGRAMMING ──────────────────────────────────────────
    Command(
        name="PRINT", dialect=BASIC, topic="PROGRAMMING",
        usage="PRINT expression [, | ; expression] [;]",
        summary="Print text or values",
        example='PRINT "Cement:", cement_mass\nPRINT "Total: "; total; " kg"',
        notes=("A comma puts two spaces between items and a semicolon "
               "nothing, as in BBC BASIC. A semicolon at the end keeps "
               "the line open, so the next PRINT carries on along it; "
               "PRINT on its own ends the line. PRINT only prints: FIND "
               "lists things, SHOW gives the detail of one thing, and "
               "PRINT RESULTS shows the last results."),
        statements=("PrintExprStmt", "PrintStmt")),
    Command(
        name="REM", aliases=("'",), dialect=BASIC, topic="PROGRAMMING",
        usage="REM text",
        summary="A comment (an apostrophe starts one too)",
        example="REM The mix design\nLET cement_mass = 300 ' kg per m3",
        statements=("CommentStmt",)),
    Command(
        name="IF", dialect=BASIC, topic="PROGRAMMING",
        usage="IF condition THEN ... [ELSE ...] END IF",
        summary="Do something only if a condition holds",
        syntax='''IF condition THEN
  statements
[ELSE
  statements]
END IF

IF condition THEN statement [ELSE statement]''',
        example='IF cement_mass > 350 THEN\n  PRINT "High cement mix"\nEND IF',
        notes="Conditions use =, <>, <, >, <=, >=, AND, OR and NOT.",
        statements=("IfStmt",)),
    Command(
        name="FOR", dialect=BASIC, topic="PROGRAMMING",
        usage="FOR name = start TO end [STEP n] ... NEXT",
        summary="Repeat with a counter",
        example='FOR i = 1 TO 3\n  PRINT i\nNEXT i',
        statements=("ForStmt",)),
    Command(
        name="FOR EACH", dialect=BASIC, topic="PROGRAMMING",
        usage="FOR EACH name IN value, value ... NEXT",
        summary="Repeat once for each value in a list",
        example='FOR EACH method$ IN "EF v3.1", "IPCC 2021"\n  PRINT method$\nNEXT',
        statements=("ForEachStmt",)),
    Command(
        name="WHILE", dialect=BASIC, topic="PROGRAMMING",
        usage="WHILE condition ... WEND",
        summary="Repeat while a condition holds",
        example="LET n = 0\nWHILE n < 3\n  LET n = n + 1\nWEND",
        statements=("WhileStmt",)),
    Command(
        name="SUB", dialect=BASIC, topic="PROGRAMMING",
        usage="SUB name(parameters) ... END SUB",
        summary="Define a subroutine; call it by name",
        example='SUB report(title$)\n  PRINT title$\nEND SUB\nreport "Results"',
        statements=("SubDef", "SubCall")),
    Command(
        name="FUNCTION", dialect=BASIC, topic="PROGRAMMING",
        usage="FUNCTION name(parameters) ... END FUNCTION",
        summary="Define a function; it returns the variable with its own name",
        example="FUNCTION double(x)\n  LET double = x * 2\nEND FUNCTION\nPRINT double(4)",
        notes="The maths is openLCA's: the same names, meanings and "
              "order of working, so a formula can be copied between a "
              ".baslca file and openLCA either way and gives the same "
              "number. Values inside brackets are separated with ;: "
              "MIN(a; b), FUNCTION double(x; y).\n"
              "Functions: ABS, SQR (x squared), SQRT, EXP, LN, LOG and LG "
              "(base 10), INT and TRUNC (towards zero), FRAC, FLOOR, CEIL, "
              "ROUND (to a whole number, halves up), MIN, MAX, SUM, AVG, "
              "MEAN, POWER, POW, IPOWER, SIN, COS, TAN, COT, COTAN, ASIN, "
              "ACOS, ATAN (also ARCSIN, ARCCOS, ARCTAN), SINH, COSH, TANH, "
              "RANDOM(), RAND(), PI(), E().\n"
              "Operators, lowest first: OR (|, ||); XOR; AND (&, &&); "
              "= == <> != < <= > >=; + -; * / DIV MOD; ^ (left to right, "
              "so 2 ^ 3 ^ 2 is 64); a sign (so -2 ^ 2 is 4). Also "
              "NOT(...), AND(a; b; ...), OR(...), TRUE(), FALSE(). Inside "
              "a function's brackets, write AND and OR as & and |, and NOT "
              "with its condition in brackets, as openLCA reads them; the "
              "words AND, OR and NOT work in IF ... THEN and WHILE.\n"
              "IF(condition; a; b) (also IFF, IIF) is a if the condition "
              "holds, else b, and is openLCA's if(), so openLCA decides (a "
              "switch a scenario can flip). In the program a comparison is "
              "1 or 0; in a formula only the condition of IF can hold one, "
              "because openLCA does not take true or false as a number.\n"
              "Names ignore case, as in openLCA: Mass and mass are one "
              "variable. MOD, DIV and XOR cannot be names.\n"
              "olcaBASIC's own functions, for the program only (openLCA "
              "has none of them): SGN, LEN, VAL, STR$, TRIM$, UCASE$, "
              "LCASE$, LEFT$, RIGHT$, MID$, INSTR, RESULT.\n"
              "RESULT(\"category\") is the amount of an impact category "
              "in the last CALCULATE, or in the scenario of the last RUN "
              "SCENARIOS when it ran one. RESULT(\"category\"; name) "
              "reads the result kept with CALCULATE ... AS name, or the "
              "scenario of that name. It goes into a LET variable, not "
              "into a PARAMETER.\n"
              "A PARAMETER inside a PROCESS block is a parameter of that "
              "process; one that uses another parameter keeps its "
              "formula. Loops stop after 1,000,000 passes.",
        statements=("FunctionDef",)),
    Command(
        name="DATA", dialect=BASIC, topic="PROGRAMMING",
        usage='DATA "name", amount, "unit"',
        summary="Queue values for READ INPUTS FROM DATA inside a PROCESS block",
        example='DATA "BRIDGE | Cement | kg", 300, "kg"\n'
                'MAKE PROCESS "Concrete block"\n'
                '  OUTPUT MAKE FLOW "Concrete block", 1, m3, PRODUCT\n'
                '  READ INPUTS FROM DATA\nEND PROCESS',
        statements=("DataStmt",)),
    Command(
        name="INPUT", dialect=BASIC, topic="PROGRAMMING",
        usage='INPUT "prompt", name [FROM LIST] [DEFAULT value]',
        summary="Ask for a value at the terminal",
        example='INPUT "Cement mass in kg?", cement_mass DEFAULT 300\n'
                'FIND PROCESS "" TOP 5\n'
                'INPUT "Pick a process (number)", choice FROM LIST DEFAULT 1\n'
                'MAKE SYSTEM choice',
        notes="At the terminal it asks, at the > prompt, in a program "
              "started with RUN, and in one started with python -m "
              "olcabasic run; Enter takes the DEFAULT. A Session, the MCP, "
              "a scheduled job or python -m olcabasic run --unattended "
              "has nobody to ask: it takes the DEFAULT and a NOTE says so, "
              "and without a DEFAULT it stops with an error. A program "
              "that runs unattended never waits.\n"
              "FROM LIST picks from the last numbered list (FIND PROCESS, "
              "FIND SYSTEM, FIND METHOD and the other FINDs): the answer is a "
              "number on the list or a name on it, and the variable gets "
              "the item's name (its UUID if the list holds the name "
              "twice), ready for MAKE SYSTEM, CALCULATE or USING. At the "
              "terminal a wrong answer is asked again, with the names "
              "close to it.",
        statements=("InputStmt",)),
    Command(
        name="INCLUDE", dialect=BASIC, topic="PROGRAMMING",
        usage='INCLUDE "file.baslca"',
        summary="Insert another program file at this point",
        example='INCLUDE "bridges.baslca"',
        statements=("IncludeStmt",)),
    Command(
        name="RUN", dialect=BASIC, topic="PROGRAMMING",
        usage='RUN ["file.baslca"]',
        summary="Run a program file, or on its own the program in memory",
        example='RUN "model.baslca"\nLOAD "model.baslca"\nRUN',
        notes="There is no GOTO and there are no line numbers.",
        statements=("RunFileStmt", "RunMemoryStmt")),
    Command(
        name="LOAD", dialect=BASIC, topic="PROGRAMMING",
        usage='LOAD "file.baslca"',
        summary="Put a program in memory without running it",
        example='LOAD "model.baslca"\nLIST\nRUN',
        notes="As on a BBC Micro: LOAD replaces the program in memory, "
              "LIST shows it, RUN runs it and SAVE writes it out. A file "
              "that does not parse is refused and memory is left as it "
              "was.",
        statements=("LoadStmt",)),
    Command(
        name="LIST", dialect=BASIC, topic="PROGRAMMING",
        usage="LIST",
        summary="Show the program in memory",
        example="LIST",
        notes="Lines are numbered for reference only; olcaBASIC programs "
              "have no line numbers.",
        statements=("ListStmt",)),

    # ── SESSION ──────────────────────────────────────────────
    Command(
        name="HELP", topic="SESSION",
        usage="HELP [topic or command]",
        summary="Show the command list, a topic, or one command",
        example="HELP\nHELP NAVIGATION\nHELP MAKE PROCESS",
        statements=("HelpStmt",)),
    Command(
        name="REFRESH", topic="SESSION",
        usage="REFRESH",
        summary="Read the lists of processes and flows from openLCA again",
        example="REFRESH",
        notes="Use it after changing the database in openLCA itself.",
        statements=("RefreshStmt",)),
    Command(
        name="CLEAR", topic="SESSION",
        usage="CLEAR",
        summary="Clear the terminal screen",
        example="CLEAR",
        statements=("ClearStmt",)),
    Command(
        name="SHUTDOWN SERVER", topic="SESSION",
        usage="SHUTDOWN SERVER CONFIRM",
        summary="Stop openLCA's IPC server (terminal only)",
        example="SHUTDOWN SERVER CONFIRM",
        notes="Closes every open result, then stops the IPC server and "
              "closes its database. Nothing can reach openLCA afterwards "
              "until the server is started again by hand. Refused without "
              "CONFIRM, and with it a person at the terminal has to "
              "answer YES: it cannot be done through a Session or the "
              "MCP.",
        statements=("ShutdownStmt",)),
    Command(
        name="EXIT", aliases=("QUIT",), topic="SESSION",
        usage="EXIT",
        summary="Leave olcaBASIC",
        example="EXIT",
        statements=("ExitStmt",)),
]


# ── lookups ──────────────────────────────────────────────────

# ── which IPC methods each command uses ──────────────────────
#
# Command name -> the methods of openLCA's IPC server it calls. The
# authoritative method list is olcabasic.engine.ipc_methods.IPC_METHODS;
# a test fails if any method there is used by no command here.
_READ = ("data/get", "data/get/descriptors")

IPC_USE: Dict[str, Tuple[str, ...]] = {
    "CAT": ("data/get/descriptors",),
    "DIR": ("data/get/descriptors",),
    "FIND PROCESS": ("data/get/descriptors",),
    "FIND FLOW": ("data/get/descriptors",),
    "FIND SYSTEM": ("data/get/descriptors",),
    "FIND METHOD": ("data/get/descriptors",),
    "FIND UNIT": ("data/get/all",),
    "SHOW PROCESS": _READ + ("data/get/descriptor",),
    "SHOW FLOW": _READ + ("data/get/providers",),
    "SHOW SYSTEM": _READ + ("data/get/parameters",),
    "DATABASE INFO": ("data/get/descriptors",),
    "MAKE PROCESS": _READ + ("data/put", "data/get/providers"),
    "MAKE FLOW": _READ + ("data/put",),
    "MAKE BRIDGE": _READ + ("data/put",),
    "MAKE SYSTEM": _READ + ("data/create/system", "data/put"),
    "LINK": _READ + ("data/put",),
    "MOVE": _READ + ("data/put",),
    "COPY": _READ + ("data/put",),
    "RENAME": _READ + ("data/put",),
    "IMPORT": ("data/get", "data/put"),
    "DELETE": _READ + ("data/delete", "data/get/usage", "data/get/all"),
    "EPD DQ SHEET": _READ + ("result/calculate", "result/dispose"),
    "EPD DQ TABLE": _READ + ("result/calculate", "result/dispose"),
    "EPD DOCUMENT": _READ + ("result/calculate", "result/dispose"),
    "EPD SENSITIVITY": _READ + ("data/get/parameters", "result/calculate",
                                "result/state", "result/total-impacts",
                                "result/dispose"),
    "EPD EXPORT MODEL": _READ + ("data/get/all",),
    "EPD SAVE": _READ + ("data/put", "result/calculate", "result/state",
                         "result/total-impacts", "result/total-flows",
                         "result/demand", "result/dispose"),
    "FIND <TYPE>": ("data/get/descriptors",),
    "SHOW <TYPE>": _READ + ("data/get/usage", "data/get/all"),
    "MAKE ACTOR": _READ + ("data/put",),
    "MAKE SOURCE": _READ + ("data/put", "data/put/source-file"),
    "MAKE CURRENCY": _READ + ("data/put", "data/get/all"),
    "MAKE LOCATION": _READ + ("data/put",),
    "MAKE UNIT GROUP": _READ + ("data/put",),
    "MAKE FLOW PROPERTY": _READ + ("data/put",),
    "MAKE SOCIAL INDICATOR": _READ + ("data/put",),
    "MAKE DQ SYSTEM": _READ + ("data/put",),
    "EDIT <TYPE>": _READ + ("data/put",),
    "MAKE METHOD": _READ + ("data/put",),
    "EDIT METHOD": _READ + ("data/put", "data/delete", "data/get/all"),
    "MAKE PROJECT": _READ + ("data/put", "data/get/parameters"),
    "CALCULATE PROJECT": ("data/get", "result/calculate", "result/state",
                          "result/total-impacts", "result/dispose"),
    "STORE RESULT": ("data/put", "result/total-impacts",
                       "result/total-flows", "result/demand"),
    "EXPORT <TYPE>": ("data/get/descriptors", "export/json-ld"),
    "SHUTDOWN SERVER": ("result/dispose", "runtime/shutdown"),
    "EDIT PROCESS": _READ + ("data/put",),
    "EDIT FLOW": _READ + ("data/put",),
    "EDIT SYSTEM": _READ + ("data/get/parameters", "data/put"),
    "PARAMETERISE PROCESS": _READ + ("data/put",),
    "PARAMETER": ("data/put",),
    "UPDATE PARAMETER": ("data/get/all", "data/put"),
    "CALCULATE": ("result/calculate", "result/state", "result/demand",
                  "result/total-impacts", "result/dispose"),
    "CLOSE RESULT": ("result/dispose",),
    "RESULT IMPACTS": ("result/total-impacts",
                       "result/total-impact-value-of",
                       "result/grouped-impact-results-of",
                       "result/tag-results-of-impact"),
    "RESULT CATEGORIES": ("result/impact-categories",),
    "RESULT PROCESSES": ("result/tech-flows",),
    "RESULT DEMAND": ("result/demand",),
    "RESULT FLOWS": ("result/total-flows", "result/envi-flows",
                     "result/total-flow-value-of",
                     "result/total-interventions-of",
                     "result/total-intervention-of",
                     "result/direct-interventions-of",
                     "result/direct-intervention-of",
                     "result/grouped-flow-results-of",
                     "result/tag-results-of-flow"),
    "RESULT FLOW": ("result/flow-contributions-of",),
    "RESULT CONTRIBUTION": ("result/impact-contributions-of",
                            "result/total-impacts-of",
                            "result/total-impact-of",
                            "result/direct-impacts-of",
                            "result/direct-impact-of",
                            "result/flow-impacts-of",
                            "result/flow-impact-of"),
    "RESULT FACTORS": ("result/impact-factors-of",
                       "result/impact-factor-of"),
    "RESULT INTENSITY": ("result/impact-intensities-of",
                         "result/impact-intensity-of",
                         "result/flow-intensities-of",
                         "result/flow-intensity-of"),
    "RESULT SCALING": ("result/scaling-factors",
                       "result/scaled-tech-flows-of",
                       "result/unscaled-tech-flows-of"),
    "RESULT TOTALITY": ("result/totality-factors",
                        "result/totality-factor-of"),
    "RESULT REQUIREMENTS": ("result/total-requirements",
                            "result/total-requirements-of"),
    "RESULT TREE": ("result/upstream-impacts-of",
                    "result/upstream-interventions-of",
                    "result/upstream-costs-of"),
    "RESULT COSTS": ("result/total-costs", "result/total-costs-of",
                     "result/direct-costs-of", "result/cost-intensities-of",
                     "result/cost-contributions",
                     "result/grouped-cost-results",
                     "result/tag-results-of-costs",
                     "result/upstream-costs-of"),
    "RESULT NORMALISED": ("result/total-impacts/normalized",),
    "RESULT WEIGHTED": ("result/total-impacts/weighted",),
    "RESULT SANKEY": ("result/sankey",),
    "MONTECARLO": ("result/simulate", "result/simulate/next",
                   "result/total-impacts", "result/dispose"),
    "RUN SCENARIOS": ("data/get/parameters", "result/calculate",
                      "result/total-impacts", "result/dispose"),
    "SENSITIVITY": ("data/get/parameters", "result/calculate",
                    "result/total-impacts", "result/dispose"),
    "VALIDATE": _READ,
    "AUDIT": _READ,
    "EXTRACT": _READ,
}


_TYPE_WORDS = (
    "PROPERTY", "FLOW PROPERTY", "UNITS", "UNIT GROUP", "PARAMETER",
    "METHOD", "CATEGORY", "IMPACT CATEGORY", "LOCATION", "DQ SYSTEM",
    "ACTOR", "SOURCE", "CURRENCY", "SOCIAL INDICATOR", "PROJECT", "RESULT",
    "STORED RESULT", "EPD", "FLOW MAP", "PROCESS", "FLOW", "SYSTEM",
    "TYPE", "<TYPE>")


def _norm(text: str) -> str:
    return " ".join(text.upper().split())


def find(name: str) -> Optional[Command]:
    """The entry for a command word or one of its aliases."""
    key = _norm(name)
    for c in COMMANDS:
        if _norm(c.name) == key or key in (_norm(a) for a in c.aliases):
            return c
    # HELP FIND ACTOR, HELP SHOW DQ SYSTEM: the entry for any type
    first, _, rest = key.partition(" ")
    if rest in _TYPE_WORDS:
        generic = f"{first} <TYPE>"
        for c in COMMANDS:
            if c.name == generic:
                return c
        if first in ("DELETE", "MOVE"):
            return find(first)
    return None


def find_all(name: str) -> List[Command]:
    """Entries a word could mean: 'FIND' gives every FIND command."""
    exact = find(name)
    if exact:
        return [exact]
    key = _norm(name)
    return [c for c in COMMANDS
            if _norm(c.name).startswith(key + " ")
            or any(_norm(a).startswith(key + " ") for a in c.aliases)]


def topic_of(name: str) -> Optional[str]:
    key = _norm(name)
    key = TOPIC_ALIASES.get(key, key)
    return key if key in TOPICS else None


def by_topic(topic: str) -> List[Command]:
    return [c for c in COMMANDS if c.topic == topic]


# Statements left out of HELP and the README on purpose: Below, which
# prints 280.
UNLISTED = {"BelowStmt"}


def documented_statements() -> set:
    """Names of every AST statement class that has an entry (or is
    left out on purpose)."""
    return {s for c in COMMANDS for s in c.statements} | UNLISTED


# ── renderers ────────────────────────────────────────────────

def _indent(text: str, by: str = "    ") -> str:
    return "\n".join(by + line if line else line for line in text.split("\n"))


def _summary_line(c: Command) -> List[str]:
    """'    CAT / LS      summary', wrapped if the words are long."""
    if len(c.heading) <= 28:
        return [f"    {c.heading:<28}  {c.summary}"]
    return [f"    {c.heading}", f"    {'':<28}  {c.summary}"]


def render_help() -> str:
    """HELP: every command with its one-line summary, by topic."""
    out = ["", "  olcaBASIC commands"]
    for topic, title in TOPICS.items():
        commands = by_topic(topic)
        if not commands:
            continue
        out.append("")
        out.append(f"  {topic}: {title}")
        for c in commands:
            out.extend(_summary_line(c))
    out.append("")
    out.append("  HELP <topic> shows syntax and examples: "
               + ", ".join(TOPICS))
    out.append("  HELP <command> shows one command, for example HELP MAKE PROCESS")
    out.append("  HELP RULES lists the rules olcaBASIC enforces; a refusal "
               "names its rule.")
    out.append("  Navigation works in two dialects: Acorn (CAT, DIR, UP) "
               "and Linux (LS, CD, CD ..).")
    out.append("")
    return "\n".join(out)


def render_command(c: Command) -> str:
    """HELP <command>."""
    out = ["", f"  {c.heading}", f"    {c.summary}."]
    if c.aliases:
        if c.alias_dialect and c.alias_dialect != c.dialect:
            out.append(f"    {c.name} is the {c.dialect} form; "
                       f"{', '.join(c.aliases)} the {c.alias_dialect} form. "
                       f"They do the same thing.")
        else:
            out.append(f"    Also written: {', '.join(c.aliases)}")
    out.append("")
    out.append("  Syntax:")
    out.append(_indent(c.full_syntax))
    out.append("")
    out.append("  Example:")
    out.append(_indent(c.example))
    if c.notes:
        out.append("")
        for para in c.notes.split("\n"):
            out.append(f"  {para}")
    out.append("")
    return "\n".join(out)


def render_topic(topic: str) -> str:
    """HELP <topic>: syntax and an example for each command."""
    out = ["", f"  {topic}: {TOPICS[topic]}"]
    for c in by_topic(topic):
        out.append("")
        out.append(f"  {c.heading}")
        out.append(f"    {c.summary}.")
        out.append(_indent(c.full_syntax, "      "))
    out.append("")
    out.append("  HELP <command> shows an example and notes for one command.")
    out.append("")
    return "\n".join(out)


def render(query: str = "") -> str:
    """What HELP prints for a query: nothing, a topic, or a command."""
    query = (query or "").strip().strip('"')
    if not query:
        return render_help()
    words = _norm(query).split()
    if words and words[0] in ("RULES", "RULE"):
        from . import rules
        if len(words) == 1:
            return "\n" + rules.help_text() + "\n"
        try:
            return "\n" + rules.help_text(words[1].strip('"')) + "\n"
        except KeyError:
            return (f"\n  There is no rule {words[1]}. HELP RULES lists "
                    f"them.\n")
    topic = topic_of(query)
    exact = find(query)
    if exact and not topic:
        return render_command(exact)
    if topic:
        text = render_topic(topic)
        if exact:
            text = render_command(exact).rstrip("\n") + "\n" + text
        return text
    if _norm(query) == "NEW":
        return ("\n  NEW is the old word for MAKE FLOW inside a PROCESS block "
                "(INPUT NEW, OUTPUT NEW).\n  It still works but is "
                "deprecated. See HELP MAKE PROCESS.\n  NEW FROM TEMPLATE "
                "copies a template program: HELP NEW FROM TEMPLATE.\n")
    matches = find_all(query)
    if len(matches) == 1:
        return render_command(matches[0])
    if matches:
        out = ["", f"  {_norm(query)} has several forms:"]
        for c in matches:
            out.extend(_summary_line(c))
        out.append("")
        out.append("  HELP <one of these> shows its syntax and an example.")
        out.append("")
        return "\n".join(out)
    shown = query if len(query) <= 80 else query[:77] + "..."
    return (f"\n  No help for: {shown}\n  Type HELP for the command list. "
            f"Topics: {', '.join(TOPICS)}\n")


RULES = """\
olcaBASIC is a BASIC-style language that drives openLCA. One statement per
line. Names go in "double quotes". Blocks end with END <word>. No GOTO, no
line numbers. Comments start with REM or '.
- Every calculation needs USING "method" (the full method name).
- A name that could mean several processes is an error: add LOCATION "code"
  or PROVIDER "uuid". FIND PROCESS shows the candidates.
- A program stops at its first error. Each error gives the line and a hint.
- DELETE needs CONFIRM DELETE ON earlier in the program.
- Variables persist between runs in the same session. PARAMETER name =
  value makes an openLCA parameter; LET is a program variable and never
  writes to openLCA.
- Maths is openLCA's: same function names, meanings and order of working
  (SQR squares, LOG is base 10, INT cuts towards zero, -2 ^ 2 is 4).
  Inside brackets, values are separated with ; (MIN(a; b)) and AND, OR,
  NOT are written &, |, NOT(...). IF(condition; a; b) is openLCA's if(),
  the formula switch. Names ignore case. HELP FUNCTION lists the rest.
- Every background process goes through a bridge: MAKE BRIDGE "short name", unit
  with PROVIDER "process" LOCATION "code", then INPUT USE PROCESS
  "BRIDGE | short name | unit". Naming a background process straight in a
  process is an error.
- MAKE is idempotent: an identical block run again changes nothing. A MAKE
  PROCESS block that differs from the stored process is an error listing
  the differences: use EDIT PROCESS, or DELETE PROCESS and run it again.
- After EDIT PROCESS, LINK, MOVE or PARAMETERISE, the product systems that
  hold the process are out of date: DELETE SYSTEM, MAKE SYSTEM, VALIDATE.
- A product system that fails VALIDATE cannot be calculated until it passes.
- OUTPUT and INPUT never create a flow by themselves: write MAKE FLOW. A new
  emission needs a characterisation factor in the method, or IGNORE FACTORS.
- MONTECARLO needs UNCERTAINTY somewhere; ALLOCATE PHYSICAL|ECONOMIC needs
  ALLOCATION factors on every process with several products.
- RESULT reads more from the result CALCULATE left open (HELP RESULT).
- Defaults that were applied are stated in the output (NOTE: default used).
- SAVE PROGRAM "file.baslca" writes out what has run, as the record of the work.
"""


# The commands whose one-line usage the overview spells out. Every
# other command is named, and olcabasic_help gives its syntax.
OVERVIEW_USAGE = (
    "FIND PROCESS", "SHOW PROCESS", "MAKE FLOW", "MAKE BRIDGE",
    "MAKE PROCESS", "MAKE SYSTEM", "VALIDATE", "CALCULATE", "RESULT CONTRIBUTION",
    "RUN SCENARIOS", "EPD", "SAVE RESULTS",
)


def overview_names(commands: List[Command]) -> str:
    """The names of some commands on one line. Commands that share a
    first word are folded: FIND PROCESS|FLOW|SYSTEM."""
    groups: Dict[str, List[str]] = {}
    for c in commands:
        first, _, rest = c.name.partition(" ")
        # a one-word command shows its one-word aliases: CAT/LS
        if not rest:
            first = "/".join([first] + [a for a in c.aliases
                                        if " " not in a])
        groups.setdefault(first, []).append(rest)
    parts = []
    for first, rests in groups.items():
        named = [r for r in rests if r]
        text = first
        if named:
            text += " " + "|".join(named)
            if len(named) < len(rests):       # the bare word is one too
                text = first + ", " + text
        parts.append(text)
    return "; ".join(parts)


def render_overview() -> str:
    """A compact reference for an assistant: the rules of the language,
    the usage of the commands most programs need, and the name of every
    command by topic. Kept under 2,000 tokens (tested)."""
    out = [RULES.rstrip(), "", "The commands most programs use:"]
    for name in OVERVIEW_USAGE:
        out.append(f"  {find(name).usage}")
    out.append("")
    out.append("Every command, by topic (A B|C means A B and A C; <TYPE> "
               "is any entity type):")
    for topic in TOPICS:
        commands = by_topic(topic)
        if commands:
            out.append(f"{topic}: {overview_names(commands)}")
    out.append("")
    out.append("A refusal names its rule (RULE BR-01): olcabasic_help "
               "with \"rules\" lists them.")
    out.append("Detail: olcabasic_help with a topic ("
               + ", ".join(t.lower() for t in TOPICS)
               + ") or a command name gives syntax, an example and notes.")
    return "\n".join(out)


def render_markdown() -> str:
    """The command reference section of the README."""
    out = ["Every command, by topic. `HELP`, `HELP <topic>` and "
           "`HELP <command>` show the same reference inside olcaBASIC.", ""]
    for topic, title in TOPICS.items():
        commands = by_topic(topic)
        if not commands:
            continue
        name = "EPD" if topic == "EPD" else topic.capitalize()
        # lower-case the first letter only of an ordinary word, so that
        # BASIC, PARAMETER and openLCA keep their spelling
        if title[:1].isupper() and title[1:2].islower():
            title = title[0].lower() + title[1:]
        out.append(f"### {name}: {title}")
        out.append("")
        out.append("| Command | Dialect | What it does |")
        out.append("|---|---|---|")
        for c in commands:
            words = " / ".join(f"`{w}`" for w in (c.name,) + c.aliases)
            dialect = c.dialect
            if c.aliases and c.alias_dialect and c.alias_dialect != c.dialect:
                dialect = f"{c.dialect} / {c.alias_dialect}"
            out.append(f"| {words} | {dialect} | {c.summary} |")
        out.append("")
        out.append("```basic")
        blocks = []
        for c in commands:
            blocks.append(c.full_syntax)
        out.append("\n".join(blocks))
        out.append("```")
        out.append("")
    from . import rules
    out.append("### Rules: what olcaBASIC refuses")
    out.append("")
    out.append("A program that would build or calculate a wrong model, or "
               "harm the database, is refused with an error on the line, a "
               "hint and the rule's ID. `HELP RULES` lists them and "
               "`HELP RULE \"BR-01\"` shows one. Clause numbers are given "
               "only once checked against the standard's text.")
    out.append("")
    out.append(rules.markdown_table())
    out.append("")
    return "\n".join(out).rstrip() + "\n"


README_BEGIN = "<!-- BEGIN COMMAND REFERENCE (generated by olcabasic.registry; do not edit by hand) -->"
README_END = "<!-- END COMMAND REFERENCE -->"


def update_readme(text: str) -> str:
    """README text with the generated reference between the markers."""
    start = text.index(README_BEGIN) + len(README_BEGIN)
    end = text.index(README_END)
    return text[:start] + "\n\n" + render_markdown() + "\n" + text[end:]


def _main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        description="Print the olcaBASIC command reference, or write it "
                    "into a README between the reference markers.")
    parser.add_argument("--readme", help="README file to update in place")
    parser.add_argument("--overview", action="store_true",
                        help="print the compact overview")
    args = parser.parse_args(argv)
    if args.readme:
        with open(args.readme, "r", encoding="utf-8") as f:
            text = f.read()
        with open(args.readme, "w", encoding="utf-8", newline="\n") as f:
            f.write(update_readme(text))
        print(f"Updated the command reference in {args.readme}")
    elif args.overview:
        print(render_overview())
    else:
        print(render_help())
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
