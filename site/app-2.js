"use strict";
function evaluateStock(eq, useSimOverrides) {
  const isAct = useSimOverrides && eq.symbol === state.selectedSymbol;
  const catKey = state.customCatalysts[eq.symbol]?.headline || "";
  const cacheKey = !isAct ? `${eq.livePrice}|${eq.priorClose}|${state.simNqPct}|${catKey}` : "";
  if (!isAct && state.evalCache[eq.symbol]?.key === cacheKey) {
    return state.evalCache[eq.symbol].val;
  }
  const mult = isAct ? (1 + state.simPricePct / 100) : 1;
  const price = Math.max(0.0002, (Number(eq.livePrice) || 1) * mult);
  const series = eq.series.slice();
  series[series.length - 1] = price;

  const ma5 = Math.max(0.0001, mean(series.slice(-5)));
  const ma20 = Math.max(0.0001, mean(series.slice(-20)));
  const ma20Prev = Math.max(0.0001, mean(series.slice(-25, -5)));
  const ma20Rising = ma20 >= ma20Prev * 0.997;
  const atr = Math.max(Math.min(eq.atr5 || 0.01, price * 0.65), price * 0.012, 0.0001);
  const d5Atr = (price - ma5) / atr;
  const chgPct = ((price / Math.max(0.01, eq.priorClose)) - 1) * 100;

  const vwapAtr = isAct && state.simVwapAtr !== null ? state.simVwapAtr : ((price - eq.vwapBase) / atr);
  const vwapPrice = Math.max(0.01, price - vwapAtr * atr);
  const rvol = Math.max(0.05, isAct && state.simRvol !== null ? state.simRvol : (eq.rvol || 1.0));
  const twoBars = isAct ? state.simTwoBars : true;

  const rsiInfo = computeWilderRsiSeries(series, 14);
  const rawRsi = rsiInfo.series[rsiInfo.series.length - 1];
  const rsi14 = Number.isFinite(rawRsi) ? rawRsi : 50;
  const rsi70Price = solveRsiTargetPrice(series, 70);
  const rsi30Price = solveRsiTargetPrice(series, 30);

  const rawStop = Math.min(price - 0.8 * atr, Math.max(ma5 - 0.85 * atr, vwapPrice - 0.45 * atr));
  const stopFloor = price < 0.05 ? 0.0001 : 0.01;
  const stopPrice = Math.max(stopFloor, Math.min(price * 0.992, rawStop));
  const stopDistPct = ((price - stopPrice) / price) * 100;
  const stopBps = Math.max(10, Math.round(stopDistPct * 100));
  const maxWeightPct = Math.min(10.0, (0.005 / Math.max(0.005, stopDistPct / 100)) * 100);

  const riskPerShare = Math.max(0.0001, price - stopPrice);
  const ma20HeadroomR = (!ma20Rising && ma20 > price) ? ((ma20 - price) / riskPerShare) : 99;

  // Pro Short-Term Pillar 1: Intraday Day-Range %, Opening Gap % & Bull-Trap Detector
  const dayOpen = Number(eq.open) > 0 ? Number(eq.open) : eq.priorClose;
  const baseHigh = Math.max(dayOpen, Number(eq.high) || 0, eq.priorClose);
  const baseLow = Math.min(dayOpen, (Number(eq.low) > 0 ? Number(eq.low) : dayOpen), eq.priorClose);
  const dayHigh = Math.max(price, vwapPrice, baseHigh);
  const dayLow = Math.min(price, vwapPrice, baseLow);
  const daySpan = Math.max(0.0001, dayHigh - dayLow);
  const dayRangePct = clampNum(((price - dayLow) / daySpan) * 100, 0, 100, 50);
  const gapPct = ((dayOpen - Math.max(0.0001, eq.priorClose)) / Math.max(0.0001, eq.priorClose)) * 100;
  const highSpikePct = ((dayHigh - Math.max(0.0001, eq.priorClose)) / Math.max(0.0001, eq.priorClose)) * 100;
  const isBullTrap = (dayRangePct < 35 && price < vwapPrice * 0.998 && (gapPct >= 0.85 || highSpikePct >= 2.0));
  const isStrongIntraday = (dayRangePct >= 70 && price >= vwapPrice && rvol >= 0.85);
  const tapeStructureCn = isBullTrap ? "⚠️ 冲高诱多派发"
    : (dayRangePct < 30 && price < vwapPrice ? "日内弱势压制"
    : (isStrongIntraday ? "🔥 日内强势承接"
    : (price >= vwapPrice ? "稳守分时均价" : "均价下方震荡")));
  const tapePillClass = isBullTrap ? "pill-red"
    : (dayRangePct < 30 && price < vwapPrice ? "pill-amber"
    : (isStrongIntraday ? "pill-green"
    : (price >= vwapPrice ? "pill-blue" : "pill-neutral")));

  // Pro Short-Term Pillar 2: Dual R-Multiple Targets (1.5R scale-half + breakeven, 2.5R swing exit) & Nearest Structural Resistance Net R:R
  const sweetLow = roundPricePrecision(Math.max(stopPrice * 1.002, ma5 - 0.45 * atr));
  const sweetHigh = roundPricePrecision(ma5 + 0.48 * atr);
  const tp1Price = roundPricePrecision(price + 1.5 * riskPerShare);
  const tp2Price = roundPricePrecision(price + 2.5 * riskPerShare);

  const swing20High = Math.max(...series.slice(-20));
  const resCandidates = [];
  if (!ma20Rising && ma20 > price * 1.004) resCandidates.push({ p: ma20, label: "下压20日线" });
  if (isBullTrap && dayHigh > price * 1.012) resCandidates.push({ p: dayHigh, label: "日内诱多高点" });
  if (swing20High > price * 1.008) resCandidates.push({ p: swing20High, label: "20日波段前高" });
  if (Number(eq.high52w) > price * 1.008) resCandidates.push({ p: Number(eq.high52w), label: "52周前高" });
  resCandidates.sort((a, b) => a.p - b.p);
  const nearestRes = resCandidates.length > 0
    ? resCandidates[0]
    : { p: roundPricePrecision(price + 3.2 * atr), label: "上方突破无近阻" };
  const fricPerShare = price * 0.0015; // 15 bps round-trip execution friction
  const netUpside = Math.max(0, nearestRes.p - price - fricPerShare);
  const netRR = Number((netUpside / (riskPerShare + fricPerShare)).toFixed(2));
  const macroVix = Number(MACRO_ECON_DEC2026?.vix) || 21.67;
  const macroSizeMult = macroVix >= 20 ? 0.5 : 1.0;

  const customCat = state.customCatalysts[eq.symbol];
  const hasHardEvent = Boolean(eq.eventTag) || (customCat && customCat.polarity === "BEARISH_CRITICAL");
  const hasModBear = customCat && customCat.polarity === "BEARISH_MODERATE";
  const hasBullCat = customCat && customCat.polarity === "BULLISH_CATALYST";

  const g1Pass = !hasHardEvent && !(hasModBear && vwapAtr < 0);
  const g1Detail = hasHardEvent ? (customCat ? customCat.headline : eq.eventDetail)
    : (hasModBear ? (vwapAtr < 0 ? "利空且跌破分时均价" : "轻度利空但守住均价")
    : (hasBullCat && vwapAtr >= 0 ? "利好催化且站稳均价" : "无财报推迟或重大利空"));

  const shockDrop = (chgPct <= -4.5 && rvol >= 1.35) || (vwapAtr <= -0.85 && rvol >= 1.45);
  const g2Pass = !shockDrop;
  const g2Detail = g2Pass ? `涨跌 ${chgPct >= 0 ? "+" : ""}${chgPct.toFixed(2)}% · 量比 ${rvol.toFixed(2)}x` : "放量急跌熔断保护";

  const breadth = computeCohortBreadth();
  const resilient = chgPct > 0.5 && vwapAtr >= 0.20 && rvol >= 1.1;
  const g3Pass = !breadth.tripped || resilient;
  const g3Detail = !breadth.tripped ? `${breadth.abovePct}% 股票站稳均价` : (resilient ? "大盘偏弱但该股逆势抗跌" : `大盘受压 (${breadth.reason})`);

  const g4Pass = price >= ma20 * 0.965 && ma20HeadroomR >= 1.2;
  const g4Detail = ma20HeadroomR < 1.2 ? `上方20日线压顶仅 ${ma20HeadroomR.toFixed(1)}R`
    : (price >= ma20 * 0.965 ? `20日线 $${ma20.toFixed(2)} ${ma20Rising ? "向上" : "走平"}` : `跌破20日趋势线 $${ma20.toFixed(2)}`);

  const inSweetSpot = d5Atr >= -0.45 && d5Atr <= 0.48;
  const overextended = d5Atr > 0.48 || rsi14 >= 70;
  const g5Pass = inSweetSpot && rsi14 < 70;
  const g5Detail = rsi14 >= 70 ? `RSI ${rsi14.toFixed(0)} 过热勿追`
    : (d5Atr > 0.48 ? `高于5日线 +${d5Atr.toFixed(2)}A 偏高`
    : (d5Atr < -0.45 ? `跌离5日线 ${d5Atr.toFixed(2)}A 偏弱` : `处于5日线绿带 (${d5Atr >= 0 ? "+" : ""}${d5Atr.toFixed(2)}A)`));

  const reqVwap = chgPct < 0 ? 0.0 : -0.10;
  const vwapOk = vwapAtr >= reqVwap && rvol >= 0.60 && !isBullTrap;
  const g6Pass = vwapOk && twoBars;
  const g6Detail = isBullTrap ? `冲高回落破均价 (日内分位 ${dayRangePct.toFixed(0)}% 诱多盘)`
    : (vwapAtr < reqVwap ? `跌破分时均价 $${vwapPrice.toFixed(2)}`
    : (rvol < 0.60 ? `量比 ${rvol.toFixed(2)}x 缩量清淡`
    : (!twoBars ? "等5分钟K线二次站稳" : `站稳均价 $${vwapPrice.toFixed(2)} · 分位 ${dayRangePct.toFixed(0)}%`)));

  let verdict = "BROKEN_TREND", verdictCn = "趋势偏弱", badgeClass = "pill-neutral", reason = g4Detail;
  if (!g1Pass) { verdict = "EVENT_BLACKOUT"; verdictCn = "事件拉闸"; badgeClass = "pill-red"; reason = g1Detail; }
  else if (!g2Pass) { verdict = "SHOCK_HALT"; verdictCn = "急跌熔断"; badgeClass = "pill-red"; reason = g2Detail; }
  else if (!g3Pass) { verdict = "REGIME_GATED"; verdictCn = "大盘休战"; badgeClass = "pill-red"; reason = g3Detail; }
  else if (!g4Pass) { verdict = "BROKEN_TREND"; verdictCn = ma20HeadroomR < 1.2 ? "阻力压顶" : "跌破趋势"; badgeClass = "pill-neutral"; reason = g4Detail; }
  else if (overextended) { verdict = "LEADER_EXTENDED"; verdictCn = "偏高勿追"; badgeClass = "pill-amber"; reason = g5Detail; }
  else if (isBullTrap) { verdict = "LEADER_FADED"; verdictCn = "冲高诱多"; badgeClass = "pill-amber"; reason = g6Detail; }
  else if (!g5Pass) { verdict = "BELOW_MA5"; verdictCn = "等待企稳"; badgeClass = "pill-neutral"; reason = g5Detail; }
  else if (!vwapOk) { verdict = "LEADER_FADED"; verdictCn = "破均价线"; badgeClass = "pill-amber"; reason = g6Detail; }
  else if (!twoBars) { verdict = "ENTRY_ARMED"; verdictCn = "买点预备"; badgeClass = "pill-green"; reason = g6Detail; }
  else { verdict = "ENTRY_CONFIRMED"; verdictCn = "黄金买点"; badgeClass = "pill-green"; reason = `${g5Detail}，${g6Detail}`; }

  const gates = [
    { id: "G1", name: "公告排雷", pass: g1Pass, detail: g1Detail },
    { id: "G2", name: "量价平稳", pass: g2Pass, detail: g2Detail },
    { id: "G3", name: "大盘顺风", pass: g3Pass, detail: g3Detail },
    { id: "G4", name: "20日趋势", pass: g4Pass, detail: g4Detail },
    { id: "G5", name: "5日绿带", pass: g5Pass, detail: g5Detail },
    { id: "G6", name: "分时站稳", pass: g6Pass, detail: g6Detail }
  ];

  const out = {
    symbol: eq.symbol, cn: eq.cn, name: eq.name, sector: eq.sector, isDefault: eq.isDefault, isMacro: Boolean(eq.isMacro),
    mcapB: eq.mcapB, pe: eq.pe, eps: eq.eps, high52w: eq.high52w, low52w: eq.low52w,
    priorClose: eq.priorClose, dayOpen, dayHigh, dayLow, dayRangePct, gapPct, isBullTrap, isStrongIntraday,
    tapeStructureCn, tapePillClass, sweetLow, sweetHigh, tp1Price, tp2Price,
    nearestResPrice: roundPricePrecision(nearestRes.p), nearestResLabel: nearestRes.label, netRR, macroSizeMult,
    price, chgPct, ma5, ma20, ma20Rising, atr, d5Atr,
    vwapPrice, vwapAtr, rvol, rsi14, rsiSeries: rsiInfo.series, rsi70Price, rsi30Price,
    stopPrice, stopDistPct, stopBps, maxWeightPct, series,
    verdict, verdictCn, badgeClass, reason, gates, knownAt: eq.knownAt, sourceName: eq.sourceName
  };
  if (!isAct) state.evalCache[eq.symbol] = { key: cacheKey, val: out };
  return out;
}

