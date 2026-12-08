"use strict";
// ==================== AUTHORIZED EMBEDDED FINNHUB LIVE KEY ====================
const EMBEDDED_FINNHUB_KEY = "dcc0d8pr01qs7kqge6a0dcc0d8pr01qs7kqge6ag";

// ==================== 8 LEGENDARY INVESTMENT MASTERS (320x320 RETINA HD) ====================
const LOCAL_AVATARS = window.MASTER_AVATARS;

// Loaded via ./market-series.js and ./market-directory.js

const MACRO_SYMBOLS = ["QQQ", "SOXX", "SPY", "IWM", "TLT", "GLD"];
const MACRO_AS_EQUITIES = MACRO_SYMBOLS.map(sym => {
  const b = BENCHMARKS_INIT[sym];
  const metaMap = {
    QQQ:  { en: "Invesco QQQ Trust", mcap: 315.0, pe: 33.8 },
    SOXX: { en: "iShares Semiconductor ETF", mcap: 16.5, pe: 36.2 },
    SPY:  { en: "SPDR S&P 500 ETF", mcap: 620.0, pe: 27.4 },
    IWM:  { en: "iShares Russell 2000 ETF", mcap: 76.25, pe: 24.5 },
    TLT:  { en: "iShares 20+ Year Treasury Bond ETF", mcap: 10.06, pe: 19.9 },
    GLD:  { en: "SPDR Gold Trust", mcap: 124.9, pe: null }
  };
  const mm = metaMap[sym] || { en: sym, mcap: 50, pe: 25 };
  return {
    symbol: b.symbol,
    cn: b.name,
    name: mm.en,
    sector: "跨资产宏观",
    isDefault: false,
    isMacro: true,
    mcapB: b.mcapB || mm.mcap,
    pe: mm.pe,
    eps: mm.pe ? Number((b.livePrice / mm.pe).toFixed(2)) : null,
    high52w: b.high52w,
    low52w: b.low52w,
    open: b.open,
    high: b.high,
    low: b.low,
    rvol: 1.05,
    eventTag: "",
    eventDetail: "",
    aliases: ["etf", "大盘", "指数", "宏观", b.name.toLowerCase(), sym.toLowerCase()],
    series: b.series.slice()
  };
});

const INITIAL_WIRE_ITEMS = [
  {
    id: "w1", timeEt: "12-08 07:12 ET", source: "SEC / Motley Fool", symbol: "NVDA",
    headline: "英伟达 (NVDA) 推迟提交 10-Q 季报并披露内部控制重大缺陷，前日收跌 5.72% 报 $130.87，盘前报 $133.75",
    polarity: "BEARISH_CRITICAL", impact: "触发 48 小时事件熔断，严禁抄底"
  },
  {
    id: "w2", timeEt: "12-08 07:05 ET", source: "宏观日历 / FOMC", symbol: "TLT",
    headline: "美联储 12 月 8–9 日议息会议召开（现基准利率 3.75%–4.00%），10年期美债收益率升至 5.02%，实际利率达 2.90%",
    polarity: "BEARISH_MODERATE", impact: "无风险折现锚破 5%，高估值脱离绿带票勿追"
  },
  {
    id: "w3", timeEt: "12-08 06:58 ET", source: "财报静默监控", symbol: "AVGO",
    headline: "博通 (AVGO) 将于 12 月 9 日盘后发布第四财季业绩（营收指引约 348 亿美元），进入财报前静默保护期",
    polarity: "BEARISH_CRITICAL", impact: "财报前 24 小时自动锁仓防跳空"
  },
  {
    id: "w4", timeEt: "12-08 06:52 ET", source: "Finnhub 实时电报", symbol: "META",
    headline: "Meta (META) 自研 AI 推理芯片大规模部署提速，股价逆势站稳 5 日线与分时均价上方 ($659.25)",
    polarity: "BULLISH_CATALYST", impact: "利好催化且站稳均价，买点共振"
  },
  {
    id: "w5", timeEt: "12-08 06:40 ET", source: "CBOE 波动率电报", symbol: "QQQ",
    headline: "恐慌指数 VIX 单日跳升 17.4% 至 21.67，核心 CPI 年化 3.7%（周四公布 11 月 CPI），盘中严查 VWAP 支撑",
    polarity: "BEARISH_MODERATE", impact: "严禁追高超买票，仅看回踩绿带标的"
  },
  {
    id: "w6", timeEt: "12-08 06:25 ET", source: "盘面异动追踪", symbol: "LLY",
    headline: "医药龙头礼来 (LLY) 稳守 $1425 关口，紧贴 5 日均线 $1415.8 窄幅整理，高利率周期展现现金流韧性",
    polarity: "BULLISH_CATALYST", impact: "处于 5 日均线绿色甜区内"
  },
  {
    id: "w7", timeEt: "12-08 06:10 ET", source: "Finnhub 产业快讯", symbol: "ANET",
    headline: "云厂商 800G 高速交换机订单保持强劲，Arista (ANET) 缩量回踩 5 日线甜区 ($194.50)",
    polarity: "BULLISH_CATALYST", impact: "顺势回踩绿带且无负面公告"
  }
];

const FAILURE_EXHIBITS = [
  {
    code: "案例 01", title: "NVDA 推迟交 10-Q 季报大跌：为什么跌多了也不能抄底？", tag: "真实排雷",
    desc: "推迟披露财报 + 内控缺陷属于最高等级治理红旗。哪怕价格跌进均线下方，第一道公告安全门也会直接亮红灯锁死。",
    replaySymbol: "NVDA", tip: "财报推迟和内控缺陷一票否决，绝不伸手接雷！"
  },
  {
    code: "案例 02", title: "AAOI 早盘冲高 +6.5% 下午翻绿：如何躲开假突破诱多？", tag: "防骗炮",
    desc: "早盘高开拉升吸引散户追涨，随后跌破当日成交均价线 VWAP。看盘只要盯死「站不稳分时均价不买」，就能躲开冲高回落。",
    replaySymbol: "AAOI", tip: "跌破分时均价 VWAP 代表今日追高资金全线被套！"
  },
  {
    code: "案例 03", title: "ARM 市盈率 176 倍遇上 5.02% 美债收益率", tag: "估值重力",
    desc: "当 10 年期无风险美债给到 5.02% 时，176 倍市盈率意味着盈利收益率仅 0.57%，逆向 DCF 隐含增速极度紧绷。",
    replaySymbol: "ARM", tip: "用估值照妖镜先对比 5.02% 美债锚，别为透支十年的梦买单！"
  },
  {
    code: "案例 04", title: "MU 放量重挫后的上方 20 日线压顶陷阱", tag: "赔率不够",
    desc: "大跌后反弹如果头顶就是正在往下压的 20 日均线，上涨空间还不到止损距离的 1.2 倍，属于亏大赚小的坏赔率。",
    replaySymbol: "MU", tip: "头顶 20 日均线往下压时，反弹空间太窄不值得出手！"
  },
  {
    code: "案例 05", title: "把市盈率 PE 和每股收益 EPS 拆开算两遍分的数学幻觉", tag: "量化错题",
    desc: "PE 乘以 EPS 本身就恒等于股价。把两个指标同时放进选股打分，只是左手倒右手的重复计算。",
    replaySymbol: "QCOM", tip: "看穿指标同义反复，只保留真正独立的量价与现金流信号！"
  }
];

// ==================== CORE STATE ====================
const state = {
  theme: "paper",
  activeTab: "cockpit",
  selectedSymbol: "ANET",
  activeMaster: "buffett",
  masterVisibility: "CARD", // "CARD" | "ORB" | "HIDDEN"
  timeframe: "1M",           // "1D" | "1M" | "3M"
  overlayBench: "NONE",     // "NONE" | "QQQ" | "SOXX" | "SPY" | "TLT" | "GLD"
  showSweetRibbon: true,
  showTargetLines: false,
  shockSentinelEnabled: true,
  heartbeatHoverPaused: false,
  shockCooldownBySym: {},
  catalystCooldownByKey: {},
  seenWireKeys: {},
  newsBootSynced: false,
  macroDrawerOpen: false,
  macro10yYield: MACRO_ECON_DEC2026.us10yYield,
  masterDockSide: "right",
  lockedWatchlistSymbols: null,
  evalCache: {},
  filterStatus: "ALL",
  filterSector: "ALL",
  filterSearch: "",
  sortBy: "sweet",
  wireFilter: "ALL",
  explainMode: false,
  speechEnabled: false,
  heartbeatAudioEnabled: false,
  missionDrawerOpen: false,
  currentMissionIdx: 0,
  completedMissions: {},
  // Cardiac Surge / Plunge Heartbeat Engine ("CALM" normally; "SURGE" or "PLUNGE" ONLY on extreme move!)
  heartbeatMode: "CALM",    // "CALM" | "SURGE" | "PLUNGE"
  heartbeatBpm: 62,
  heartbeatExpireTimer: null,
  heartbeatSoundTimer: null,
  // What-If Sandbox
  simPricePct: 0,
  simVwapAtr: null,
  simRvol: null,
  simNqPct: 0.45,
  simTwoBars: true,
  // Finnhub Live Bus & Sliding-Window Rate Governor (Prevents HTTP 429!)
  streamRateMs: 2000,
  streamTimerId: null,
  streamInFlight: false,
  tickCounter: 0,
  finnhubApiKey: EMBEDDED_FINNHUB_KEY,
  twelveApiKey: "",
  customJin10Url: "",
  finnhubCallTimestamps: [],
  finnhubBackoffUntil: 0,
  lastLatencyMs: null,
  lastTickLabel: "Finnhub 稳态直连",
  fundamentalsCache: {},    // symbol -> { fetchedAt, roe, grossMargin, revGrowth, beta, divYield, pe, eps, mcapB, high52w, low52w, industry, isLive }
  fundamentalsInFlight: {},
  // Data
  benchmarks: JSON.parse(JSON.stringify(BENCHMARKS_INIT)),
  equities: [],
  intradayCache: {},
  watchlistDomOrder: "",
  chartSignature: "",
  rsiSignature: "",
  wireItems: JSON.parse(JSON.stringify(INITIAL_WIRE_ITEMS)),
  customCatalysts: {},
  // Time Machine
  tmSymbol: "ANET",
  tmCutoffIdx: 29,
  tmLockedChoice: null,
  tmLockHash: "",
  tmRevealed: false,
  tmRounds: 0,
  tmWins: 0
};

