"""
Live run of the course's rebuild scripts on 0.5.0 (report of 02/12/2026).

1. A process with one flow twice (PMMA production: electricity for
   polymerisation and for extrusion) was refused as changed when the
   database held the two exchanges in the other order.
2. The database's global parameter was 'factory_impact_per_part ', with a
   space at the end; the program's factory_impact_per_part did not match
   it, and a second global of that name was made.
"""

import olca_schema as o
import pytest

from olcabasic import Session
from test_interpreter_lca import B_ELEC, BRIDGES, SETUP, process

PMMA = SETUP + BRIDGES + f'''MAKE PROCESS "PMMA production"
  OUTPUT MAKE FLOW "PMMA", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_ELEC}", 3, kWh COMMENT "polymerisation"
  INPUT USE PROCESS "{B_ELEC}", 1, kWh COMMENT "extrusion"
END PROCESS'''


@pytest.fixture
def s(client):
    return Session(client=client)


def test_a_flow_twice_in_another_order_is_unchanged(s, client):
    assert s.run(PMMA).ok
    p = process(client, "PMMA production")
    p.exchanges = list(reversed(p.exchanges))       # openLCA's order
    client.put(p)
    r = s.run(PMMA)
    assert r.ok, r.errors
    assert "PMMA production (nothing changed)" in r.text


def test_a_real_change_to_one_of_them_is_still_found(s, client):
    assert s.run(PMMA).ok
    p = process(client, "PMMA production")
    p.exchanges = list(reversed(p.exchanges))
    client.put(p)
    r = s.run(PMMA.replace('1, kWh COMMENT "extrusion"',
                           '2, kWh COMMENT "extrusion"'))
    assert not r.ok
    text = r.errors[0]["message"] + " " + r.errors[0].get("hint", "")
    assert "amount is 1 in the database and 2 in the block" in text
    assert "comment" not in text


def _global(client, name, **kw):
    client.put(o.Parameter(id=name.strip() + "-id", name=name,
                           parameter_scope=o.ParameterScope.GLOBAL_SCOPE,
                           **kw))


def _globals(client):
    return [q for q in client.store["Parameter"].values()
            if q.parameter_scope == o.ParameterScope.GLOBAL_SCOPE]


def test_a_global_spelt_with_a_space_is_the_same_parameter(s, client):
    _global(client, "per_part ", value=1.0, is_input_parameter=True)
    r = s.run(SETUP + BRIDGES + f'''PARAMETER per_part = 0.5
MAKE PROCESS "Share"
  OUTPUT MAKE FLOW "Share", 1, kg, PRODUCT
  INPUT USE PROCESS "{B_ELEC}", per_part, kWh
END PROCESS''')
    assert r.ok, r.errors
    assert [(q.id, q.name, q.value) for q in _globals(client)] == \
        [("per_part-id", "per_part", 0.5)]
    assert "'per_part ' is now spelt 'per_part'" in r.text


def test_two_globals_of_one_name_are_refused(s, client):
    _global(client, "per_part", value=1.0, is_input_parameter=True)
    _global(client, "Per_part ", value=2.0, is_input_parameter=True)
    r = s.run("UPDATE PARAMETER per_part = 3")
    assert not r.ok
    assert "2 global parameters called per_part" in r.errors[0]["message"]