// ==================== FLOATING 8-MASTER COMPANION (ZERO BUGS, VIEWPORT CLAMPED) ====================
function getMaster() {
  return MASTER_PROFILES[state.activeMaster] || MASTER_PROFILES.buffett;
}

let pointerHideTimer = null;
let pointerDelayTimer = null;

function clearHoppingPointer() {
  if (pointerDelayTimer) { clearTimeout(pointerDelayTimer); pointerDelayTimer = null; }
  if (pointerHideTimer) { clearTimeout(pointerHideTimer); pointerHideTimer = null; }
  const ptr = document.getElementById("hoppingPointer");
  if (ptr) ptr.classList.add("hidden");
  document.querySelectorAll(".coach-spotlight").forEach(el => el.classList.remove("coach-spotlight"));
}

function clampMasterCardToViewport() {
  const card = document.getElementById("floatingMasterCard");
  if (!card || card.classList.contains("hidden")) return;
  // Only clamp explicit top/left when card has been positioned via drag
  if (!card.style.left || card.style.left === "auto") return;
  const rect = card.getBoundingClientRect();
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  const maxLeft = Math.max(8, vw - rect.width - 8);
  const maxTop = Math.max(62, vh - rect.height - 8);
  const clampedLeft = Math.max(8, Math.min(maxLeft, rect.left));
  const clampedTop = Math.max(62, Math.min(maxTop, rect.top));
  card.style.left = clampedLeft + "px";
  card.style.top = clampedTop + "px";
}