// ==================== QUANT MATH & FUNDAMENTALS ENGINE ====================
function mean(arr) {
  if (!arr || !arr.length) return 0;
  let s = 0, c = 0;
  for (let i = 0; i < arr.length; i++) {
    const v = Number(arr[i]);
    if (Number.isFinite(v)) { s += v; c++; }
  }
  return c ? s / c : 0;
}

function median(arr) {
  if (!arr || !arr.length) return 0;
  const a = arr.filter(v => Number.isFinite(v)).slice().sort((x, y) => x - y);
  if (!a.length) return 0;
  const m = Math.floor(a.length / 2);
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

function clampNum(val, lo, hi, fallback) {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(lo, Math.min(hi, n));
}

function formatUsd(val) {
  const n = Number(val) || 0;
  if (Math.abs(n) > 0 && Math.abs(n) < 1) return "$" + n.toFixed(4);
  return "$" + n.toFixed(2);
}

function roundPricePrecision(val) {
  const n = Number(val) || 0;
  return Math.abs(n) < 1 ? Number(n.toFixed(4)) : Number(n.toFixed(2));
}

function rollingMeanSeries(arr, win) {
  return arr.map((_, idx) => {
    const sub = arr.slice(Math.max(0, idx + 1 - win), idx + 1);
    return Number(mean(sub).toFixed(2));
  });
}

function computeWilderRsiSeries(closes, period) {
  const p = period || 14;
  const out = new Array(closes.length).fill(null);
  if (!closes || closes.length <= p) return { series: out, avgGain: 0, avgLoss: 0 };
  let gain = 0, loss = 0;
  for (let i = 1; i <= p; i++) {
    const d = (Number(closes[i]) || 0) - (Number(closes[i - 1]) || 0);
    if (d >= 0) gain += d; else loss -= d;
  }
  let avgGain = gain / p;
  let avgLoss = loss / p;
  out[p] = avgLoss === 0 ? (avgGain === 0 ? 50 : 100) : 100 - 100 / (1 + avgGain / avgLoss);
  for (let i = p + 1; i < closes.length; i++) {
    const d = (Number(closes[i]) || 0) - (Number(closes[i - 1]) || 0);
    avgGain = (avgGain * (p - 1) + (d > 0 ? d : 0)) / p;
    avgLoss = (avgLoss * (p - 1) + (d < 0 ? -d : 0)) / p;
    out[i] = avgLoss === 0 ? (avgGain === 0 ? 50 : 100) : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return { series: out, avgGain, avgLoss };
}

function solveRsiTargetPrice(closes, targetRsi) {
  if (!closes || closes.length < 16) return closes?.[closes.length - 1] || 1;
  const prev = closes.slice(0, closes.length - 1);
  const { avgGain, avgLoss } = computeWilderRsiSeries(prev, 14);
  const last = Number(prev[prev.length - 1]) || 1;
  const rs = targetRsi / Math.max(1, 100 - targetRsi);
  const up = 13 * (rs * avgLoss - avgGain);
  if (up >= 0) return Math.max(0.01, last + up);
  const down = 13 * (avgGain / Math.max(0.0001, rs) - avgLoss);
  return Math.max(0.01, last - Math.max(0, down));
}

function solveImpliedGrowth(price, baseFcf, hurdle, termMult) {
  if (!(price > 0) || !(baseFcf > 0.02)) return 45.0;
  let lo = -0.25, hi = 0.85;
  for (let it = 0; it < 42; it++) {
    const g = (lo + hi) / 2;
    let pv = 0, f = baseFcf;
    for (let y = 1; y <= 10; y++) { f *= (1 + g); pv += f / Math.pow(1 + hurdle, y); }
    pv += (f * termMult) / Math.pow(1 + hurdle, 10);
    if (pv < price) lo = g; else hi = g;
  }
  return ((lo + hi) / 2) * 100;
}

function ensureIntradaySeries(eq) {
  if (state.intradayCache[eq.symbol] && state.intradayCache[eq.symbol].prices.length >= 12) {
    return state.intradayCache[eq.symbol];
  }
  const openP = eq.open || eq.priorClose;
  const highP = Math.max(openP, eq.livePrice, eq.high || eq.livePrice);
  const lowP = Math.min(openP, eq.livePrice, eq.low || eq.livePrice);
  const anchors = eq.livePrice >= openP
    ? [eq.priorClose, openP, lowP, (openP + highP) / 2, highP, (highP + eq.livePrice) / 2, eq.livePrice]
    : [eq.priorClose, openP, highP, (openP + lowP) / 2, lowP, (lowP + eq.livePrice) / 2, eq.livePrice];

  const prices = [];
  const labels = [];
  const totalPts = 36;
  for (let i = 0; i < totalPts; i++) {
    const pos = (i / (totalPts - 1)) * (anchors.length - 1);
    const k = Math.min(anchors.length - 2, Math.floor(pos));
    const frac = pos - k;
    const val = anchors[k] * (1 - frac) + anchors[k + 1] * frac;
    prices.push(Number(val.toFixed(2)));
    const mins = 9 * 60 + 30 + i * 5;
    const hh = String(Math.floor(mins / 60)).padStart(2, "0");
    const mm = String(mins % 60).padStart(2, "0");
    labels.push(`${hh}:${mm}`);
  }
  prices[prices.length - 1] = Number(eq.livePrice.toFixed(2));
  state.intradayCache[eq.symbol] = { labels, prices, lastMinuteBucket: "", isReal1m: false };
  return state.intradayCache[eq.symbol];
}

function enrichEquity(raw) {
  const s = raw.series.slice();
  const n = s.length;
  const priorClose = Math.max(0.01, Number(s[n - 2]) || 1);
  const baseLive = Math.max(0.01, Number(s[n - 1]) || priorClose);
  const trs = [];
  for (let i = Math.max(1, n - 6); i < n - 1; i++) {
    trs.push(Math.max(Math.abs(s[i] - s[i - 1]) * 1.32, s[i] * 0.016));
  }
  const todayTr = Math.max(
    (raw.high || baseLive) - (raw.low || baseLive),
    Math.abs((raw.high || baseLive) - priorClose),
    Math.abs((raw.low || baseLive) - priorClose),
    baseLive * 0.015
  );
  trs.push(todayTr);
  const atr5 = Math.max(0.01, mean(trs.slice(-5)));
  const vwapBase = ((raw.open || priorClose) + (raw.high || baseLive) + (raw.low || baseLive) + baseLive) / 4;
  const baseVwapAtr = atr5 > 0 ? (baseLive - vwapBase) / atr5 : 0;
  return {
    ...raw,
    priorClose,
    livePrice: baseLive,
    atr5,
    vwapBase,
    baseVwapAtr: Number(baseVwapAtr.toFixed(2)),
    knownAt: raw.knownAt || "12-08 08:35 ET",
    sourceName: raw.sourceName || "Google Finance + Finnhub"
  };
}

state.equities = RAW_EQUITIES.concat(MACRO_AS_EQUITIES).map(enrichEquity);

// Get live-enriched or baseline fundamentals for any symbol
function getFundamentalsFor(eq) {
  const cached = state.fundamentalsCache[eq.symbol];
  const pe = (cached?.pe !== undefined && cached?.pe !== null) ? cached.pe : eq.pe;
  const eps = (cached?.eps !== undefined && cached?.eps !== null) ? cached.eps : eq.eps;
  const mcapB = cached?.mcapB || eq.mcapB || 0;
  const high52w = cached?.high52w || eq.high52w || Math.max(...eq.series);
  const low52w = cached?.low52w || eq.low52w || Math.min(...eq.series);

  // Compute 38-session empirical beta vs SPY when live Finnhub beta hasn't arrived yet
  let empBeta = 1.12;
  const spy = state.benchmarks.SPY?.series;
  if (spy && spy.length === eq.series.length) {
    let cov = 0, varSpy = 0;
    const rEq = [], rSpy = [];
    for (let i = 1; i < eq.series.length; i++) {
      rEq.push((eq.series[i] / eq.series[i - 1]) - 1);
      rSpy.push((spy[i] / spy[i - 1]) - 1);
    }
    const mE = mean(rEq), mS = mean(rSpy);
    for (let i = 0; i < rEq.length; i++) {
      cov += (rEq[i] - mE) * (rSpy[i] - mS);
      varSpy += (rSpy[i] - mS) * (rSpy[i] - mS);
    }
    if (varSpy > 1e-9) empBeta = clampNum(cov / varSpy, -1.5, 3.5, 1.1);
  }

  const active10y = state.macro10yYield || MACRO_ECON_DEC2026.us10yYield;
  const earnYield = (eps && eps > 0 && eq.livePrice > 0)
    ? (eps / eq.livePrice) * 100
    : (pe && pe > 0 ? (100 / pe) : (eq.isMacro && eq.symbol === "TLT" ? active10y : 0));
  const erpVs10y = earnYield - active10y;

  const betaForHurdle = clampNum(cached?.beta !== undefined ? cached.beta : empBeta, 0.75, 1.85, 1.0);
  const dynamicHurdle = clampNum((active10y + betaForHurdle * 4.75) / 100, 0.08, 0.145, 0.10);
  const mid52w = Math.max(0.05, ((high52w || eq.livePrice) + (low52w || eq.livePrice)) / 2);
  const baseFcf = (eps && eps > 0) ? eps * 0.90 : Math.max(0.01, mid52w * 0.011);
  const impliedGrowth10y = solveImpliedGrowth(eq.livePrice, baseFcf, dynamicHurdle, 18);

  const revGrowth = cached?.revGrowth !== undefined ? cached.revGrowth : null;
  const roe = cached?.roe !== undefined ? cached.roe : null;
  const grossMargin = cached?.grossMargin !== undefined ? cached.grossMargin : null;
  const beta = cached?.beta !== undefined ? cached.beta : Number(empBeta.toFixed(2));
  const peg = (pe && pe > 0 && revGrowth && revGrowth > 2)
    ? Number((pe / revGrowth).toFixed(2))
    : (pe && pe > 0 && impliedGrowth10y > 3 ? Number((pe / Math.max(6, impliedGrowth10y)).toFixed(2)) : null);

  return {
    pe, eps, mcapB, high52w, low52w,
    earnYield: Number(earnYield.toFixed(2)),
    erpVs10y: Number(erpVs10y.toFixed(2)),
    impliedGrowth10y: Number(impliedGrowth10y.toFixed(1)),
    revGrowth, roe, grossMargin, beta, peg,
    isLiveFinnhub: Boolean(cached?.isLive)
  };
}

// ==================== 8-MASTER PANTHEON PROFILES & QUANTITATIVE VOTE ENGINE ====================
const MASTER_PROFILES = {
  buffett: {
    id: "buffett", name: "巴菲特", en: "Warren Buffett", tag: "护城河与现金流安全垫",
    avatar: LOCAL_AVATARS.buffett, panicAvatar: LOCAL_AVATARS.buffett,
    evaluate: function (ev, fd) {
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT") {
        return { vote: "VETO", voteCn: "一票否决", metric: `风控红旗`, text: `厨房里发现一只蟑螂，暗处往往还有一窝。${ev.symbol} 触发「${ev.verdictCn}」，第一原则是永远别亏本金。` };
      }
      if (ev.symbol === "GLD" || ev.sector === "加密高弹") {
        return { vote: "WAIT", voteCn: "能力圈外", metric: `现金流 N/A`, text: `${ev.symbol} 不产生自由现金流分红或估值偏投机，我更偏爱有定价权和真实盈利收益率的好生意。` };
      }
      const roeStr = fd.roe !== null ? `ROE ${fd.roe.toFixed(1)}% · ` : "";
      if ((ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") && fd.impliedGrowth10y <= 26 && (fd.eps === null || fd.eps > 0)) {
        return { vote: "BUY", voteCn: "击球甜区", metric: `${roeStr}隐含增速 ${fd.impliedGrowth10y}%`, text: `好球进区了！${ev.symbol} 回踩 5 日成本绿带（$${ev.ma5.toFixed(2)}），10% 折现门槛下隐含增速 ${fd.impliedGrowth10y}%，赔率合适。` };
      }
      if (fd.impliedGrowth10y > 30 || ev.verdict === "LEADER_EXTENDED") {
        return { vote: "WAIT", voteCn: "估值偏贵", metric: `隐含增速 ${fd.impliedGrowth10y}%`, text: `${ev.symbol} 隐含 10 年复合增速高达 ${fd.impliedGrowth10y}%（10Y美债已给到 5.02%），好公司买贵了也没有安全边际。` };
      }
      return { vote: "WAIT", voteCn: "耐心等球", metric: `盈利收益率 ${fd.earnYield}%`, text: `棒球场上没有三振出局。${ev.symbol} 当前「${ev.verdictCn}」，手握现金等它落稳绿带再挥棒。` };
    }
  },
  munger: {
    id: "munger", name: "查理·芒格", en: "Charlie Munger", tag: "逆向排除清单",
    avatar: LOCAL_AVATARS.munger, panicAvatar: LOCAL_AVATARS.munger,
    evaluate: function (ev, fd) {
      const failedGates = ev.gates.filter(g => !g.pass);
      if (failedGates.length >= 2 || !ev.gates[0].pass || !ev.gates[1].pass) {
        return { vote: "VETO", voteCn: "逆向排雷", metric: `挂掉 ${failedGates.length}/6 道门`, text: `如果我知道自己会死在哪里，我就永远不去那里。${ev.symbol} 在【${failedGates[0]?.name || "风控"}】亮红灯，直接划掉！` };
      }
      if (fd.eps !== null && fd.eps < 0) {
        return { vote: "WAIT", voteCn: "拒绝亏损股", metric: `EPS $${fd.eps.toFixed(2)}`, text: `别用花哨的调整后指标骗自己——${ev.symbol} 目前会计每股收益仍是负数，等商业模式真正造血再看。` };
      }
      if (failedGates.length === 0 && fd.impliedGrowth10y <= 28) {
        return { vote: "BUY", voteCn: "六门全过", metric: `6/6 门禁全绿`, text: `用逆向思维把大坑全排干净后，${ev.symbol} 六道安全门全绿且不透支泡沫，这就是值得坐等复利的位置。` };
      }
      return { vote: "WAIT", voteCn: "克制手痒", metric: `未过 ${failedGates[0]?.name || "估值关"}`, text: `绝大多数人都死于管不住手。${ev.symbol} 还有【${failedGates[0]?.name || "预期"}】没达标，坐着不动就是胜利。` };
    }
  },
  lynch: {
    id: "lynch", name: "彼得·林奇", en: "Peter Lynch", tag: "PEG 成长匹配度",
    avatar: LOCAL_AVATARS.lynch, panicAvatar: LOCAL_AVATARS.lynch,
    evaluate: function (ev, fd) {
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT") {
        return { vote: "VETO", voteCn: "基本面走坏", metric: `事件拉闸`, text: `买自己看得懂的成长股，但一旦季报内控或业绩出硬伤，千万别跟股票谈恋爱，立刻离场。` };
      }
      const pegTxt = fd.peg !== null ? `PEG ${fd.peg.toFixed(2)}` : (fd.pe ? `PE ${fd.pe.toFixed(1)}x` : "无PE");
      const gTxt = fd.revGrowth !== null ? `营收同比 ${fd.revGrowth >= 0 ? "+" : ""}${fd.revGrowth.toFixed(1)}% · ` : "";
      if ((ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") && (fd.peg === null || fd.peg <= 1.85)) {
        return { vote: "BUY", voteCn: "成长合理价", metric: pegTxt, text: `${gTxt}${ev.symbol} 的 ${pegTxt} 与成长性匹配，而且正好回踩 5 日均线打折促销，属于我最爱的 GARP 击球点！` };
      }
      if (fd.peg !== null && fd.peg > 2.3) {
        return { vote: "WAIT", voteCn: "PEG 偏高", metric: pegTxt, text: `${ev.symbol} 当前 ${pegTxt}，市盈率跑得比业绩增速快太多了，等股价消化估值回到绿带再看。` };
      }
      return { vote: "WAIT", voteCn: "跟踪订单", metric: pegTxt, text: `${gTxt}${ev.symbol} 当前「${ev.verdictCn}」，好成长股不急于追在半山腰，等回踩均线绿带再捡便宜。` };
    }
  },
  dalio: {
    id: "dalio", name: "瑞·达利欧", en: "Ray Dalio", tag: "全天候宏观与利差",
    avatar: LOCAL_AVATARS.dalio, panicAvatar: LOCAL_AVATARS.dalio,
    evaluate: function (ev, fd) {
      const y10 = (state.macro10yYield || MACRO_ECON_DEC2026.us10yYield).toFixed(2);
      const erpStr = `ERP ${fd.erpVs10y >= 0 ? "+" : ""}${fd.erpVs10y.toFixed(2)}%`;
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "REGIME_GATED" || ev.verdict === "SHOCK_HALT") {
        return { vote: "VETO", voteCn: "宏观收缩", metric: `10Y美债 ${y10}%`, text: `10Y 美债无风险收益率达 ${y10}%，叠加 ${ev.symbol} 触发「${ev.verdictCn}」，全天候框架要求用 TLT/GLD 分散风险。` };
      }
      if ((ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") && fd.beta <= 1.75) {
        return { vote: "BUY", voteCn: "风险平价通过", metric: `${erpStr} · β ${fd.beta}`, text: `明日 FOMC 议息前大盘宽度稳健，${ev.symbol}（Beta ${fd.beta}）落在低波动回踩带，配合 50 bps 定量仓位可纳入组合。` };
      }
      return { vote: "WAIT", voteCn: "严控相关性", metric: `${erpStr} · VIX 21.67`, text: `核心 CPI 仍在 3.7%、VIX 处于 21.67 警戒区。${ev.symbol} 当前「${ev.verdictCn}」，别在紧缩周期里单押高波动仓位。` };
    }
  },
  simons: {
    id: "simons", name: "吉姆·西蒙斯", en: "Jim Simons", tag: "纯数学统计期望",
    avatar: LOCAL_AVATARS.simons, panicAvatar: LOCAL_AVATARS.simons,
    evaluate: function (ev) {
      const zStr = `Z=${ev.d5Atr >= 0 ? "+" : ""}${ev.d5Atr.toFixed(2)}σ · RSI ${ev.rsi14.toFixed(0)}`;
      if (!ev.gates[0].pass || !ev.gates[1].pass) {
        return { vote: "VETO", voteCn: "负期望截断", metric: zStr, text: `不听故事只看分布：跳空与公告异常尾部的历史扣费胜率显著为负，模型执行硬编码清零。` };
      }
      if (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") {
        return { vote: "BUY", voteCn: "正期望触发", metric: zStr, text: `模型亮绿灯：${ev.symbol} 偏离度 ${ev.d5Atr.toFixed(2)} ATR 落入 [-0.45, +0.48] 均值回归甜区，扣 15 bps 滑点后统计期望为正。` };
      }
      if (ev.d5Atr > 0.48 || ev.rsi14 >= 70) {
        return { vote: "WAIT", voteCn: "右尾超买区", metric: zStr, text: `切忌人工干预模型！当前价格偏离 5 日均值 +${ev.d5Atr.toFixed(2)} ATR，追涨样本在历史回测中扣费超额为负。` };
      }
      return { vote: "WAIT", voteCn: "信噪比不足", metric: zStr, text: `${ev.symbol} 当前统计特征（${zStr}）未落入高夏普触发区间，保持空仓等待信噪比达标。` };
    }
  },
  livermore: {
    id: "livermore", name: "利弗莫尔", en: "Jesse Livermore", tag: "关键枢纽点与铁血止损",
    avatar: LOCAL_AVATARS.livermore, panicAvatar: LOCAL_AVATARS.livermore,
    evaluate: function (ev) {
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT") {
        return { vote: "VETO", voteCn: "破位禁入", metric: `量比 ${ev.rvol.toFixed(2)}x`, text: `报价带已经在尖叫危险！${ev.symbol} 放量破位或撞雷，逆着最小阻力线接飞刀会让本金瞬间蒸发！` };
      }
      if (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") {
        return { vote: "BUY", voteCn: "关键点共振", metric: `止损 ${ev.stopBps} bps`, text: `教科书级关键点！${ev.symbol} 回踩 5 日线不破且站稳分时均价 $${ev.vwapPrice.toFixed(2)}，止损钉死在 $${ev.stopPrice.toFixed(2)}！` };
      }
      if (ev.verdict === "LEADER_EXTENDED") {
        return { vote: "WAIT", voteCn: "拒绝追高", metric: `偏离 +${ev.d5Atr.toFixed(2)}A`, text: `错过关键点启动后绝不在半空中追单！${ev.symbol} 脱离 5 日枢纽太远，追进去一次正常回吐就会打穿止损。` };
      }
      return { vote: "WAIT", voteCn: "等最小阻力线", metric: `VWAP $${ev.vwapPrice.toFixed(2)}`, text: `大钱是坐出来的不是频繁交易赚来的。等 ${ev.symbol} 重新夺回分时均价与 20 日趋势线再扣扳机。` };
    }
  },
  soros: {
    id: "soros", name: "索罗斯", en: "George Soros", tag: "反身性与非对称狙击",
    avatar: LOCAL_AVATARS.soros, panicAvatar: LOCAL_AVATARS.soros,
    evaluate: function (ev) {
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT" || ev.verdict === "REGIME_GATED") {
        return { vote: "VETO", voteCn: "反身性崩塌", metric: `VIX 21.67`, text: `负反馈螺旋已经触发！${ev.symbol} 遭遇「${ev.reason}」，抛售会自我强化，先认错活下来再谈反击。` };
      }
      if (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") {
        return { vote: "BUY", voteCn: "非对称狙击", metric: `风险 ${ev.stopBps} bps`, text: `漂亮的盈亏不对称点！${ev.symbol} 消化浮筹后资金重新承接在 VWAP 上方，向下仅冒 ${ev.stopBps} bps 可控止损博取主升波段。` };
      }
      if (ev.verdict === "LEADER_EXTENDED") {
        return { vote: "WAIT", voteCn: "多头拥挤", metric: `RSI ${ev.rsi14.toFixed(0)}`, text: `市场共识正处在狂热拥挤端（RSI ${ev.rsi14.toFixed(0)}），此时入场的风险收益比严重倒挂，等浮筹洗出再狙击。` };
      }
      return { vote: "WAIT", voteCn: "观察预期差", metric: `${ev.verdictCn}`, text: `${ev.symbol} 尚未形成正反馈合力（${ev.verdictCn}），把弹药留给宏观催化与技术关键点共振的一刻。` };
    }
  },
  daxiao: {
    id: "daxiao", name: "李大霄", en: "Li Daxiao", tag: "专治地球顶追高",
    avatar: LOCAL_AVATARS.daxiao, panicAvatar: LOCAL_AVATARS.daxiao_panic,
    evaluate: function (ev) {
      if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT") {
        return { vote: "VETO", voteCn: "快缩手焊死", metric: `高危红灯`, text: `快缩手啊同志们！${ev.symbol}（${ev.cn}）撞上大雷了：「${ev.reason}」！这时候冲进去抄底，地板下面还有十八层地下室！` };
      }
      if (ev.verdict === "LEADER_EXTENDED") {
        return { vote: "WAIT", voteCn: "地球顶警报", metric: `飞出绿带 +${ev.d5Atr.toFixed(2)}A`, text: `哎呀地球顶警报！${ev.symbol} 冲出绿带 +${ev.d5Atr.toFixed(2)} ATR、RSI 干到 ${ev.rsi14.toFixed(0)}！千万别去给主力抬轿做好人好事！` };
      }
      if (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") {
        return { vote: "BUY", voteCn: "黄金绿带位", metric: `止损 $${ev.stopPrice.toFixed(2)}`, text: `好股票也要买在好位置！${ev.symbol}（${ev.cn}）乖乖落在绿色买点带里，均价 $${ev.vwapPrice.toFixed(2)} 托底，止损焊死在 $${ev.stopPrice.toFixed(2)}！` };
      }
      return { vote: "WAIT", voteCn: "喝茶等绿带", metric: ev.verdictCn, text: `${ev.symbol}（${ev.cn}）眼下是「${ev.verdictCn}」，还没进绿色甜区呢，捂紧钱包喝口茶，好猎人绝不乱开枪！` };
    }
  }
};

