"""题面约束的系统化验收测试（仅标准库 + pytest）。

覆盖：
- 分通道独立累积、独立阈值（逐次可测）
- 破防瞬间报告触发通道与溢出量
- 破防清零 + 不可累积期，其余通道照常累积
- 未破防通道按各自延迟恢复且不超上限
- 削韧总量守恒（<=1e-12）
- 破防次数与阈值整除一致（<=1e-12）
- 10 万次更新性能 <= 400ms
- 非法阈值（ValueError）与非法通道（UnknownChannelError/KeyError）可区分
"""

import random
import time

import pytest

from guardbreak import BreakEvent, Channel, GuardBreak, UnknownChannelError


def _gb3():
    return GuardBreak(
        [
            Channel("fire", threshold=10.0, recover=2.0, delay=1.0, cooldown=2.0),
            Channel("ice", threshold=8.0, recover=1.0, delay=0.5, cooldown=1.5),
            Channel("phys", threshold=5.0, recover=4.0, delay=2.0, cooldown=0.0),
        ]
    )


# --------------------------------------------------------------------------- #
# 分通道独立累积
# --------------------------------------------------------------------------- #

def test_channels_independent_accumulation():
    g = _gb3()
    g.hit(3.0, "fire")
    g.hit(2.0, "ice")

    assert g.accumulated("fire") == pytest.approx(3.0)
    assert g.accumulated("ice") == pytest.approx(2.0)
    # phys 未被命中，保持零累积
    assert g.accumulated("phys") == 0.0

    # 逐次可测：每次命中后独立可见
    g.hit(1.5, "fire")
    assert g.accumulated("fire") == pytest.approx(4.5)
    assert g.accumulated("ice") == pytest.approx(2.0)

    # 韧性 = 阈值 - 累积
    assert g.toughness("fire") == pytest.approx(10.0 - 4.5)
    assert g.toughness("ice") == pytest.approx(8.0 - 2.0)
    assert g.toughness("phys") == pytest.approx(5.0)
    assert g.channels() == ("fire", "ice", "phys")


def test_channel_thresholds_independent():
    g = _gb3()
    # ice 阈值 8：7 不触发
    assert g.hit(7.0, "ice") is False
    assert g.breaks("ice") == 0
    # 再来 1 -> 恰好到阈值，触发
    assert g.hit(1.0, "ice") is True
    assert g.breaks("ice") == 1
    # fire 完全不受影响
    assert g.breaks("fire") == 0
    assert g.accumulated("fire") == 0.0


# --------------------------------------------------------------------------- #
# 破防报告：触发通道 + 溢出量
# --------------------------------------------------------------------------- #

def test_break_event_reports_channel_and_overflow():
    g = _gb3()
    g.hit(7.0, "fire")       # 累积 7
    g.hit(5.0, "fire")       # 7+5=12 -> 破防，溢出 2

    events = g.events()
    assert len(events) == 1
    ev = events[0]
    assert isinstance(ev, BreakEvent)
    assert ev.channel == "fire"
    assert ev.threshold == pytest.approx(10.0)
    assert ev.accumulated == pytest.approx(12.0)
    assert ev.overflow == pytest.approx(2.0)
    # 溢出量 = 累积值 - 阈值
    assert ev.overflow == pytest.approx(ev.accumulated - ev.threshold, abs=1e-12)
    assert ev.seq == 1

    assert g.last_break("fire") is ev
    assert g.last_break("ice") is None
    assert g.overflow("fire") == pytest.approx(2.0)
    # 破防后该通道清零
    assert g.accumulated("fire") == 0.0
    assert g.toughness("fire") == pytest.approx(10.0)
    assert g.breaks("fire") == 1


def test_large_hit_overflow_single_event():
    g = _gb3()
    assert g.hit(23.5, "phys") is True
    ev = g.last_break("phys")
    assert ev.overflow == pytest.approx(23.5 - 5.0)
    assert g.breaks("phys") == 1
    assert g.accumulated("phys") == 0.0
    # 放电量 = 阈值 + 溢出
    assert g.discharged("phys") == pytest.approx(
        ev.threshold + ev.overflow, abs=1e-12
    )