function setMasterVisibility(mode) {
  state.masterVisibility = mode; // "CARD" | "ORB" | "HIDDEN"
  const card = document.getElementById("floatingMasterCard");
  const orbWrap = document.getElementById("floatingMasterOrbWrap");
  const topBtn = document.getElementById("btnToggleMasterVisibility");
  const topLbl = document.getElementById("masterVisLabel");

  if (mode !== "CARD") {
    clearHoppingPointer();
    if (typeof window.speechSynthesis !== "undefined") { try { window.speechSynthesis.cancel(); } catch (_) {} }
  }

  card.classList.toggle("hidden", mode !== "CARD");
  orbWrap.classList.toggle("hidden", mode !== "ORB");
  orbWrap.classList.toggle("flex", mode === "ORB");

  if (mode === "CARD") {
    topLbl.textContent = "👑 宗师";
    topBtn.style.background = "var(--sig-amber-bg)";
    requestAnimationFrame(clampMasterCardToViewport);
  } else if (mode === "ORB") {
    topLbl.textContent = "👑 悬浮球";
    topBtn.style.background = "";
  } else {
    topLbl.textContent = "👑 唤出宗师";
    topBtn.style.background = "";
  }
}

function syncMasterTabsUi() {
  const m = getMaster();
document.querySelectorAll(".master-tab").forEach(btn => {
    const active = btn.dataset.master === state.activeMaster;
    btn.style.background = active ? "var(--ink-primary)" : "var(--bg-subtle)";
    btn.style.color = active ? "var(--bg-surface)" : "var(--ink-secondary)";
  });
  document.getElementById("masterCardTitle").textContent = m.name;
  document.getElementById("masterStyleTag").textContent = m.tag;
  document.getElementById("masterOrbName").textContent = `${m.name}陪盘`;
}