// 8 Interactive Missions
const MISSIONS = [
  {
    id: "m1", short: "① 绿带买点直觉", tab: "cockpit", targetId: "heroChartCard",
    tip: "平时平稳一条线，落进绿带才是不追高的好球！",
    run: function () {
      calmResetHeartbeat();
      state.showSweetRibbon = true;
      document.getElementById("chkSweetRibbon").checked = true;
      state.timeframe = "1M";
      syncTimeframeButtons();
      selectSymbol("ANET", false);
      speakMaster("看主图！平时行情线安静平稳不乱跳，保护你的专注力；半透明绿带就是 5 日成本买点区，ANET 稳稳落在绿带里，一眼就能做判断！");
    }
  },
  {
    id: "m2", short: "② 识破冲高诱多盘", tab: "cockpit", targetId: "shortTermPlaybookBar",
    tip: "看日内分位与 VWAP，一眼拆穿早盘冲高回落骗炮！",
    run: function () {
      calmResetHeartbeat();
      state.timeframe = "1D";
      syncTimeframeButtons();
      selectSymbol("CRWD", false);
      switchMaster("livermore", true);
      const ev = evaluateStock(getSelectedEquity(), true);
      speakMaster(`利弗莫尔短线铁律：看 CRWD 1D 分时！表面微涨 +${ev.chgPct.toFixed(2)}%，实则早盘跳空高开 +${ev.gapPct.toFixed(1)}% 冲至 $${ev.dayHigh.toFixed(2)} 后一路派发跌穿均价 $${ev.vwapPrice.toFixed(2)}，日内分位仅 ${ev.dayRangePct.toFixed(0)}%，一眼识破「冲高诱多派发」！`, true);
    }
  },
  {
    id: "m3", short: "③ 宏观与美债锚", tab: "cockpit", targetId: "macroEconPanel",
    tip: "看 5.02% 美债利率与股债金六大跨资产共振！",
    run: function () {
      state.macroDrawerOpen = true;
      document.getElementById("macroDeepDrawer").classList.remove("hidden");
      document.getElementById("macroDetailBtnLabel").textContent = "▴ 收起宏观透视";
      state.overlayBench = "TLT";
      syncOverlayButtons();
      renderAll(true);
      switchMaster("dalio", true);
      speakMaster("达利欧带你先看宏观机器：10Y 美债 5.02%、明日 FOMC 议息、VIX 21.67！我已经把 20 年美债 TLT 叠加到了主图上，股债跷跷板一目了然！");
    }
  },
  {
    id: "m4", short: "④ 八大宗师会诊", tab: "cockpit", targetId: "pantheonSectionCard",
    tip: "八位大师同时对当前股票投票打分！",
    run: function () {
      calmResetHeartbeat();
      selectSymbol("LLY", false);
      speakMaster("看下方【八大投资宗师同堂会诊】！巴菲特算 DCF、芒格查排雷、林奇看 PEG、达利欧比美债、西蒙斯算 Z-score，8 个人同时给你亮票！");
    }
  },
  {
    id: "m5", short: "⑤ Finnhub搜全美股", tab: "cockpit", targetId: "omniboxWrap",
    tip: "内置密钥直连 Finnhub 搜全美股代码与实时财报！",
    run: function () {
      const inp = document.getElementById("omniboxInput");
      inp.value = "RKLB";
      openOmnibox();
      triggerOmniboxSearch("RKLB");
      speakMaster("内置 Finnhub 官方接口已激活！搜任意美股代码（如 RKLB、NVO、OKLO）或中文关键词，都能直连最新报价与 ROE/PE 基本面！");
    }
  },
  {
    id: "m6", short: "⑥ 突发利空急刹", tab: "catalyst", targetId: "tourJin10Card",
    tip: "Finnhub + 金十突发财报推迟，第一道门秒拉闸！",
    run: function () {
      switchTab("catalyst");
      injectCustomFlash("AAPL", "【突发演练】宣布推迟披露季度财报并提交 Form NT 10-Q", "实战压力演练");
    }
  },
  {
    id: "m7", short: "⑦ 以损定量算仓", tab: "catalyst", targetId: "tourBpsCard",
    tip: "单笔最多亏 50 bps ($500)，自动倒推买几股！",
    run: function () {
      switchTab("catalyst");
      document.getElementById("inpRiskBps").value = "50";
      renderBpsCalculator();
      speakMaster("10 万美元账户定死单笔最多亏 50 bps（500 美元），系统按止损红线距离自动算出股数，就算看错也绝不伤筋动骨！");
    }
  },
  {
    id: "m8", short: "⑧ 时光机防作弊", tab: "timemachine", targetId: "tourTimeMachineCard",
    tip: "封印右边 5 天 K 线盖哈希章盲测真实胜率！",
    run: function () {
      switchTab("timemachine");
      resetTimeMachineRound();
      speakMaster("看着历史图人人都是股神！时光机把右边 5 天 K 线彻底封印，必须先盖 SHA-256 钢印下单再揭晓扣费真账！");
    }
  }
];

