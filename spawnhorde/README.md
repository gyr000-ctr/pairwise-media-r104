# spawnhorde

## 题面（可直接粘贴）

成群刷怪（分批 + 同步窗口 + 预算）。约束：分批数量与解析式 ≤1e-12 且总数为预算上限；同批怪在同一帧生成（同步窗口可测）；批间隔不小于下限（不得为零间隔）；预算耗尽后返回空且不再计数（≤1e-12）；1 万次不超过 400 ms；非法批大小可区分报错。 工作目录为仓库内的 spawnhorde/。 验收：cd spawnhorde && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd spawnhorde && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
