# bufftimer

## 题面（可直接粘贴）

Buff 计时（叠加规则 + 刷新/独立）。约束：同 buff 按叠加策略（刷新/独立/取最大）逐条可测；独立叠加时剩余时长各自递减且总时长为和（≤1e-9）；到期移除恰好一次；层数上限生效且超出丢弃最旧（≤1e-12）；10 万次更新不超过 400 ms；非法时长可区分报错。 工作目录为仓库内的 bufftimer/。 验收：cd bufftimer && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd bufftimer && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
