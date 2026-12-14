# 电力交易算法测试

按被测职责组织，文件名不用开发阶段或版本号。模块行为放在 `tests/<领域>/`，共享输入就近维护。跨领域流程、工程边界、性能预算分别放在 `integration/`、`architecture/`、`performance/`。

## 从干净工作区执行

```bash
uv sync --locked --extra dev --extra weather --extra archived-user-side
uv run --no-sync python -m pytest -q
uv run --no-sync python -m pytest -q -o addopts= -W error::RuntimeWarning
```

`archived-user-side` 是兼容的可选依赖组名，用户侧调度是活动领域。默认只排除 `slow`；第二条 pytest 命令包含性能预算。测试不要求安装 `research`。

| 验证范围 | 在上述环境运行 |
|---|---|
| 快速回归：领域算法、架构、市场仿真、用户侧调度 | `uv run --no-sync python -m pytest -q -m "not integration and not slow"` |
| 导入方向、插件隔离、可选依赖与 YAML 加载 | `uv run --no-sync python -m pytest -q tests/architecture` |
| 交易编排、回测、入口子进程与跨模块验证 | `uv run --no-sync python -m pytest -q -m integration` |
| 日前、日内、逐日回测、两阶段优化与分位预测预算 | `uv run --no-sync python -m pytest -q -m slow` |

## 数据与验收

- `fixtures/prices/` 保存历史示例价格（提交 `18a14ab` 的 `data/raw/`），不是实际报价。日清分样例由 `ele_trading.trading.demo_fixtures` 用固定种子在 pytest 临时目录生成。入口测试使用脚本、配置和源码副本，不读取或覆盖本地 `data/` 与 `results/`。
- 优化测试核对功率、电量、SOC、目标值与失败状态；预测和交易测试核对决策时点、版本、履约和结算。不能用求解成功替代业务断言。
- 样例回归不证明真实市场收益或生产资格，验收边界见 [v6 §8](../docs/策略算法框架详细设计-v6.md)。迁移或合并测试时核对 pytest 用例 ID 与断言去向。