const EXPLAIN_TOPICS = {
  macro_strip: "六大跨资产风向标：纳指 QQQ、芯片 SOXX、标普 SPY、罗素小盘 IWM、20年长债 TLT、黄金 GLD。点任意卡片直接切入 445px 大主图看盘！",
  macro_econ: "宏观经济底盘：实时锚定美联储基准利率 3.75%–4.00%、10Y 美债 5.02%、核心 CPI 3.7% 与恐慌指数 VIX 21.67，防止逆宏观周期重仓。",
  intraday_tape: "短线盘口三要素：日内强弱分位 Day-Range %（靠近100%代表收盘抢筹，低于35%且破VWAP代表冲高回落诱多）、开盘缺口与实时量比 RVOL。",
  short_term_playbook: "短线作战剧本：下单前一眼锁定 ① 5日线低吸绿带、② 1R破位硬止损、③ 1.5R减半推保本与2.5R清波段目标、④ 扣除15bps摩擦后距上方结构阻力的真实净赔率 Net R:R。",
  price_chart: "445px 零闪烁直觉主图：采用原地无感刷新技术。半透明绿带是「5日成本买点区」，红虚线是「破位止损线」，落进绿带才出手！",
  rsi14: "动量温度计 RSI-14：高于 70 代表买盘过热易回吐，低于 30 代表超卖。标题栏已反解出触发 70 和 30 的精确临界股价。",
  spatial_gauge: "位置直觉尺：把不同股价统一折算成日均波幅 ATR。圆点落在中间绿带且位于金色分时均价右侧，就是高赔率低吸点。",
  fundamentals_xray: "Finnhub 基本面透视：自动拉取市盈率 PE、盈利收益率、对比 5.02% 美债的股权风险溢价 ERP、ROE、营收增速与逆向 DCF 隐含增速。",
  pantheon_board: "八大宗师同堂会诊：巴菲特、芒格、林奇、达利欧、西蒙斯、利弗莫尔、索罗斯、李大霄从 8 个正交维度同时对当前股票亮票打分！",
  ma5_atr: "5日成本与日波幅：5日均线是短线资金平均成本，日波幅 ATR 衡量每天正常震荡几美元。",
  vwap: "分时均价 VWAP：今日开盘以来所有成交筹码的平均成本价，站稳其上代表当日买盘处于盈利状态。",
  stop_bps: "破位止损红线：下单前先设好的认错离场价。100 bps = 1%，止损越宽，建议买入股数自动等比缩小。",
  bps_card: "以损定量：按账户总资金的 50 bps（0.5%）反推股数，把单笔最大回撤锁死在可控范围内。"
};

