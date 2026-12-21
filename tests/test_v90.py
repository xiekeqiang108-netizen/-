import xml.etree.ElementTree as ET
from scripts.test_supervisor import evidence_matches
from app.version import RELEASE
from app.main import app
from test_v20 import client
from pathlib import Path


def test_evidence_identity_not_just_count():
    nodes = ['tests/test_a.py::TestExample::test_a[x::y]', 'tests/test_b.py::test_b']
    a = ET.Element('testcase', classname='tests.test_a.TestExample', name='test_a[x::y]')
    b = ET.Element('testcase', classname='tests.test_b', name='test_b')
    assert evidence_matches([b, a], nodes)
    assert not evidence_matches([a, a], nodes)
    assert not evidence_matches([a], nodes)
    b.set('name', 'test_other')
    assert not evidence_matches([a, b], nodes)


def test_release_identity():
    assert RELEASE == Path('VERSION').read_text().strip() == app.version
    assert client.get('/api/health').json()['version'] == RELEASE
    assert client.get('/api/v60/readiness').json()['production_ready'] is False
