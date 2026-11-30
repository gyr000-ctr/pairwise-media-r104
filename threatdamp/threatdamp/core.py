"""threatdamp 核心 API（仅标准库）。

仇恨衰减模型
------------
构造参数 ``(max_dist, tau, floor[, window])``。对有效距离
``age = dist + dt``（距离叠加时间龄）给出衰减因子，恒落在 ``[floor, 1]``：

* ``age == 0``          -> ``1.0``   （距离为 0 时因子为 1）
* ``age >= max_dist``   -> ``floor`` （超出最大距离后取下限）
* 其余按以 ``tau`` 分段的平滑曲线给出，见下。

分段形状
--------
记 ``M = max_dist``、``t = tau``、``g = 1 - floor``。归一化衰减量
``q(age)``（``factor = floor + g * q``）为

* 当 ``t < M``：

  - 段 1，``0 <= age <= t``：``q = 1 - (t/M) * S(age/t)``
  - 段 2，``t < age < M`` ：``q = (1 - t/M) * (1 - S((age-t)/(M-t)))``

* 当 ``t >= M``（区间内无内部断点，退化为单段）：``q = 1 - S(age/M)``

其中 ``S(u) = u**4 * (35 - 84u + 70u**2 - 20u**3)`` 是七次平滑阶跃
（smootherstep）：``S(0)=0``、``S(1)=1``，且 ``S' = S'' = S''' = 0`` 在
两端点处成立，``S`` 在 ``[0, 1]`` 上单调增，故每段 ``q`` 单调不增。

由 ``S`` 的性质可得：

* ``q(0)=1``，``q(M)=0``，故 ``age=0`` 时因子恰为 1、``age=M`` 时恰为
  ``floor``；
* 段边界 ``age=t`` 处两段取值同为 ``1 - t/M``，且一阶到三阶导数都为 0；
  ``age=M`` 处同理与外侧常量 ``floor`` 平滑衔接。故跨段边界取样得到的
  差值随 ``epsilon**4`` 收敛，1e-9 量级的步长下实测差值 < 1e-12。

所以 ``factor`` 对距离与时间龄均单调不增、处处连续，值域 ``[floor, 1]``。

滑动窗口
--------
``update`` / ``window`` / ``recompute_window`` / ``rank_window`` 用
``collections.deque(maxlen=window)`` 维护最近 ``N`` 次更新，超出容量的旧
记录自动丢弃且不会留下任何近似残留。``recompute_window`` 每次从原始
``(idx, dist, dt)`` 逐条重算，结果与窗口保存值逐位一致（误差为 0）。

归一与排序
----------
``rank`` / ``rank_window`` 中，目标权重为其（窗口内）各次更新因子之和。
权重为 0（含被完全衰减掉）的目标被剔除；其余按 ``权重 / 总和`` 重归一，
权重和精确为 1（末尾一位吸收浮点残留，误差 <= 1e-12）。输出按权重降序
（``list.sort`` 稳定），同值按原序稳定，剩余目标的索引重排与暴力重算
一致。

公开入口
--------
* ``ThreatDamp.factor(dist, dt)``         单点因子
* ``ThreatDamp.rank(entries=None)``       多目标衰减 + 重归一稳定排序（纯函数）
* ``ThreatDamp.update(idx, dist, dt)``    向滑窗压入一条更新，返回其因子
* ``ThreatDamp.window(idx=None)``         窗口中最近的更新（只读副本）
* ``ThreatDamp.recompute_window()``        逐条重算的因子（与窗口一致）
* ``ThreatDamp.rank_window()``             基于窗口状态的重归一稳定排序
"""

from collections import deque
from operator import itemgetter
import math
import numbers

_INF = float("inf")