// ==================== FINNHUB TOKEN-BUCKET RATE GOVERNOR (ZERO HTTP 429!) ====================
function pruneFinnhubWindow() {
  const cutoff = Date.now() - 60000;
  try {
    const shared = JSON.parse(localStorage.getItem("qd_fh_bucket_v4") || "null");
    if (shared && Array.isArray(shared.ts)) {
      const merged = Array.from(new Set(state.finnhubCallTimestamps.concat(shared.ts))).sort((a, b) => a - b);
      state.finnhubCallTimestamps = merged;
      if (shared.backoff && shared.backoff > state.finnhubBackoffUntil) state.finnhubBackoffUntil = shared.backoff;
    }
  } catch (_) {}
  while (state.finnhubCallTimestamps.length && state.finnhubCallTimestamps[0] < cutoff) {
    state.finnhubCallTimestamps.shift();
  }
  try {
    localStorage.setItem("qd_fh_bucket_v4", JSON.stringify({ ts: state.finnhubCallTimestamps, backoff: state.finnhubBackoffUntil }));
  } catch (_) {}
}

function canSpendFinnhubToken(highPriority) {
  if (!state.finnhubApiKey) return false;
  const now = Date.now();
  if (now < state.finnhubBackoffUntil) return false;
  pruneFinnhubWindow();
  const limit = highPriority ? 54 : 44; // Finnhub free limit is 60/min; reserve 10-16 slots so user clicks never 429!
  return state.finnhubCallTimestamps.length < limit;
}

async function finnhubGet(pathWithQuery, highPriority, timeoutMs) {
  if (!canSpendFinnhubToken(highPriority)) return null;
  const sep = pathWithQuery.includes("?") ? "&" : "?";
  const url = `https://finnhub.io/api/v1${pathWithQuery}${sep}token=${encodeURIComponent(state.finnhubApiKey)}`;
  const t0 = performance.now();
  state.finnhubCallTimestamps.push(Date.now());
  updateBusTelemetryDom();
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(timeoutMs || 3200) });
    if (res.status === 429) {
      // Graceful 12s cool-off if external tab shared same key
      state.finnhubBackoffUntil = Date.now() + 12000;
      updateBusTelemetryDom("配额冷却保护中");
      return null;
    }
    if (!res.ok) return null;
    const json = await res.json();
    state.lastLatencyMs = Math.max(1, Math.round(performance.now() - t0));
    updateBusTelemetryDom();
    return json;
  } catch (_) {
    return null;
  }
}