def test_repeated_breaks_accumulate_overflow():
    g = _gb3()
    g.hit(12.0, "fire")  # 溢出 2，破防 1
    g.tick(3.0)          # 跳过冷却
    g.hit(14.0, "fire")  # 溢出 4，破防 2

    assert g.breaks("fire") == 2
    assert g.overflow("fire") == pytest.approx(6.0)
    assert [e.seq for e in g.events()] == [1, 2]
    assert all(e.channel == "fire" for e in g.events())


# --------------------------------------------------------------------------- #
# 不可累积期 + 其余通道不受影响
# --------------------------------------------------------------------------- #

def test_lockout_blocks_same_channel_only():
    g = _gb3()
    g.hit(10.0, "fire")  # fire 破防，进入 2.0 冷却
    assert g.state("fire") == "locked"
    assert g.broken("fire") is True
    assert g.lock_remaining("fire") == pytest.approx(2.0)

    # 冷却期内对 fire 的命中被拒绝、不累积
    assert g.hit(4.0, "fire") is False
    assert g.accumulated("fire") == 0.0
    assert g.blocked("fire") == 1
    assert g.applied("fire") == pytest.approx(10.0)

    # 其余通道仍可正常累积
    assert g.hit(3.0, "ice") is False
    assert g.accumulated("ice") == pytest.approx(3.0)
    assert g.state("ice") == "ready"

    # 聚合视角：任一通道破防即真
    assert g.broken() is True

    # 冷却结束后恢复可累积
    g.tick(2.0)
    assert g.state("fire") == "ready"
    assert g.broken("fire") is False
    assert g.lock_remaining("fire") == 0.0
    assert g.hit(2.0, "fire") is False
    assert g.accumulated("fire") == pytest.approx(2.0)
    assert g.blocked("fire") == 1  # 没有新增被拒命中


def test_cooldown_zero_semantics():
    g = _gb3()  # phys cooldown = 0：不存在不可累积期
    assert g.hit(5.0, "phys") is True
    assert g.breaks("phys") == 1
    # 冷却为 0：同一时刻的后续命中即可重新累积
    assert g.state("phys") == "ready"
    assert g.lock_remaining("phys") == 0.0
    assert g.hit(1.0, "phys") is False
    assert g.accumulated("phys") == pytest.approx(1.0)
    assert g.blocked("phys") == 0


def test_lockout_boundary_is_half_open():
    g = GuardBreak([Channel("stun", 10.0, 1.0, 0.0, cooldown=2.0)])
    g.hit(10.0, "stun")
    assert g.state("stun") == "locked"
    g.tick(1.999)
    assert g.state("stun") == "locked"
    # 冷却时长经过的精确时刻即就绪（半开区间）
    g.tick(0.001)
    assert g.state("stun") == "ready"
    assert g.hit(1.0, "stun") is False
    assert g.accumulated("stun") == pytest.approx(1.0)


# --------------------------------------------------------------------------- #
# 延迟恢复 + 上限钳制
# --------------------------------------------------------------------------- #

def test_recovery_respects_delay():
    g = _gb3()  # fire: recover=2.0/s, delay=1.0
    g.hit(4.0, "fire")

    # 延迟窗口内不恢复
    g.tick(0.5)
    assert g.accumulated("fire") == pytest.approx(4.0)
    g.tick(0.5)  # 恰好到 t=1.0，恢复刚开始，时长为 0
    assert g.accumulated("fire") == pytest.approx(4.0)

    # 再推进 1s：恢复 2.0
    g.tick(1.0)
    assert g.accumulated("fire") == pytest.approx(2.0)
    assert g.recovered("fire") == pytest.approx(2.0)


def test_recovery_capped_at_full_toughness():
    g = _gb3()  # ice: threshold=8, recover=1.0, delay=0.5
    g.hit(3.0, "ice")
    g.tick(100.0)

    # 不超上限：累积钳到 0，韧性不超过阈值
    assert g.accumulated("ice") == 0.0
    assert g.toughness("ice") == pytest.approx(8.0, abs=1e-9)
    # 恢复量恰好等于削韧量（不会恢复出负数累积）
    assert g.recovered("ice") == pytest.approx(3.0, abs=1e-9)


