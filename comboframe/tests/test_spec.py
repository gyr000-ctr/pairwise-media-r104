"""comboframe 完整规格测试（仅标准库）。"""

import time

import pytest

import comboframe
from comboframe import (
    EPS,
    ComboFrame,
    ZeroTotalError,
    InvalidDurationError,
    WindowBoundsError,
    ZeroSpeedError,
    InvalidSpeedError,
    FrameOutOfRangeError,
    InvalidFrameError,
    InvalidPhaseError,
)


def make():
    c = ComboFrame(3, 4, 5, default_window=False)
    c.add_window("a", "active", 0, 2)
    c.add_window("b", "active", 2, 4)
    c.add_window("c", "recovery", 1, 3)
    return c


# ---------------------------------------------------------------------------
# 三段时长与边界
# ---------------------------------------------------------------------------
def test_total_equals_sum_and_int_type():
    c = ComboFrame(3, 4, 5)
    assert c.total() == 12
    assert isinstance(c.total(), int)
    assert abs(c.total() - (3 + 4 + 5)) <= EPS
    assert c.boundaries() == (0, 3, 7, 12)


def test_phase_boundaries_half_open():
    c = ComboFrame(3, 4, 5)
    # 边界帧归后段
    assert c.phase(0) == "startup"
    assert c.phase(2) == "startup"
    assert c.phase(3) == "active"
    assert c.phase(6) == "active"
    assert c.phase(7) == "recovery"
    assert c.phase(11) == "recovery"


def test_float_durations_boundaries():
    c = ComboFrame(2.5, 3.5, 4.0)
    assert abs(c.total() - 10.0) <= EPS
    assert c.frame_count() == 10
    assert c.phase(2) == "startup"
    assert c.phase(3) == "active"
    assert c.phase(5) == "active"
    assert c.phase(6) == "recovery"  # 半开边界 6.0 归 recovery
    assert c.phase(7) == "recovery"


# ---------------------------------------------------------------------------
# 取消窗口：半开、多目标独立、窗口外不可取消
# ---------------------------------------------------------------------------
def test_windows_half_open_and_independent():
    c = make()
    # active 段全局帧 [3, 7)；a=[0,2) -> 全局 [3,5)，b=[2,4) -> 全局 [5,7)
    assert c.targets(3) == frozenset({"a"})
    assert c.targets(4) == frozenset({"a"})
    assert c.targets(5) == frozenset({"b"})
    assert c.targets(6) == frozenset({"b"})
    # 半开：局部帧 2 不属于 a，局部帧 4（全局 7）不属于 b
    assert "a" not in c.targets(5)
    assert c.targets(7) == frozenset()  # recovery 局部 0，c 窗口从 1 开始
    assert c.targets(8) == frozenset({"c"})
    assert c.targets(9) == frozenset({"c"})
    assert c.targets(10) == frozenset()  # c 窗口 [1,3) 半开
    # startup 段无窗口
    assert c.targets(0) == frozenset()
    assert c.cancellable(0) is False
    assert c.cancellable(3) is True
    assert c.cancellable(3, "a") is True
    assert c.cancellable(3, "b") is False
    assert isinstance(c.cancellable(3), bool)


def test_multiple_windows_same_target_are_union():
    c = ComboFrame(3, 4, 5, default_window=False)
    c.add_window("x", "active", 0, 1).add_window("x", "active", 3, 4)
    assert c.targets(3) == frozenset({"x"})
    assert c.targets(4) == frozenset()
    assert c.targets(6) == frozenset({"x"})


def test_window_out_of_bounds_distinct_error():
    c = ComboFrame(3, 4, 5)
    with pytest.raises(WindowBoundsError):
        c.add_window("a", "startup", 0, 4)  # startup 时长只有 3
    with pytest.raises(WindowBoundsError):
        c.add_window("a", "active", -1, 2)
    with pytest.raises(WindowBoundsError):
        c.add_window("a", "recovery", 2, 6)  # recovery 时长 5
    with pytest.raises(WindowBoundsError):
        c.add_window("a", "active", 3, 2)   # start > end
    with pytest.raises(InvalidPhaseError):
        c.add_window("a", "nope", 0, 1)
    # 越界错误必须可与其他 ValueError 区分
    assert issubclass(WindowBoundsError, ValueError)


def test_window_endpoint_on_segment_edge_allowed():
    c = ComboFrame(3, 4, 5, default_window=False)
    c.add_window("a", "active", 0, 4)  # 末端恰为段长，合法
    assert c.cancellable(6, "a") is True
    assert c.cancellable(7, "a") is False  # 半开，边界帧不在窗口内