function updateBusTelemetryDom(overrideNote) {
  pruneFinnhubWindow();
  const rpm = state.finnhubCallTimestamps.length;
  const latTxt = state.lastLatencyMs !== null ? `${state.lastLatencyMs}ms` : "就绪";
  const badge = document.getElementById("finnhubTelemetryBadge");
  if (badge) badge.textContent = overrideNote || `${latTxt} · ${rpm}/60m`;
  const qEl = document.getElementById("busStatusQuota");
  if (qEl) qEl.textContent = `${rpm} / 48 req/min (硬上限60防429)`;
  const lEl = document.getElementById("busStatusLatency");
  if (lEl && state.lastLatencyMs !== null) lEl.textContent = `${state.lastLatencyMs} ms`;
  const cEl = document.getElementById("busStatusChannel");
  if (cEl) {
    cEl.textContent = state.finnhubApiKey ? (overrideNote || "Finnhub 官方接口已激活") : "公共备用通道";
    cEl.style.color = state.finnhubApiKey ? "var(--sig-green)" : "var(--sig-amber)";
  }
}

// Fetch live Finnhub /stock/metric + /stock/profile2 for the active stock (10-min cache)
async function fetchFinnhubFundamentals(sym) {
  if (!sym || !state.finnhubApiKey) return;
  const existing = state.fundamentalsCache[sym];
  if (existing && (Date.now() - existing.fetchedAt < 600000)) return;
  if (state.fundamentalsInFlight[sym]) return;
  state.fundamentalsInFlight[sym] = true;
  try {
    const [metricRes, profRes] = await Promise.all([
      finnhubGet(`/stock/metric?symbol=${encodeURIComponent(sym)}&metric=all`, true, 3800),
      finnhubGet(`/stock/profile2?symbol=${encodeURIComponent(sym)}`, false, 3800)
    ]);
    const m = metricRes?.metric || {};
    const p = profRes || {};
    if (Object.keys(m).length > 0 || p.marketCapitalization) {
      const eq = state.equities.find(e => e.symbol === sym);
      const rec = {
        fetchedAt: Date.now(),
        isLive: true,
        pe: Number.isFinite(Number(m.peBasicExclExtraTTM)) ? Number(m.peBasicExclExtraTTM)
          : (Number.isFinite(Number(m.peTTM)) ? Number(m.peTTM) : eq?.pe ?? null),
        eps: Number.isFinite(Number(m.epsBasicExclExtraItemsTTM)) ? Number(m.epsBasicExclExtraItemsTTM)
          : (Number.isFinite(Number(m.epsTTM)) ? Number(m.epsTTM) : eq?.eps ?? null),
        roe: Number.isFinite(Number(m.roeTTM)) ? Number(m.roeTTM) : undefined,
        grossMargin: Number.isFinite(Number(m.grossMarginTTM)) ? Number(m.grossMarginTTM) : undefined,
        revGrowth: Number.isFinite(Number(m.revenueGrowthTTMYoy)) ? Number(m.revenueGrowthTTMYoy)
          : (Number.isFinite(Number(m.revenueGrowthQuarterlyYoy)) ? Number(m.revenueGrowthQuarterlyYoy) : undefined),
        beta: Number.isFinite(Number(m.beta)) ? Number(Number(m.beta).toFixed(2)) : undefined,
        high52w: Number.isFinite(Number(m["52WeekHigh"])) ? Number(m["52WeekHigh"]) : eq?.high52w,
        low52w: Number.isFinite(Number(m["52WeekLow"])) ? Number(m["52WeekLow"]) : eq?.low52w,
        divYield: Number.isFinite(Number(m.dividendYieldIndicatedAnnual)) ? Number(m.dividendYieldIndicatedAnnual) : 0,
        mcapB: p.marketCapitalization ? Number((Number(p.marketCapitalization) / 1000).toFixed(1)) : eq?.mcapB,
        industry: p.finnhubIndustry || eq?.sector || ""
      };
      state.fundamentalsCache[sym] = rec;
      if (eq) {
        if (rec.pe !== null) eq.pe = rec.pe;
        if (rec.eps !== null) eq.eps = rec.eps;
        if (rec.mcapB) eq.mcapB = rec.mcapB;
        if (rec.high52w) eq.high52w = rec.high52w;
        if (rec.low52w) eq.low52w = rec.low52w;
      }
      if (sym === state.selectedSymbol) {
        const ev = evaluateStock(getSelectedEquity(), true);
        renderFundamentalsStrip(ev);
        renderPantheonBoard(ev);
        if (state.activeTab === "valuation") renderDcfAndMuseum();
      }
    }
  } finally {
    state.fundamentalsInFlight[sym] = false;
  }
}

// ==================== CARDIAC SURGE / PLUNGE HEARTBEAT ENGINE (CALM BY DEFAULT!) ====================
let audioCtx = null;
function playLubDubThump(isPlunge) {
  if (!state.heartbeatAudioEnabled) return;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    if (!audioCtx) audioCtx = new AC();
    if (audioCtx.state === "suspended") audioCtx.resume();
    const now = audioCtx.currentTime;
    // Double cardiac beat: "lub" (0.00s) + "dub" (0.19s)
    [0, 0.19].forEach((offset, idx) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = "sine";
      const baseFreq = isPlunge ? (idx === 0 ? 54 : 44) : (idx === 0 ? 64 : 78);
      osc.frequency.setValueAtTime(baseFreq, now + offset);
      osc.frequency.exponentialRampToValueAtTime(28, now + offset + 0.13);
      gain.gain.setValueAtTime(0.001, now + offset);
      gain.gain.linearRampToValueAtTime(idx === 0 ? 0.14 : 0.10, now + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.14);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(now + offset);
      osc.stop(now + offset + 0.15);
    });
  } catch (_) {}
}

function scheduleShockAutoDismiss(delayMs) {
  if (state.heartbeatExpireTimer) { clearTimeout(state.heartbeatExpireTimer); state.heartbeatExpireTimer = null; }
  const wait = Math.max(1500, Number(delayMs) || 8000);
  state.heartbeatExpireTimer = setTimeout(() => {
    if (state.heartbeatHoverPaused) {
      scheduleShockAutoDismiss(3000);
      return;
    }
    setHeartbeatVisualMode("CALM");
  }, wait);
}

function setHeartbeatVisualMode(mode, headlineLabel, subLabel) {
  if (!state.shockSentinelEnabled && mode !== "CALM") mode = "CALM";
  state.heartbeatMode = mode; // "CALM" | "SURGE" | "PLUNGE"
  const pBox = document.getElementById("activePriceBox");
  const mBox = document.getElementById("cardiacMonitorBox");
  const path = document.getElementById("ecgPathLine");
  const stTxt = document.getElementById("cardiacStateText");
  const sbTxt = document.getElementById("cardiacSubText");
  const resetBtn = document.getElementById("btnCalmResetBeat");

  if (state.heartbeatExpireTimer) { clearTimeout(state.heartbeatExpireTimer); state.heartbeatExpireTimer = null; }
  if (state.heartbeatSoundTimer) { clearInterval(state.heartbeatSoundTimer); state.heartbeatSoundTimer = null; }

  if (pBox) pBox.classList.remove("heartbeat-surge", "heartbeat-plunge");
  if (path) path.classList.remove("ecg-trace-active");

  // NON-DEFAULT HIDDEN INVARIANT: 0 pixels, display:none whenever CALM!
  if (mode === "CALM") {
    if (mBox) mBox.classList.add("hidden");
    if (path) {
      path.setAttribute("d", "M 2 14 L 94 14");
      path.setAttribute("stroke", "var(--ink-muted)");
    }
    if (stTxt) stTxt.textContent = "";
    if (sbTxt) sbTxt.textContent = "";
    if (resetBtn) resetBtn.classList.add("hidden");
    return;
  }

  const isSurge = mode === "SURGE";
  const stroke = isSurge ? "var(--sig-green)" : "var(--sig-red)";
  if (mBox) {
    mBox.classList.remove("hidden");
    mBox.style.borderColor = stroke;
    mBox.style.background = isSurge ? "var(--sig-green-bg)" : "var(--sig-red-bg)";
  }
  if (pBox) pBox.classList.add(isSurge ? "heartbeat-surge" : "heartbeat-plunge");
  if (path) {
    path.setAttribute("d", "M 2 15 L 18 15 L 23 11 L 27 15 L 33 15 L 36 22 L 41 3 L 46 25 L 50 15 L 58 15 L 64 9 L 70 15 L 94 15");
    path.setAttribute("stroke", stroke);
    path.classList.add("ecg-trace-active");
  }
  if (stTxt) {
    stTxt.textContent = headlineLabel || (isSurge ? "⚡ 极端逼空异动警报" : "⚡ 极端闪崩破位警报");
    stTxt.style.color = stroke;
  }
  if (sbTxt) {
    sbTxt.textContent = subLabel || "触发尾部波动率阈值，请注意风控线";
  }
  if (resetBtn) resetBtn.classList.remove("hidden");

  // At most 2 crisp low-frequency double-thumps if user explicitly enabled audio in Data Bus modal
  if (state.heartbeatAudioEnabled) {
    playLubDubThump(!isSurge);
    let count = 1;
    state.heartbeatSoundTimer = setInterval(() => {
      if (count >= 2 || state.heartbeatMode === "CALM") {
        clearInterval(state.heartbeatSoundTimer);
        state.heartbeatSoundTimer = null;
        return;
      }
      playLubDubThump(!isSurge);
      count++;
    }, 950);
  }

  // Transient 8-second flash, then automatically vanishes back to 0-pixel hidden state!
  scheduleShockAutoDismiss(8000);
}

