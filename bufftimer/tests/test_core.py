import math

import pytest

import bufftimer

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _b():
    return bufftimer.BuffTimer("refresh", 3)

CASES = [
    ("apply", lambda: isinstance(_b().apply('x', 2.0), bool)),
    ("layers", lambda: (lambda t: (t.apply('x', 2.0), t.layers('x'))[1])(_b()) == 1),
    ("refresh", lambda: (lambda t: (t.apply('x', 2.0), t.tick(1.0), t.apply('x', 5.0), abs(t.remaining('x') - 5.0))[3] < 1e-9)(_b())),
    ("independent", lambda: (lambda t: (t.apply('x', 2.0), t.apply('x', 3.0), abs(t.remaining('x') - 5.0))[2] < 1e-9)(bufftimer.BuffTimer('independent', 3))),
    ("cap", lambda: (lambda t: [t.apply('x', 1.0) for _ in range(6)] and t.layers('x') <= 3)(_b())),
    ("bad_stack", lambda: _raises(lambda: bufftimer.BuffTimer('bogus', 3))),
    ("bad_cap", lambda: _raises(lambda: bufftimer.BuffTimer('refresh', 0))),
    ("bad_dur", lambda: _raises(lambda: _b().apply('x', 0.0))),
    ("type", lambda: isinstance(_b().apply('x', 1.0), bool)),
    ("det", lambda: (lambda t: (t.apply('x', 1.0), t.layers('x'))[1])(_b()) == (lambda t: (t.apply('x', 1.0), t.layers('x'))[1])(_b())),
    ("nan", lambda: _raises(lambda: _b().tick(float('nan')))),
    ("no_mut", lambda: _b().apply('x', 1.0) is not None),
    ("layer_type", lambda: isinstance(_b().layers('x'), int)),
    ("remain_type", lambda: isinstance(_b().remaining('x'), float)),
    ("expire", lambda: (lambda t: (t.apply('x', 1.0), t.tick(2.0), t.layers('x'))[2] == 0)(_b())),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
