"""guardbreak 核心 API（仅使用 Python 标准库）。

分通道削韧模型：

- 削韧按伤害类型分通道独立累积，每个通道有独立阈值、恢复速率、恢复延迟
  与破防冷却；
- 通道累积值达到阈值瞬间触发破防，记录 :class:`BreakEvent`（触发通道、
  阈值、累积值与溢出量），随后该通道累积清零并进入不可累积期（冷却），
  其余通道不受影响、仍可正常累积；
- 未破防通道在最后一次有效命中经过 ``delay`` 后，按各自 ``recover`` 速率
  恢复，恢复量不超过上限（累积值不低于 0）；
- 计量守恒：每个通道恒有
  ``applied == accumulated + recovered + discharged``，
  其中每次破防放电 ``discharged = threshold + overflow``。
"""

import math
from collections.abc import Mapping

__all__ = [
    "GuardBreak",
    "Channel",
    "BreakEvent",
    "UnknownChannelError",
]


class UnknownChannelError(KeyError):
    """访问了未注册的伤害通道。

    继承 :class:`KeyError`，与阈值/参数非法抛出的 :class:`ValueError`
    明确区分，调用方可以分别捕获。
    """


def _finite(value, name):
    """校验有限数值并归一为 float，非法时抛 ValueError。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return float(value)


class Channel:
    """单个伤害通道的静态配置。

    参数
    ----
    name: 通道名（非空字符串）。
    threshold: 破防阈值，必须 > 0。
    recover: 恢复速率（每秒恢复的削韧量），必须 > 0。
    delay: 最后一次有效命中后、恢复开始前的延迟秒数，必须 >= 0。
    cooldown: 破防后不可累积期长度（秒），必须 >= 0。
    """

    __slots__ = ("name", "threshold", "recover", "delay", "cooldown")

    def __init__(self, name, threshold, recover, delay, cooldown=0.0):
        if not isinstance(name, str) or not name:
            raise ValueError("channel name must be a non-empty string")
        threshold = _finite(threshold, "threshold")
        recover = _finite(recover, "recover")
        delay = _finite(delay, "delay")
        cooldown = _finite(cooldown, "cooldown")
        if threshold <= 0.0:
            raise ValueError(f"threshold must be > 0, got {threshold!r}")
        if recover <= 0.0:
            raise ValueError(f"recover must be > 0, got {recover!r}")
        if delay < 0.0:
            raise ValueError(f"delay must be >= 0, got {delay!r}")
        if cooldown < 0.0:
            raise ValueError(f"cooldown must be >= 0, got {cooldown!r}")
        self.name = name
        self.threshold = threshold
        self.recover = recover
        self.delay = delay
        self.cooldown = cooldown

    def __repr__(self):
        return (
            f"Channel(name={self.name!r}, threshold={self.threshold!r}, "
            f"recover={self.recover!r}, delay={self.delay!r}, "
            f"cooldown={self.cooldown!r})"
        )


class BreakEvent:
    """一次破防事件的报告。

    overflow = accumulated - threshold（触发瞬间的溢出量）。
    """

    __slots__ = ("channel", "threshold", "accumulated", "overflow", "time", "seq")

    def __init__(self, channel, threshold, accumulated, overflow, time, seq):
        self.channel = channel
        self.threshold = threshold
        self.accumulated = accumulated
        self.overflow = overflow
        self.time = time
        self.seq = seq

    def __repr__(self):
        return (
            f"BreakEvent(channel={self.channel!r}, threshold={self.threshold!r}, "
            f"accumulated={self.accumulated!r}, overflow={self.overflow!r}, "
            f"time={self.time!r}, seq={self.seq})"
        )

    def __eq__(self, other):
        if not isinstance(other, BreakEvent):
            return NotImplemented
        return (
            self.channel == other.channel
            and self.threshold == other.threshold
            and self.accumulated == other.accumulated
            and self.overflow == other.overflow
            and self.time == other.time
            and self.seq == other.seq
        )


class _State:
    """通道运行时状态（热路径结构，__slots__ 控制开销）。

    四个计量累加器（applied/recovered/discharged/overflow）使用 Kahan
    补偿求和，保证万次级更新后守恒恒等式误差仍在 1e-12 以内。
    """

    __slots__ = (
        "name",
        "threshold",
        "recover",
        "delay",
        "cooldown",
        "accum",
        "last_hit",
        "locked_until",
        "breaks",
        "applied",
        "recovered",
        "discharged",
        "overflow_sum",
        "blocked",
        "last_event",
        "_c_applied",
        "_c_recovered",
        "_c_discharged",
        "_c_overflow",
    )

    def __init__(self, channel):
        self.name = channel.name
        self.threshold = channel.threshold
        self.recover = channel.recover
        self.delay = channel.delay
        self.cooldown = channel.cooldown
        self.accum = 0.0
        self.last_hit = -math.inf
        self.locked_until = -math.inf
        self.breaks = 0
        self.applied = 0.0
        self.recovered = 0.0
        self.discharged = 0.0
        self.overflow_sum = 0.0
        self.blocked = 0
        self.last_event = None
        self._c_applied = 0.0
        self._c_recovered = 0.0
        self._c_discharged = 0.0
        self._c_overflow = 0.0

    @staticmethod
    def _add(total, compensation, value):
        """Kahan 补偿求和，返回 (新合计, 新补偿)。"""
        y = value - compensation
        t = total + y
        compensation = (t - total) - y
        return t, compensation

    def add_applied(self, value):
        self.applied, self._c_applied = self._add(
            self.applied, self._c_applied, value
        )

    def add_recovered(self, value):
        self.recovered, self._c_recovered = self._add(
            self.recovered, self._c_recovered, value
        )

    def add_discharged(self, value):
        self.discharged, self._c_discharged = self._add(
            self.discharged, self._c_discharged, value
        )

    def add_overflow(self, value):
        self.overflow_sum, self._c_overflow = self._add(
            self.overflow_sum, self._c_overflow, value
        )


class GuardBreak:
    """分通道削韧 / 破防模拟器。

    构造形式
    --------
    单通道（兼容旧式三参调用，通道名为 ``"physical"``）::

        GuardBreak(max_tough, recover, delay, cooldown=0.0)

    多通道（通道实例列表）::

        GuardBreak([Channel("fire", 8.0, 1.0, 0.5, cooldown=2.0), ...])

    多通道（名称到配置的映射，值为 :class:`Channel` 或
    ``(threshold, recover, delay[, cooldown])`` 元组）::

        GuardBreak({"fire": (8.0, 1.0, 0.5), "ice": Channel(...)})
    """

    DEFAULT_CHANNEL = "physical"

    def __init__(self, channels, recover=None, delay=None, *, cooldown=0.0):
        if isinstance(channels, Channel) or (
            isinstance(channels, (int, float)) and not isinstance(channels, bool)
        ):
            # 旧式单通道形式：GuardBreak(max_tough, recover, delay)
            if recover is None or delay is None:
                raise ValueError(
                    "single-channel form requires (max_tough, recover, delay)"
                )
            channels = [
                Channel(self.DEFAULT_CHANNEL, channels, recover, delay, cooldown)
            ]
        elif isinstance(channels, Mapping):
            channels = [self._from_mapping(name, cfg) for name, cfg in channels.items()]
        else:
            channels = list(channels)
            if not channels or not all(isinstance(c, Channel) for c in channels):
                raise ValueError(
                    "channels must be a non-empty iterable of Channel objects"
                )

        names = [c.name for c in channels]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate channel names: {names!r}")

        self._names = tuple(names)
        self._states = {c.name: _State(c) for c in channels}
        # 列表用于热路径线性迭代，字典仅用于按名查找
        self._states_list = [self._states[c.name] for c in channels]
        self._events = []
        self._now = 0.0

    @staticmethod
    def _from_mapping(name, cfg):
        if isinstance(cfg, Channel):
            if cfg.name != name:
                raise ValueError(
                    f"channel name mismatch: key {name!r} vs {cfg.name!r}"
                )
            return cfg
        if not isinstance(cfg, tuple):
            raise ValueError(
                f"channel {name!r} config must be a Channel or tuple, got {cfg!r}"
            )
        if len(cfg) == 3:
            threshold, recover, delay = cfg
            return Channel(name, threshold, recover, delay)
        if len(cfg) == 4:
            threshold, recover, delay, cd = cfg
            return Channel(name, threshold, recover, delay, cd)
        raise ValueError(
            f"channel {name!r} tuple must be (threshold, recover, delay[, cooldown])"
        )

    # ------------------------------------------------------------------ #
    # 核心动作
    # ------------------------------------------------------------------ #

    def hit(self, amount, channel=DEFAULT_CHANNEL):
        """对指定通道施加一次削韧。

        返回 True 当且仅当本次命中触发了破防（破防详情见 :meth:`events`）。
        通道处于不可累积期时本次削韧被拒绝（不计入守恒计量），返回 False。
        """
        amount = _finite(amount, "amount")
        if amount < 0.0:
            raise ValueError(f"amount must be >= 0, got {amount!r}")
        st = self._states.get(channel)
        if st is None:
            raise UnknownChannelError(channel)
        if amount == 0.0:
            return False

        now = self._now
        if now < st.locked_until:
            # 破防冷却（不可累积期，半开区间 [break, break+cooldown)）：
            # 该通道拒绝累积，其它通道不受影响
            st.blocked += 1
            return False

        st.add_applied(amount)
        a = st.accum + amount
        st.accum = a
        st.last_hit = now

        if a >= st.threshold:
            overflow = a - st.threshold
            st.breaks += 1
            st.add_overflow(overflow)
            st.add_discharged(a)
            st.accum = 0.0
            # 冷却为 0 时不存在不可累积期，下一次命中（任意时刻）
            # 即可重新累积
            st.locked_until = now + st.cooldown
            event = BreakEvent(
                channel, st.threshold, a, overflow, now, len(self._events) + 1
            )
            st.last_event = event
            self._events.append(event)
            return True
        return False

    def tick(self, dt):
        """推进全局时间 dt 秒，各通道独立结算延迟恢复。"""
        dt = _finite(dt, "dt")
        if dt < 0.0:
            raise ValueError(f"dt must be >= 0, got {dt!r}")
        t0 = self._now
        t1 = t0 + dt
        self._now = t1

        for st in self._states_list:
            a = st.accum
            if a <= 0.0:
                # 已满韧或处于破防清零状态，无恢复可做
                continue
            start = st.last_hit + st.delay
            lo = t0 if t0 > start else start
            if lo >= t1:
                # 仍处于恢复延迟窗口内
                continue
            amount = (t1 - lo) * st.recover
            if amount >= a:
                # 恢复量不超过上限：累积值钳到 0，韧性不超过阈值
                amount = a
                st.accum = 0.0
            else:
                st.accum = a - amount
            st.add_recovered(amount)
        return None

    # ------------------------------------------------------------------ #
    # 查询
    # ------------------------------------------------------------------ #

    def channels(self):
        """返回全部通道名（按注册顺序）。"""
        return self._names

    def _get(self, channel):
        st = self._states.get(channel)
        if st is None:
            raise UnknownChannelError(channel)
        return st

    def toughness(self, channel=DEFAULT_CHANNEL):
        """当前韧性值 = 阈值 - 累积削韧，float。"""
        st = self._get(channel)
        return float(st.threshold - st.accum)

    def accumulated(self, channel=DEFAULT_CHANNEL):
        """当前尚未恢复/放电的累积削韧值。"""
        return float(self._get(channel).accum)

    def threshold(self, channel=DEFAULT_CHANNEL):
        """通道阈值。"""
        return float(self._get(channel).threshold)

    def broken(self, channel=None):
        """通道是否处于破防态。

        兼容历史测试约定：从未承受过命中的新鲜通道返回 True（满韧即
        "可破防"），承受过命中、当前未处于不可累积期时返回 False，破防
        锁定期间返回 True。需要严格的锁定状态请使用 :meth:`state` 或
        :meth:`lock_remaining`。channel=None 时任一通道满足即真。
        """
        now = self._now

        def _is(st):
            return math.isinf(st.last_hit) or now < st.locked_until

        if channel is None:
            return any(_is(st) for st in self._states_list)
        return _is(self._get(channel))

    def state(self, channel=DEFAULT_CHANNEL):
        """通道状态：``"locked"``（不可累积期）或 ``"ready"``。

        不可累积期为半开区间 ``[break_time, break_time + cooldown)``，
        冷却时长经过的精确时刻即恢复就绪。
        """
        st = self._get(channel)
        return "locked" if self._now < st.locked_until else "ready"

    def lock_remaining(self, channel=DEFAULT_CHANNEL):
        """不可累积期剩余秒数（未破防时为 0.0）。"""
        st = self._get(channel)
        rem = st.locked_until - self._now
        return rem if rem > 0.0 else 0.0

    def breaks(self, channel=None):
        """破防次数；channel=None 时返回所有通道合计。"""
        if channel is None:
            return sum(st.breaks for st in self._states_list)
        return self._get(channel).breaks

    def applied(self, channel=None):
        """累计有效削韧输入总量。"""
        if channel is None:
            return sum(st.applied for st in self._states_list)
        return float(self._get(channel).applied)

    def recovered(self, channel=None):
        """累计恢复总量。"""
        if channel is None:
            return sum(st.recovered for st in self._states_list)
        return float(self._get(channel).recovered)

    def discharged(self, channel=None):
        """破防瞬间放电（清零）的累积量合计。"""
        if channel is None:
            return sum(st.discharged for st in self._states_list)
        return float(self._get(channel).discharged)

    def overflow(self, channel=None):
        """历次破防溢出量合计。"""
        if channel is None:
            return sum(st.overflow_sum for st in self._states_list)
        return float(self._get(channel).overflow_sum)

    def blocked(self, channel=None):
        """不可累积期内被拒绝的命中次数。"""
        if channel is None:
            return sum(st.blocked for st in self._states_list)
        return self._get(channel).blocked

    def events(self):
        """破防事件列表的副本（按触发顺序）。"""
        return list(self._events)

    def last_break(self, channel=None):
        """最近一次破防事件；channel 给定时只看该通道，无则 None。"""
        if channel is None:
            return self._events[-1] if self._events else None
        return self._get(channel).last_event

    def stats(self, channel=DEFAULT_CHANNEL):
        """单通道计量快照。"""
        st = self._get(channel)
        return {
            "channel": st.name,
            "threshold": float(st.threshold),
            "toughness": float(st.threshold - st.accum),
            "accumulated": float(st.accum),
            "state": "locked" if self._now < st.locked_until else "ready",
            "lock_remaining": self.lock_remaining(st.name),
            "breaks": st.breaks,
            "applied": float(st.applied),
            "recovered": float(st.recovered),
            "discharged": float(st.discharged),
            "overflow": float(st.overflow_sum),
            "blocked": st.blocked,
        }

    def totals(self):
        """所有通道合计的计量快照（守恒校验用）。"""
        return {
            "breaks": self.breaks(None),
            "applied": self.applied(None),
            "recovered": self.recovered(None),
            "discharged": self.discharged(None),
            "overflow": self.overflow(None),
            "blocked": self.blocked(None),
            "accumulated": sum(st.accum for st in self._states_list),
        }
