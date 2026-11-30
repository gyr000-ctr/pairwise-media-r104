"""spawnhorde 核心 API（初始未实现，仅标准库）。"""


class SpawnHorde:
    def __init__(self, total, batch, interval):
        """构造"""
        raise NotImplementedError

    def next_batch(self, t):
        """下一批"""
        raise NotImplementedError

    def remaining(self):
        """剩余"""
        raise NotImplementedError
