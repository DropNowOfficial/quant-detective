# Quant Detective 深度研究报告与 Apple × Anthropic 专业化多 Agent 工程宪章

本文档汇总对 `DropNowOfficial/quant-detective` 现网选股与盯盘链路的实证诊断、三阶段多因子与事件驱动演进规格，以及融合 **Apple 职能制 DRI（单一直接责任人）分工** 与 **Anthropic 宪章式分级门控（Constitutional & QSL Gates）** 的专业化多 Agent 研发工作流。所有设计严格服从仓库既有铁律：只读市场分析与研究定位（零自动交易指令）、`source + known_at` 时点防泄漏，以及 `make verify` 单一验证入口。

## 一、现网系统病灶复盘与止血重构（QSL-2 基线加固）

### 1. 为什么原版选股在震荡与逆风期频繁踩雷

结合仓库提交历史与线上告警记录，原系统在顺风局看似敏锐、逆风局集中误报的根源集中在四处结构性缺口：

1. **单行业高 Beta 抱团池被误读为选股 Alpha**：`DEFAULT_SYMBOLS` 的 41 只标的几乎全部集中在 AI 算力、晶圆设备（AMAT、LRCX、KLAC）、存储（MU、SNDK、WDC、STX）、光模块（COHR、LITE、AAOI）与电力基建（VST、CEG、VRT），外加高波动加密资产影子股（MSTR、CRCL）。北美云厂商资本开支顺风期全池同涨；一旦板块轮动或资本开支预期降温，池内相关系数迅速逼近 `0.85`，缺乏行业分散度与幸存者偏差校正。
2. **盘中 `VWAP` 支撑与 `LEADER_FADED` 防线在早期提交中遗失**：提交 `eca0157b` 移除了 `c3b32896` 原本建立的 `price_vs_vwap_atr` 与冲高回落识别，导致只要日线 `MA5` 仍在惯性上翘、现价跌回 `[-0.35, 0.40] ATR` 带内，哪怕盘中放量跳水跌穿 `VWAP` 也会触发 `ENTRY_ARMED`（如 `Issue #96` 中单日重挫超 `5%` 的 HPE、STX、MU，以及 `Issue #99` 中高开 `+6.57%` 后倒跌 `-2.39%` 的 AAOI）。
3. **黑天鹅治理冲击与财报赌博窗口失明**：纯均线与量比算子无法识别高管突发性离职、会计师事务所辞职、重大协议终止或盘后即将披露财报的隐含波动率跳空风险（如 `Issue #99` 中处于管理层过渡震荡期且临近财报窗口的 NVDA 仍被标为 `LEADER_WATCH`），也无法在盘前无 `VWAP` 时段拦截阴跌标的（如 `Issue #110` 中盘前下跌 `-1.57%` 的 META）。
4. **单一指数代理盲区与缺乏事后对照账本**：仅看 `QQQ` 相对涨跌幅（`chg - qqq_change >= 0.5pp`），在大盘暴跌日会把“跌 `-2.5%` 跑赢 `-3.0%` 指数”的弱势股标成相对强势；而在防御性大权重护住纳指、二线芯片股内部大面积破位时，单靠指数涨跌幅又会漏判板块踩踏。此外，原先缺少带结构止损位与反事实对照组的落盘账本，跑完一个月也算不清规则究竟在排雷还是在踏空。

### 2. 本次代码级止血重构清单（`us_watch.py` + `signal_audit.py`）

本次合入在零改动 `slack_alerts.py`、`quote_validity.py` 与 `transport.py` 的前提下，打通了从盘中门控到离线审计的完整验证链：