# ---------------------------------------------------------------------------
# query 与逐帧状态机逐项一致
# ---------------------------------------------------------------------------
def test_query_matches_frame_by_frame_simulation():
    c = make()
    sim = c.simulate()
    assert len(sim) == c.frame_count()
    for i in range(c.frame_count()):
        assert c.query(i) == sim[i]
        assert c.phase(i) == sim[i][0]
        assert c.targets(i) == sim[i][1]


def test_query_matches_simulation_float_and_default_window():
    c = ComboFrame(2.5, 3.5, 4.0)
    sim = c.simulate()
    for i in range(c.frame_count()):
        assert c.query(i) == sim[i]


def test_query_returns_frozenset_and_deterministic():
    c = make()
    q1 = c.query(5)
    q2 = c.query(5)
    assert q1 == q2
    assert isinstance(q1[1], frozenset)
    snapshot = c.targets(5)
    c.windows().append(("z", 0, 0, 1))  # 副本修改不影响内部状态
    assert c.targets(5) == snapshot


# ---------------------------------------------------------------------------
# 速度缩放
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rate", [0.5, 0.7, 1.0, 1.5, 2.0, 3.0])
def test_scaled_frame_remap_consistency(rate):
    c = make()
    s = c.scaled(rate)
    assert abs(s.total() - c.total() * rate) <= EPS
    assert s.rate == rate
    assert s.source is c
    for i in range(c.frame_count()):
        mapped = i * rate
        assert abs(ComboFrame.remap(mapped, rate) - i) <= EPS
        assert abs(s.source_frame(mapped) - i) <= EPS
        assert s.query(mapped) == c.query(i)


def test_scaled_windows_preserved_half_open():
    c = ComboFrame(3, 4, 5, default_window=False)
    c.add_window("a", "active", 1, 3)
    s = c.scaled(2.0)
    # 原窗口全局 [4,6)，缩放后 [8,12)
    assert s.targets(7) == frozenset()
    assert s.targets(8) == frozenset({"a"})
    assert s.targets(11) == frozenset({"a"})
    assert s.targets(12) == frozenset()
    assert s.simulate() == [s.query(i) for i in range(s.frame_count())]


def test_scaled_then_phase_names_unchanged():
    s = make().scaled(1.25)
    names = {p for p, _ in s.simulate()}
    assert names == {"startup", "active", "recovery"}


# ---------------------------------------------------------------------------
# 可区分报错
# ---------------------------------------------------------------------------
def test_zero_total_distinct_error():
    with pytest.raises(ZeroTotalError):
        ComboFrame(0, 0, 0)
    with pytest.raises(ZeroTotalError):
        ComboFrame(1, -1, 0)
    assert issubclass(ZeroTotalError, InvalidDurationError)


def test_single_zero_duration_is_invalid_duration_not_zero_total():
    with pytest.raises(InvalidDurationError) as ei:
        ComboFrame(0, 4, 5)
    assert not isinstance(ei.value, ZeroTotalError)
    with pytest.raises(InvalidDurationError):
        ComboFrame(3, -4, 5)
    with pytest.raises(InvalidDurationError):
        ComboFrame(3, 4, float("nan"))


def test_zero_speed_distinct_from_negative_speed():
    c = make()
    with pytest.raises(ZeroSpeedError):
        c.scaled(0)
    with pytest.raises(InvalidSpeedError) as ei:
        c.scaled(-1.0)
    assert not isinstance(ei.value, ZeroSpeedError)
    with pytest.raises(InvalidSpeedError):
        c.scaled(float("inf"))
    assert issubclass(ZeroSpeedError, InvalidSpeedError)
    assert issubclass(ZeroSpeedError, ValueError)


def test_frame_errors():
    c = make()
    with pytest.raises(FrameOutOfRangeError):
        c.phase(99)
    with pytest.raises(FrameOutOfRangeError):
        c.phase(-1)
    with pytest.raises(InvalidFrameError):
        c.phase(float("nan"))
    with pytest.raises(InvalidFrameError):
        c.phase(float("inf"))
    with pytest.raises(InvalidFrameError):
        c.phase("3")
    assert issubclass(FrameOutOfRangeError, InvalidFrameError)
    assert issubclass(InvalidFrameError, ValueError)


# ---------------------------------------------------------------------------
# 性能：1 万次查询 < 300 ms
# ---------------------------------------------------------------------------
def test_10k_queries_under_300ms():
    c = make()
    n = 10000
    t0 = time.perf_counter()
    acc = 0
    for k in range(n):
        phase, targets = c.query(k % c.frame_count())
        acc += len(phase) + len(targets)
    elapsed = time.perf_counter() - t0
    assert acc > 0
    assert elapsed < 0.3, "1 万次查询耗时 %.3fs" % elapsed
