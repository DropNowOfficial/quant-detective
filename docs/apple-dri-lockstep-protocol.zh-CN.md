# Apple 职能制工程分工与 ANPP 锁步移交协议（Quant Detective 专版）

量化仓库接入多 Agent 后，最常见的腐化路径是“全栈工单包干”：单个编码 Agent 为了让某条新选股规则跑通，顺手修改网络抓取重试、绕过报价新鲜度校验、在盯盘状态机里硬塞特判参数，最后改写通知文案。代码量成倍膨胀，前视偏差（Look-ahead Bias）与样本内过拟合却无人兜底。

本协议借鉴 [Podolny & Hansen《How Apple Is Organized for Innovation》](https://www.apple.com/careers/pdf/HBR_How_Apple_Is_Organized_For_Innovation-4.pdf) 中总结的苹果公司核心工程制度，将模块写权限按专业纵深切开，并通过 `scripts/check_dri_boundary.py` 执行机械校验。

## 一、从 Apple 工程机制提炼的四条量化研发硬规则

1. **按技术专业层纵向切分写权限，废除“策略全栈 Agent”**：苹果不按独立事业部拆分全套研发，全公司只有一个相机团队、一个芯片团队、一个系统团队。映射至本仓库，目录写权限按“数据与时点、因子与微结构、风控与体制门控、独立归因审计、发布与冒烟”纵向切开，跨层仅通过确定性字典/数据契约交互。
2. **单一直接责任人（DRI），废除圆桌折中**：任何文件与线上阈值旁只有一个责任角色。研究端认为信号强、风控端认为回撤失控时，绝不折中凑一个模糊阈值；下游 DRI 拥有明确的准入拒签权（Veto）。
3. **ANPP 硬件级准入评审（未过前序证伪禁碰生产目录）**：把 `market_data/` 视为硬件开模区。任何新因子（季频质量排雷、周/日频双因子 PEAD、60 日正交残差动量）在 `research_lab/` 完成时点无偏验证（EVT）与双边 `>= 15 bps` 扣费压力测试（DVT）前，严禁触碰 `market_data/` 生产文件。
4. **复杂度预算与 90% 淘汰率**：立项先交不超过 500 字的《市场定价偏差假设卡》（写清对手盘是谁、为何定价滞后、何种环境下必然失效）。单因子自由参数上限为 `3` 个；每增一条过滤规则须通过反事实账本证明净增值，或淘汰一条旧规则。

## 二、五大互斥职能席位（DRI Lanes）管辖边界

| 席位代号 | 映射角色 | 允许修改路径（由 `scripts/check_dri_boundary.py` 校验） | 禁止越权红线与交付验收凭证 |
| :--- | :--- | :--- | :--- |
| **`[DRI:Data]` 数据与时点官** | `LEDGER` | `market_data/transport.py`、`quote_validity.py`、`providers.py`、`time_machine/*` | 禁定义选股权重或风控阈值；确保离线回放与实时拉取时点一致，缺失时间戳一律硬拒收 |
| **`[DRI:Alpha]` 因子与微结构官** | `VECTOR` | `research_lab/*`、`market_data/features.py` | 禁直接发外部请求或改 `us_watch.py`；交付无副作用纯函数算子及 `>= 15 bps` 扣费、参数 `±15%` 扰动报告 |
| **`[DRI:Risk]` 风控与体制门控官** | `SKEPTIC` | `market_data/us_watch.py`、`validation_kernel/*` | 仅拥有收缩权限（降级、截断、熔断、限仓），严禁放大弱信号；确保 `publication_event` 二次复核零分叉 |
| **`[DRI:Audit]` 归因与否决审计官** | `SKEPTIC` / `ATLAS` | `market_data/signal_audit.py`、`failure_museum/*` | 自己不写因子与风控规则；只读审计 `signal_ledger.jsonl` 放行与拦截双组表现，签发 `PROMOTE_QSL3` 或 `VETO_REBUILD` |
| **`[DRI:Release]` 发布与冒烟官** | `ATLAS` | `smoke_check.py`、`*_alerts.py`、`.github/*`、`scripts/*`、`AGENTS.md` | 通知脚本零选股逻辑，且执行体积冻结（新增 1 行投递代码须净删 `>= 1.5` 行旧代码），保障 `make verify` 全绿 |

## 三、ANPP 五阶锁步移交与退回路由（Lockstep Handoff）

| ANPP 阶段 | 签字流转顺位 | 放行硬凭证 | 拒签触发条件与退回目标 |
| :--- | :--- | :--- | :--- |
| **P0 概念立项** | `Alpha` / `Risk` 提议 → `Audit` 初审 | 500 字假设卡与证伪红线 | 事后看图编故事或自由参数 `> 3` 个 → 退回提议人重写或直接作废 |
| **EVT 时点验证** | `Data` 签契约 → `Alpha` 交回测 | PIT 时间戳核验与正交残差报告 | 检出财报/8-K 未来函数（跨级清零退回 `Data`）；邻域微调即崩溃（退回 `Alpha`） |
| **DVT 摩擦与门控联调** | `Alpha` 扣费测算 → `Risk` 接入门控 | 双倍滑点压力单与极端行情回放单 | 扣费后净超额归零（退回 `Alpha`）；板块踩踏期尾部 MAE 失控（退回 `Risk`） |
| **PVT 影子账本审计** | `Audit` 运行 `signal_audit.py` 终审 | 连续 30 交易日 `signal_ledger.jsonl` 双向对账单 | `gate_value_add <= 0`、净超额 `<= 0` 或赔率 `< 1.20` → 签发 `VETO_REBUILD` 打回 |
| **MP 冒烟与主干合入** | `Release` 执行边界与冒烟检查 | `check_dri_boundary.py` 与 `make verify` 全绿 | 跨目录越权修改或破坏幂等投递 → 退回提交人拆分 PR |

**防扯皮三条死规**：
1. 下游发现缺陷只出具拒签原因码退回上游，严禁下游代改上游目录代码。
2. 任何阶段一旦查出时点泄漏（如盘后 16:30 公告混入当日 16:00 收盘截面），前序签字全部作废，强制退回 `[DRI:Data]` 补齐回归单测后全链路重跑。
3. 同一假设累计退回 **2 次** 仍未跑出扣费后正超额，立即归档至 `failure_museum/`，至少一个财报季内禁止换皮重提。
