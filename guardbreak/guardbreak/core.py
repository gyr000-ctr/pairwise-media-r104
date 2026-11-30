"""guardbreak 核心 API（初始未实现，仅标准库）。"""


class GuardBreak:
    def __init__(self, max_tough, recover, delay):
        """构造"""
        raise NotImplementedError

    def hit(self, amount):
        """削韧"""
        raise NotImplementedError

    def tick(self, dt):
        """推进"""
        raise NotImplementedError

    def broken(self):
        """是否破防"""
        raise NotImplementedError
