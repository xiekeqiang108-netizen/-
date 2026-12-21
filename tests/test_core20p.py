from pathlib import Path
import pytest
from scripts.core20p import exercise


def test_bundled_demo():
    raw=(Path(__file__).resolve().parents[1]/'examples/LineUnique20O.zip').read_bytes()
    assert exercise(raw)==dict(unit_tests=True,utf8_cli=True)


def test_reject_changed_demo():
    with pytest.raises(ValueError,match='checksum'):
        exercise(b'not the shipped file')
