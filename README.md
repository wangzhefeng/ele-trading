# 电力交易算法架构

`ele-trading` 的 `dev` 分支专用于电力市场交易算法的开发与验证，面向虚拟电厂等市场参与者。核心代码位于 `src/ele_trading/`，由 `app/` 入口和 `configs/` 配置装配。

交易策略围绕已有资源和合约，覆盖预测、场景生成、头寸管理、运行优化、结算与回测。收益评价关注套利净收益、履约成本和策略风险。市场仿真与用户侧调度作为独立研究模块保留，不进入默认交易流程。

## 文档导航

| 文档 | 用途 | 权威性 |
|---|---|---|
| [策略算法框架详细设计 v6](docs/策略算法框架详细设计-v6.md) | 当前代码事实、算法审计、未退出项、目标架构和下一开发路线 | 唯一在研设计 |
| [策略算法框架详细设计 v3](docs/策略算法框架详细设计-v3.md) | 已批准的领域边界、配置和优化内核决策 | 架构决策记录 |
| [策略算法框架详细设计 v4](docs/策略算法框架详细设计-v4.md) | P0 算法增强与 P1/P2 的历史溯源 | 历史设计 |
| [应用入口说明](app/README.md) | 交易、优化及用户侧入口 | 使用说明 |
| [配置目录说明](configs/README.md) | 当前配置与加载边界 | 使用说明 |
| [测试目录说明](tests/README.md) | 测试范围、命令和验证口径 | 验证说明 |
| v0/v1/v2/v5 | 原地归档 | 仅供追溯，非当前规范 |

协作准则见 [AGENTS.md](AGENTS.md)；`CLAUDE.md` 仅提供指针，不另立规则副本。

## 项目目标

1. 形成可验证的电力市场交易算法工程闭环。
2. 统一数据时间、预测来源、场景概率、储能物理状态、结算分项和决策追踪。
3. 为储能套利、MPC、风险优化、日前/日内运行和 walk-forward 回测提供可复用基线。
4. 按 v6 路线完善报价、成交与履约流程，统一资源运行与结算输入，并以真实数据校准和验证策略。

## 当前活动链路

```text
市场 / 资产 / 气象数据
  → 数据质量与可追溯快照
  → 价格 / 负荷 / 风电 / 光伏预测
  → 联合场景生成与缩减
  → 中长期与月度头寸
  → 日前运行计划
  → 日内滚动调整
  → 单结算
  → walk-forward 回测与指标
```

当前默认链路仍使用单结算和价格接受者单 BESS 运行。Award 约束、资源实测、可选多资源日内与 synthetic-only 工程验收已接线，但多资源尚未成为正式结算主路径，双结算仍是规则库，市场仿真仍为离线原型。完整事实、未退出项和下一批次见 [v6](docs/策略算法框架详细设计-v6.md)。

## 仓库结构

```text
ele-trading/
├── src/ele_trading/
│   ├── domain/                # 领域与决策追踪契约
│   ├── data_provider/         # 市场、资产、气象数据与质量处理
│   ├── forecasting/           # 统一预测接口与基线模型
│   ├── scenario/              # 联合场景生成与缩减
│   ├── market_simulation/     # SCED/SCUC、ABM、MARL 的独立市场仿真核
│   ├── optimization/          # 共享 BESS 物理核、目标组件、统一求解出口、套利/MPC/Two-stage + CVaR
│   ├── positions/             # 中长期和月度头寸
│   ├── operations/            # 日前运行与日内滚动
│   ├── markets/               # MarketMode 协议、共享配置子对象、单/双结算插件
│   ├── demand_response/       # 独立 DR 经济性评估
│   ├── trading/               # 活动交易编排、事件链与 demo fixtures
│   ├── backtest/              # walk-forward 回测与指标
│   ├── user_side_dispatch/    # 用户侧/分布式/CVXPY 调度（独立领域能力）
│   └── utils/                 # 时间、数据对齐、IO、数值和日志工具
├── app/                       # 项目级入口
├── configs/                   # 交易、优化及用户侧入口配置
├── data/                      # 样例、fixture 和兼容数据
├── docs/                      # v6 当前路线、v3 架构决策和历史资料
├── tests/                     # 单元、集成、结构和入口测试
├── AGENTS.md                  # 通用协作准则
└── CLAUDE.md                  # 文档指针
```