function speakMaster(text, isAlert) {
  const m = getMaster();
  const img = document.getElementById("masterAvatarImg");
  const orbImg = document.getElementById("masterOrbImg");
  const src = isAlert ? (m.panicAvatar || m.avatar) : m.avatar;
  if (img.getAttribute("src") !== src) img.setAttribute("src", src);
  if (orbImg.getAttribute("src") !== src) orbImg.setAttribute("src", src);

  syncMasterTabsUi();
  document.getElementById("masterSpeechText").textContent = text;

  img.classList.remove("master-hop");
  void img.offsetWidth;
  img.classList.add("master-hop");

  if (state.speechEnabled && state.masterVisibility !== "HIDDEN" && typeof window.speechSynthesis !== "undefined") {
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(`${m.name}：${text}`);
      u.lang = "zh-CN";
      u.rate = 1.06;
      window.speechSynthesis.speak(u);
    } catch (_) {}
  }
}

function hopMasterToElement(targetId, shortTip) {
  clearHoppingPointer();
  if (state.masterVisibility === "HIDDEN") return;
  const el = document.getElementById(targetId);
  const ptr = document.getElementById("hoppingPointer");
  if (!el || !ptr) return;

  const m = getMaster();
  document.getElementById("hoppingPointerImg").setAttribute("src", m.avatar);
  document.getElementById("hoppingPointerName").textContent = m.name + "指路";
  document.getElementById("hoppingPointerTip").textContent = shortTip;

  el.classList.add("coach-spotlight");
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });

  pointerDelayTimer = setTimeout(() => {
    if (state.masterVisibility === "HIDDEN") return;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) return;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const maxLeft = Math.max(12, vw - 290);
    const targetLeft = Math.max(12, Math.min(maxLeft, rect.left + Math.min(36, rect.width * 0.12)));
    const targetTop = Math.max(66, Math.min(vh - 96, rect.top - 22));
    ptr.style.left = targetLeft + "px";
    ptr.style.top = targetTop + "px";
    ptr.classList.remove("hidden");
  }, 190);

  pointerHideTimer = setTimeout(() => {
    clearHoppingPointer();
  }, 5200);
}

