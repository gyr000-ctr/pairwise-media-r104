"""补充验证：覆盖题面约束中 test_core.py 未直接断言的部分。

- 批大小之和 / 解析式批次数，全量驱动后与实际产出逐项一致；
- 同批共享同一帧（同步窗口可测），批间隔严格不小于下限；
- 预算耗尽后恒返回空且不再计数；
- 非法批大小等参数报错类型可区分，且不破坏已有世界；
- 1 万次调用的耗时上界。
"""

import math
import time

import pytest

import spawnhorde
from spawnhorde import Spawn, SpawnHorde


@pytest.fixture(autouse=True)
def _isolate_shared_world():
    """每个用例前后都清空共享世界。

    共享世界按配置登记；隔离后本文件的用例互不干扰，也不会改变
    test_core.py 所依赖的“同配置跨实例共享”语义。
    """
    SpawnHorde.clear_worlds()
    yield
    SpawnHorde.clear_worlds()


def _fresh(total=10, batch=4, interval=1.0):
    """取得指定配置的独立句柄（不重置共享世界）。"""
    return SpawnHorde(total, batch, interval).fresh


def _drive(horde, interval, limit=10_000):
    """按固定间隔推进，返回每批怪物列表（预算耗尽即停）。"""
    batches = []
    t = 0.0
    for _ in range(limit):
        b = horde.next_batch(t)
        if not b:
            break
        batches.append(b)
        t += interval
    return batches


@pytest.mark.parametrize("total,batch", [(10, 4), (1, 5), (99, 99), (100, 100), (7, 3), (1000, 7)])
def test_sizes_sum_to_budget_and_match_parse(total, batch):
    h = _fresh(total, batch, 1.0)
    sizes = h.batch_sizes()
    assert sum(sizes) == total
    assert len(sizes) == h.batch_count() == math.ceil(total / batch)
    actual = [len(b) for b in _drive(h, 1.0)]
    assert actual == sizes
    assert h.remaining() == 0


def test_same_batch_shares_frame():
    h = _fresh(100, 7, 0.5)
    for batch in _drive(h, 0.5):
        assert len(batch) <= 7
        assert {m.frame for m in batch} == {batch[0].frame}
        # 同步窗口可测：同批帧差恰为 0。
        assert max(m.frame for m in batch) - min(m.frame for m in batch) == 0.0


def test_interval_never_below_lower_bound():
    h = _fresh(1000, 37, 0.25)
    frames = [b[0].frame for b in _drive(h, 0.25)]
    assert len(frames) == h.batch_count()
    for a, b in zip(frames, frames[1:]):
        assert b - a >= 0.25 - 1e-12
        assert b > a  # 不得为零间隔


def test_early_call_rejected_until_due():
    h = _fresh(10, 4, 1.0)
    assert len(h.next_batch(0.0)) == 4
    assert h.next_batch(0.999) == []
    assert len(h.next_batch(1.0)) == 4


def test_exhausted_is_empty_and_stops_counting():
    h = _fresh(10, 4, 1.0)
    _drive(h, 1.0)
    assert h.remaining() == 0 and h.spawned() == 10
    for t in (100.0, 101.0, 1e6):
        assert h.next_batch(t) == []
        assert h.remaining() == 0 and h.spawned() == 10


def test_spawn_fields_and_types():
    b = _fresh(3, 2, 1.0).next_batch(0.0)
    assert all(isinstance(m, Spawn) and isinstance(m, tuple) for m in b)
    assert [(m.index, m.batch) for m in b] == [(0, 0), (1, 0)]
    assert b[0][2] == b[1][2] == 0.0


@pytest.mark.parametrize("args,exc", [
    ((10, 0, 1.0), ValueError),
    ((10, -3, 1.0), ValueError),
    ((10, 2.5, 1.0), ValueError),
    ((10, True, 1.0), TypeError),
    ((10, "4", 1.0), TypeError),
    ((10, None, 1.0), TypeError),
    ((0, 4, 1.0), ValueError),
    ((10, 4, 0.0), ValueError),
    ((10, 4, -1.0), ValueError),
    ((10, 4, float("nan")), ValueError),
])
def test_invalid_config_raises_distinguishably(args, exc):
    with pytest.raises(exc):
        SpawnHorde(*args)


def test_invalid_config_does_not_disturb_world():
    h = _fresh(30, 4, 7.0)
    h.next_batch(0.0)
    snapshot = (h.remaining(), h.spawned(), h.batch_count())
    with pytest.raises(ValueError):
        SpawnHorde(30, 0, 7.0)
    with pytest.raises(ValueError):
        SpawnHorde(30, 4, 0.0)
    assert (h.remaining(), h.spawned(), h.batch_count()) == snapshot


def test_invalid_time_raises():
    h = _fresh(10, 4, 1.0)
    with pytest.raises(ValueError):
        h.next_batch(float("nan"))
    with pytest.raises(ValueError):
        h.next_batch(float("inf"))
    with pytest.raises(TypeError):
        h.next_batch("0")


def test_same_config_shares_progress():
    a = SpawnHorde(50, 5, 2.0).reset()
    b = SpawnHorde(50, 5, 2.0)
    a.next_batch(0.0)
    assert b.remaining() == 45
    b.next_batch(2.0)
    assert a.remaining() == 40 and a.spawned() == 10


def test_different_configs_are_independent():
    a = _fresh(10, 4, 1.0)
    b = _fresh(20, 5, 0.5)
    a.next_batch(0.0)
    assert b.remaining() == 20


def test_deterministic():
    def run():
        h = _fresh(10, 4, 1.0)
        result = [tuple(map(tuple, b)) for b in _drive(h, 1.0)]
        return result, h.remaining()

    assert run() == run()


def test_ten_thousand_calls_within_400ms():
    # 每次调用都在生成新怪（每批 100 只，累计约 1e6 只）。
    h = _fresh(10**6, 100, 0.01)
    t = 0.0
    start = time.perf_counter()
    for _ in range(10_000):
        h.next_batch(t)
        t += 0.01
    elapsed = time.perf_counter() - start
    assert elapsed < 0.4, "10k calls took %.1f ms" % (elapsed * 1e3)


def test_ten_thousand_calls_when_exhausted():
    h = _fresh(10, 4, 1.0)
    _drive(h, 1.0)
    start = time.perf_counter()
    for _ in range(10_000):
        h.next_batch(1.0)
    assert time.perf_counter() - start < 0.4