function calmResetHeartbeat() {
  if (state.simPricePct !== 0) {
    state.simPricePct = 0;
    const sld = document.getElementById("sldSimPricePct");
    if (sld) sld.value = "0";
  }
  setHeartbeatVisualMode("CALM");
  renderAll(false);
}

function triggerSimulatedShock(direction) {
  const eq = getSelectedEquity();
  const pct = direction === "SURGE" ? 8.5 : -8.5;
  state.simPricePct = pct;
  const sld = document.getElementById("sldSimPricePct");
  if (sld) sld.value = String(pct);
  renderAll(false);
  const ev = evaluateStock(eq, true);
  if (direction === "SURGE") {
    setHeartbeatVisualMode("SURGE", `⚡ [沙盘演练] ${eq.symbol} 极端逼空断层 +8.5%`, `现价 ${formatUsd(ev.price)} 远超5日绿带 (+${ev.d5Atr.toFixed(2)} ATR)，严禁追高接盘`);
    speakMaster(`${getMaster().name}异动提醒：[沙盘演练] ${eq.symbol} 盘中突发 +8.5% 逼空断层至 ${formatUsd(ev.price)}，已远离安全买点带，切忌情绪追涨，持仓者可按 2.5R 目标分批止盈。`, false);
  } else {
    setHeartbeatVisualMode("PLUNGE", `⚡ [沙盘演练] ${eq.symbol} 极端闪崩断层 -8.5%`, `跌穿 VWAP ${formatUsd(ev.vwapPrice)} 与硬止损 ${formatUsd(ev.stopPrice)}，熔断锁死`);
    speakMaster(`${getMaster().name}紧急风控：[沙盘演练] ${eq.symbol} 突发 -8.5% 闪崩断层至 ${formatUsd(ev.price)}，击穿分时均价与 1R 止损线，严禁伸手接飞刀！`, true);
  }
}

// ==================== PROP-DESK TAIL-SHOCK SENTINEL & TIER-1 CATALYST FIREWALL ====================
const CLICKBAIT_NOISE_RE = /\b(why\s+.{1,36}\s+(dropped|fell|slipped|surged|jumped|soared|plunged|tanked)|stocks?\s+to\s+(buy|watch|avoid|hold)|top\s+\d+\s+stocks|what\s+to\s+expect|earnings\s+preview|market\s+recap|daily\s+roundup|podcast|opinion|analyst\s+maintains)\b|(盘点|复盘|前瞻|为什么大跌|为何暴涨|值得买的.*股|机构观点汇总|收盘综述)/i;

function classifyHeadline(text) {
  const raw = (text || "").trim();
  const t = raw.toLowerCase();
  if (!raw) return { polarity: "NEUTRAL_NOISE", isTier1Shock: false, impact: "常规资讯，按客观量价执行" };
  if (CLICKBAIT_NOISE_RE.test(raw)) {
    return { polarity: "NEUTRAL_NOISE", isTier1Shock: false, impact: "复盘/观点类资讯，已过滤防误报" };
  }
  const crit = [
    /nt\s*10-[kq]/, /delayed\s+(earnings|filing|10-[kq]|quarterly|annual)/, /推迟.*(财报|季报|年报|披露|提交)/, /延期.*(财报|季报|年报)/,
    /internal[- ]control\s+(material\s+)?weakness/, /内部控制.*缺陷/, /restatement/, /财务重述|会计差错/,
    /auditor\s+resign/, /审计师辞职/, /\b(indict|indicted|criminal\s+probe|sec\s+charges|fraud\s+probe)\b/, /刑事|欺诈调查|立案调查/,
    /trading\s+halt|delist/, /停牌|退市警告/, /大幅下调.*指引|下调.*全年指引|slashes?\s+guidance|cuts?\s+(full[- ]year\s+|quarterly\s+)?guidance|profit\s+warning|业绩暴雷/,
    /complete\s+response\s+letter|clinical\s+hold|fda\s+reject/, /fda.*拒绝|临床暂停/
  ];
  for (const re of crit) {
    if (re.test(t)) return { polarity: "BEARISH_CRITICAL", isTier1Shock: true, impact: "一级重大利空：48小时事件熔断，严禁抄底" };
  }

  const bullTier1 = [
    /raises?\s+(full[- ]year\s+|quarterly\s+|annual\s+)?guidance|raises?\s+outlook/, /上调.*(全年|季度|营收|利润)?指引/,
    /agrees?\s+to\s+(acquire|buy|be\s+acquired)|buyout\s+at\s+\$|definitive\s+merger/, /溢价收购|达成并购协议|私有化要约/,
    /fda\s+approv|breakthrough\s+therapy/, /获\s*fda\s*批准/,
    /reinstate|复职/, /clears?\s+.*investigation|drops?\s+(investigation|probe|charges)|无罪|撤诉|撤销调查/,
    /百亿.*大单|重大算力合同|special\s+dividend|特别回购/
  ];
  for (const re of bullTier1) {
    if (re.test(t)) return { polarity: "BULLISH_CATALYST", isTier1Shock: true, impact: "一级重磅利好：站稳均价可顺势跟进" };
  }

  const mod = [
    /congressional|hearing|grilled/, /国会|听证|质询/, /antitrust|probe|subpoena/, /反垄断|调查|传票/,
    /vix.*跳升|rate\s+hike|加息|静默保护期|发布.*财季业绩/
  ];
  for (const re of mod) {
    if (re.test(t)) return { polarity: "BEARISH_MODERATE", isTier1Shock: false, impact: "观察级风险，跌破分时均价即拉闸" };
  }

  const bullRoutine = [/大单|提速|强劲|韧性|站稳|beat|超预期/];
  for (const re of bullRoutine) {
    if (re.test(t)) return { polarity: "BULLISH_CATALYST", isTier1Shock: false, impact: "正面催化，站稳均价共振确认" };
  }
  return { polarity: "NEUTRAL_NOISE", isTier1Shock: false, impact: "常规资讯，按客观量价执行" };
}

function maybeWakeShockFromCatalyst(sym, headline, cls, pubUnixSec, isManualDrill) {
  if (!state.shockSentinelEnabled || !cls || cls.polarity === "NEUTRAL_NOISE") return false;
  if (!isManualDrill) {
    if (!state.newsBootSynced) return false; // Boot sync NEVER fires shock banner
    const nowSec = Date.now() / 1000;
    const ageSec = pubUnixSec ? (nowSec - Number(pubUnixSec)) : Infinity;
    // Strict 15-minute freshness gate (-60s clock skew tolerance .. +900s max age)
    if (!(ageSec >= -60 && ageSec <= 900)) return false;
    const cdKey = `${sym}|${cls.polarity}`;
    const lastAlertTs = state.catalystCooldownByKey[cdKey] || 0;
    if (Date.now() - lastAlertTs < 45 * 60 * 1000) return false;
  }

  const eq = state.equities.find(e => e.symbol === sym) || getSelectedEquity();
  const ev = evaluateStock(eq, sym === state.selectedSymbol);
  const tagPrefix = isManualDrill ? "[快讯演练] " : "";
  const shortTitle = headline.length > 44 ? headline.slice(0, 44) + "…" : headline;

  if (cls.polarity === "BEARISH_CRITICAL" && cls.isTier1Shock) {
    state.catalystCooldownByKey[`${sym}|${cls.polarity}`] = Date.now();
    setHeartbeatVisualMode("PLUNGE", `⚡ ${tagPrefix}${sym} 一级重大利空熔断`, `${shortTitle} · G1安全门已锁死`);
    return true;
  }
  if (cls.polarity === "BEARISH_MODERATE") {
    // Tier-2 moderate risk ONLY wakes shock HUD if price simultaneously breaks below VWAP * 0.992 with volume/drop confirmation
    const tapeBroken = ev.price < ev.vwapPrice * 0.992 && (ev.rvol >= 2.0 || ev.chgPct <= -2.5);
    if (!tapeBroken) return false;
    state.catalystCooldownByKey[`${sym}|${cls.polarity}`] = Date.now();
    setHeartbeatVisualMode("PLUNGE", `⚡ ${tagPrefix}${sym} 利空共振破均价`, `${shortTitle} · 跌穿 VWAP ${formatUsd(ev.vwapPrice)}`);
    return true;
  }
  if (cls.polarity === "BULLISH_CATALYST" && cls.isTier1Shock) {
    if (eq.eventTag) return false; // Hard blackout overrides bullish pop
    state.catalystCooldownByKey[`${sym}|${cls.polarity}`] = Date.now();
    setHeartbeatVisualMode("SURGE", `⚡ ${tagPrefix}${sym} 一级重磅利好刺激`, `${shortTitle} · 盯紧 VWAP ${formatUsd(ev.vwapPrice)} 承接`);
    return true;
  }
  return false;
}