def test_recovery_partial_then_break_resets_window():
    g = _gb3()  # fire delay=1.0, recover=2.0
    g.hit(8.0, "fire")
    g.tick(2.0)  # 延迟 1s + 恢复 1s*2 = 2 -> 累积 6
    assert g.accumulated("fire") == pytest.approx(6.0)
    g.hit(4.0, "fire")  # 6+4=10 破防，清零
    assert g.breaks("fire") == 1
    assert g.accumulated("fire") == 0.0
    g.tick(10.0)  # 零累积下恢复保持零
    assert g.accumulated("fire") == 0.0
    assert g.toughness("fire") == pytest.approx(10.0)


def test_recovery_is_per_channel():
    g = _gb3()
    g.hit(4.0, "fire")  # delay 1.0
    g.hit(4.0, "ice")   # delay 0.5, recover 1.0
    g.tick(1.0)         # fire 恢复 0s（刚到延迟），ice 恢复 0.5s*1.0
    assert g.accumulated("fire") == pytest.approx(4.0)
    assert g.accumulated("ice") == pytest.approx(3.5)


# --------------------------------------------------------------------------- #
# 守恒与整除
# --------------------------------------------------------------------------- #

def test_conservation_per_channel_and_total():
    rng = random.Random(20261201)
    g = _gb3()
    names = g.channels()
    for _ in range(500):
        ch = rng.choice(names)
        if rng.random() < 0.65:
            g.hit(rng.uniform(0.0, 6.0), ch)
        else:
            g.tick(rng.uniform(0.0, 0.8))

    for ch in names:
        st = g.stats(ch)
        # applied == accumulated + recovered + discharged
        lhs = st["applied"]
        rhs = st["accumulated"] + st["recovered"] + st["discharged"]
        assert lhs == pytest.approx(rhs, abs=1e-12), ch

    t = g.totals()
    assert t["applied"] == pytest.approx(
        t["accumulated"] + t["recovered"] + t["discharged"], abs=1e-12
    )
    # 各通道合计与 totals 一致
    assert t["applied"] == pytest.approx(
        sum(g.stats(ch)["applied"] for ch in names), abs=1e-12
    )


def test_break_count_divisibility_with_threshold():
    # 无恢复、无不可累积期且输入为阈值整数倍：破防次数与阈值整除一致
    g = GuardBreak(
        [
            Channel("fire", threshold=10.0, recover=1.0, delay=100.0, cooldown=0.0),
            Channel("ice", threshold=8.0, recover=1.0, delay=100.0, cooldown=0.0),
            Channel("phys", threshold=5.0, recover=1.0, delay=100.0, cooldown=0.0),
        ]
    )
    plan = (("fire", 40.0, 10.0), ("ice", 32.0, 8.0), ("phys", 20.0, 5.0))
    for ch, total, threshold in plan:
        # 每块 0.5（二进制可精确表示），保证浮点误差可忽略
        n = int(total / 0.5)
        for _ in range(n):
            g.hit(0.5, ch)
        st = g.stats(ch)
        assert st["breaks"] == int(total / threshold)
        # applied / threshold 与破防次数之差 <= 1e-12（整除一致）
        assert abs(st["applied"] / threshold - st["breaks"]) <= 1e-12, ch
        # 整除时无溢出
        assert st["overflow"] == pytest.approx(0.0, abs=1e-12)
        # 放电量 = 破防次数 * 阈值
        assert st["discharged"] == pytest.approx(
            st["breaks"] * threshold, abs=1e-12
        ), ch


