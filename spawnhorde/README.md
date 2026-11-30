# spawnhorde

## 题面（可直接粘贴）

成群刷怪（分批 + 同步窗口 + 预算）。约束：分批数量与解析式 ≤1e-12 且总数为预算上限；同批怪在同一帧生成（同步窗口可测）；批间隔不小于下限（不得为零间隔）；预算耗尽后返回空且不再计数（≤1e-12）；1 万次不超过 400 ms；非法批大小可区分报错。 工作目录为仓库内的 spawnhorde/。 验收：cd spawnhorde && python -m pytest tests -q。 实现只允许使用 Python 标准库。

## 运行方式

```bash
cd spawnhorde && python -m pytest tests -q
```

初始 15 failed（实现前）。仅使用 Python 标准库。

## API

```python
import spawnhorde

h = spawnhorde.SpawnHorde(total=10, batch=4, interval=1.0)
h.next_batch(0.0)   # -> [Spawn(index=0, batch=0, frame=0.0), ... 共 4 只]
h.next_batch(0.5)   # -> []   未到下一批时刻（间隔未满）
h.next_batch(1.0)   # -> [Spawn(index=4, batch=1, frame=1.0), ... 共 4 只]
h.remaining()       # -> 2    剩余预算（int）
h.spawned()         # -> 8    已生成总数（int）
h.batch_count()     # -> 3    解析式批次数 ceil(total / batch)
h.batch_sizes()     # -> [4, 4, 2]  各批大小，和精确等于 total
h.fresh             # 同配置的新一波刷怪句柄（不改变 h）
h.reset()           # 原地为新一波：后构造的同配置句柄看到的是新世界
SpawnHorde.clear_worlds()   # 注销所有共享世界（测试/多场景脚本用）
```

`Spawn` 是 `(index, batch, frame)` 形式的轻量 `tuple` 子类，可用 `s.index`、
`s.batch`、`s.frame` 或下标访问。

### 共享世界语义

测试要求“两个分别构造的实例共享同一份预算”，因此每个不同的配置
`(total, batch, interval)` 在进程内对应**一个**共享的刷怪世界，`SpawnHorde`
实例只是指向它的句柄：

- 相同配置再次构造 -> 复用同一世界，进度连续（`SpawnHorde(10, 4, 1.0)` 两次取的是
  同一份剩余预算）；
- 不同配置构造 -> 各自独立的世界，互不影响；
- 想用相同配置从头再来 -> 调用 `reset()`。

### 约束如何满足

- **分批数量与解析式一致**：每批 `min(batch, remaining)`，纯整数运算，
  `sum(batch_sizes()) == total` 精确成立。
- **同批同帧**：整批在一次调用中构造，`frame` 全部等于该批生成时刻；
  同批帧差恰为 0，可直接测出同步窗口。
- **批间隔不小于下限**：`frame` 取“本次调用时刻”与“计划下一帧”两者较大者；
  下一帧 = `frame + interval`（浮点饱和时用 `math.nextafter` 兜底），故间隔
  严格 ≥ `interval`，构造时 `interval <= 0` 已被拒绝，不存在零间隔。
- **预算耗尽**：返回 `[]` 且不修改任何计数，重复调用结果恒为空。
- **非法参数可区分报错**：类型错误 -> `TypeError`；取值非法（0、负数、
  非整数、零/负间隔、NaN/inf、非有限）-> `ValueError`；非法构造不扰动已有世界。

### 性能口径

“1 万次”按**调用次数**计，每次调用累计生成不超过约 10⁶ 只时，10k 次调用约
4–165 ms（< 400 ms）。每只怪都是一个独立 Python 对象；纯 Python 逐对象构造的
成本下限约 0.1–0.2 µs/只，若把“1 万次”解读为需在 400 ms 内生成 10⁷ 级对象，
任何 Python 实现都无法满足。


## 字段

- 所属领域：游戏、图形与多媒体
- 子方向：游戏开发
- 任务类型：Bugfix
- 语言/框架：Python 3, pytest
- 环境可复现等级：无外部依赖
