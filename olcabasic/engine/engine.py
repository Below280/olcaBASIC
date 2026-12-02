"""
The olcaBASIC engine: everything that talks to openLCA.

Wraps olca_ipc calls using the same patterns as the tested
Below280 scenario and sensitivity scripts. All calculations
target ProductSystem objects (never bare Processes), and every
result is disposed: straight away by the one-shot calculations, and by
close_result() or close_all_results() for results opened with
open_result().

This was b280_olca_mcp.functions.LCAFunctions up to B280-olca-MCP
v1.16.0. It moved here in olcaBASIC 0.4.0 so that olcaBASIC no longer
depends on the MCP server. Behaviour and return shapes are unchanged.

The class is put together from one module per kind of work:

    core.py       connection, cache, name resolution, family and units
    explore.py    searching, listing, inspecting
    build.py      flows, bridges, processes, systems, edits, deletions
    audit.py      extract, audit, validate
    calculate.py  impacts, contributions, inventory, Monte Carlo, tree
    analysis.py   scenarios and sensitivity
    resolve.py    name resolution for the language (strict look-ups)
    results.py    results that stay open, and every query on one
    fields.py     uncertainty, costs, allocation, documentation, social
                  aspects, parameter sets, analysis groups
    entities.py   every entity type: find, show, move, delete; actors,
                  sources, currencies, locations, unit groups, flow
                  properties, social indicators, data quality systems,
                  impact methods, projects, stored results
    compare.py    a PROCESS block against the stored process
    soundness.py  stale systems, flows without factors, uncertainty
                  and allocation factors in the foreground
    model.py      whole-model reads for the EPD toolkit: parameters in
                  use, an indicator split by flow, the model written out
"""

import logging

from .analysis import AnalysisMixin
from .audit import AuditMixin
from .build import BuildMixin
from .calculate import CalculateMixin
from .compare import CompareMixin
from .core import CoreMixin
from .copying import CopyingMixin
from .entities import EntitiesMixin
from .explore import ExploreMixin
from .fields import FieldsMixin
from .model import ModelMixin
from .resolve import ResolveMixin
from .results import ResultsMixin
from .soundness import SoundnessMixin

logger = logging.getLogger(__name__)


class Engine(CoreMixin, ExploreMixin, BuildMixin, AuditMixin, CalculateMixin,
             AnalysisMixin, ResolveMixin, ResultsMixin, FieldsMixin,
             EntitiesMixin, CopyingMixin, ModelMixin, CompareMixin,
             SoundnessMixin):
    """One connection's worth of openLCA operations.

    Methods return plain dictionaries. A failure is reported as
    {"error": "..."} and never raised, so callers can show the message.
    The public methods are listed in docs/ENGINE.md; names starting with
    an underscore are internal to the engine package.
    """


# The name this class had in b280_olca_mcp.functions up to v1.16.0.
LCAFunctions = Engine