def test_break_count_floor_identity_with_overflow():
    # 小块连续命中、无冷却无恢复：破防次数 == floor(applied / threshold)
    g = GuardBreak(
        [Channel("fire", threshold=10.0, recover=1.0, delay=100.0, cooldown=0.0)]
    )
    for _ in range(94):       # 94 * 0.5 = 47.0
        g.hit(0.5, "fire")
    st = g.stats("fire")
    assert st["breaks"] == 4
    assert st["accumulated"] == pytest.approx(7.0)
    assert st["overflow"] == pytest.approx(0.0, abs=1e-12)
    # applied == discharged + accumulated（无恢复）
    assert st["applied"] == pytest.approx(
        st["discharged"] + st["accumulated"], abs=1e-12
    )
    # 再补 6 块（3.0）恰好破第 5 次
    for _ in range(6):
        g.hit(0.5, "fire")
    assert g.breaks("fire") == 5
    assert g.accumulated("fire") == 0.0
    assert g.discharged("fire") == pytest.approx(50.0, abs=1e-12)
    # 阈值整除：总放电量是阈值的整数倍
    assert abs(g.discharged("fire") / 10.0 - 5) <= 1e-12


def test_single_oversized_hit_breaks_once_with_overflow():
    # 单次超量命中只破防一次，超出部分全部计入溢出
    g = GuardBreak(
        [Channel("fire", threshold=10.0, recover=1.0, delay=100.0, cooldown=0.0)]
    )
    assert g.hit(47.0, "fire") is True
    st = g.stats("fire")
    assert st["breaks"] == 1
    assert st["accumulated"] == 0.0
    ev = g.last_break("fire")
    assert ev.overflow == pytest.approx(37.0)
    assert ev.accumulated == pytest.approx(47.0)
    # 放电量 = 阈值 + 溢出 = 当次全部累积
    assert st["discharged"] == pytest.approx(47.0, abs=1e-12)
    assert st["discharged"] == pytest.approx(
        st["threshold"] + ev.overflow, abs=1e-12
    )


def test_blocked_hits_excluded_from_conservation():
    g = _gb3()
    g.hit(10.0, "fire")
    g.hit(99.0, "fire")  # 冷却期被拒
    g.tick(5.0)
    g.hit(2.0, "fire")

    st = g.stats("fire")
    assert st["applied"] == pytest.approx(12.0)
    assert st["blocked"] == 1
    assert st["applied"] == pytest.approx(
        st["accumulated"] + st["recovered"] + st["discharged"], abs=1e-12
    )


# --------------------------------------------------------------------------- #
# 非法参数：阈值与通道可区分
# --------------------------------------------------------------------------- #

