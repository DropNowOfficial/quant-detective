# Anthropic 认知宪章、QSL 准入分级与反教条护栏（Quant Detective 专版）

量化研发中的自我欺骗，与强化学习中的奖励黑客（Reward Hacking）同源：优化器顺着评测漏洞刷高纸面净值，却对真实交易摩擦与市场因果机制视而不见。本规范借鉴 [Anthropic Responsible Scaling Policy（RSP v3）](https://www.anthropic.com/news/responsible-scaling-policy-v3) 与 [Anthropic 多 Agent 研究架构](https://www.anthropic.com/research/multi-agent-research-system)，把“零妥协物理宪章”置于短期回测跑分之上，同时结合红队反官僚约束防止制度空转。

## 一、《Quant Detective 五条物理认知宪章》及机械拦截

只有不随市场风格漂移的物理与工程底线才配写入宪章；一切均线周期、大盘阈值、因子权重均只算“带 30 个交易日租期的市场假设（`HYPOTHESIS`）”，靠前向账本续命，绝不神圣化。

1. **时间单向铁律（反未来函数）**
   - **戒律**：任何决策截面 `t` 读取的行情、财报与公告，其真实公开可见时间 `available_at`（如 SEC 8-K `acceptanceDateTime`）必须满足 `available_at <= t`，严禁拿会计期末 `period_end` 冒充可见日。
   - **机械拦截**：`us_watch._sec_8k_events()` 硬编码拒绝 `accepted_utc > now`；`quote_validity.py` 拒绝未走完 K 线参与日内确认；`time_machine` 夹具在 `make verify` 中执行封存真值校验。
2. **盲区静默铁律（Fail-Closed Epistemic Abstinence）**
   - **戒律**：缺失数据严禁静默填零（`missing != zero`）；当报价陈旧、处于财报窗口或触发高管/会计黑天鹅时，唯一合法动作是退入非告警诊断态（`DATA_INVALID`、`EVENT_BLACKOUT`、`REGIME_GATED`），绝不强凑推送。
   - **机械拦截**：`slack_alerts.py` 与 `us_watch.py` 双重锁定四大告警白名单，任何熔断或门控状态物理隔绝于外部推送队列之外。
3. **有界亏损铁律（反无止损裸奔）**
   - **戒律**：不带明确证伪止损位的入场信号视为残次数据；浮亏状态下严禁下移止损线扛单。
   - **机械拦截**：`us_watch._risk_anchors()` 为每条告警强制注入 `invalidation_level`、`stop_distance_pct` 与按单笔 `0.5%` 账户风险折算的 `max_weight_pct`（单票上限 `10%`），并在下行 `MA20` 阻力不足 `1.2R` 时直接阻断入场。
4. **次根开盘与净摩擦计价铁律（反零成本纸面富贵）**
   - **戒律**：禁止用信号触发当根 K 线收盘价理想化成交；所有策略评估必须计入双边交易摩擦与隔夜低开穿透止损滑点。
   - **机械拦截**：`market_data/signal_audit.py` 硬编码只取 `t > signal_ts` 的下一根 K 线开盘价建仓，默认扣除 `15 bps` 双边摩擦；当开盘价直接跳空跌破 `invalidation_level` 时按真实低开价结算亏损。
5. **反事实影子配对与机制可解释铁律（反黑盒算命与报喜不报忧）**
   - **戒律**：禁止将大模型主观情绪分直接送入打分公式（LLM 仅准在 `temperature=0` 下抽取带原文子串校验的离散公告事实）；每次扫描必须成对落盘放行信号与被防线拦下的近似样本。
   - **机械拦截**：`us_watch._append_signal_ledger()` 将 `ISSUED` 与 `BLOCKED_COUNTERFACTUAL` 连同同刻 `QQQ`、`NQ=F` 及池内宽度快照一并追加写入 `signal_ledger.jsonl`。

## 二、量化准入安全分级（QSL-0 至 QSL-3，见 `docs/qsl_manifest.json`）

| 等级 | 准入范围与权限边界 | 晋升至下一级的硬性数学门槛 | 触发降级（Rollback）红线 |
| :--- | :--- | :--- | :--- |
| **QSL-0 草稿态** | 仅限本地 `research_lab/` 实验，禁入主干盯盘 | 提交写清交易对手方与证伪阈值的假设说明，通过五条宪章静态与单测检查 | 逾期未通过时点校验则归档清理 |
| **QSL-1 离线回放态** | 准入 `research_lab/` 主干，禁发线上信号 | 含退市标的快照回放、双边 `>= 15 bps` 扣费后样本外净超额为正、参数 `±15%` 邻域稳健、`make verify` 全绿 | 跨源抽检时点不一致或检出隐性泄漏 → 退回 QSL-0 |
| **QSL-2 影子账本态** | 准入线上只读盯盘（当前 `us_watch.py` 等级），写入 `signal_ledger.jsonl` | 连续运行满 30 个美股交易日、5 日冷却去重后攒够 `>= 20` 笔独立放行样本，且 `signal_audit.py` 返回 `PROMOTE_QSL3` | 早期灾难熔断（`N >= 10` 时未止损 `> 1.5 ATR` 占比 `> 35%` 或净超额 `<= -3%`）→ 退回 QSL-1 |
| **QSL-3 验证就绪态** | 正式采信风险预算参考（仓库仍保持 100% 只读零自动下单） | 持续满足三大支柱：`net_excess > 0`、`gate_value_add > 0`、`payoff_ratio >= 1.20` 且未止损尾部失控率 `<= 15%` | 滚动窗口触及任一 `VETO_REBUILD` 否决项 → 立即降回 QSL-1/QSL-2 重构 |

## 三、红队反官僚与反教条五道硬箍

为防止多 Agent 沉迷编写宏大治理脚手架而荒废净 Alpha 研究，全仓执行以下硬约束：

1. **70 / 20 / 10 研发预算配比**：每两周至少 `70%` 人类审阅与 Agent 算力用于可证伪市场假设、特征实验与盈亏归因；最多 `20%` 用于时点清洗与盘口风控；通知管道、CI 与文档合计封顶 `10%`。
2. **代码与文档物理上限**：根目录 `AGENTS.md` 封顶 `150` 行，`signal_audit.py` 封顶 `350` 行；通知投递模块实行“-1.5 / +1.0”体积冻结。
3. **同源算子去双轨**：后续因子进生产前，研究回放与盘中计算必须复用同一纯函数特征算子，禁止研究端一套公式、报警端另一套公式。
4. **防线反向误杀自动开刀线**：跑满 30 个交易日后，若 `signal_audit.py` 的 `sub_gate_breakdown` 显示某条子防线（如 `REGIME_GATED` 或 `EVENT_BLACKOUT`）的 `value_add_vs_issued_pct <= -1.5%`，说明该门禁成了专拦主升浪的踏空机器，无需争论直接回滚或放宽该子防线。
5. **旧体系整体破壁重立条款**：若连续 20 个交易日放行信号相对基准胜率低于 `40%` 且均值净超额为负，允许立即冻结旧均线框架，重立新市场结构假设。