function switchMaster(masterId, silent) {
  if (!MASTER_PROFILES[masterId]) return;
  state.activeMaster = masterId;
  const eq = getSelectedEquity();
  const ev = evaluateStock(eq, true);
  const fd = getFundamentalsFor(eq);
  const res = MASTER_PROFILES[masterId].evaluate(ev, fd);
  syncMasterTabsUi();
  renderPantheonBoard(ev);
  if (!silent) {
    if (state.masterVisibility === "HIDDEN") setMasterVisibility("CARD");
    speakMaster(res.text, res.vote === "VETO");
  }
  requestAnimationFrame(clampMasterCardToViewport);
}

function renderMissionMenu() {
  const doneCnt = Object.keys(state.completedMissions).length;
  document.getElementById("missionProgressBadge").textContent = `${doneCnt}/${MISSIONS.length}`;
  document.getElementById("masterOrbSub").textContent = `任务 ${doneCnt}/${MISSIONS.length} · 点我展开`;
  const grid = document.getElementById("missionGridContainer");
  grid.innerHTML = "";
  MISSIONS.forEach((ms, idx) => {
    const done = Boolean(state.completedMissions[ms.id]);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "text-left px-2.5 py-2 rounded-xl border text-[11.5px] font-semibold cursor-pointer transition-colors flex items-center justify-between gap-1";
    btn.style.background = done ? "var(--sig-green-bg)" : "var(--bg-surface)";
    btn.style.borderColor = idx === state.currentMissionIdx ? "var(--sig-blue)" : "var(--hairline)";
    btn.style.color = done ? "var(--sig-green)" : "var(--ink-primary)";
    btn.innerHTML = `<span class="truncate">${ms.short}</span><span>${done ? "✓" : "→"}</span>`;
    btn.addEventListener("click", () => runMission(idx));
    grid.appendChild(btn);
  });
}

function runMission(idx) {
  const ms = MISSIONS[idx];
  if (!ms) return;
  state.currentMissionIdx = idx;
  state.completedMissions[ms.id] = true;
  if (state.activeTab !== ms.tab) switchTab(ms.tab);
  ms.run();
  renderMissionMenu();
  hopMasterToElement(ms.targetId, ms.tip);
  requestAnimationFrame(clampMasterCardToViewport);
}

// Mouse + Touch Draggable Master Companion with strict Viewport Clamping
(function initDraggableMaster() {
  const card = document.getElementById("floatingMasterCard");
  const handle = document.getElementById("masterDragHandle");
  let dragging = false, startX = 0, startY = 0, origLeft = 0, origTop = 0;

  function beginDrag(clientX, clientY, target) {
    if (target && target.closest("button")) return;
    dragging = true;
    const r = card.getBoundingClientRect();
    startX = clientX;
    startY = clientY;
    origLeft = r.left;
    origTop = r.top;
    card.style.right = "auto";
    card.style.bottom = "auto";
    card.style.left = origLeft + "px";
    card.style.top = origTop + "px";
  }
  function moveDrag(clientX, clientY) {
    if (!dragging) return;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const nx = Math.max(8, Math.min(vw - card.offsetWidth - 8, origLeft + (clientX - startX)));
    const ny = Math.max(62, Math.min(vh - card.offsetHeight - 8, origTop + (clientY - startY)));
    card.style.left = nx + "px";
    card.style.top = ny + "px";
  }

  handle.addEventListener("mousedown", e => beginDrag(e.clientX, e.clientY, e.target));
  window.addEventListener("mousemove", e => moveDrag(e.clientX, e.clientY));
  window.addEventListener("mouseup", () => { dragging = false; });

  handle.addEventListener("touchstart", e => {
    const t = e.touches[0];
    if (t) beginDrag(t.clientX, t.clientY, e.target);
  }, { passive: true });
  window.addEventListener("touchmove", e => {
    if (!dragging) return;
    const t = e.touches[0];
    if (t) moveDrag(t.clientX, t.clientY);
  }, { passive: true });
  window.addEventListener("touchend", () => { dragging = false; });
  window.addEventListener("resize", clampMasterCardToViewport);
})();

// ==================== MACRO STRIP, MACRO ECON BAR, FUNDAMENTALS & 8-MASTER BOARD ====================
let priceChart = null;
let rsiChart = null;
let tmChart = null;
let dcfChart = null;

