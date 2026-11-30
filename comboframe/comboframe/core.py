"""comboframe 核心 API（仅标准库）。

帧模型
------
帧 ``i`` 占据时间区间 ``[i, i+1)``。三段（startup / active / recovery）按顺序
拼成半开时间轴 ``[0, total)``，边界为::

    b0 = 0
    b1 = startup
    b2 = startup + active
    b3 = total

帧 ``i`` 的阶段即满足 ``b_k <= i < b_{k+1}`` 的段（边界处归后段，半开语义）。
所有时间比较在浮点情形下以 ``EPS = 1e-12`` 为容差；整数数据全程精确。

取消窗口
--------
每个窗口是 *段内* 半开区间 ``[start, end)``，坐标为相对该段起点的局部帧号，
绑定一个任意可哈希的目标标识 ``target``。不同目标的窗口彼此独立；同一目标可
注册多个窗口（并集）。窗口外的帧对该目标不可取消。

速度缩放
--------
``scaled(rate)`` 返回时长与窗口端点整体乘 ``rate`` 的新对象：缩放后帧 ``f'``
对应未缩放时刻 ``f' / rate``（见 ``remap`` / ``source_frame``）。
"""

from bisect import bisect_right
import math

__all__ = [
    "EPS",
    "PHASES",
    "DEFAULT_TARGET",
    "ComboFrame",
    "ComboFrameError",
    "InvalidDurationError",
    "ZeroTotalError",
    "InvalidPhaseError",
    "WindowBoundsError",
    "InvalidSpeedError",
    "ZeroSpeedError",
    "InvalidFrameError",
    "FrameOutOfRangeError",
]

#: 浮点时间比较容差。
EPS = 1e-12

#: 阶段名（顺序即段序号）。
PHASES = ("startup", "active", "recovery")

#: 构造时默认注册的取消目标（窗口覆盖整个 active 段）。
DEFAULT_TARGET = "cancel"


# ---------------------------------------------------------------------------
# 可区分的异常类型：全部继承 ValueError，故 ``except ValueError`` 仍可捕获。
# ---------------------------------------------------------------------------
class ComboFrameError(ValueError):
    """comboframe 所有错误的基类。"""


class InvalidDurationError(ComboFrameError):
    """段时长非法（非数值、NaN/Inf、负数或单个段为 0）。"""


class ZeroTotalError(InvalidDurationError):
    """总帧数为 0。"""


class InvalidPhaseError(ComboFrameError):
    """阶段名 / 段序号无法识别。"""


class WindowBoundsError(ComboFrameError):
    """取消窗口越出所属段的范围。"""


class InvalidSpeedError(ComboFrameError):
    """速度倍率非法（非数值、NaN/Inf 或负数）。"""


class ZeroSpeedError(InvalidSpeedError):
    """速度倍率为 0。"""


class InvalidFrameError(ComboFrameError):
    """帧号非法（非数值、NaN/Inf）。"""


class FrameOutOfRangeError(InvalidFrameError):
    """帧号落在 ``[0, total)`` 之外。"""


def _is_number(x):
    # bool 是 int 的子类，但帧号 / 时长不接受布尔值。
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _check_duration(value, name):
    if not _is_number(value) or not math.isfinite(value):
        raise InvalidDurationError("%s 必须为有限数值，得到 %r" % (name, value))
    return value


def _phase_index(phase):
    """把阶段名 / 段序号规范化为 0/1/2。"""
    if isinstance(phase, str):
        if phase in PHASES:
            return PHASES.index(phase)
    elif _is_number(phase) and float(phase) in (0.0, 1.0, 2.0):
        return int(phase)
    raise InvalidPhaseError("未知阶段 %r，应为 %s 之一" % (phase, ", ".join(PHASES)))


def _check_rate(rate):
    if not _is_number(rate) or not math.isfinite(rate):
        raise InvalidSpeedError("速度倍率必须为有限数值，得到 %r" % (rate,))
    if rate == 0:
        raise ZeroSpeedError("速度倍率不能为 0")
    if rate < 0:
        raise InvalidSpeedError("速度倍率必须为正，得到 %r" % (rate,))
    return rate


