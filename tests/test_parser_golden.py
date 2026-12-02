"""test_features.baslca, the program that exercises every feature.

The copy in tests/golden is the file as it was in 0.3.0: it is kept as a
record. 0.5.1 removed commands it uses (the PRINT lists, among others),
so it no longer parses, and the error says what to type instead. The one
at the top of the repository is kept current and must parse."""

from collections import Counter
from pathlib import Path

import pytest

from olcabasic.parser import ParseError, parse

ROOT = Path(__file__).resolve().parents[1]



def test_the_current_file_parses_and_uses_bridges():
    source = (ROOT / "test_features.baslca").read_text(encoding="utf-8")
    types = Counter(type(s).__name__ for s in parse(source))
    assert types["BridgeStmt"] == 2
    assert types["ProcessStmt"] == 3
    assert all(s.line > 0 for s in parse(source))


def test_the_0_3_0_record_is_refused_with_what_to_type():
    source = (ROOT / "tests" / "golden" / "test_features_0_3_0.baslca"
              ).read_text(encoding="utf-8")
    with pytest.raises(ParseError) as e:
        parse(source)
    assert "was removed in 0.5.1" in str(e.value)
    assert "Type:" in str(e.value)
