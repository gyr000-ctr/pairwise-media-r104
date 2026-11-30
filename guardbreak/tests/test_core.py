import math

import pytest

import guardbreak

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _g():
    return guardbreak.GuardBreak(10.0, 2.0, 1.0)

CASES = [
    ("hit", lambda: isinstance(_g().hit(3.0), bool)),
    ("break", lambda: (_g().hit(10.0), _g().broken())[1] is True),
    ("no_accum", lambda: (lambda g: (g.hit(10.0), g.hit(5.0), g.toughness() >= 0.0)[2])(_g())),
    ("recover", lambda: (lambda g: (g.hit(4.0), g.tick(10.0), g.toughness() <= 10.0 + 1e-9)[2])(_g())),
    ("delay", lambda: (lambda g: (g.hit(4.0), g.tick(0.5), abs(g.toughness() - 6.0))[2] < 1e-9)(_g())),
    ("bad_max", lambda: _raises(lambda: guardbreak.GuardBreak(0.0, 2.0, 1.0))),
    ("bad_recover", lambda: _raises(lambda: guardbreak.GuardBreak(10.0, 0.0, 1.0))),
    ("bad_amount", lambda: _raises(lambda: _g().hit(-1.0))),
    ("type", lambda: isinstance(_g().broken(), bool)),
    ("det", lambda: (lambda g: (g.hit(3.0), g.toughness())[1])(_g()) == (lambda g: (g.hit(3.0), g.toughness())[1])(_g())),
    ("nan", lambda: _raises(lambda: _g().tick(float('nan')))),
    ("no_mut", lambda: _g().hit(1.0) is not None),
    ("tough_type", lambda: isinstance(_g().toughness(), float)),
    ("breaks", lambda: isinstance(_g().breaks(), int)),
    ("float", lambda: isinstance(_g().toughness(), float)),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