function evaluateLivePriceTailShock(eq, prevPrice, newPrice, nowMs, extraMeta) {
  if (!state.shockSentinelEnabled || !eq || !(prevPrice > 0) || !(newPrice > 0)) return false;
  if (extraMeta?.isBootSync) {
    eq._hasLiveBaseline = true;
    return false;
  }
  // First real quote sync establishes baseline price without false-alarming on overnight gap vs cached snapshot
  if (!eq._hasLiveBaseline && !extraMeta?.allowFirstTickShock) {
    eq._hasLiveBaseline = true;
    eq.recentWindow60s = [{ t: nowMs, p: newPrice }];
    return false;
  }
  eq._hasLiveBaseline = true;

  const deltaPct = ((newPrice - prevPrice) / prevPrice) * 100;
  const vixVal = Number(MACRO_ECON_DEC2026?.vix) || 21.67;
  const vixMult = Math.max(1.0, vixVal / 18.0); // 1.204x under VIX 21.67
  const atrPct = clampNum(((eq.atr5 || prevPrice * 0.025) / prevPrice) * 100, 1.2, 18.0, 2.8);

  // Maintain 60-second sliding tape window for Kaufman Efficiency Ratio (ER) waterfall/squeeze check
  if (!Array.isArray(eq.recentWindow60s)) eq.recentWindow60s = [];
  if (eq.recentWindow60s.length === 0) {
    eq.recentWindow60s.push({ t: nowMs - 1000, p: prevPrice });
  }
  const lastPt = eq.recentWindow60s[eq.recentWindow60s.length - 1];
  if (!lastPt || Math.abs(newPrice - lastPt.p) / Math.max(0.0001, lastPt.p) >= 0.0001) {
    eq.recentWindow60s.push({ t: nowMs, p: newPrice });
  }
  while (eq.recentWindow60s.length > 1 && (nowMs - eq.recentWindow60s[0].t) > 60000) {
    eq.recentWindow60s.shift();
  }

  // 1) Flash Tape Gap: single tick >= max(1.80% * vixMult, 0.58 * atrPct) -> min >= 2.17%
  const flashGapThr = Math.max(1.80 * vixMult, 0.58 * atrPct);
  const hitFlashGap = Math.abs(deltaPct) >= flashGapThr;

  // 2) 60s Unidirectional Waterfall / Short-Squeeze: >= 8 ticks over >= 15s, Kaufman ER >= 0.72, dirRatio >= 0.75, |winRet| >= max(2.90%, 0.78*ATR%)
  let hitWaterfall = false;
  let winRetPct = 0;
  const win = eq.recentWindow60s;
  if (win.length >= 8 && (nowMs - win[0].t) >= 15000) {
    const netDiff = newPrice - win[0].p;
    winRetPct = win[0].p > 0 ? (netDiff / win[0].p) * 100 : 0;
    let pathSum = 0, sameDirSteps = 0, activeSteps = 0;
    const netSign = Math.sign(netDiff);
    for (let i = 1; i < win.length; i++) {
      const step = win[i].p - win[i - 1].p;
      if (Math.abs(step) > 0) {
        pathSum += Math.abs(step);
        activeSteps++;
        if (Math.sign(step) === netSign) sameDirSteps++;
      }
    }
    const er = pathSum > 0 ? Math.abs(netDiff) / pathSum : 0;
    const dirRatio = activeSteps > 0 ? sameDirSteps / activeSteps : 0;
    const wfThr = Math.max(2.90, 0.78 * atrPct);
    if (activeSteps >= 6 && er >= 0.72 && dirRatio >= 0.75 && Math.abs(winRetPct) >= wfThr) {
      hitWaterfall = true;
    }
  }

  // 3) High-Volume Session Extreme Capitulation / Breakout: |dayChg| >= max(6.6%, 1.65*ATR%) + RVOL >= 2.2x at session High/Low
  const dayChgPct = eq.priorClose > 0 ? ((newPrice / eq.priorClose) - 1) * 100 : 0;
  const nearHigh = eq.high > 0 && ((eq.high - newPrice) / eq.high) <= 0.002;
  const nearLow = eq.low > 0 && ((newPrice - eq.low) / eq.low) <= 0.002;
  const hitExtreme = !eq._sessionExtremeAlerted
    && Math.abs(dayChgPct) >= Math.max(6.60, 1.65 * atrPct)
    && (eq.rvol || 1.0) >= 2.20
    && ((dayChgPct > 0 && nearHigh) || (dayChgPct < 0 && nearLow));

  if (!hitFlashGap && !hitWaterfall && !hitExtreme) return false;

  // 15-Minute Per-Symbol Refractory Cooldown (900,000 ms), bypassed ONLY if price extends another max(2.2%, 0.65*ATR%)
  const cd = state.shockCooldownBySym[eq.symbol];
  const COOLDOWN_MS = 15 * 60 * 1000;
  if (cd && (nowMs - cd.lastTs) < COOLDOWN_MS) {
    const extPct = cd.lastPrice > 0 ? Math.abs(((newPrice - cd.lastPrice) / cd.lastPrice) * 100) : 0;
    const escThr = Math.max(2.20, 0.65 * atrPct);
    if (extPct < escThr || cd.count >= 3) return false;
  }

  const prevCount = (cd && (nowMs - cd.lastTs) < COOLDOWN_MS) ? cd.count : 0;
  state.shockCooldownBySym[eq.symbol] = {
    lastTs: nowMs,
    lastPrice: newPrice,
    count: prevCount + 1
  };
  if (hitExtreme) eq._sessionExtremeAlerted = true;
  if (hitWaterfall) eq.recentWindow60s = [{ t: nowMs, p: newPrice }];

  if (eq.symbol !== state.selectedSymbol) return false;

  const ev = evaluateStock(eq, true);
  const effMove = hitFlashGap ? deltaPct : (hitWaterfall ? winRetPct : dayChgPct);
  const isSurge = effMove > 0;
  const reasonTag = hitFlashGap ? `单笔断层 ${effMove >= 0 ? "+" : ""}${effMove.toFixed(2)}%`
    : (hitWaterfall ? `60s单边${isSurge ? "逼空" : "瀑布"} ${effMove >= 0 ? "+" : ""}${effMove.toFixed(2)}%`
    : `放量极值突破 ${dayChgPct >= 0 ? "+" : ""}${dayChgPct.toFixed(2)}%`);
  const actionSub = isSurge
    ? `现价 ${formatUsd(ev.price)} (距5日线 ${ev.d5Atr >= 0 ? "+" : ""}${ev.d5Atr.toFixed(2)}A) · 勿追高，盯 1.5R/2.5R 止盈位`
    : `现价 ${formatUsd(ev.price)} · 关注 VWAP ${formatUsd(ev.vwapPrice)} 与硬止损 ${formatUsd(ev.stopPrice)}`;

  setHeartbeatVisualMode(
    isSurge ? "SURGE" : "PLUNGE",
    `⚡ ${eq.symbol} ${isSurge ? "盘中异动急拉" : "盘中异动急挫"} · ${reasonTag}`,
    actionSub
  );
  return true;
}

function computeCohortBreadth() {
  const pool = state.equities.filter(e => e.isDefault);
  const changes = pool.map(e => ((e.livePrice / e.priorClose) - 1) * 100);
  const belowVwap = pool.filter(e => e.livePrice < e.vwapBase).length;
  const ratio = pool.length ? belowVwap / pool.length : 0;
  const med = median(changes);
  const breadthTripped = pool.length >= 8 && (ratio >= 0.65 || med <= -1.20);
  const nqTripped = state.simNqPct <= -1.50;
  let reason = "大盘顺风";
  if (nqTripped) reason = `纳指期货 ${state.simNqPct.toFixed(2)}%`;
  else if (ratio >= 0.65) reason = `${(ratio * 100).toFixed(0)}% 跌破均价`;
  else if (med <= -1.20) reason = `中位数 ${med.toFixed(2)}%`;
  return { belowRatio: ratio, abovePct: Math.round((1 - ratio) * 100), medianChg: med, tripped: nqTripped || breadthTripped, reason };
}
