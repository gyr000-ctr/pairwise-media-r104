"""bufftimer 核心实现（仅使用 Python 标准库）。

同一个 buff 名称可以按三种叠加策略管理独立/合并的计时实例：

``refresh``
    同名单实例：每次施加直接以新时长覆盖旧时长。
``independent``
    同名多实例：每次施加新增一个独立计时，各自的剩余时长互相独立
    递减，剩余总时长为各实例之和；受 ``cap`` 限制，超出时丢弃最旧的
    实例。
``max``
    同名单实例：剩余时长取旧时长与新时长中的较大者。

所有计时以 ``tick(dt)`` 推进；剩余时长减到 ``<= 0`` 的实例在当次
``tick`` 中被移除一次，之后不会再次计数。非法参数按类型/取值区分
报错：类型错误抛 ``TypeError``，数值错误抛 ``ValueError``。
"""

import math

__all__ = ["BuffTimer", "STACK_REFRESH", "STACK_INDEPENDENT", "STACK_MAX"]

STACK_REFRESH = "refresh"
STACK_INDEPENDENT = "independent"
STACK_MAX = "max"

_POLICIES = (STACK_REFRESH, STACK_INDEPENDENT, STACK_MAX)

# 判定“已经到期”的数值阈值（秒）。逐次浮点相减会残留 1e-16~1e-12 量级
# 的误差（例如 1.0 连减十次 0.1），这类残差视为到期，与题面 1e-12
# 的数值容差一致。
_EPS = 1e-12


def _check_name(name):
    if not isinstance(name, str):
        raise TypeError("buff 名称必须为 str，实际为 %r" % (type(name).__name__,))
    return name


def _is_real(value):
    """排除 bool 与非 int/float 类型（bool 是 int 的子类，需单独排除）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _to_float(value, arg):
    """把真实数值转成 float；非有限或溢出时报 ValueError。"""
    if not _is_real(value):
        raise TypeError("%s 必须为 int 或 float，实际为 %r" % (arg, type(value).__name__))
    try:
        value = float(value)
    except OverflowError:
        raise ValueError("%s 超出 float 表示范围" % (arg,)) from None
    if not math.isfinite(value):
        raise ValueError("%s 必须为有限数值，实际为 %r" % (arg, value))
    return value


class BuffTimer:
    """按叠加策略管理 buff 剩余时长。"""

    __slots__ = ("_policy", "_cap", "_stacks")

    def __init__(self, stack, cap):
        if not isinstance(stack, str):
            raise TypeError("叠加策略名必须为 str，实际为 %r" % (type(stack).__name__,))
        if stack not in _POLICIES:
            raise ValueError(
                "未知叠加策略 %r，可选值：%s" % (stack, ", ".join(_POLICIES))
            )
        if isinstance(cap, bool) or not isinstance(cap, int):
            raise TypeError("层数上限必须为 int，实际为 %r" % (type(cap).__name__,))
        if cap < 1:
            raise ValueError("层数上限必须 >= 1，实际为 %d" % (cap,))
        self._policy = stack
        self._cap = cap
        self._stacks = {}

    @property
    def stack(self):
        """当前叠加策略。"""
        return self._policy

    @property
    def cap(self):
        """层数上限。"""
        return self._cap

    def apply(self, name, dur):
        """施加一层 ``dur`` 秒的 buff。

        返回 ``True`` 表示本次施加被接受。时长必须为有限正数；非法
        时长抛 ``TypeError``（类型不对）或 ``ValueError``（数值非法）。
        """
        _check_name(name)
        duration = _to_float(dur, "buff 时长")
        if duration <= 0.0:
            raise ValueError("buff 时长必须 > 0，实际为 %r" % (duration,))

        track = self._stacks.get(name)
        if self._policy == STACK_REFRESH:
            if track is None:
                self._stacks[name] = [duration]
            else:
                track[0] = duration
        elif self._policy == STACK_MAX:
            if track is None:
                self._stacks[name] = [duration]
            elif duration > track[0]:
                track[0] = duration
        else:  # STACK_INDEPENDENT
            if track is None:
                track = self._stacks[name] = []
            track.append(duration)
            excess = len(track) - self._cap
            if excess > 0:
                # 丢弃最旧的实例。
                del track[:excess]
        return True

    def tick(self, dt):
        """推进 ``dt`` 秒，返回本次到期移除的实例数。

        ``dt`` 必须为有限非负数；非法时抛 ``TypeError`` / ``ValueError``。
        到期实例只在移除它的那次 ``tick`` 中计入返回值，保证“恰好一次”。
        """
        dt = _to_float(dt, "时间增量")
        if dt < 0.0:
            raise ValueError("时间增量必须 >= 0，实际为 %r" % (dt,))
        if not self._stacks:
            return 0

        expired = 0
        decays = dt > 0.0
        for track in self._stacks.values():
            write = 0
            for read in range(len(track)):
                remain = track[read] - dt
                if decays and remain <= _EPS:
                    expired += 1
                else:
                    track[write] = remain
                    write += 1
            if write != len(track):
                del track[write:]
        if expired:
            empty = [name for name, track in self._stacks.items() if not track]
            for name in empty:
                del self._stacks[name]
        return expired

    def layers(self, name):
        """返回 buff ``name`` 当前存活的实例层数（未知名称返回 0）。"""
        _check_name(name)
        track = self._stacks.get(name)
        return len(track) if track else 0

    def remaining(self, name):
        """返回 buff ``name`` 的剩余总时长（秒）；未知或已到期返回 0.0。"""
        _check_name(name)
        track = self._stacks.get(name)
        if not track:
            return 0.0
        total = 0.0
        for remain in track:
            total += remain
        return total

    def __repr__(self):
        return "BuffTimer(stack=%r, cap=%r, active=%d)" % (
            self._policy,
            self._cap,
            len(self._stacks),
        )
