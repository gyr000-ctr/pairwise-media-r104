import math

import pytest

import comboframe

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _c():
    return comboframe.ComboFrame(3, 4, 5)

CASES = [
    ("total", lambda: _c().total() == 12),
    ("startup", lambda: _c().phase(0) == 'startup'),
    ("active", lambda: _c().phase(3) == 'active'),
    ("recovery", lambda: _c().phase(7) == 'recovery'),
    ("cancel", lambda: _c().cancellable(4) is True),
    ("no_cancel", lambda: _c().cancellable(0) is False),
    ("bad_startup", lambda: _raises(lambda: comboframe.ComboFrame(0, 4, 5))),
    ("bad_active", lambda: _raises(lambda: comboframe.ComboFrame(3, 0, 5))),
    ("bad_recovery", lambda: _raises(lambda: comboframe.ComboFrame(3, 4, 0))),
    ("type", lambda: isinstance(_c().total(), int)),
    ("det", lambda: _c().phase(3) == _c().phase(3)),
    ("nan", lambda: _raises(lambda: _c().phase(float('nan')))),
    ("no_mut", lambda: _c().cancellable(3) is not None),
    ("phase_type", lambda: isinstance(_c().phase(0), str)),
    ("out_of_range", lambda: _raises(lambda: _c().phase(99))),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
