"""threatdamp 核心 API（初始未实现，仅标准库）。"""


class ThreatDamp:
    def __init__(self, max_dist, tau, floor):
        """构造"""
        raise NotImplementedError

    def factor(self, dist, dt):
        """因子"""
        raise NotImplementedError

    def rank(self, entries):
        """排序"""
        raise NotImplementedError
