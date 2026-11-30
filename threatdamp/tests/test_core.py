import math

import pytest

import threatdamp

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _t():
    return threatdamp.ThreatDamp(30.0, 5.0, 0.1)

CASES = [
    ("close", lambda: abs(_t().factor(0.0, 0.0) - 1.0) < 1e-9),
    ("far", lambda: _t().factor(100.0, 0.0) >= 0.1 - 1e-12),
    ("monotone_d", lambda: _t().factor(5.0, 0.0) >= _t().factor(20.0, 0.0)),
    ("monotone_t", lambda: _t().factor(5.0, 1.0) >= _t().factor(5.0, 10.0)),
    ("rank", lambda: isinstance(_t().rank([('a', 10.0, 5.0, 0.0), ('b', 10.0, 1.0, 0.0)]), list)),
    ("bad_dist", lambda: _raises(lambda: threatdamp.ThreatDamp(0.0, 5.0, 0.1))),
    ("bad_tau", lambda: _raises(lambda: threatdamp.ThreatDamp(30.0, 0.0, 0.1))),
    ("bad_floor", lambda: _raises(lambda: threatdamp.ThreatDamp(30.0, 5.0, 1.5))),
    ("type", lambda: isinstance(_t().factor(1.0, 1.0), float)),
    ("det", lambda: _t().factor(1.0, 1.0) == _t().factor(1.0, 1.0)),
    ("nan", lambda: _raises(lambda: _t().factor(float('nan'), 0.0))),
    ("no_mut", lambda: _t().rank([]) is not None),
    ("rank_type", lambda: isinstance(_t().rank([]), list)),
    ("range", lambda: 0.0 <= _t().factor(10.0, 3.0) <= 1.0),
    ("float", lambda: isinstance(_t().factor(2.0, 2.0), float)),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