| 防线模块 | 核心机制与参数边界 | 解决的实盘问题 |
| :--- | :--- | :--- |
| **分级 8-K 与财报静默门控** | 72h 内命中 [SEC Form 8-K](https://www.sec.gov/files/form8-k.pdf) `1.02`（重大合同终止）、`1.03`（破产）、`2.06`（重大减值）、`3.01`（退市）、`4.01`（更换审计师）、`4.02`（财报不可信重述）或 24h 内命中 `2.02`（财报披露）直接转入 `EVENT_BLACKOUT`；`Item 5.02` 做降噪分流，仅在摘要/新闻命中高管离任或伴随盘中负向反馈（跌幅 `>= 1%` 或跌破 VWAP `0.2 ATR`）时熔断 | 堵住会计暴雷、换帅动荡与财报前夜盲目博弈，同时消除 [《The Accounting Review》8-K 研究](https://publications.aaahq.org/accounting-review/article/97/5/59/336/Who-Pays-Attention-to-SEC-Form-8-K) 指出的常规 `5.02` 薪酬/换届噪音 |
| **客观量价负向冲击熔断** | 不依赖新闻标题措辞，盘中一旦出现高点瀑布派发（距日高 `<= -1.0 ATR` 且 `RVOL >= 1.4`）、放量重挫（较昨收 `<= -0.8 ATR` 且 `RVOL >= 1.5`）或放量跳空跌破 VWAP，立即熔断 | 兜底免费新闻正则抓不到的突发出口管制、关税清单、产线事故与大客户砍单 |
| **`VWAP` 确认与 `LEADER_FADED`** | 恢复 `price_vs_vwap_atr >= -0.10`（翻红股须 `>= 0.0`）、`RVOL >= 0.6` 与无 `VWAP` 盘前禁跌约束；早盘强势股一旦翻红、较开盘回落 `>= 1%` 或跌破 `VWAP` 超 `0.10 ATR` 即降级为 `LEADER_FADED` | 根治 `Issue #96`、`Issue #99`、`Issue #110` 中的盘中接飞刀与假突破诱多 |
| **双层市场体制门控（`REGIME_GATED`）** | 同时监控 `NQ=F <= -1.5%` 与池内截面宽度 `_cohort_breadth()`（样本 `>= 8` 时，跌破 VWAP 且下跌占比 `>= 65%` 或中位数 `<= -1.2%`）；逆势观察股须满足涨幅 `>= +1%`、`RVOL >= 1.2`、站稳开盘价与 VWAP 且距日高回撤 `< 0.3 ATR` | 解决大盘急跌倾覆与“大权重护住指数、半导体内部崩塌”的结构性盲区 |
| **结构证伪锚点与反事实审计器** | 输出 `invalidation_level`、`stop_distance_pct`、`max_weight_pct` 及下行 `MA20` 空间的 `1.2R` 赔率过滤；`QD_SIGNAL_LEDGER_PATH` 同步落盘放行组（`ISSUED`）与被拦截对照组（`BLOCKED_COUNTERFACTUAL`）及同刻 `QQQ` 基准，由 `market_data/signal_audit.py` 按次根开盘价与双边 `15 bps` 摩擦执行一票否决核算 | 终结无止损、无赔率、无事后检验的单向报警状态 |

## 二、新闻、政策、市场情绪与量化因子的反自嗨演进路线

在进入多因子研发前，必须明确四条实盘死胡同并将其排除在路线图之外：

1. **禁止用大模型给免费滞后新闻打 `[-1, +1]` 连续情绪分选股**：[美联储 Heston & Sinha 基于 90 万篇路透新闻的实证](https://www.federalreserve.gov/econresdata/feds/2016/files/2016048pap.pdf) 显示，日频新闻情绪对收益的预测力仅维持 1 至 2 个交易日（次日均值仅 `0.17%`，扣滑点后微乎其微），且单日情绪分位数剧烈跳变；[防泄漏滚动评估（arXiv:2611.40394）](https://arxiv.org/html/2611.40394v1) 进一步证实，盘中与盘后新闻时间戳混排极易在回测中制造虚假超额。大模型在系统内唯一合法的用途是 `temperature=0` 下从 8-K / 10-K 原文抽取离散结构化事实（如高管职位变动类型、受限地区收入占比、业绩指引上下限），并校验原文子串存在性以防幻觉。
2. **禁止在同源小股票池上堆砌共线性技术指标或黑盒树模型**：RSI、MACD、KDJ、布林带与均线斜率本质都是收盘价序列的变换。在 `N=41` 的高相关科技股池上跑 XGBoost 或神经网络，只会死记硬背特定年份的个股行情特征，样本外必然失效。
3. **禁止写脚本押注美联储议息或关税落地时点**：公开宏观文本对专业宏观基金不存在信息优势。应对政策风险的正途是建立静态“供应链与地区收入脆弱性标签”，在板块异常波动时按敞口自动收缩仓位上限。
4. **禁止用今日赢家静态名单回测多年历史**：后续阶段须将手写 41 股名单迁移至客观流动性动态池（美股过去 20 日均成交额 `>= 1 亿美元`、股价 `>= 10 美元` 的科技/工业/公用事业标的，并纳入历史退市与被并购标的快照）。

扣除双边 `15 bps` 摩擦后仍具备机构实证支撑的目标体系，按信息半衰期拆为互不越界的三阶段（仅在 `research_lab/` 验证通过并满足 QSL 晋升门槛后方可接入生产）：

| 演进阶段 | 更新频率与生效锚点 | 核心因子与风控原语 | Point-in-Time 存储表 | 免费/低成本合规数据源 |
| :--- | :--- | :--- | :--- | :--- |
| **Stage 1：护城河与周期底座** | 季频更新，严格锚定 SEC `acceptanceDateTime` | `(OCF - CapEx - SBC) / EV` 真实自由现金流收益率、毛利资产比、存货/营收同比剪刀差 | `pit_fundamentals_quarterly` | [SEC EDGAR XBRL `companyfacts` API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)、Yahoo 日线市值 |
| **Stage 2：截面 Alpha 与政策敞口** | 日频盘前批处理 + 年频 10-K 静态快照 | 双因子 PEAD（`SUE + EAR`）、60 日双基准正交残差动量、10-K 供应链/地区敞口 | `daily_alpha_factors`、`static_10k_exposure` | SEC `submissions` 与 10-K/8-K 原文、`SOXX`/`QQQ`/`SPY` 日线 |
| **Stage 3：盘中宏观与宽度防线** | 盘中每 5 至 15 分钟快照刷新 | `^VIX / ^VIX3M` 期限结构比值、池内 `P > VWAP` 与 `P > MA20` 双维宽度门控 | `intraday_regime_snapshots` | Yahoo 图表接口（`^VIX`、`^VIX3M` 及池内成分股） |

### 1. Stage 1（季频底座）：真实自由现金流排雷与库存剪刀差

遵循 [SEC EDGAR 公平访问规范](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)（显式配置 `User-Agent`，本地限速 `<= 10 req/s`），严禁将财报会计期末日 `fiscal_period_end` 当作交易可见日；盘后（`> 16:00 ET`）受理的 10-Q/10-K 最早在下一交易日盘前生效，并将 US-GAAP 现金流量表年初至今（YTD）累计值差分还原为单季流量后再滚动求和构造 TTM：

- **扣除股权激励后的真实自由现金流收益率**：计算 `TrueFCFYield = sum_4q(OCF - CapEx - SBC) / (MarketCap + TotalDebt - CashAndSTInv)`，核心 XBRL 标签依次映射 `NetCashProvidedByUsedInOperatingActivities`、`PaymentsToAcquirePropertyPlantAndEquipment` 与 `ShareBasedCompensation`。
- **毛利资产比（Gross Profitability）**：[Novy-Marx（2013）的毛利溢价研究](https://mysimon.rochester.edu/novy-marx/research/OSoV.pdf)（另见 [Alpha Architect 跨国证据](https://alphaarchitect.com/the-profitability-factor-international-evidence/) 与 [《Managerial Finance》盈利加动量联合实证](https://www.emerald.com/mf/article/44/8/992/289835/Gross-profitability-and-momentum)）证实，`(Revenue - COGS) / TotalAssets` 在大盘股中具备稳健超额，能有效过滤纯题材亏损股的动量崩盘。
- **硬件/半导体存货剪刀差预警**：针对非纯软件标的，当存货（`InventoryNet`）同比增速超出单季营收同比增速 `15` 个百分点以上且单季毛利率同比下滑超 `150 bps` 时，触发 `QUALITY_VETO_INVENTORY_BLOAT`，提前一至两个季度规避下游砍单与降价去库周期。

### 2. Stage 2（周/日频中枢）：双因子 PEAD、正交残差动量与 10-K 静态敞口

- **零卖方预期依赖的双因子 PEAD（`SUE + EAR`）**：公开免费源不存在无生存偏差的历史一致预期，因此采用过去 8 个季度稀释每股收益（`EarningsPerShareDiluted`）季节性同比增量的标准化意外盈余 `SUE`，叠加围绕 `8-K Item 2.02` 披露日 `[-1, +1]` 三日相对 `SOXX` 的复合超额收益 `EAR`。[Rockstead Capital 1996 至 2026 年双因子 PEAD 实证](https://rockstead.com/market-insights/capturing-post-earnings-drift-a-two-factor-approach/)（及 [QuantPedia PEAD 综述](https://quantpedia.com/strategies/post-earnings-announcement-effect)）显示两者相关性仅 `0.004`；按 30 个交易日半衰期衰减合成，重点捕捉财报双正且随后 3 日守住缺口上沿的机构建仓趋势。
- **60 日双基准正交残差动量（Orthogonal Residual Momentum）**：每日收盘后取过去 60 个交易日序列，对纳指基准 `QQQ` 与剥离 `QQQ` 后的半导体纯行业残差因子 `SOXX_perp` 做滚动线性回归，剔除最近 5 日极短期反转区间，以残差均值除以残差标准差排序，挑出板块横盘或回调时独立走强的真龙头。
- **10-K 静态政策与供应链脆弱性敞口表**：年度离线提取受限地区收入占比、第一大客户占比、单一先进制程代工依赖度。平时不干预选股；当 `SOXX` 单日相对 `SPY` 异常跑输超 `2.0%` 时，高敞口标的自动将 `max_weight_pct` 减半。

### 3. Stage 3（盘中快变量）：隐含波动率期限结构与宽度共振

在现有 `NQ=F` 与池内宽度门控之上，引入 `^VIX / ^VIX3M` 期限结构比值：当近月恐慌高于远月（`VIX / VIX3M >= 1.0` 倒挂）时，挂起一切普通均线回踩买点，仅保留高分位 PEAD 独立标的观察。

## 三、Apple 职能制工程分工 × Anthropic 宪章信仰：专业化多 Agent 工作流

为防止多 Agent 协作滑向“同一个 Agent 既写因子、又改回测、再顺手放宽测试阈值交差”的自欺模式，同时吸取本仓库此前通知模块体积膨胀超核心策略三倍的历史教训，工作流取 Apple 与 Anthropic 两家精髓并套上反官僚硬箍：

### 1. 取自 Apple 的骨架：专家职能切分、唯一 DRI 与 ANPP 锁步门禁

[Joel Podolny 与 Morten Hansen 在《哈佛商业评论》剖析苹果创新组织](https://www.apple.com/careers/pdf/HBR_How_Apple_Is_Organized_For_Innovation-4.pdf) 时指出，苹果废除各自为政的事业部总经理制，坚持按专业纵深划分职能团队、每项交付绑定唯一直接责任人（DRI），并用硬件级里程碑（ANPP：概念 P0 → 工程验证 EVT → 设计验证 DVT → 试产验证 PVT → 量产 MP）拦截带病上线。映射至本仓库 5 个互斥席位：

| 专业席位（DRI Agent） | 对应仓库角色 | 独占写入目录边界 | 越权禁区与签字验收凭证（Artifact Gate） |
| :--- | :--- | :--- | :--- |
| **1. 数据与时点官（Data & PIT DRI）** | `LEDGER` | `market_data/transport.py`、`quote_validity.py`、`time_machine/` | 禁碰选股公式与告警阈值；签发《PIT 时间戳与陈旧报价零泄漏核验单》 |
| **2. 因子与微结构研究官（Alpha & Cost DRI）** | `VECTOR` | `research_lab/`、`market_data/features.py` | 禁改生产 `us_watch.py` 与通知层；单个因子可调参数 `<= 3`，须交付含 `>= 15 bps` 成本扣减与参数 `±15%` 扰动稳健性的纯函数算子 |
| **3. 风控与体制门控官（Risk & Regime DRI）** | `SKEPTIC` | `market_data/us_watch.py`、`validation_kernel/` | 只拥有收缩权限（熔断、降级、止损、限仓），严禁放大弱信号；确保输出确定性门控原因码且不破坏发布复核一致性 |
| **4. 独立归因与否决官（Attribution & Veto DRI）** | `SKEPTIC` / `ATLAS` | `market_data/signal_audit.py`、`failure_museum/` | 严禁参与因子与门控编写（自己不审自己）；只读消费 `signal_ledger.jsonl`，出具双向反事实对账单并执掌一票否决权 |
| **5. 发布与冒烟可靠性官（Release & Smoke DRI）** | `ATLAS` | `smoke_check.py`、`*_alerts.py`、`.github/workflows/` | 严禁在通知脚本内塞选股逻辑；投递代码实行体积冻结（每增 1 行须净删 `>= 1.5` 行旧管道代码），确保 `make verify` 全绿 |

**扇出研究与串行合入协议**：参照 [Anthropic 多 Agent 研究系统架构](https://www.anthropic.com/research/multi-agent-research-system)，探索阶段并行派发独立上下文窗口的子 Agent 分别承担文献实证、代码实现与红队挑刺；合入主干则严格按 `P0 假设卡 -> EVT 时点验证 -> DVT 摩擦回放 -> PVT 30 天影子账本 -> MP 冒烟合入` 串行签字。下游发现缺陷只准出具拒签单退回上游对应 DRI，严禁越界代改；检出未来函数时前序签字全部清零重跑；同一假设累计退回 2 次不达标即归档至 `failure_museum/`。

### 2. 取自 Anthropic 的灵魂：五条物理宪章与 QSL-0 至 QSL-3 准入分级

参照 [Anthropic Responsible Scaling Policy（RSP v3）](https://www.anthropic.com/news/responsible-scaling-policy-v3) 将能力升级与安全实证强制绑定的机制，把“零容忍物理底线”与“30 天有效期的市场假设”二元切开：

- **五条不可谈判的物理宪章**：① `known_at <= now` 因果单向铁律；② `missing != zero` 盲区静默铁律（脏报价与黑天鹅窗口一律退入非告警诊断态）；③ 有界亏损铁律（多头入场必带 `invalidation_level`、`stop_distance_pct` 与 `max_weight_pct`）；④ 次根开盘与 `>= 15 bps` 净摩擦计价铁律（含隔夜低开穿透止损真实滑点）；⑤ `ISSUED` 与 `BLOCKED_COUNTERFACTUAL` 反事实影子配对记账铁律。
- **QSL 四级准入阶梯**：`QSL-0`（`research_lab/` 草稿假设）→ `QSL-1`（离线无泄漏回放与 `make verify` 全绿）→ `QSL-2`（线上只读盯盘连续挂载 `signal_ledger.jsonl` 满 30 个交易日且有效放行样本 `>= 20` 笔，当前 `us_watch.py` 所处等级）→ `QSL-3`（`python -m market_data.signal_audit` 返回 `PROMOTE_QSL3` 后正式采信；一旦触及回撤或衰减红线自动降级回滚）。

### 3. 反官僚护栏与 30 天一票否决铁律

1. **70 / 20 / 10 研发预算铁律**：每两周至少 `70%` 精力与算力用于可证伪因子实验与盈亏归因，最多 `20%` 用于时点清洗与盘口风控，通知管道、CI 与治理文档合计封顶 `10%`；`AGENTS.md` 封顶 `150` 行，`signal_audit.py` 封顶 `350` 行。
2. **30 天一票否决硬指标**：所有均线周期、`NQ=F` 阈值与量比门槛均视为 30 天租期的 `HYPOTHESIS`。跑满 30 个美股交易日后，运行 `python -m market_data.signal_audit` 检验以下三条底线——任一触发 `VETO_REBUILD`，立即回滚或推倒重做：
   - **净超额否决线**：扣除双边 `15 bps` 后，`ISSUED` 放行组相对 `SOXX`（或池内等权基准）的平均净超额收益 `<= 0%`；
   - **防线反事实否决线**：`gate_value_add_pct = mean(R_issued) - mean(R_blocked) <= 0%`（被拦下的股票事后反而涨得更好），或 `EVENT_BLACKOUT` 样本（`>= 5` 笔时）事后 3 日真实冲击命中率 `< 30%`；
   - **赔率与尾部失控否决线**：机械止损结算的实现盈亏比 `< 1.20`，或未止损单笔最大不利偏离（MAE）击穿 `1.5 ATR` 的比例 `> 15%`。
