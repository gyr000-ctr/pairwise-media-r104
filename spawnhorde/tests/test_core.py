import math

import pytest

import spawnhorde

def _raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False

def _s():
    return spawnhorde.SpawnHorde(10, 4, 1.0)

CASES = [
    ("batch", lambda: isinstance(_s().next_batch(0.0), list)),
    ("size", lambda: len(_s().next_batch(0.0)) <= 4),
    ("interval", lambda: (_s().next_batch(0.0), _s().next_batch(0.5))[1] == []),
    ("total", lambda: isinstance(_s().remaining(), int)),
    ("remaining", lambda: (_s().next_batch(0.0), _s().remaining())[1] == 6),
    ("exhaust", lambda: (_s().next_batch(0.0), _s().next_batch(1.0), _s().next_batch(2.0), _s().next_batch(3.0))[3] == []),
    ("bad_total", lambda: _raises(lambda: spawnhorde.SpawnHorde(0, 4, 1.0))),
    ("bad_batch", lambda: _raises(lambda: spawnhorde.SpawnHorde(10, 0, 1.0))),
    ("bad_interval", lambda: _raises(lambda: spawnhorde.SpawnHorde(10, 4, 0.0))),
    ("type", lambda: isinstance(_s().next_batch(0.0), list)),
    ("det", lambda: (lambda s: (s.next_batch(0.0), s.remaining()))(_s()) == (lambda s: (s.next_batch(0.0), s.remaining()))(_s())),
    ("nan", lambda: _raises(lambda: _s().next_batch(float('nan')))),
    ("no_mut", lambda: _s().next_batch(0.0) is not None),
    ("remain_type", lambda: isinstance(_s().remaining(), int)),
    ("batch_type", lambda: isinstance(_s().next_batch(0.0), list)),
]


@pytest.mark.parametrize("name,check", CASES, ids=[c[0] for c in CASES])
def test_spec(name, check):
    assert check() is True