## 当前能力摘要

### 数据与预测

- `MarketDataSnapshot` 记录市场、scope、`as_of`、版本、质量标记和观测来源。
- `ForecastRequest` / `ForecastResult` 统一价格、负荷、天气和风光预测边界。
- 现有预测实现以工程基线、兼容模型和外部 adapter 边界为主，不代表生产预测精度。

### 场景与优化

- 联合场景支持 LHS、Monte Carlo、相关性注入和 Wasserstein L1 后向缩减。
- 活动优化包含 BESS 套利、MPC 和 Two-stage + CVaR，全部构建在统一共享 BESS 物理核之上，共用目标组件层、结果提取与 typed 求解出口。
- 日前运行支持可选 CVaR 和 DR 联合优化；日内支持冻结已执行前缀、滚动重优化与受控回退。

### 市场与回测

- 单结算链覆盖中长期差价、实时电能、回收、DR、退化和执行调整等分项。
- 中长期、月度和独立 DR 决策当前主要是透明启发式基线。
- 回测提供无储能、确定性、风险和 oracle 对照；仅 oracle 可以使用未来实际值。

## 活动入口

从项目根目录运行：

```bash
uv sync --locked --extra dev --extra weather --extra archived-user-side
# 首次运行 demo 时准备样例；已有同名数据请跳过，生成器会覆盖同名 CSV。
mkdir -p data/trading/prices
cp -n tests/fixtures/prices/*.csv data/trading/prices/
uv run --no-sync python -c "from ele_trading.trading.demo_fixtures import main; main()"
uv run --no-sync python app/optimization/run_bess_arbitrage.py
uv run --no-sync python app/optimization/run_mpc_demo.py
uv run --no-sync python app/optimization/run_two_stage_skeleton.py
uv run --no-sync python app/trading/run_pipeline.py
uv run --no-sync python app/trading/run_backtest.py
```

可选研究工具（Jupyter、Matplotlib、Seaborn）按需加装 `--extra research`。入口与配置见 [app/README.md](app/README.md) 与 [configs/README.md](configs/README.md)。

## 验证

从干净工作区运行（无需准备 demo 数据）：

```bash
uv sync --locked --extra dev --extra weather --extra archived-user-side
uv run --no-sync python -m pytest -q -o addopts= -W error::RuntimeWarning
```

[测试分层](tests/README.md)区分领域、集成和性能验证。工程回归不证明生产效果，验收条件见 [v6 §8](docs/策略算法框架详细设计-v6.md)。

## 当前实现状态

- 单结算样例主链已形成可运行闭环，决策全程经事件链可追踪。
- 预测时间契约、场景概率、BESS 运行计划、结算分项和事件链完整性已有活动测试保护。
- 市场配置、结算和价格角色已插件化；头寸、运行和报价策略尚未成为完整的 MarketProfile 可替换策略；规则驱动 Bid→Award→资源履约→结算闭环属于 v6 后续批次。
- 配置为六子对象组合式 typed config + `schema_version`；BESS 物理核、目标组件、求解出口与结果提取已四层拆分。
- 用户侧调度已恢复为独立领域能力；需量控制的经济规则待业务侧确认。

## 数据边界

`data/` 中的人工样例、fixture、模拟数据和兼容数据只用于接口验证、demo 和回归测试，不代表真实市场数据，不能直接用于生产策略评估。

## 文档维护

- 当前代码事实、实施状态、验证快照或下一批次变化时更新 [v6](docs/策略算法框架详细设计-v6.md)。
- 已批准的领域边界、配置或优化内核决策变化时更新 [v3 设计](docs/策略算法框架详细设计-v3.md)。
- 入口、配置或测试变化时同步更新对应 README。
- 历史文档不得重新作为当前需求、实现约束或验收依据。