class ComboFrame:
    """三段式连段帧数据。

    Parameters
    ----------
    startup, active, recovery:
        三段时长（帧）。均须为正的有限数值；三者之和即总帧数。
    windows:
        可选的窗口序列，每项为 ``(target, phase, start, end)``，表示目标
        ``target`` 在 ``phase`` 段内的半开取消窗口 ``[start, end)``（局部帧号）。
    default_window:
        是否默认注册覆盖整个 active 段的取消目标 :data:`DEFAULT_TARGET`。
    """

    def __init__(self, startup, active, recovery, windows=None, *, default_window=True):
        startup = _check_duration(startup, "startup")
        active = _check_duration(active, "active")
        recovery = _check_duration(recovery, "recovery")

        total = startup + active + recovery
        # 总帧数为 0 是独立可区分的错误，优先于单段为 0 判定。
        if abs(total) <= EPS:
            raise ZeroTotalError("总帧数为 0：三段时长之和必须为正")
        for name, value in (("startup", startup), ("active", active),
                            ("recovery", recovery)):
            if value <= 0:
                raise InvalidDurationError("%s 段时长必须为正，得到 %r" % (name, value))

        self._dur = (startup, active, recovery)
        self._total = total
        # 分段边界：由时长累加得到，天然精确（浮点误差仅来自运算本身）。
        self._bounds = (0, startup, startup + active, total)
        self._windows = []
        self._source = None
        self._rate = 1.0

        if windows:
            for target, phase, start, end in windows:
                self.add_window(target, phase, start, end)
        if default_window:
            self.add_window(DEFAULT_TARGET, "active", 0, active)

    # ------------------------------------------------------------------
    # 基础属性
    # ------------------------------------------------------------------
    def total(self):
        """总帧数（整数时长时返回 ``int``）。"""
        return self._total

    def durations(self):
        """三段时长 ``(startup, active, recovery)`` 的副本。"""
        return self._dur

    def boundaries(self):
        """分段边界 ``(0, startup, startup+active, total)``。"""
        return self._bounds

    def frame_count(self):
        """有效帧数量，即 ``ceil(total)``（帧号取自 ``0..frame_count-1``）。"""
        return int(math.ceil(self._total - EPS))

    def windows(self):
        """已注册窗口 ``(target, phase_index, start, end)`` 的副本列表。"""
        return list(self._windows)

    # ------------------------------------------------------------------
    # 取消窗口
    # ------------------------------------------------------------------
    def add_window(self, target, phase, start, end):
        """注册段内半开取消窗口 ``[start, end)``（局部帧号），返回自身。

        窗口必须满足 ``0 <= start <= end <= 段时长``，否则抛出
        :class:`WindowBoundsError`。不同目标的窗口互相独立。
        """
        if target is None:
            raise InvalidPhaseError("取消目标不能为 None")
        idx = _phase_index(phase)
        if not (_is_number(start) and math.isfinite(start) and
                _is_number(end) and math.isfinite(end)):
            raise WindowBoundsError("窗口端点必须为有限数值，得到 %r, %r" % (start, end))
        duration = self._dur[idx]
        if start < -EPS or end > duration + EPS or start > end + EPS:
            raise WindowBoundsError(
                "窗口 [%r, %r) 越出 %s 段（时长 %r）"
                % (start, end, PHASES[idx], duration))
        self._windows.append((target, idx, start, end))
        return self

    add_cancel_window = add_window

    def remove_windows(self, target=None):
        """移除指定目标的全部窗口；``target=None`` 时清空所有窗口。"""
        if target is None:
            self._windows = []
        else:
            self._windows = [w for w in self._windows if w[0] != target]
        return self

    # ------------------------------------------------------------------
    # 帧查询
    # ------------------------------------------------------------------
    def _check_frame(self, frame):
        if not _is_number(frame):
            raise InvalidFrameError("帧号必须为数值，得到 %r" % (frame,))
        if not math.isfinite(frame):
            raise InvalidFrameError("帧号必须有限，得到 %r" % (frame,))
        if frame < -EPS or frame >= self._total - EPS:
            raise FrameOutOfRangeError(
                "帧号 %r 超出范围 [0, %r)" % (frame, self._total))
        return frame

    def _phase_index_at(self, frame):
        # 边界容差：距边界 <= EPS 的时刻归入后一段（半开边界的稳定化）。
        idx = bisect_right(self._bounds, frame + EPS) - 1
        if idx < 0:
            idx = 0
        elif idx > 2:
            idx = 2
        return idx

    def phase(self, frame):
        """返回帧所属阶段名 ``'startup' | 'active' | 'recovery'``。"""
        frame = self._check_frame(frame)
        return PHASES[self._phase_index_at(frame)]

    def targets(self, frame):
        """返回帧上可取消目标的 ``frozenset``（窗口外目标不出现）。"""
        frame = self._check_frame(frame)
        hit = set()
        for target, idx, start, end in self._windows:
            lo = self._bounds[idx] + start
            hi = self._bounds[idx] + end
            # 半开 [lo, hi)，边界处带 EPS 稳定化。
            if frame >= lo - EPS and frame < hi - EPS:
                hit.add(target)
        return frozenset(hit)

    def query(self, frame):
        """帧 -> ``(阶段名, 可取消目标集合)``。"""
        frame = self._check_frame(frame)
        idx = self._phase_index_at(frame)
        hit = set()
        for target, w_idx, start, end in self._windows:
            lo = self._bounds[w_idx] + start
            hi = self._bounds[w_idx] + end
            if frame >= lo - EPS and frame < hi - EPS:
                hit.add(target)
        return PHASES[idx], frozenset(hit)

    frame_info = query

    def cancellable(self, frame, target=None):
        """该帧是否可取消。

        不传 ``target`` 时：是否存在任意可取消目标，返回严格的 ``True/False``。
        传入 ``target`` 时：该特定目标在当前帧是否处于其某个窗口内。
        """
        hit = self.targets(frame)
        if target is None:
            return bool(hit)
        return target in hit

    def simulate(self):
        """逐帧状态机模拟。

        独立于 :meth:`query` 的线性推进实现：阶段指针只随帧前移，窗口逐帧
        判定。返回 ``[(阶段名, frozenset(目标)), ...]``，长度为
        :meth:`frame_count`，可与逐帧 :meth:`query` 结果逐项核对。
        """
        result = []
        phase_idx = 0
        bounds = self._bounds
        for i in range(self.frame_count()):
            while phase_idx < 2 and i + EPS >= bounds[phase_idx + 1]:
                phase_idx += 1
            hit = set()
            for target, w_idx, start, end in self._windows:
                lo = bounds[w_idx] + start
                hi = bounds[w_idx] + end
                if i >= lo - EPS and i < hi - EPS:
                    hit.add(target)
            result.append((PHASES[phase_idx], frozenset(hit)))
        return result

    # ------------------------------------------------------------------
    # 速度缩放
    # ------------------------------------------------------------------
    def scaled(self, rate):
        """按速度倍率返回缩放后的新 :class:`ComboFrame`。

        缩放后帧 ``f'`` 对应未缩放时刻 ``f' / rate``（见 :meth:`source_frame`
        与 :meth:`remap`）：对任意原帧 ``i``，缩放对象在帧 ``i*rate`` 上的
        查询结果与原对象在帧 ``i`` 上一致。
        """
        rate = _check_rate(rate)
        scaled_windows = [
            (target, idx, start * rate, end * rate)
            for target, idx, start, end in self._windows
        ]
        clone = ComboFrame(
            self._dur[0] * rate,
            self._dur[1] * rate,
            self._dur[2] * rate,
            windows=scaled_windows,
            default_window=False,
        )
        clone._source = self
        clone._rate = rate
        return clone

    scale = scaled

    @property
    def rate(self):
        """本对象相对源对象的速度倍率（未缩放时为 1.0）。"""
        return self._rate

    @property
    def source(self):
        """缩放前的源对象；未缩放时为 ``None``。"""
        return self._source

    def source_frame(self, frame):
        """缩放帧号 -> 未缩放时刻（``frame / rate``）。"""
        frame = self._check_frame(frame)
        return frame / self._rate

    @staticmethod
    def remap(frame, rate):
        """通用重映射：缩放帧号 ``frame`` 在倍率 ``rate`` 下的未缩放时刻。"""
        if not _is_number(frame) or not math.isfinite(frame):
            raise InvalidFrameError("帧号必须为有限数值，得到 %r" % (frame,))
        return frame / _check_rate(rate)
