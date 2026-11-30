"""bufftimer 核心 API（初始未实现，仅标准库）。"""


class BuffTimer:
    def __init__(self, stack, cap):
        """构造"""
        raise NotImplementedError

    def apply(self, name, dur):
        """施加"""
        raise NotImplementedError

    def tick(self, dt):
        """推进"""
        raise NotImplementedError

    def layers(self, name):
        """层数"""
        raise NotImplementedError