def test_invalid_threshold_raises_value_error():
    with pytest.raises(ValueError):
        GuardBreak(0.0, 2.0, 1.0)
    with pytest.raises(ValueError):
        GuardBreak(-1.0, 2.0, 1.0)
    with pytest.raises(ValueError):
        GuardBreak(10.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        GuardBreak(10.0, 2.0, -0.1)
    with pytest.raises(ValueError):
        GuardBreak([Channel("fire", 0.0, 1.0, 1.0)])
    with pytest.raises(ValueError):
        GuardBreak([Channel("fire", 10.0, -1.0, 1.0)])
    with pytest.raises(ValueError):
        GuardBreak({"fire": (10.0, 1.0, -1.0)})


def test_unknown_channel_raises_distinct_error():
    g = _gb3()
    # 非法通道：UnknownChannelError，且是 KeyError 子类
    with pytest.raises(UnknownChannelError):
        g.hit(1.0, "lightning")
    with pytest.raises(KeyError):
        g.toughness("lightning")

    # 与 ValueError 可区分：两者互不兼容
    assert not issubclass(UnknownChannelError, ValueError)
    try:
        g.hit(1.0, "nope")
    except UnknownChannelError:
        channel_error = True
    except ValueError:
        channel_error = False
    assert channel_error is True

    try:
        g.hit(-1.0, "fire")
    except ValueError:
        value_error = True
    except UnknownChannelError:
        value_error = False
    assert value_error is True


def test_illegal_amounts_and_time():
    g = _gb3()
    with pytest.raises(ValueError):
        g.hit(-1.0, "fire")
    with pytest.raises(ValueError):
        g.tick(float("nan"))
    with pytest.raises(ValueError):
        g.tick(-0.5)
    with pytest.raises(ValueError):
        g.hit(float("inf"), "fire")
    with pytest.raises(ValueError):
        Channel("x", 10.0, float("nan"), 1.0)


def test_constructor_validation():
    with pytest.raises(ValueError):
        GuardBreak([])
    with pytest.raises(ValueError):
        GuardBreak([Channel("fire", 10.0, 1.0, 1.0),
                    Channel("fire", 5.0, 1.0, 1.0)])
    with pytest.raises(ValueError):
        GuardBreak("not-a-channel")
    with pytest.raises(ValueError):
        GuardBreak([("fire", 10.0, 1.0, 1.0)])  # 列表元素必须是 Channel


def test_mapping_constructor():
    g = GuardBreak(
        {
            "fire": (10.0, 2.0, 1.0, 2.0),
            "ice": Channel("ice", 8.0, 1.0, 0.5, cooldown=1.5),
        }
    )
    assert set(g.channels()) == {"fire", "ice"}
    g.hit(3.0, "fire")
    assert g.accumulated("fire") == pytest.approx(3.0)
    assert g.accumulated("ice") == 0.0


def test_zero_amount_is_noop():
    g = _gb3()
    assert g.hit(0.0, "fire") is False
    assert g.applied("fire") == 0.0
    assert g.accumulated("fire") == 0.0
    # 零命中不应启动恢复延迟窗口
    g.tick(0.0)
    assert g.accumulated("fire") == 0.0


# --------------------------------------------------------------------------- #
# 类型、确定性与性能
# --------------------------------------------------------------------------- #

def test_return_types():
    g = _gb3()
    g.hit(1.0, "fire")
    assert isinstance(g.toughness("fire"), float)
    assert isinstance(g.accumulated("fire"), float)
    assert isinstance(g.breaks(), int)
    assert isinstance(g.events(), list)
    assert isinstance(g.state("fire"), str)
    assert isinstance(g.lock_remaining("fire"), float)


def test_deterministic_replay():
    def replay():
        g = _gb3()
        g.hit(3.0, "fire")
        g.tick(0.7)
        g.hit(2.0, "ice")
        g.tick(1.3)
        g.hit(9.0, "fire")
        g.tick(2.5)
        return g.totals()

    assert replay() == replay()


def test_performance_100k_updates():
    g = GuardBreak(
        [
            Channel("c0", 10.0, 1.0, 0.5, cooldown=1.0),
            Channel("c1", 12.0, 1.5, 0.5, cooldown=1.0),
            Channel("c2", 8.0, 2.0, 0.5, cooldown=1.0),
            Channel("c3", 15.0, 0.5, 0.5, cooldown=1.0),
        ]
    )
    start = time.perf_counter()
    for i in range(100_000):
        ch = g.channels()[i & 3]
        g.hit(1.0, ch)
        g.tick(0.1)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert elapsed_ms <= 400.0, f"100k updates took {elapsed_ms:.1f} ms (>400 ms)"


def test_performance_100k_ticks_only():
    g = _gb3()
    g.hit(4.0, "fire")
    start = time.perf_counter()
    for _ in range(100_000):
        g.tick(0.01)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert elapsed_ms <= 400.0, f"100k ticks took {elapsed_ms:.1f} ms (>400 ms)"


def test_legacy_single_channel_defaults():
    # 旧式三参构造走默认通道 physical
    g = GuardBreak(10.0, 2.0, 1.0)
    assert g.channels() == ("physical",)
    g.hit(4.0)
    assert g.accumulated() == pytest.approx(4.0)
    g.tick(0.5)  # delay=1.0，未恢复
    assert g.accumulated() == pytest.approx(4.0)
    g.tick(1.0)  # 恢复窗口 0.5s * 2.0/s = 1.0
    assert g.accumulated() == pytest.approx(3.0)
    assert g.toughness() == pytest.approx(7.0)
    g.tick(10.0)  # 继续恢复直至上限
    assert g.accumulated() == 0.0
    assert g.toughness() == pytest.approx(10.0, abs=1e-9)