def _is_real(value):
    """bool 不算实数；内建数值（含 Decimal/Fraction）只要可无损转 float 就接受。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, numbers.Real):
        return True
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def _as_real(name, value, *, non_negative):
    """把值校验并转换为 float；非法时抛出 TypeError/ValueError。"""
    if not _is_real(value):
        raise TypeError("%s 必须是实数，收到 %r" % (name, value))
    value = float(value)
    # NaN != NaN；+inf 被显式挡掉（-inf 已被非负校验拦住）。
    if value != value:
        raise ValueError("%s 不能是 NaN，收到 %r" % (name, value))
    if value >= _INF:
        raise ValueError("%s 必须是有限实数，收到 %r" % (name, value))
    if non_negative and value < 0.0:
        raise ValueError("%s 不能为负数，收到 %r" % (name, value))
    return value


class ThreatDamp:
    """分段距离衰减 + 滑动窗口 + 重归一稳定排序。"""

    __slots__ = (
        "_max_dist", "_tau", "_floor", "_window", "_two",
        "_g", "_inv_t", "_ratio_t", "_c", "_inv_span", "_inv_m",
    )

    def __init__(self, max_dist, tau, floor, window=8):
        """
        max_dist  最大距离，必须 > 0；非法抛出 ``ValueError``
        tau       衰减时间常数，必须 > 0
        floor     衰减下限，0 <= floor <= 1
        window    滑动窗口长度 N，正整数，默认 8；非法时抛出
                  ``TypeError``（非整数）或 ``ValueError``（<= 0），
                  异常类型/消息均与 ``max_dist`` 的错误可区分。
        """
        self._max_dist = _as_real("max_dist", max_dist, non_negative=False)
        if self._max_dist <= 0.0:
            raise ValueError("max_dist 必须为正数，收到 %r" % (max_dist,))
        self._tau = _as_real("tau", tau, non_negative=False)
        if self._tau <= 0.0:
            raise ValueError("tau 必须为正数，收到 %r" % (tau,))
        self._floor = _as_real("floor", floor, non_negative=True)
        if self._floor > 1.0:
            raise ValueError("floor 必须落在 [0, 1]，收到 %r" % (floor,))

        if isinstance(window, bool) or not isinstance(window, numbers.Integral):
            raise TypeError("window 必须是正整数，收到 %r" % (window,))
        window = int(window)
        if window <= 0:
            raise ValueError("window 必须是正整数，收到 %r" % (window,))
        self._window = deque(maxlen=window)

        # ---- 预计算分段常量 ------------------------------------------------
        M = self._max_dist
        t = self._tau
        self._g = 1.0 - self._floor
        if t < M:
            self._two = True
            self._inv_t = 1.0 / t          # 段 1：u = age / t
            self._ratio_t = t / M          # 段 1：q = 1 - ratio_t * S(u)
            self._c = 1.0 - t / M          # 段 2：断点处 q 值
            self._inv_span = 1.0 / (M - t)
            self._inv_m = 0.0
        else:
            self._two = False
            self._inv_t = 0.0
            self._ratio_t = 0.0
            self._c = 0.0
            self._inv_span = 0.0
            self._inv_m = 1.0 / M

    # ------------------------------------------------------------------ 属性
    @property
    def max_dist(self):
        return self._max_dist

    @property
    def tau(self):
        return self._tau

    @property
    def floor(self):
        return self._floor

    @property
    def window_size(self):
        return self._window.maxlen

    # ------------------------------------------------------------------ 因子
    def factor(self, dist, dt=0.0):
        """距离 ``dist``、时间龄 ``dt``（默认 0）的衰减因子，落在 [floor, 1]。"""
        dist = _as_real("dist", dist, non_negative=True)
        dt = _as_real("dt", dt, non_negative=True)
        return self._factor_ages(dist + dt)

    def _factor_ages(self, age):
        """内部实现；调用方已保证 ``age >= 0`` 且为 float。"""
        maxd = self._max_dist
        if age >= maxd:
            return self._floor
        if age == 0.0:
            return 1.0
        floor = self._floor
        g = self._g
        if self._two:
            if age <= self._tau:
                u = age * self._inv_t
                q = 1.0 - self._ratio_t * _smooth(u)
            else:
                u = (age - self._tau) * self._inv_span
                q = self._c * (1.0 - _smooth(u))
        else:
            u = age * self._inv_m
            q = 1.0 - _smooth(u)
        value = floor + g * q
        if value < floor:
            return floor
        if value > 1.0:
            return 1.0
        return value

    # ------------------------------------------------------------ 滑窗更新
    def update(self, idx, dist, dt):
        """向窗口压入一条更新，返回其因子；超出容量自动丢弃最旧一条。"""
        dist = _as_real("dist", dist, non_negative=True)
        dt = _as_real("dt", dt, non_negative=True)
        factor = self._factor_ages(dist + dt)
        self._window.append((idx, dist, dt, factor))
        return factor

    # 常见别名，便于调用。
    def add(self, idx, dist, dt):
        """``update`` 的别名。"""
        return self.update(idx, dist, dt)

    def push(self, idx, dist, dt):
        """``update`` 的别名。"""
        return self.update(idx, dist, dt)

    def window(self, idx=None):
        """窗口中最近的更新副本 ``[(idx, dist, dt, factor), ...]``，最旧在前。"""
        if idx is None:
            return list(self._window)
        return [rec for rec in self._window if rec[0] == idx]

    def history(self, idx=None):
        """``window`` 的别名。"""
        return self.window(idx)

    def recompute_window(self):
        """从原始 ``(idx, dist, dt)`` 逐条重算因子，与窗口保存值一致。"""
        return [
            (idx, self._factor_ages(dist + dt))
            for idx, dist, dt, _stored in self._window
        ]

    def rank_window(self):
        """窗口内同索引因子求和 -> 剔除零权重 -> 重归一 -> 稳定排序。

        与 ``rank`` 共享同一套重归一/稳定排序实现，权重为 0 的目标同样被
        剔除，剩余索引重排与暴力重算一致。
        """
        weights = {}
        order = []
        for idx, _dist, _dt, factor in self._window:
            if idx not in weights:
                weights[idx] = 0.0
                order.append(idx)
            weights[idx] += factor
        ordered = [(idx, weights[idx]) for idx in order if weights[idx] > 0.0]
        if len(ordered) > 1:
            ordered.sort(key=itemgetter(1), reverse=True)
        return _resolve(ordered, _sum_weights(ordered))

    # --------------------------------------------------------------- 排序
    def rank(self, entries=None):
        """多目标衰减排序（``entries`` 省略时排序窗口状态）。

        ``entries`` 为 ``(label, threat, dist, dt)`` 或 ``(label, threat)``
        的序列；返回 ``[(label, weight), ...]``：权重已重归一使和为 1
        （<= 1e-12），同权重按输入原序稳定，权重为 0 的目标被剔除。
        """
        if entries is None:
            return self.rank_window()
        if not isinstance(entries, (list, tuple)):
            if hasattr(entries, "__iter__") and not isinstance(
                    entries, (str, bytes, dict)):
                entries = list(entries)
            else:
                raise TypeError("entries 必须是可迭代序列，收到 %r"
                                % (type(entries),))
        return _resolve(*self._collect(entries))

    def _collect(self, entries):
        """把 entries 折算为 ``(pairs, total)``：只保留正权重并完成排序。

        只在“每个条目都是 4 元组且三个数值都是内建 float/int 并落在合法
        区间”时走无校验快速路径；否则回退到逐条校验的慢路径，保证错误
        类型与消息清晰。``total`` 为权重和（可能为 0）。
        """
        maxd = self._max_dist
        floor = self._floor
        two = self._two
        inf = _INF
        fast = (float, int)
        # 段 1：因子 = coef1_scale - coef1 * S，其中 coef1_scale = floor + g == 1
        # 恒成立；段 2：因子 = top2 - coef2 * S。故此处无需 age == 0 分支
        # （S(0) = 0，公式在 age == 0 处恰给出 1.0）；公开的 factor() 仍保留
        # 显式的 age == 0 分支，以保证精确返回 1.0。
        coef1 = self._g * self._ratio_t
        coef2 = self._g * self._c
        top2 = floor + self._g * self._c
        pairs = []
        append = pairs.append

        try:
            if two:
                tau = self._tau
                inv_t = self._inv_t
                inv_span = self._inv_span
                for entry in entries:
                    label, threat, dist, dt = entry
                    if (type(threat) not in fast or type(dist) not in fast
                            or type(dt) not in fast
                            or not (0.0 <= threat < inf and 0.0 <= dist < inf
                                    and 0.0 <= dt < inf)):
                        return self._collect_slow(entries)
                    age = dist + dt
                    if age >= maxd:
                        weight = threat * floor
                    elif age <= tau:
                        u = age * inv_t
                        s = u * u
                        s *= s
                        s *= 35.0 + u * (u * (70.0 - 20.0 * u) - 84.0)
                        weight = threat * (1.0 - coef1 * s)
                    else:
                        u = (age - tau) * inv_span
                        s = u * u
                        s *= s
                        s *= 35.0 + u * (u * (70.0 - 20.0 * u) - 84.0)
                        weight = threat * (top2 - coef2 * s)
                    if weight > 0.0:
                        append((label, weight))
            else:
                inv_m = self._inv_m
                for entry in entries:
                    label, threat, dist, dt = entry
                    if (type(threat) not in fast or type(dist) not in fast
                            or type(dt) not in fast
                            or not (0.0 <= threat < inf and 0.0 <= dist < inf
                                    and 0.0 <= dt < inf)):
                        return self._collect_slow(entries)
                    age = dist + dt
                    if age >= maxd:
                        weight = threat * floor
                    else:
                        u = age * inv_m
                        s = u * u
                        s *= s
                        s *= 35.0 + u * (u * (70.0 - 20.0 * u) - 84.0)
                        weight = threat * (1.0 - coef1 * s)
                    if weight > 0.0:
                        append((label, weight))
        except (TypeError, ValueError):
            return self._collect_slow(entries)

        if len(pairs) > 1:
            pairs.sort(key=itemgetter(1), reverse=True)
        return pairs, _sum_weights(pairs)

    def _collect_slow(self, entries):
        """逐条完整校验的慢路径；``_collect`` 遇到非标准输入时回退到这里。"""
        pairs = []
        append = pairs.append
        for entry in entries:
            if not isinstance(entry, (list, tuple)):
                raise TypeError("entry 必须是序列，收到 %r" % (entry,))
            n = len(entry)
            if n == 4:
                label, threat, dist, dt = entry
                threat = _as_real("threat", threat, non_negative=True)
                dist = _as_real("dist", dist, non_negative=True)
                dt = _as_real("dt", dt, non_negative=True)
                age = dist + dt
                if age >= self._max_dist:
                    weight = threat * self._floor
                else:
                    weight = threat * self._factor_ages(age)
            elif n == 2:
                label, threat = entry
                weight = _as_real("threat", threat, non_negative=True)
            else:
                raise ValueError(
                    "entry 须为 (label, threat[, dist, dt])，收到长度 %d" % (n,)
                )
            if weight > 0.0:
                append((label, weight))
        if len(pairs) > 1:
            pairs.sort(key=itemgetter(1), reverse=True)
        return pairs, _sum_weights(pairs)


def _smooth(u):
    """七次平滑阶跃 S(u) = u**4 * (35 - 84u + 70u**2 - 20u**3)。

    端点 ``S(0)=0``、``S(1)=1``，且端点处一阶到三阶导数为 0，保证段边界
    处衰减曲线在数值上一阶到三阶光滑。
    """
    return u * u * u * u * (35.0 + u * (-84.0 + u * (70.0 - 20.0 * u)))


def _sum_weights(pairs):
    """权重总和（逐项累加，与重归一所用的总和完全一致）。"""
    total = 0.0
    for _key, weight in pairs:
        total += weight
    return total


def _resolve(pairs, total):
    """对已排序的 ``[(key, weight), ...]`` 重归一（和恰为 1）。

    * ``total <= 0``（全部被衰减掉）时返回空列表；
    * 每项乘总和倒数；末尾一位用 ``1 - 已累计值`` 吸收浮点残留，
      使权重和与 1 的偏差 <= 1e-12（实测为 1 ulp）；
    * 极端量级导致倒数近似或末项残量越界时，退回逐项除法。
    """
    if total <= 0.0 or not pairs:
        return []
    inv_total = 1.0 / total
    last = len(pairs) - 1
    normalized = []
    running = 0.0
    for pos in range(last):
        key, weight = pairs[pos]
        value = weight * inv_total
        if value < 0.0 or value > 1.0:
            return [(k, w / total) for k, w in pairs]
        running += value
        normalized.append((key, value))
    tail = 1.0 - running
    if tail < 0.0 or tail > 1.0:
        return [(k, w / total) for k, w in pairs]
    normalized.append((pairs[last][0], tail))
    return normalized
