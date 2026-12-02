"""
Live test: bridges to USEEIO processes, measured in USD (bug report of
25/11/2026). Runs on a database that holds USEEIO v2.0 (FLCAC with the
USEEIO library); skipped on others.
"""

import olca_schema as o
import pytest

pytestmark = pytest.mark.live

FOLDER = "00: olcaBASIC live currency"
PROVIDERS = {
    "buildings": "Manufacturing buildings",
    "minerals": "Sand, gravel, clay, phosphate, other nonmetallic minerals",
}


def _has(client, name):
    return any(d.name == name for d in client.get_descriptors(o.Process))


@pytest.mark.parametrize("key, amount", [("buildings", 6300000),
                                         ("minerals", 0.185)])
def test_a_useeio_bridge_in_usd_builds_and_calculates(runner, key, amount):
    s = runner.session
    provider = PROVIDERS[key]
    if not _has(s.client, provider):
        pytest.skip(f"no '{provider}' in this database (USEEIO)")
    bridge = f"BRIDGE | live {key} | USD"
    product = f"olcaBASIC live currency {key}"
    method = next((m.name for m in s.client.get_descriptors(o.ImpactMethod)
                   if "IPCC" in m.name or "TRACI" in m.name), None)
    if method is None:
        pytest.skip("no IPCC or TRACI method in this database")
    try:
        r = s.run(f'SET PROCESS FOLDER "{FOLDER}"\nSET FLOW FOLDER "{FOLDER}"\n'
                  f'MAKE BRIDGE "live {key}", USD\n  PROVIDER "{provider}" '
                  f'LOCATION "US"\nEND BRIDGE\n'
                  f'MAKE PROCESS "{product}"\n  OUTPUT MAKE FLOW "{product}", '
                  f'1, Item(s), PRODUCT\n  INPUT USE PROCESS "{bridge}", '
                  f'{amount}, USD\nEND PROCESS\nMAKE SYSTEM "{product}"\n'
                  f'CALCULATE "{product}" USING "{method}"')
        assert r.ok, r.errors
        totals = [d for d in (r.data or []) if d.get("command") == "CALCULATE"]
        values = [abs(i.get("amount") or 0)
                  for d in totals for i in (d.get("result") or {}).get(
                      "impacts", [])]
        assert values and max(values) > 0, r.text[-2000:]
    finally:
        s.run(f'CONFIRM DELETE ON\nDELETE SYSTEM "{product}"\n'
              f'DELETE PROCESS "{product}"\nDELETE PROCESS "{bridge}"\n'
              f'DELETE FLOW "{product}"\nDELETE FLOW "{bridge}"')
