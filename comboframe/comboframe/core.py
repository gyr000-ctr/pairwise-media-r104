"""comboframe 核心 API（初始未实现，仅标准库）。"""


class ComboFrame:
    def __init__(self, startup, active, recovery):
        """构造"""
        raise NotImplementedError

    def total(self):
        """总帧"""
        raise NotImplementedError

    def phase(self, frame):
        """阶段"""
        raise NotImplementedError

    def cancellable(self, frame):
        """可取消"""
        raise NotImplementedError
