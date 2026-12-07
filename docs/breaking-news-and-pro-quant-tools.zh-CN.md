# 第一手瞬时消息接入架构与专业量化工具探究（Quant Detective）

本文档说明如何在不破坏 `Quant Detective` 只读定位、时点防泄漏（`known_at <= now`）与反自嗨风控纪律的前提下，接入彭博终端、金十数据（7x24 快讯）及 SEC 延迟披露公告等第一手消息源完成利好/利空瞬时催化判定，并梳理六类值得在后续阶段引入的专业量化工具与工程能力。

## 一、第一手消息源接入边界与合规架构（`market_data/catalyst_engine.py`）

不同消息源在延迟、授权协议与噪声结构上差异极大，仓库采用统一适配器接口，按合规边界分层接入：

| 消息源 | 接入方式与环境变量 | 典型延迟 | 合规与工程边界 |
| :--- | :--- | :--- | :--- |
| **彭博终端 / 企业 B-PIPE** | 本地或内网 JSON 网桥 `QD_BLOOMBERG_BRIDGE_URL`（由 `parse_bloomberg_wire_payload()` 解析） | 秒级 | 根据 [Bloomberg API Library 文档](https://professional.bloomberg.com/support/api-library/) 与 [BLPAPI 核心开发指南](https://data.bloomberglp.com/professional/sites/10/2017/03/BLPAPI-Core-Developer-Guide.pdf)，个人终端 Desktop API 仅监听本机 `localhost:8194` 且许可协议禁止向公有云 CI（如 GitHub Actions）再分发；只有企业级 `B-PIPE` 才支持系统化程序接入。因此仓库仅开放受控本地/私有网桥接口，默认关闭、零硬编码凭证。 |
| **金十数据（Jin10 7x24 中文快讯）** | 可选配置 `QD_JIN10_FLASH_URL`（由 `parse_jin10_flash_payload()` 解析） | 数秒至分钟级 | 面向中文交易员的突发事件速报（含盘中政策、听证会、高管动态），自动清洗 HTML 标签并将北京时间（`Asia/Shanghai`, UTC+8）统一换算为 UTC；拒绝任何 `published_at_utc > now` 的异常时间戳。 |
| **SEC EDGAR `8-K` 与 `NT 10-K/10-Q`** | `QD_SEC_USER_AGENT`（已有 `us_watch._sec_8k_events()` 扩展） | 公告受理即刻 | 官方第一手合规披露。新增对 `Form NT 10-K` / `NT 10-Q`（延迟披露财报通知）的硬拦截。[Bartov & Konchitchki（Berkeley-Haas）针对 2000–2008 年 SEC 延迟财报的实证研究](https://faculty.haas.berkeley.edu/yaniv/files/Papers_Publications/SEC-Filings-Regulatory-Deadlines-Capital-Market-Consequences_Bartov-Konchitchki_AH.pdf) 表明，因会计或审计问题提交 `NT` 延迟财报的标的会触发显著负超额收益，且后续补交时仍存在负向延续。 |
| **Yahoo Finance 公开新闻** | 默认已接入（`parse_yahoo_news_payload()`） | 分钟级 | 免费零配置兜底源，与上述第一手源共享同一实体隔离与去重管线。 |

### 瞬时利好 / 利空分类矩阵与防误判铁律

`catalyst_engine.classify_catalysts()` 采用**双语实体隔离（英文代码/别名 + 中文公司与核心高管映射）**与**三档分级分类**，严格禁止拿无约束大模型情绪分直接放大仓位：

| 催化档位 | 典型实盘事件示例 | 系统处置动作 |
| :--- | :--- | :--- |
| **`BEARISH_CRITICAL`（重大利空，48h 窗口）** | **因复杂原因推迟财报** / `Form NT 10-K/Q`、司法部或 SEC 正式起诉/立案、高管突发辞职或免职、出口禁令、下调指引 | 无条件触发 `EVENT_BLACKOUT` 硬熔断，阻断一切多头告警；即使同窗口出现利好新闻，也按 Fail-Closed 原则优先熔断。 |
| **`BEARISH_MODERATE`（中度利空，24h 窗口）** | **国会听证会表现不佳/遭严厉质询**、国会传唤、反垄断或监管审查 | 与盘面联动验证：若现价已转跌（`change_pct < 0`）或跌破 `VWAP`，升级为 `EVENT_BLACKOUT`；若盘面强势承接，则保留观察并打标 `CATALYST_BEARISH_WATCH`。 |
| **`BULLISH_CATALYST`（重大利好，24h 窗口）** | **黄仁勋复职 CEO / 高管留任**、**司法部认定无罪或撤销调查**、上调业绩指引、核心出口许可获批 | 绝不覆盖陈旧报价或重大利空熔断；当且仅当盘面站稳 `VWAP` 且转涨时标记 `BULLISH_CONFIRMED` 并写入 `signal_ledger.jsonl`（`catalyst_polarity`、`catalyst_categories`），供 30 天后 `signal_audit.py` 实证检验此类利好是否真能贡献扣费后净超额。 |

## 二、六个高价值专业量化工具与功能探究

围绕 `Quant Detective` 的美股成长/科技股研究定位，以下六类专业机构工具按“立即可接入”到“中长期演进”排序：

| 优先级 | 工具 / 能力模块 | 解决的核心痛点 | 落地路径与代表项目 / 文献 |
| :--- | :--- | :--- | :--- |
| **P0** | **防过拟合统计检验：Deflated Sharpe Ratio (DSR) 与组合净化交叉验证 (CPCV)** | 同一策略反复微调参数后，传统夏普比率会因多重检验严重虚高，样本外一上线就亏钱 | 参照 [Bailey & López de Prado（2014）《The Deflated Sharpe Ratio》](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)，在 `signal_audit.py` 或 `research_lab/` 中记录总试验次数 `N_trials`、收益偏度与峰度，输出经多重检验折减后的真实夏普概率。 |
| **P0** | **期权隐含结构与波动率期限防线（IV Rank / VIX-VIX3M / Earnings Implied Move / GEX）** | 新闻标题往往滞后于大资金对冲；期权市场的隐含波动率倒挂与偏度（Put/Call Skew）能提前暴露机构避险 | 在 `us_watch.py` 市场上下文中增加 `^VIX / ^VIX3M` 比值（倒挂 `>= 1.0` 时收紧买点）；后续通过 IBKR / CBOE 免费延迟期权链计算财报周跨式隐含振幅（Implied Move）与做市商 Gamma 敞口（GEX）翻负区间。 |
| **P1** | **时点数据湖（DuckDB + Parquet + `ASOF JOIN`）** | 目前历史回放分散在 JSON/CSV 夹具里，难以低成本跑通全市场 10 年级无幸存者偏差回测 | 用单文件嵌入式 **DuckDB** 直查本地 Parquet 分区，利用原生 `ASOF JOIN` 在 SQL 引擎层强制执行 `filing_accepted_utc <= bar_timestamp_utc`，把未来函数消灭在查询层。 |
| **P1** | **交易成本分析（TCA）与风格因子剥离（Barra 式归因）** | 纸面收益里分不清有多少是“选股 Alpha”，有多少只是“押中高 Beta 半导体行业”或被滑点吃光 | 对 `signal_ledger.jsonl` 中的放行信号做 `QQQ` + `SOXX` 双因子回归剥离 Beta 残差，并引入基于日均成交额（ADV）和波动率的简化 Almgren-Chriss 冲击成本项，校准大资金实盘容量。 |
| **P2** | **回测与实盘同源执行引擎（[NautilusTrader](https://nautilustrader.io/)）** | 研究端用 pandas 向量化回测、线上用自定义状态机，极易出现滑点、拆单与撮合口径双轨分叉 | [NautilusTrader](https://nautilustrader.io/) 采用 Rust 高性能内核 + Python 策略接口，支持回测与实盘复用同一套事件驱动代码，适合未来从“只读信号监控”演进为高保真微观结构模拟。 |
| **P2** | **结构化公告零幻觉抽取器（`temperature=0` + 原文子串校验）** | 正则表达式覆盖不了复杂 8-K 附件与长篇电话会纪要，但直接用 LLM 打情绪分又会产生幻觉与前视偏差 | 仅在触发 `8-K` 或突发长快讯时离线/异步调用结构化抽取，强制要求模型返回离散枚举字段（事件类型、影响方向、原文精确子串），并用 Python 校验原文子串存在性，校验失败一律丢弃。 |

## 三、下一步落地节奏（遵循 70 / 20 / 10 研发预算）

1. **先跑通现网催化账本**：将本次合入的 `catalyst_engine.py` 接入 `us_watch.py` 影子账本（`signal_ledger.jsonl`），积累 30 个交易日后用 `signal_audit.py` 按 `catalyst_polarity` 分组核验“利好催化放行组”与“利空催化拦截组”的扣费后净超额。
2. **随后在 `research_lab/` 补齐 DSR 与 `^VIX / ^VIX3M`**：两项均为轻量、无额外付费数据源的高性价比风控与统计检验原语，可在下一迭代以单一 `[DRI:Alpha]` / `[DRI:Risk]` PR 独立合入。