function getChartColors() {
  const dark = state.theme === "obsidian";
  return {
    ink: dark ? "#F5F5F7" : "#1D1D1F",
    muted: dark ? "#8E8E93" : "#86868B",
    grid: dark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.05)",
    price: dark ? "#0A84FF" : "#0066CC",
    priceFill: dark ? "rgba(10,132,255,0.12)" : "rgba(0,102,204,0.08)",
    sweetBorder: dark ? "rgba(48,209,88,0.55)" : "rgba(0,135,90,0.45)",
    sweetFill: dark ? "rgba(48,209,88,0.14)" : "rgba(0,135,90,0.12)",
    ma5: dark ? "#30D158" : "#00875A",
    ma20: dark ? "#FFD60A" : "#B87503",
    stop: dark ? "#FF453A" : "#D92D20",
    overlay: dark ? "#BF5AF2" : "#6E3FF3"
  };
}

function renderMacroStrip(allEvaluations) {
  MACRO_SYMBOLS.forEach(sym => {
    const b = state.benchmarks[sym];
    if (!b) return;
    const eq = state.equities.find(e => e.symbol === sym);
    if (eq) {
      b.livePrice = eq.livePrice;
      b.series = eq.series.slice();
    }
    const chg = ((b.livePrice / b.priorClose) - 1) * 100;
    const up = chg >= 0;
    const pEl = document.getElementById("macroPrice-" + sym);
    if (pEl) pEl.textContent = "$" + b.livePrice.toFixed(2);
    const pill = document.getElementById("macroChg-" + sym);
    if (pill) {
      pill.textContent = (up ? "+" : "") + chg.toFixed(2) + "%";
      pill.className = "pill num text-[10.5px] py-0.5 px-2 " + (up ? "pill-green" : "pill-red");
    }
    const card = document.getElementById("macroCard-" + sym);
    if (card) {
      card.style.borderColor = (state.selectedSymbol === sym || state.overlayBench === sym)
        ? "var(--sig-blue)" : "var(--hairline)";
    }

    const svgEl = document.getElementById("macroSvg-" + sym);
    if (svgEl) {
      const pts = b.series.slice(-22);
      const minV = Math.min(...pts);
      const maxV = Math.max(...pts);
      const span = Math.max(0.01, maxV - minV);
      const coords = pts.map((v, i) => {
        const x = (i / (pts.length - 1)) * 92 + 2;
        const y = 36 - ((v - minV) / span) * 32;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      });
      const stroke = up ? "var(--sig-green)" : "var(--sig-red)";
      const poly = coords.join(" ");
      svgEl.innerHTML = `
        <polygon points="2,38 ${poly} 94,38" fill="${stroke}" opacity="0.12"></polygon>
        <polyline points="${poly}" fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></polyline>
      `;
    }
  });

  const breadth = computeCohortBreadth();
  const regPill = document.getElementById("regimePill");
  regPill.textContent = breadth.tripped ? "急跌休战" : "顺风放行";
  regPill.className = "pill " + (breadth.tripped ? "pill-red" : "pill-green");

  let armed = 0, blackout = 0;
  allEvaluations.filter(e => !e.isMacro).forEach(ev => {
    if (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") armed++;
    else if (ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT" || ev.verdict === "REGIME_GATED") blackout++;
  });
  document.getElementById("breadthInlineSummary").textContent =
    `池内 ${breadth.abovePct}% 站稳分时均价 · 黄金买点 ${armed} 只 · 风险拉闸 ${blackout} 只`;
}

function renderMacroIndicatorsBar() {
  const grid = document.getElementById("macroIndicatorsGrid");
  if (!grid) return;
  const spyEq = state.equities.find(e => e.symbol === "SPY");
  const spyPrice = spyEq ? spyEq.livePrice : 724.26;
  const spyEps = 26.43; // 724.26 / 27.4 PE = $26.43 TTM EPS
  const spyEy = (spyEps / Math.max(1, spyPrice)) * 100;
  const y10 = state.macro10yYield || MACRO_ECON_DEC2026.us10yYield;
  const liveErp = spyEy - y10;
  const spread2s10s = Math.round((y10 - MACRO_ECON_DEC2026.us2yYield) * 100);

  if (grid.childElementCount !== MACRO_ECON_DEC2026.cards.length) {
    grid.innerHTML = "";
    MACRO_ECON_DEC2026.cards.forEach(item => {
      const toneCls = item.tone === "red" ? "pill-red" : (item.tone === "amber" ? "pill-amber" : "pill-blue");
      const box = document.createElement("div");
      box.className = "card-subtle px-2.5 py-2 flex flex-col justify-between gap-1";
      box.setAttribute("data-macro-ind", item.id);
      box.title = item.note;
      box.innerHTML = `
        <div class="flex items-center justify-between gap-1">
          <span class="text-[10.5px] truncate" style="color: var(--ink-muted);">${item.label}</span>
          <span class="pill ${toneCls} text-[9.5px] py-0 px-1.5 shrink-0" data-ind="delta">${item.delta}</span>
        </div>
        <strong class="num text-xs sm:text-[13px] whitespace-nowrap truncate" data-ind="val">${item.id === "erp" ? ((liveErp >= 0 ? "+" : "") + liveErp.toFixed(2) + "%") : (item.id === "us10y" ? (y10.toFixed(2) + "%") : item.value)}</strong>
      `;
      grid.appendChild(box);
    });
  }

  // Surgically keep 10Y yield & dynamic S&P 500 Equity Risk Premium (ERP) live!
  const u10Card = grid.querySelector('[data-macro-ind="us10y"]');
  if (u10Card) {
    u10Card.querySelector('[data-ind="val"]').textContent = `${y10.toFixed(2)}%`;
    u10Card.querySelector('[data-ind="delta"]').textContent = `利差 ${spread2s10s >= 0 ? "+" : ""}${spread2s10s}bp`;
  }
  const erpCard = grid.querySelector('[data-macro-ind="erp"]');
  if (erpCard) {
    const vEl = erpCard.querySelector('[data-ind="val"]');
    vEl.textContent = `${liveErp >= 0 ? "+" : ""}${liveErp.toFixed(2)}%`;
    vEl.style.color = liveErp >= 0 ? "var(--sig-green)" : "var(--sig-amber)";
    erpCard.querySelector('[data-ind="delta"]').textContent = `E/P ${spyEy.toFixed(2)}%`;
  }
}

function renderFundamentalsStrip(ev) {
  const eq = state.equities.find(e => e.symbol === ev.symbol) || getSelectedEquity();
  const fd = getFundamentalsFor(eq);
  const badge = document.getElementById("fundSourceBadge");
  badge.textContent = fd.isLiveFinnhub ? "Finnhub 实时财报已同步" : "基准财报快照 + 5.02% 美债锚";
  badge.className = "pill text-[10px] " + (fd.isLiveFinnhub ? "pill-green" : "pill-blue");
  document.getElementById("fundRange52w").textContent =
    `52周区间: $${(fd.low52w || 0).toFixed(2)} – $${(fd.high52w || 0).toFixed(2)} · 市值 $${(fd.mcapB || 0).toFixed(1)}B`;

  const cells = [
    {
      k: "市盈率 PE / EPS",
      v: fd.pe && fd.pe > 0 ? `${fd.pe.toFixed(1)}x` : (fd.eps !== null && fd.eps < 0 ? "会计亏损" : "ETF/指数"),
      s: fd.eps !== null ? `EPS $${fd.eps.toFixed(2)}` : "跨资产标的"
    },
    {
      k: "盈利收益率 vs 10Y美债",
      v: `${fd.earnYield.toFixed(2)}%`,
      s: `ERP ${fd.erpVs10y >= 0 ? "+" : ""}${fd.erpVs10y.toFixed(2)}%`,
      color: fd.erpVs10y >= 0 ? "var(--sig-green)" : "var(--sig-amber)"
    },
    {
      k: "逆向DCF隐含10年增速",
      v: `${fd.impliedGrowth10y >= 0 ? "+" : ""}${fd.impliedGrowth10y.toFixed(1)}%/年`,
      s: fd.impliedGrowth10y > 28 ? "预期紧绷" : (fd.impliedGrowth10y <= 18 ? "安全垫厚" : "成长适中"),
      color: fd.impliedGrowth10y > 28 ? "var(--sig-red)" : "var(--sig-green)"
    },
    {
      k: "林奇 PEG / 营收增速",
      v: fd.peg !== null ? `${fd.peg.toFixed(2)}x` : "—",
      s: fd.revGrowth !== null ? `营收同比 ${fd.revGrowth >= 0 ? "+" : ""}${fd.revGrowth.toFixed(1)}%` : "按隐含增速折算"
    },
    {
      k: "巴菲特 ROE / 毛利率",
      v: fd.roe !== null ? `${fd.roe.toFixed(1)}%` : (fd.eps && fd.eps > 0 ? "盈利造血" : "待拉取"),
      s: fd.grossMargin !== null ? `毛利率 ${fd.grossMargin.toFixed(1)}%` : "点击标的自动同步"
    },
    {
      k: "达利欧 Beta 弹性",
      v: `${fd.beta}x`,
      s: fd.beta > 1.5 ? "高弹性高波动" : (fd.beta < 0.6 ? "防御低相关" : "标普同步盘")
    }
  ];

  const grid = document.getElementById("fundamentalsGrid");
  grid.innerHTML = cells.map(c => `
    <div class="p-2 rounded-lg border" style="background: var(--bg-surface); border-color: var(--hairline);">
      <div class="text-[10.5px] truncate" style="color: var(--ink-muted);">${c.k}</div>
      <div class="font-bold num text-xs sm:text-[13px] mt-0.5" style="${c.color ? "color:" + c.color : ""}">${c.v}</div>
      <div class="text-[10.5px] num truncate mt-0.5" style="color: var(--ink-secondary);">${c.s}</div>
    </div>
  `).join("");
}

function renderPantheonBoard(ev) {
  const eq = state.equities.find(e => e.symbol === ev.symbol) || getSelectedEquity();
  const fd = getFundamentalsFor(eq);
  const grid = document.getElementById("pantheonCardsGrid");
  if (!grid) return;

  const keys = Object.keys(MASTER_PROFILES);
  // Mount 8 master cards ONCE so base64 Retina portraits NEVER re-decode or flicker on 1s ticks!
  if (grid.children.length !== keys.length) {
    grid.innerHTML = "";
    keys.forEach(key => {
      const m = MASTER_PROFILES[key];
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "pantheonCard-" + key;
      btn.setAttribute("data-pick-master", key);
      btn.className = "pantheon-card text-left p-3 rounded-2xl border transition-colors cursor-pointer flex flex-col justify-between gap-2";
      btn.innerHTML = `
        <div class="flex items-center justify-between gap-2 w-full">
          <div class="flex items-center gap-2.5 min-w-0">
            <img data-p="img" src="${m.avatar}" alt="${m.name}" class="w-12 h-12 rounded-xl avatar-hd border shrink-0" style="border-color: var(--accent-gold);" />
            <div class="min-w-0">
              <div class="text-xs font-bold truncate">${m.name}</div>
              <div class="text-[10.5px] truncate" style="color: var(--ink-muted);">${m.tag}</div>
            </div>
          </div>
          <span data-p="pill" class="pill text-[10.5px] shrink-0"></span>
        </div>
        <div data-p="text" class="text-[11.5px] leading-relaxed" style="color: var(--ink-primary);"></div>
        <div class="flex items-center justify-between text-[10.5px] num pt-1 border-t w-full" style="border-color: var(--hairline); color: var(--ink-muted);">
          <span data-p="metric"></span>
          <span data-p="status" style="color: var(--sig-blue);"></span>
        </div>
      `;
      btn.addEventListener("click", () => switchMaster(key, false));
      grid.appendChild(btn);
    });
  }

  let buyCnt = 0, waitCnt = 0, vetoCnt = 0;
  keys.forEach(key => {
    const m = MASTER_PROFILES[key];
    const res = m.evaluate(ev, fd);
    if (res.vote === "BUY") buyCnt++;
    else if (res.vote === "VETO") vetoCnt++;
    else waitCnt++;

    const isActive = state.activeMaster === key;
    const pillCls = res.vote === "BUY" ? "pill-green" : (res.vote === "VETO" ? "pill-red" : "pill-amber");
    const avatarSrc = (res.vote === "VETO" && m.panicAvatar) ? m.panicAvatar : m.avatar;
    const card = document.getElementById("pantheonCard-" + key);
    if (!card) return;
    card.style.background = isActive ? "var(--sig-blue-bg)" : "var(--bg-elevated)";
    card.style.borderColor = isActive ? "var(--sig-blue)" : "var(--hairline)";
    const imgEl = card.querySelector('[data-p="img"]');
    if (imgEl && imgEl.getAttribute("src") !== avatarSrc) imgEl.setAttribute("src", avatarSrc);
    const pillEl = card.querySelector('[data-p="pill"]');
    if (pillEl) {
      pillEl.className = `pill ${pillCls} text-[10.5px] shrink-0`;
      pillEl.textContent = res.voteCn;
    }
    const txtEl = card.querySelector('[data-p="text"]');
    if (txtEl) txtEl.textContent = res.text;
    const metEl = card.querySelector('[data-p="metric"]');
    if (metEl) metEl.textContent = `核心依据: ${res.metric}`;
    const stEl = card.querySelector('[data-p="status"]');
    if (stEl) stEl.textContent = isActive ? "● 当前陪盘" : "设为陪盘 →";
  });

  const sumEl = document.getElementById("pantheonVoteSummary");
  sumEl.textContent = `${buyCnt} 票看多 · ${waitCnt} 票观望 · ${vetoCnt} 票否决`;
  sumEl.className = "pill num " + (vetoCnt >= 3 ? "pill-red" : (buyCnt >= 5 ? "pill-green" : "pill-amber"));
}

// ==================== SERENE IN-PLACE HERO CHART ENGINE (ZERO DESTROY ON TICKS!) ====================
